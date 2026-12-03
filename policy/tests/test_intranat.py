"""Enhetstester för intranät-agenten.

Placeras i `policy/tests/test_intranat.py` och körs med pytest (samma mönster som
övriga tester i policy-tjänsten). Ingen nätverkstrafik – httpx och gateway mockas.
"""
from __future__ import annotations

import pytest

from app import intranat, rag_answer


# --- html_to_text -----------------------------------------------------------

def test_html_to_text_strips_tags_and_keeps_text():
    html = "<div><h2>Rubrik</h2><p>Hej &amp; välkommen</p><script>ignore()</script></div>"
    out = intranat.html_to_text(html)
    assert "Rubrik" in out
    assert "Hej & välkommen" in out
    assert "ignore" not in out          # script-innehåll ska bort
    assert "<" not in out and ">" not in out


def test_html_to_text_handles_empty_and_broken():
    assert intranat.html_to_text("") == ""
    # Trasig HTML ska inte kasta undantag
    assert isinstance(intranat.html_to_text("<p>oavslutad"), str)


# --- _build_context (numrering + dedupe per URL) ----------------------------
# Flyttad till den delade motorn (Steg 0). Samma beteende → regressionsskydd.

def test_build_context_numbers_unique_sources():
    results = [
        {"doc": "https://x/se/a", "text": "Alfa", "score": 0.9},
        {"doc": "https://x/se/a", "text": "Alfa-2", "score": 0.8},   # samma URL → samma [1]
        {"doc": "https://x/se/b", "text": "Beta", "score": 0.7},
    ]
    context, sources = rag_answer._build_context(results)
    assert len(sources) == 2
    assert sources[0]["n"] == 1 and sources[0]["url"].endswith("/a")
    assert sources[1]["n"] == 2 and sources[1]["url"].endswith("/b")
    assert "[1]" in context and "[2]" in context


# --- fetch_pages (mockad WP REST API) ---------------------------------------

class _FakeResponse:
    def __init__(self, payload, headers=None, status_code=200):
        self._payload = payload
        self.headers = headers or {}
        self.status_code = status_code

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError(f"HTTP {self.status_code}")


class _FakeClient:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, params=None):
        # En sida med två poster; X-WP-TotalPages=1 → loopen stannar.
        payload = [
            {"id": 1, "link": "https://intranat/se/semester",
             "title": {"rendered": "Semester"},
             "content": {"rendered": "<p>Så ansöker du</p>"}, "modified": "2026-01-01"},
            {"id": 2, "link": "https://intranat/se/it-support",
             "title": {"rendered": "IT-support"},
             "content": {"rendered": "<p>Kontakta Servicedesk</p>"}, "modified": "2026-02-01"},
        ]
        return _FakeResponse(payload, headers={"X-WP-TotalPages": "1"})


def test_fetch_pages_parses_fields(monkeypatch):
    monkeypatch.setattr(intranat.httpx, "Client", _FakeClient)
    pages = intranat.fetch_pages(base_url="https://intranat")
    assert len(pages) == 2
    first = pages[0]
    assert first["url"] == "https://intranat/se/semester"
    assert first["title"] == "Semester"
    assert "ansöker" in first["text"]
    assert "<p>" not in first["text"]     # HTML rensad
    assert first["type"] == "pages"       # typ-etikett för per-typ-rapporten


def test_fetch_content_covers_multiple_types(monkeypatch):
    # Fler källor (#2): posts och CPT:er hämtas, inte bara pages.
    monkeypatch.setattr(intranat.httpx, "Client", _FakeClient)
    items = intranat.fetch_content(types=["pages", "posts"], base_url="https://intranat")
    assert len(items) == 4                                  # 2 per typ (mockad)
    assert {it["type"] for it in items} == {"pages", "posts"}


def test_fetch_passes_auth_when_configured(monkeypatch):
    # Behörighetsstyrd hämtning (#3): satt servicekonto → Basic auth till klienten.
    captured = {}

    class _AuthClient(_FakeClient):
        def __init__(self, *a, **k):
            captured["auth"] = k.get("auth")

    monkeypatch.setattr(intranat.httpx, "Client", _AuthClient)
    monkeypatch.setattr(intranat, "AUTH", ("svc", "app-pw"))
    intranat.fetch_pages(base_url="https://intranat")
    assert captured["auth"] == ("svc", "app-pw")


def test_fetch_no_auth_by_default(monkeypatch):
    # Default: ingen auth (AUTH=None) → enbart publikt, som förr.
    captured = {}

    class _AuthClient(_FakeClient):
        def __init__(self, *a, **k):
            captured["auth"] = k.get("auth")

    monkeypatch.setattr(intranat.httpx, "Client", _AuthClient)
    monkeypatch.setattr(intranat, "AUTH", None)
    intranat.fetch_pages(base_url="https://intranat")
    assert captured["auth"] is None


def test_fetch_content_skips_broken_type(monkeypatch):
    # En typ som kastar (fel rest_base / kräver auth) ska inte fälla hela synken.
    class _PartlyBrokenClient(_FakeClient):
        def get(self, url, params=None):
            if url.endswith("/hemligt"):
                raise RuntimeError("401")
            return super().get(url, params)

    monkeypatch.setattr(intranat.httpx, "Client", _PartlyBrokenClient)
    items = intranat.fetch_content(types=["pages", "hemligt"], base_url="https://intranat")
    assert {it["type"] for it in items} == {"pages"}        # 'hemligt' hoppades tyst


# --- answer (mockad vektorsök + gateway) ------------------------------------

class _FakeKB:
    def query(self, project_id, folder, fraga, k=6):
        return [
            {"id": "a1", "doc": "https://intranat/se/semester", "text": "Så ansöker du om semester.", "score": 0.91},
            {"id": "a2", "doc": "https://intranat/se/semester", "text": "Ansökan sker i systemet.", "score": 0.80},
        ]


def test_answer_builds_sources_and_calls_model(monkeypatch):
    # Motorn ligger nu i rag_answer (Steg 0) — patcha där. intranat.answer ska
    # ge EXAKT samma resultat som före refaktorn.
    monkeypatch.setattr(rag_answer, "_kb", lambda: _FakeKB())
    captured = {}

    def fake_chat(messages, model=rag_answer.DEFAULT_ANSWER_MODEL):
        captured["messages"] = messages
        captured["model"] = model
        return "Du ansöker om semester i systemet [1]."

    monkeypatch.setattr(rag_answer, "_chat", fake_chat)

    res = intranat.answer("Hur ansöker jag om semester?", k=5)
    assert res["ok"] is True
    assert "[1]" in res["answer"]
    assert len(res["sources"]) == 1                     # dubbletter på samma URL slås ihop
    assert res["sources"][0]["url"].endswith("/semester")
    assert res["model"] == "formai-coder" and res["k"] == 5
    assert captured["model"] == "formai-coder"             # svar genereras lokalt
    # Systemprompten ska tvinga svar enbart från källor
    assert "ENBART" in captured["messages"][0]["content"]


def test_answer_when_no_hits(monkeypatch):
    class _EmptyKB:
        def query(self, *a, **k):
            return []

    monkeypatch.setattr(rag_answer, "_kb", lambda: _EmptyKB())
    res = intranat.answer("obefintlig fråga")
    assert res["ok"] is True
    assert res["sources"] == []
    assert "hittar inget" in res["answer"].lower()


def test_answer_below_threshold_skips_llm(monkeypatch):
    # Relevans-tröskel (#4): svaga träffar → ärligt "hittar inget" UTAN LLM-anrop.
    class _WeakKB:
        def query(self, *a, **k):
            return [{"doc": "https://intranat/se/x", "text": "n", "score": 0.05}]

    monkeypatch.setattr(rag_answer, "_kb", lambda: _WeakKB())
    monkeypatch.setattr(rag_answer, "MIN_SCORE", 0.30)
    called = {"chat": False}

    def _fail_chat(*a, **k):
        called["chat"] = True
        return "borde aldrig anropas"

    monkeypatch.setattr(rag_answer, "_chat", _fail_chat)
    res = intranat.answer("fråga med svaga träffar")
    assert res["sources"] == []
    assert called["chat"] is False                          # ingen dyr lokal generering
    assert "hittar inget" in res["answer"].lower()


def test_answer_above_threshold_still_answers(monkeypatch):
    # Regressionsskydd: en stark träff passerar tröskeln som vanligt.
    monkeypatch.setattr(rag_answer, "_kb", lambda: _FakeKB())     # score 0.91
    monkeypatch.setattr(rag_answer, "MIN_SCORE", 0.30)
    monkeypatch.setattr(rag_answer, "_chat", lambda messages, model="formai-coder": "Svar [1].")
    res = intranat.answer("fråga")
    assert res["sources"] and "[1]" in res["answer"]


def test_answer_shape_is_stable(monkeypatch):
    """Regressionslås: intranät-svaret behåller exakt sina nycklar efter Steg 0."""
    monkeypatch.setattr(rag_answer, "_kb", lambda: _FakeKB())
    monkeypatch.setattr(rag_answer, "_chat", lambda messages, model="formai-coder": "Svar [1].")
    res = intranat.answer("fråga", k=6)
    assert set(res) == {"ok", "answer", "sources", "model", "k"}
    assert set(res["sources"][0]) == {"n", "url", "score"}


# --- streaming (SSE) --------------------------------------------------------

def test_stream_yields_tokens_then_sources_then_done(monkeypatch):
    monkeypatch.setattr(rag_answer, "_kb", lambda: _FakeKB())
    monkeypatch.setattr(rag_answer, "_chat_stream",
                        lambda messages, model="formai-coder": iter(["Du ", "ansöker ", "[1]."]))
    evs = list(intranat.stream("Hur ansöker jag om semester?", k=5))
    assert [e["type"] for e in evs] == ["token", "token", "token", "sources", "done"]
    assert "".join(e["text"] for e in evs if e["type"] == "token") == "Du ansöker [1]."
    assert len(evs[-2]["sources"]) == 1                  # dubbletter på samma URL slås ihop
    assert evs[-2]["sources"][0]["url"].endswith("/semester")


def test_stream_empty_kb_emits_friendly_message(monkeypatch):
    class _EmptyKB:
        def query(self, *a, **k):
            return []

    monkeypatch.setattr(rag_answer, "_kb", lambda: _EmptyKB())
    evs = list(intranat.stream("obefintlig fråga"))
    assert evs[0]["type"] == "token" and "hittar inget" in evs[0]["text"].lower()
    assert evs[-1]["type"] == "done"


def test_stream_error_before_any_token(monkeypatch):
    monkeypatch.setattr(rag_answer, "_kb", lambda: _FakeKB())

    def boom(messages, model="formai-coder"):
        raise RuntimeError("gateway nere")
        yield  # pragma: no cover — gör funktionen till en generator

    monkeypatch.setattr(rag_answer, "_chat_stream", boom)
    evs = list(intranat.stream("fråga"))
    assert evs[-1]["type"] == "error" and "Kunde inte söka" in evs[-1]["reason"]
