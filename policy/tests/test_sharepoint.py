"""Enhetstester för SharePoint-agenten (kurerade stadsdokument).

Samma mönster som test_intranat.py. Ingen nätverkstrafik — vektorsök, gateway och
textextraktion mockas. Verifierar särskilt att ingest ALLTID sker med känslig-klass
(stannar lokalt) och att källan blir URL när sådan angavs, annars filnamn.
"""
from __future__ import annotations

from app import rag_answer, sharepoint


# --- answer (mockad vektorsök + gateway) ------------------------------------

class _FakeKB:
    def __init__(self):
        self.ingested = []

    def query(self, project_id, folder, fraga, k=6):
        return [
            {"id": "a1", "doc": "https://kommun.sharepoint.com/riktlinje", "text": "Distansarbete tillåts.", "score": 0.92},
            {"id": "a2", "doc": "https://kommun.sharepoint.com/riktlinje", "text": "Chef godkänner.", "score": 0.81},
        ]

    def ingest(self, project_id, folder, doc, text, klass):
        self.ingested.append({"doc": doc, "text": text, "klass": klass})
        return {"ok": True, "backend": "local", "chunks": 3, "doc": doc}

    def folders(self, project_id):
        return [{"folder": "sharepoint", "chunks": 3, "docs": 1}]


def test_answer_builds_sources_and_runs_locally(monkeypatch):
    monkeypatch.setattr(rag_answer, "_kb", lambda: _FakeKB())
    captured = {}

    def fake_chat(messages, model=rag_answer.DEFAULT_ANSWER_MODEL):
        captured["messages"] = messages
        captured["model"] = model
        return "Distansarbete tillåts efter chefens godkännande [1]."

    monkeypatch.setattr(rag_answer, "_chat", fake_chat)

    res = sharepoint.answer("Får jag jobba på distans?", k=5)
    assert res["ok"] is True and res["k"] == 5
    assert "[1]" in res["answer"]
    assert len(res["sources"]) == 1                       # dubbletter på samma källa slås ihop
    assert res["sources"][0]["url"].endswith("/riktlinje")
    assert captured["model"] == "formai-coder"               # svar genereras lokalt
    assert "ENBART" in captured["messages"][0]["content"]


def test_answer_when_no_hits(monkeypatch):
    class _EmptyKB:
        def query(self, *a, **k):
            return []

    monkeypatch.setattr(rag_answer, "_kb", lambda: _EmptyKB())
    res = sharepoint.answer("obefintlig fråga")
    assert res["ok"] is True and res["sources"] == []
    assert "hittar inget" in res["answer"].lower()


# --- ingest_doc (klassning + källa) -----------------------------------------

def test_ingest_uses_sensitive_class_and_url_source(monkeypatch):
    fake = _FakeKB()
    # ingest_doc slår upp _kb i sharepoint-modulens namnrymd (importerat namn).
    monkeypatch.setattr(sharepoint, "_kb", lambda: fake)
    monkeypatch.setattr(
        sharepoint, "extract_text",
        lambda data, filename: {"text": "innehåll", "pages": 1, "ocr_pages": 0,
                                "skipped_pages": 0, "method": "pdf"},
    )
    res = sharepoint.ingest_doc(b"%PDF", "rutin.pdf", url="https://kommun.sharepoint.com/rutin")
    assert res["ok"] is True and res["chunks"] == 3
    assert res["doc"] == "https://kommun.sharepoint.com/rutin"   # URL blir klickbar källa
    assert res["backend"] == "local"
    # ⚠️ Kärnkravet: ingest sker med känslig-klass (annars kunde det gå till moln).
    assert fake.ingested[0]["klass"] == "känslig"
    assert fake.ingested[0]["doc"].endswith("/rutin")


def test_ingest_falls_back_to_filename_when_no_url(monkeypatch):
    fake = _FakeKB()
    monkeypatch.setattr(sharepoint, "_kb", lambda: fake)
    monkeypatch.setattr(
        sharepoint, "extract_text",
        lambda data, filename: {"text": "innehåll", "pages": 1, "ocr_pages": 0,
                                "skipped_pages": 0, "method": "docx"},
    )
    res = sharepoint.ingest_doc(b"PK", "policy.docx")
    assert res["doc"] == "policy.docx"                    # ingen URL → filnamn som källa
    assert fake.ingested[0]["klass"] == "känslig"


def test_ingest_rejects_empty_text(monkeypatch):
    monkeypatch.setattr(rag_answer, "_kb", lambda: _FakeKB())
    monkeypatch.setattr(
        sharepoint, "extract_text",
        lambda data, filename: {"text": "   ", "pages": 1, "ocr_pages": 0,
                                "skipped_pages": 0, "method": "pdf"},
    )
    res = sharepoint.ingest_doc(b"%PDF", "tom.pdf")
    assert res["ok"] is False and "läsbar text" in res["reason"]
