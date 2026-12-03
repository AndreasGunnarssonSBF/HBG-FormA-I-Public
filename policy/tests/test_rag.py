"""Tester för RAG (F-33/F-42): chunking, klassningsrouting, lokal lagring + sökning."""
import hashlib

from app import rag
from app.classification import DataClass


class FakeEmbedder(rag.Embedder):
    """Deterministisk embedder (hash → vektor) — ingen nätverkstrafik i test."""
    dim = 16

    def embed(self, texts):
        out = []
        for t in texts:
            h = hashlib.sha256(t.lower().encode()).digest()
            out.append([h[i % len(h)] / 255.0 for i in range(self.dim)])
        return out


def test_chunking_overlap():
    text = "ord " * 400  # ~1600 tecken
    chunks = rag.chunk_text(text, size=300, overlap=50)
    assert len(chunks) > 1
    assert all(len(c) <= 320 for c in chunks)


def test_chunk_empty():
    assert rag.chunk_text("") == []
    assert rag.chunk_text("   ") == []


def test_cosine():
    assert rag.cosine([1, 0], [1, 0]) == 1.0
    assert abs(rag.cosine([1, 0], [0, 1])) < 1e-9
    assert rag.cosine([], [1]) == 0.0


def test_route_backend_by_class():
    assert rag.route_backend("känslig") == "local"
    assert rag.route_backend("personuppgift") == "local"
    assert rag.route_backend(DataClass.OPEN) == "eneo"
    assert rag.route_backend("intern") == "eneo"
    assert rag.route_backend(None) == "local"          # okänt → säkrast lokalt


def test_ingest_and_query_local(tmp_path):
    kb = rag.KnowledgeBase(FakeEmbedder(), rag.LocalVectorStore(str(tmp_path)))
    r = kb.ingest("proj-1", "riktlinjer", "policy.txt",
                  "Reglerna för ledighet säger att ansökan ska lämnas in i god tid. "
                  "Semester beviljas av närmaste chef.", klass="känslig")
    assert r["ok"] and r["backend"] == "local" and r["chunks"] >= 1

    hits = kb.query("proj-1", "riktlinjer", "hur ansöker jag om ledighet?", k=3)
    assert hits and "score" in hits[0] and "hybrid" in hits[0] and "lscore" in hits[0]
    # Rankningen sorteras nu på den sammanvägda hybrid-poängen (vektor + BM25).
    assert hits == sorted(hits, key=lambda h: h["hybrid"], reverse=True)

    folders = kb.folders("proj-1")
    assert folders and folders[0]["folder"] == "riktlinjer" and folders[0]["docs"] == 1


def test_bm25_rescues_exact_term():
    """BM25 ska ranka det chunk som innehåller det exakta nyckelordet högst,
    även när alla vektorer är i stort sett identiska (svag vektorsignal)."""
    texts = [
        "Allmän information om verksamheten och dess öppettider.",
        "Parkeringstillstånd för nyttofordon beviljas av gatukontoret.",
        "Kontakta växeln för övriga ärenden under kontorstid.",
    ]
    scores = rag.bm25_scores("hur får jag parkeringstillstånd?", texts)
    assert scores[1] == max(scores) and scores[1] > 0


def test_rrf_fuse_combines_rankings():
    # Index 2 rankas topp av lista A, index 0 topp av B; fusionen ska lyfta dem.
    fused = rag.rrf_fuse([2, 1, 0], [0, 1, 2], n=3)
    assert len(fused) == 3
    assert fused[1] < fused[0] and fused[1] < fused[2]  # mitten straffas av båda


def test_hybrid_can_be_disabled(monkeypatch, tmp_path):
    monkeypatch.setenv("RAG_HYBRID", "0")
    kb = rag.KnowledgeBase(FakeEmbedder(), rag.LocalVectorStore(str(tmp_path)))
    kb.ingest("p", "f", "d.txt", "Semester beviljas av närmaste chef.", klass="känslig")
    hits = kb.query("p", "f", "vem beviljar semester?", k=2)
    # Ren vektor: hybrid-poängen ska då vara lika med cosinus-poängen (avrundad).
    assert hits and hits[0]["hybrid"] == round(hits[0]["score"], 6)


def test_open_class_marks_eneo_pending(tmp_path):
    kb = rag.KnowledgeBase(FakeEmbedder(), rag.LocalVectorStore(str(tmp_path)))
    r = kb.ingest("proj-2", "info", "oppettider.txt", "Biblioteket öppnar 09.", klass="öppen")
    assert r["backend"] == "eneo" and r["eneo_pending"] is True
    # Indexeras ändå lokalt i piloten (säker default):
    assert kb.query("proj-2", "info", "när öppnar biblioteket?", k=1)
