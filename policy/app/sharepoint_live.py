"""SharePoint direktläsning (väg B) — efemärt semantiskt index i minnet.

Bygger ett embeddings-index DIREKT från SharePoint via Graph (app-only) och
håller det ENBART i RAM. Ingenting skrivs till `RAG_DIR` eller någon annan disk.
Vid container-omstart är indexet borta och byggs om från källan; det byggs också
om när det är äldre än TTL (`SP_INDEX_TTL_SEC`, default 3600 s).

Retrieval återanvänder EXAKT samma hybrid-logik som den lokala kunskapsmappen
(`rag.cosine` + `rag.bm25_scores` + `rag.rrf_fuse`), och svaret genereras med den
delade motorn (`rag_answer._build_context` + `_chat`/`_chat_stream`) på den lokala
modellen. Frågan kan innehålla personuppgifter → inget lämnar servern.

Indexet byggs app-only och delas mellan användare (annars skulle varje person betala
hela byggkostnaden), men INGEN text når modellen förrän Graph bekräftat att just den
frågande användaren får läsa dokumentet — med hens EGET delegerade token (`_trim`).
Åtkomsten blir därmed identisk med SharePoints egen: den som saknar behörighet får
inga träffar. Utan token ges inga träffar alls (fail-closed).

Klassning: hård **känslig** — svaret genereras alltid lokalt.
"""
from __future__ import annotations

import hashlib
import re
import os
import threading
import time

from . import adresser
from . import rag_answer
from .ingest import DOC_EXTS, IMAGE_EXTS, TEXT_EXTS, extract_text, ocr_available
from .rag import GatewayEmbedder, bm25_scores, chunk_text, cosine, rrf_fuse

# --- konfiguration ----------------------------------------------------------

TTL = int(os.getenv("SP_INDEX_TTL_SEC", "3600"))
# Hoppa över filer större än så här (nedladdning + OCR blir dyrt); default 25 MB.
MAX_FILE_BYTES = int(os.getenv("SP_MAX_FILE_MB", "25")) * 1024 * 1024
ANSWER_MODEL = os.getenv("SHAREPOINT_ANSWER_MODEL", rag_answer.DEFAULT_ANSWER_MODEL)
# Hur många kandidater som hämtas per önskad träff innan behörighetstrimning.
CANDIDATE_FACTOR = max(1, int(os.getenv("SP_CANDIDATE_FACTOR", "5")))
# Hur länge ett behörighetsbesked får återanvändas (s). Kort → snabbare genomslag
# när någon får/förlorar access i SharePoint; långt → färre Graph-anrop.
_PERM_TTL = int(os.getenv("SP_PERM_TTL_SEC", "300"))

# Läsbara filändelser: bild-OCR bara om tesseract finns (annars kastar extract_text).
_READABLE_EXTS = TEXT_EXTS | DOC_EXTS | {"pdf"}

SYSTEM_PROMPT = (
    adresser.fyll("Du är en hjälpsam assistent för medarbetare i [[ORG_NAMN]]. "
    "Svara ENBART utifrån KÄLLORNA nedan (dokument som lästs direkt från organisationens "
    "SharePoint). Om svaret inte finns i källorna, säg tydligt att du inte hittar "
    "det och föreslå vem/vad de kan söka vidare på. Svara kort och konkret på "
    "svenska. Hänvisa till källorna med [n] och lista alltid de använda källorna sist.")
)
EMPTY_ANSWER = "Jag hittar inget om detta på SharePoint-sajten just nu."

# --- efemärt index (endast i RAM) -------------------------------------------

_INDEX: dict = {"built_at": 0.0, "items": [], "docs": 0}
_LOCK = threading.Lock()

# Behörighetsbesked per (token-hash, dokument-id) -> (tillåten, tidpunkt). Endast i RAM.
_PERM_CACHE: dict[tuple[str, str], tuple[bool, float]] = {}
_PERM_LOCK = threading.Lock()

# Pågår en bakgrundsombyggnad? (skyddar mot att flera frågor startar var sitt bygge)
_REBUILDING = False
_REBUILD_LOCK = threading.Lock()

# Injicerbara backends (default lat-skapade; tester sätter fejkar via set_backends).
_client = None
_embedder = None


def set_backends(client=None, embedder=None) -> None:
    """Sätt Graph-klient och/eller embedder (för tester eller alternativ config)."""
    global _client, _embedder
    if client is not None:
        _client = client
    if embedder is not None:
        _embedder = embedder


def _get_client():
    global _client
    if _client is None:
        from .sharepoint_graph import GraphClient

        _client = GraphClient()
    return _client


def _get_embedder():
    global _embedder
    if _embedder is None:
        _embedder = GatewayEmbedder()
    return _embedder


def _readable(name: str) -> bool:
    ext = (name or "").rsplit(".", 1)[-1].lower() if "." in (name or "") else ""
    if ext in _READABLE_EXTS:
        return True
    if ext in IMAGE_EXTS:
        return ocr_available()  # bara om OCR faktiskt kan läsa bilden
    return False


_ORD = re.compile(r"[A-Za-zÅÄÖÜÉåäöüé]+")

# Vanliga funktionsord (svenska + engelska). Löpande text innehåller dem nästan
# alltid; teckensoppa ur handstil gör det i praktiken aldrig. Det är den bästa
# billiga signalen vi har på "det här är ett språk" — utan ordlista eller modell.
#
# ⚠️ Inga korta ENGELSKA ord i listan. Första versionen hade med "as", "at", "on",
# "in", "it", "to", "of", "we" — och då slank IMG_2375.jpg (handskriven whiteboard)
# igenom grinden på just de tre första. Tvåbokstavskombinationer uppstår hela tiden
# ur OCR-brus; korta engelska funktionsord är därför ingen språksignal alls. De
# svenska korta orden (av, om, vi, på, de, är) syntes däremot inte en enda gång i
# bruset — de får vara kvar, annars faller vanliga svenska mötesanteckningar bort.
_FUNKTIONSORD = {
    # svenska — korta ord OK, se noten ovan
    "och", "att", "det", "som", "för", "med", "till", "är", "en", "ett", "den",
    "de", "på", "av", "om", "inte", "har", "vi", "kan", "ska", "från", "vid",
    "eller", "man", "sig", "dig", "här", "när", "över", "under", "efter", "inom",
    "denna", "detta", "dessa", "samt", "men", "också", "alla", "varje", "sina",
    # engelska — ENDAST ord om tre bokstäver eller mer
    "the", "and", "for", "that", "with", "are", "this", "not", "you", "from",
    "will", "have", "was", "were", "they", "their", "there", "which", "been",
}


def ser_ut_som_text(
    text: str, min_ord: int = 8, min_andel: float = 0.45, min_funktionsord: int = 2
) -> bool:
    """Är det här läsbar text, eller OCR-brus?

    ⚠️ Varför detta finns: när foton började indexeras (MPO-fixen 2026-09-08) visade
    det sig att sajtens bilder mest är handskrivna whiteboard-anteckningar. Tesseract
    läser inte handstil, och gav rader som

        "STRVUUTUR | Meme” COR we | EME£ NI KMT = een Pe viker RQ Bete SPER"

    Sådant är värre än ingenting i en kunskapsbas: det blir sökbar kontext som
    modellen kan citera som om det vore en källa. Bättre att hoppa över dokumentet
    än att svara med brus.

    Tre krav, alla måste uppfyllas:
      1. minst `min_ord` ord om tre bokstäver eller mer,
      2. minst `min_andel` av tecknen tillhör sådana ord (silar bort tabeller av
         siffror, streck och skiljetecken),
      3. minst `min_funktionsord` OLIKA vanliga funktionsord (`och`, `till`, `the`
         …). Det tredje kravet är det som faktiskt biter: exemplet ovan klarar
         både 1 och 2 — det är bara språket som saknas.

    Grinden gäller BARA OCR-resultat (se `_build_index`). Text ur Word/PDF släpps
    igenom oavsett längd; där vet vi redan att det är ett dokument.

    Priset: ett foto av en skylt med bara versaler ("UTRYMNINGSVÄG") faller bort.
    Det är medvetet — sådana bilder ger ändå ingen användbar kontext.
    """
    if not text:
        return False
    alla = _ORD.findall(text)
    langa = [o for o in alla if len(o) >= 3]
    if len(langa) < min_ord:
        return False
    if sum(len(o) for o in langa) / max(1, len(text)) < min_andel:
        return False
    unika = {o.lower() for o in alla}
    return len(unika & _FUNKTIONSORD) >= min_funktionsord


def _build_index(client, embedder) -> dict:
    """Hämta sajtens dokument via Graph, extrahera text, chunk:a och embed:a — allt
    i minnet. Returnerar {built_at, items:[{doc,text,vec}], docs}. Kastar inte på
    enskilda trasiga filer; hoppar över dem."""
    site_id = client.get_site_id()
    documents = client.list_documents(site_id)
    items: list[dict] = []
    doc_count = 0
    for d in documents:
        name = d.get("name", "")
        if not _readable(name):
            continue
        if d.get("size", 0) and d["size"] > MAX_FILE_BYTES:
            continue
        try:
            data = client.download_bytes(d)
            resultat = extract_text(data, name)
            text = (resultat.get("text") or "").strip()
        except Exception:  # noqa: BLE001 — en trasig fil får inte sänka hela indexet
            continue
        if not text:
            continue
        # OCR-resultat kvalitetsgranskas: en bild av handstil ger teckensoppa som
        # annars blir sökbar kontext. Se `ser_ut_som_text`. Gäller BARA OCR —
        # text ur Word/PDF släpps igenom som förr.
        if resultat.get("method") == "ocr" and not ser_ut_som_text(text):
            continue
        doc_count += 1
        source = (d.get("url") or "").strip() or name
        body = f"{name}\n\n{text}"  # titeln överst → finns i kontexten även med URL-källa
        for ch in chunk_text(body):
            # site_id/item_id följer med varje chunk → behörighetskollen (`_trim`)
            # kan fråga Graph om just det dokumentet med användarens eget token.
            items.append(
                {"doc": source, "text": ch, "site_id": d.get("site_id", ""), "item_id": d.get("id", "")}
            )
    if items:
        vecs = embedder.embed([it["text"] for it in items])
        for it, v in zip(items, vecs):
            it["vec"] = v
    return {"built_at": time.time(), "items": items, "docs": doc_count}


def _rebuild_now() -> None:
    """Bygg om indexet och byt in det. Trådsäkert: bara en byggare i taget."""
    with _LOCK:
        built = _build_index(_get_client(), _get_embedder())
        _INDEX.update(built)


def _rebuild_in_background() -> None:
    """Starta en bakgrundsombyggnad om ingen redan pågår."""
    global _REBUILDING
    with _REBUILD_LOCK:
        if _REBUILDING:
            return
        _REBUILDING = True

    def run():
        global _REBUILDING
        try:
            _rebuild_now()
        except Exception:  # noqa: BLE001 — ett misslyckat bygge får inte döda tråden tyst
            pass           # gamla indexet ligger kvar och nästa fråga försöker igen
        finally:
            with _REBUILD_LOCK:
                _REBUILDING = False

    threading.Thread(target=run, name="sp-index-rebuild", daemon=True).start()


def ensure_fresh(force: bool = False) -> None:
    """Se till att det finns ett användbart index.

    Bygget tar ~45 s (varav ~30 s embeddings — den lokala modellen serialiserar, så
    parallella batchar hjälper inte: uppmätt 1 % vinst). Därför får ingen användare
    vänta på en OMbyggnad: ett utgånget index serveras vidare medan det byggs om i
    bakgrunden (stale-while-revalidate). Bara det allra första bygget blockerar,
    eftersom det då inte finns något att svara med.
    """
    now = time.time()
    if _INDEX["items"] and not force:
        if now - _INDEX["built_at"] >= TTL:
            _rebuild_in_background()   # servera det gamla under tiden
        return
    _rebuild_now()


# --- retrieval (hybrid, i minnet) -------------------------------------------

def _search(query: str, k: int, embedder) -> list[dict]:
    """Hybrid-sök (cosinus + BM25 → RRF) mot minnesindexet. Samma träffform som
    `LocalVectorStore.search`: {doc, text, score, lscore, hybrid}."""
    items = _INDEX["items"]
    if not items:
        return []
    qvec = embedder.embed([query])[0]
    vscores = [cosine(qvec, it["vec"]) for it in items]
    from .rag import _tokens  # samma tokenisering som lagringens hybrid

    use_hybrid = os.getenv("RAG_HYBRID", "1") != "0" and bool(_tokens(query))
    if use_hybrid:
        lscores = bm25_scores(query, [it["text"] for it in items])
        v_order = sorted(range(len(items)), key=lambda i: vscores[i], reverse=True)
        l_order = sorted(range(len(items)), key=lambda i: lscores[i], reverse=True)
        fused = rrf_fuse(v_order, l_order, n=len(items))
    else:
        lscores = [0.0] * len(items)
        fused = list(vscores)
    order = sorted(range(len(items)), key=lambda i: fused[i], reverse=True)[:k]
    return [
        {
            "doc": items[i]["doc"],
            "text": items[i]["text"],
            "score": vscores[i],
            "lscore": round(lscores[i], 6),
            "hybrid": round(fused[i], 6),
            "site_id": items[i].get("site_id", ""),
            "item_id": items[i].get("item_id", ""),
        }
        for i in order
    ]


# --- behörighetstrimning (delegerad, per användare) -------------------------

def _trim(results: list[dict], user_token: str) -> list[dict]:
    """Filtrera träffar till de dokument ANVÄNDAREN själv får läsa i SharePoint.

    Indexet är delat (byggt app-only), men ingen text når modellen förrän Graph
    bekräftat åtkomst med användarens eget token. Svaren blir därmed identiska med
    vad personen ser i SharePoint. Resultatet cachas per (användare, dokument) under
    `_PERM_TTL` så att en fråga inte ger ett Graph-anrop per chunk.
    """
    if not user_token:
        return []  # fail-closed: ingen identitet → inga träffar
    from .sharepoint_graph import UserGraphClient

    client = UserGraphClient(user_token)
    # Cache-nyckel: hash av tokenet (aldrig tokenet självt) + dokumentets id.
    ukey = hashlib.sha256(user_token.encode("utf-8")).hexdigest()[:16]
    now = time.time()
    out: list[dict] = []
    with _PERM_LOCK:
        for key, (_, ts) in list(_PERM_CACHE.items()):
            if now - ts > _PERM_TTL:
                _PERM_CACHE.pop(key, None)
    for r in results:
        site_id, item_id = r.get("site_id", ""), r.get("item_id", "")
        if not (site_id and item_id):
            continue  # okänt ursprung → kan inte bevisa åtkomst → släpp inte igenom
        key = (ukey, item_id)
        with _PERM_LOCK:
            hit = _PERM_CACHE.get(key)
        if hit is not None and now - hit[1] <= _PERM_TTL:
            allowed = hit[0]
        else:
            allowed = client.can_access(site_id, item_id)
            with _PERM_LOCK:
                _PERM_CACHE[key] = (allowed, now)
        if allowed:
            out.append(r)
    return out


def _no_access() -> dict:
    """Svar när användarens åtkomst inte kan bevisas (ingen token)."""
    return {"ok": True, "answer": EMPTY_ANSWER, "sources": [], "model": ANSWER_MODEL}


def _search_allowed(fraga: str, k: int, embedder, user_token: str) -> list[dict]:
    """Hämta fler kandidater än vi behöver, trimma bort det användaren inte får se,
    och returnera de k bästa som återstår. Översamplingen gör att en person med
    begränsad åtkomst ändå får sina egna dokument, i stället för en tom lista bara
    för att andras dokument råkade ranka högst."""
    candidates = _search(fraga, k * CANDIDATE_FACTOR, embedder)
    return _trim(candidates, user_token)[:k]


# --- fråga/svar -------------------------------------------------------------

def answer(fraga: str, k: int = 6, user_token: str = "") -> dict:
    """Sök direkt mot SharePoint-sajten (efemärt index) och generera svar med
    källor — helt lokalt (embeddings + svar på organisationens server).

    `user_token` är användarens delegerade Graph-token; utan det ges inga träffar
    (fail-closed), eftersom åtkomsten då inte kan bevisas mot SharePoint."""
    if not user_token:
        return _no_access()   # bygg inte indexet i onödan — svaret blir ändå tomt
    ensure_fresh()
    results = _search_allowed(fraga, k, _get_embedder(), user_token)
    if not results:
        return {"ok": True, "answer": EMPTY_ANSWER, "sources": [], "model": ANSWER_MODEL}
    context, sources = rag_answer._build_context(results)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"KÄLLOR:\n{context}\n\nFRÅGA: {fraga}"},
    ]
    text = rag_answer._chat(messages, model=ANSWER_MODEL)
    return {"ok": True, "answer": text, "sources": sources, "model": ANSWER_MODEL, "k": k}


def stream_answer(fraga: str, k: int = 5, user_token: str = ""):
    """Strömmande variant — yield:ar SSE-händelser (tokens löpande, källor sist).
    Samma händelseformat som `rag_answer.stream_answer_from_folder`. Samma
    behörighetstrimning (och fail-closed utan token) som `answer`."""
    if not user_token:
        yield {"type": "token", "text": EMPTY_ANSWER}
        yield {"type": "sources", "sources": []}
        yield {"type": "done", "model": ANSWER_MODEL}
        return
    ensure_fresh()
    results = _search_allowed(fraga, k, _get_embedder(), user_token)
    if not results:
        yield {"type": "token", "text": EMPTY_ANSWER}
        yield {"type": "sources", "sources": []}
        yield {"type": "done", "model": ANSWER_MODEL}
        return
    context, sources = rag_answer._build_context(results)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"KÄLLOR:\n{context}\n\nFRÅGA: {fraga}"},
    ]
    got_any = False
    try:
        for piece in rag_answer._chat_stream(messages, model=ANSWER_MODEL):
            got_any = True
            yield {"type": "token", "text": piece}
    except Exception as e:  # noqa: BLE001 — vänligt fel, aldrig stacktrace mot användaren
        if not got_any:
            yield {"type": "error", "reason": f"Kunde inte söka just nu ({type(e).__name__})."}
            return
    yield {"type": "sources", "sources": sources}
    yield {"type": "done", "model": ANSWER_MODEL}


def status() -> dict:
    """Lättviktig status för admin/health: läge, ålder och storlek på minnesindexet.
    Bygger INTE indexet (för att inte trigga Graph-anrop vid en statuskoll)."""
    built_at = _INDEX["built_at"]
    return {
        "ok": True,
        "mode": "live",
        "docs": _INDEX.get("docs", 0),
        "chunks": len(_INDEX["items"]),
        "built_at": built_at,
        "age_sec": round(time.time() - built_at) if built_at else None,
        "ttl_sec": TTL,
    }
