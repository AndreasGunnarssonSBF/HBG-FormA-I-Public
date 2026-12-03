"""RAG (F-33/F-42) — självbetjänad kunskapsmapp med klassningsstyrd lagring.

Princip (Kravspec 3.2.1 / Funktionsgap 8.1):
- **Känslig/personuppgift** → **lokal** vektorlagring (denna modul). Embeddings
  genereras av en **lokal** modell via gatewayen och lämnar aldrig servern.
- **Öppen/intern** → får gå till Eneo (när Eneos ingest-API bekräftats). Tills dess
  faller allt tillbaka på den lokala lagringen — det är den säkra defaulten.

Pilot-lagringen är **SQLite med vektorer som JSON + cosine i Python** — enkelt, lokalt,
utan extra tjänst, och räcker för pilotens volymer. `postgres-rag` (pgvector) är
skala-upp-vägen (samma gränssnitt, byt `LocalVectorStore` mot en pgvector-backend)."""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone

from .classification import DataClass, _coerce_class
from .config import settings


# ---- chunking --------------------------------------------------------------

def chunk_text(text: str, size: int = 800, overlap: int = 120) -> list[str]:
    """Dela text i ~size-teckens bitar på ordgräns, med överlapp."""
    text = (text or "").strip()
    if not text:
        return []
    chunks: list[str] = []
    i, n = 0, len(text)
    while i < n:
        end = min(i + size, n)
        if end < n:
            j = text.rfind(" ", i, end)
            if j > i:
                end = j
        piece = text[i:end].strip()
        if piece:
            chunks.append(piece)
        if end >= n:
            break
        i = max(end - overlap, i + 1)
    return chunks


# ---- likhet ----------------------------------------------------------------

def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b:
        return 0.0
    s = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return s / (na * nb) if na and nb else 0.0


# ---- lexikalisk likhet (BM25) för hybrid-sökning ---------------------------
# Rren vektorsökning missar frågor där SVARET sitter i ett kort, nyckelords-
# tätt chunk (t.ex. en tabellcell) som cosinuslikheten rankar lågt. BM25 fångar
# exakt term-överlapp och kompletterar därför vektorn. Fusionen (RRF nedan) körs
# på redan lagrade chunk-texter vid frågetillfället — INGEN om-embedding behövs.

_TOKEN_RE = re.compile(r"[0-9a-zA-ZåäöÅÄÖéèüÉÈÜ]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


def bm25_scores(query: str, texts: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    """BM25-poäng för `query` mot varje text i `texts` (Okapi BM25, IDF över just
    denna kandidatmängd). Returnerar 0.0 för alla när frågan saknar termer."""
    q_terms = set(_tokens(query))
    if not q_terms or not texts:
        return [0.0] * len(texts)
    tokenized = [_tokens(t) for t in texts]
    n = len(tokenized)
    avgdl = (sum(len(t) for t in tokenized) / n) or 1.0
    df: dict[str, int] = {}
    for toks in tokenized:
        for term in set(toks) & q_terms:
            df[term] = df.get(term, 0) + 1
    idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
    scores: list[float] = []
    for toks in tokenized:
        dl = len(toks)
        if not dl:
            scores.append(0.0)
            continue
        tf: dict[str, int] = {}
        for w in toks:
            if w in q_terms:
                tf[w] = tf.get(w, 0) + 1
        s = 0.0
        for term, f in tf.items():
            s += idf.get(term, 0.0) * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / avgdl))
        scores.append(s)
    return scores


def rrf_fuse(*orderings: list[int], n: int, c: int = 60) -> list[float]:
    """Reciprocal Rank Fusion: väg samman flera rankningar (listor av index i
    fallande relevansordning) till en poäng per index. Robust och parameterfattig
    — standardsättet att kombinera vektor- och lexikalisk rankning."""
    fused = [0.0] * n
    for order in orderings:
        for rank, idx in enumerate(order):
            fused[idx] += 1.0 / (c + rank)
    return fused


# ---- embeddings ------------------------------------------------------------

class Embedder:
    """Gränssnitt: text -> vektorer."""
    def embed(self, texts: list[str]) -> list[list[float]]:  # pragma: no cover
        raise NotImplementedError


class GatewayEmbedder(Embedder):
    """Riktig embedder: anropar den LOKALA embeddings-modellen via gatewayen
    (OpenAI-kompatibelt /embeddings). Inget innehåll lämnar servern."""

    def __init__(self, base_url: str | None = None, api_key: str | None = None, model: str | None = None):
        self.base_url = base_url or settings.gateway_base_url
        self.api_key = api_key or settings.gateway_api_key
        self.model = model or settings.embeddings_model

    # Embeddings-backenden avvisar batchar > 32 med 422. Väg A ingestar dokument
    # för dokument och nådde aldrig taket; SharePoint-live embeddar hela sajten på
    # en gång och slog i det direkt (60 chunks).
    MAX_BATCH = 32

    def embed(self, texts: list[str]) -> list[list[float]]:
        import httpx

        out: list[list[float]] = []
        for i in range(0, len(texts), self.MAX_BATCH):
            r = httpx.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "input": texts[i : i + self.MAX_BATCH]},
                timeout=60.0,
            )
            r.raise_for_status()
            out.extend(d["embedding"] for d in r.json()["data"])
        return out


# ---- lokal vektorlagring (SQLite, persistent, ingen egress) ----------------

def _safe(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]", "_", name or "")
    return s[:80] or "default"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LocalVectorStore:
    """En SQLite-fil per projekt; vektorer lagras som JSON. Cosine-sökning i Python.
    Räcker för pilotens volymer; byt mot pgvector vid skala (samma gränssnitt)."""

    def __init__(self, data_dir: str):
        os.makedirs(data_dir, exist_ok=True)
        self.data_dir = data_dir

    def _db(self, project_id: str) -> sqlite3.Connection:
        con = sqlite3.connect(os.path.join(self.data_dir, _safe(project_id) + ".db"))
        con.row_factory = sqlite3.Row
        con.execute(
            """CREATE TABLE IF NOT EXISTS chunks(
                id TEXT PRIMARY KEY, folder TEXT NOT NULL, doc TEXT NOT NULL,
                text TEXT NOT NULL, vec TEXT NOT NULL, created_at TEXT NOT NULL)"""
        )
        con.execute("CREATE INDEX IF NOT EXISTS ix_folder ON chunks(folder)")
        return con

    def add(self, project_id: str, folder: str, doc: str, items: list[tuple[str, list[float]]]) -> int:
        con = self._db(project_id)
        now = _now()
        with con:
            con.executemany(
                "INSERT INTO chunks(id,folder,doc,text,vec,created_at) VALUES(?,?,?,?,?,?)",
                [(uuid.uuid4().hex[:16], _safe(folder), doc, text, json.dumps(vec), now)
                 for text, vec in items],
            )
        con.close()
        return len(items)

    def search(
        self,
        project_id: str,
        folder: str,
        query_vec: list[float],
        k: int = 5,
        query_text: str = "",
    ) -> list[dict]:
        """Hämta top-`k` chunks. Med `query_text` (och RAG_HYBRID != 0) körs
        **hybrid** sökning: vektor-cosinus + BM25, sammanvägt med RRF. Utan
        frågetext (eller hybrid avstängt) faller den tillbaka på ren vektor.

        Varje träff bär `score` (rå cosinus, för procent-badge), `lscore` (BM25)
        och `hybrid` (RRF-poängen som rankningen sorteras på)."""
        con = self._db(project_id)
        rows = con.execute(
            "SELECT id,doc,text,vec FROM chunks WHERE folder=?", (_safe(folder),)
        ).fetchall()
        con.close()
        if not rows:
            return []
        vscores = [cosine(query_vec, json.loads(r["vec"])) for r in rows]
        use_hybrid = os.getenv("RAG_HYBRID", "1") != "0" and bool(_tokens(query_text))
        if use_hybrid:
            lscores = bm25_scores(query_text, [r["text"] for r in rows])
            v_order = sorted(range(len(rows)), key=lambda i: vscores[i], reverse=True)
            l_order = sorted(range(len(rows)), key=lambda i: lscores[i], reverse=True)
            fused = rrf_fuse(v_order, l_order, n=len(rows))
        else:
            lscores = [0.0] * len(rows)
            fused = list(vscores)  # ren vektor-rankning
        order = sorted(range(len(rows)), key=lambda i: fused[i], reverse=True)[:k]
        return [
            {
                "id": rows[i]["id"],
                "doc": rows[i]["doc"],
                "text": rows[i]["text"],
                "score": vscores[i],
                "lscore": round(lscores[i], 6),
                "hybrid": round(fused[i], 6),
            }
            for i in order
        ]

    def folders(self, project_id: str) -> list[dict]:
        path = os.path.join(self.data_dir, _safe(project_id) + ".db")
        if not os.path.exists(path):
            return []
        con = self._db(project_id)
        rows = con.execute(
            "SELECT folder, COUNT(*) AS chunks, COUNT(DISTINCT doc) AS docs "
            "FROM chunks GROUP BY folder ORDER BY folder"
        ).fetchall()
        con.close()
        return [{"folder": r["folder"], "chunks": r["chunks"], "docs": r["docs"]} for r in rows]


# ---- klassningsstyrd dirigering --------------------------------------------

def route_backend(klass: str | DataClass | None) -> str:
    """Vilken lagring ska användas för en dataklass?

    Känslig/personuppgift → 'local' (aldrig moln/Eneo). Öppen/intern → 'eneo'
    (när Eneos ingest-API bekräftats). Okänt → 'local' (säkrast)."""
    resolved = _coerce_class(klass)
    if resolved in (DataClass.OPEN, DataClass.INTERNAL):
        return "eneo"
    return "local"  # personuppgift, känslig, eller okänt -> lokalt


# ---- orkestrering: kunskapsmapp (ingest + query) ---------------------------

class KnowledgeBase:
    def __init__(self, embedder: Embedder, store: LocalVectorStore | None = None):
        self.embedder = embedder
        self.store = store or LocalVectorStore(settings.rag_dir)

    def ingest(self, project_id: str, folder: str, doc_name: str, text: str, klass: str | DataClass | None) -> dict:
        """Indexera ett dokument i projektets kunskapsmapp enligt klassningen.

        I piloten lagras allt **lokalt** (säkrast). För öppen/intern returneras
        backend='eneo' som markör — koppla Eneos ingest när dess API bekräftats."""
        backend = route_backend(klass)
        chunks = chunk_text(text)
        if not chunks:
            return {"ok": False, "reason": "Tomt dokument.", "backend": backend, "chunks": 0}
        vecs = self.embedder.embed(chunks)
        added = self.store.add(project_id, folder, doc_name, list(zip(chunks, vecs)))
        return {
            "ok": True,
            "backend": backend,            # 'local' = klart; 'eneo' = lokalt nu, Eneo när API klart
            "eneo_pending": backend == "eneo",
            "folder": _safe(folder),
            "doc": doc_name,
            "chunks": added,
        }

    def query(self, project_id: str, folder: str, question: str, k: int = 5) -> list[dict]:
        qvec = self.embedder.embed([question])[0]
        return self.store.search(project_id, folder, qvec, k, query_text=question)

    def folders(self, project_id: str) -> list[dict]:
        return self.store.folders(project_id)
