"""Enhetstester för SharePoint direktläsning (väg B) — efemärt minnesindex.

Ingen nätverkstrafik och ingen riktig Graph: FakeGraphClient + FakeEmbedder
injiceras via `set_backends`. Verifierar bygge-i-minnet, filtypsfiltrering,
hybrid-träff, tom-svar, och — kärnkravet — att INGENTING skrivs till RAG_DIR.
"""
from __future__ import annotations

import os

from app import rag_answer, sharepoint, sharepoint_live
from app.config import settings


# --- fejkar -----------------------------------------------------------------

class FakeGraphClient:
    """Härmar GraphClient. Levererar textfiler som bytes; spårar nedladdningar."""

    def __init__(self, docs):
        self._docs = docs
        self.downloaded: list[str] = []

    def get_site_id(self, host=None, path=None):
        return "SITE1"

    def list_documents(self, site_id=None):
        return self._docs

    def download_bytes(self, item):
        self.downloaded.append(item["name"])
        return item["_bytes"]


class FakeEmbedder:
    """Deterministisk hash-embedder (32 dim) — ger meningsfull cosinus utan modell."""

    DIM = 32

    def embed(self, texts):
        out = []
        for t in texts:
            v = [0.0] * self.DIM
            for tok in t.lower().split():
                v[hash(tok) % self.DIM] += 1.0
            out.append(v)
        return out


def _doc(name, text, url=""):
    return {"id": name, "name": name, "url": url, "size": len(text),
            "site_id": "SITE1", "_bytes": text.encode("utf-8")}


class FakeUserGraph:
    """Härmar UserGraphClient: släpper igenom dokument vars id finns i `allowed`.
    Räknar anrop så att cache-beteendet kan verifieras."""

    allowed: set[str] = set()
    calls: list[str] = []

    def __init__(self, token, timeout=15.0):
        self.token = token

    def can_access(self, site_id, item_id):
        FakeUserGraph.calls.append(item_id)
        return item_id in FakeUserGraph.allowed


def _perms(monkeypatch, allowed):
    """Koppla in fejkad behörighetskoll och nollställ cache + anropsräknare."""
    FakeUserGraph.allowed = set(allowed)
    FakeUserGraph.calls = []
    sharepoint_live._PERM_CACHE.clear()
    from app import sharepoint_graph

    monkeypatch.setattr(sharepoint_graph, "UserGraphClient", FakeUserGraph)


def _rag_dir_snapshot() -> set[str]:
    root = settings.rag_dir
    if not os.path.isdir(root):
        return set()
    return {os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs}


def _use(client, embedder=None):
    """Injicera fejkar och bygg om indexet från grunden."""
    sharepoint_live.set_backends(client=client, embedder=embedder or FakeEmbedder())
    sharepoint_live.ensure_fresh(force=True)


# --- bygge + filtrering -----------------------------------------------------

def test_builds_in_memory_and_filters_unreadable():
    client = FakeGraphClient([
        _doc("rutin.txt", "Distansarbete tillåts efter chefens godkännande.", "https://sp/rutin"),
        _doc("policy.txt", "Semester ansöks i systemet Heroma."),
        _doc("arkiv.zip", "skräp"),  # oläsbar filtyp → ska hoppas över (ingen nedladdning)
    ])
    _use(client)
    st = sharepoint_live.status()
    assert st["mode"] == "live"
    assert st["docs"] == 2                       # zip filtrerad bort
    assert st["chunks"] >= 2
    assert "arkiv.zip" not in client.downloaded  # oläsbar fil laddas aldrig ned


def test_hybrid_retrieval_ranks_relevant_doc_first():
    client = FakeGraphClient([
        _doc("rutin.txt", "Distansarbete tillåts efter chefens godkännande.", "https://sp/rutin"),
        _doc("semester.txt", "Semester ansöks i systemet Heroma senast i mars."),
    ])
    _use(client)
    hits = sharepoint_live._search("Får jag jobba på distans?", 3, FakeEmbedder())
    assert hits, "förväntade träffar"
    assert hits[0]["doc"] == "https://sp/rutin"   # BM25/hybrid lyfter distans-dokumentet
    assert "hybrid" in hits[0] and "score" in hits[0]


# --- svar (mockad lokal modell) ---------------------------------------------

def test_answer_builds_sources_and_runs_locally(monkeypatch):
    client = FakeGraphClient([
        _doc("rutin.txt", "Distansarbete tillåts efter chefens godkännande.", "https://sp/rutin"),
    ])
    _use(client)
    captured = {}

    def fake_chat(messages, model=rag_answer.DEFAULT_ANSWER_MODEL):
        captured["messages"] = messages
        captured["model"] = model
        return "Distansarbete tillåts efter chefens godkännande [1]."

    monkeypatch.setattr(rag_answer, "_chat", fake_chat)
    _perms(monkeypatch, allowed={"rutin.txt"})
    res = sharepoint_live.answer("Får jag jobba på distans?", k=5, user_token="TOKEN")
    assert res["ok"] is True and res["k"] == 5
    assert "[1]" in res["answer"]
    assert res["sources"][0]["url"] == "https://sp/rutin"
    assert captured["model"] == sharepoint_live.ANSWER_MODEL  # svar genereras lokalt
    assert "SharePoint" in captured["messages"][0]["content"]


def test_answer_empty_when_no_documents():
    _use(FakeGraphClient([]))
    res = sharepoint_live.answer("vad som helst")
    assert res["ok"] is True and res["sources"] == []
    assert "hittar inget" in res["answer"].lower()


def test_stream_answer_yields_tokens_sources_done(monkeypatch):
    _use(FakeGraphClient([_doc("rutin.txt", "Distansarbete tillåts.", "https://sp/rutin")]))
    monkeypatch.setattr(rag_answer, "_chat_stream", lambda messages, model=None: iter(["Dis", "tans"]))
    _perms(monkeypatch, allowed={"rutin.txt"})
    events = list(sharepoint_live.stream_answer("distans?", k=3, user_token="TOKEN"))
    types = [e["type"] for e in events]
    assert types == ["token", "token", "sources", "done"]
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Distans"


# --- behörighetstrimning: SharePoint är auktoritet, inte indexet -------------

def test_user_only_sees_documents_they_may_read(monkeypatch):
    """Kärnkravet: ett dokument som användaren saknar access till i SharePoint får
    varken bli träff eller källa — trots att det ligger i det delade indexet."""
    _use(FakeGraphClient([
        _doc("hemlig.txt", "Distansarbete regleras i den hemliga rutinen.", "https://sp/hemlig"),
        _doc("oppen.txt", "Distansarbete nämns även i den öppna rutinen.", "https://sp/oppen"),
    ]))
    _perms(monkeypatch, allowed={"oppen.txt"})   # användaren når BARA den öppna
    monkeypatch.setattr(rag_answer, "_chat", lambda messages, model=None: "Svar [1].")
    res = sharepoint_live.answer("distansarbete", k=5, user_token="TOKEN")
    urls = [s["url"] for s in res["sources"]]
    assert urls == ["https://sp/oppen"]
    # Den hemliga textens innehåll får aldrig ens nå modellen.
    assert all("hemliga" not in s.get("url", "") for s in res["sources"])


def test_no_token_gives_nothing(monkeypatch):
    """Fail-closed: utan användaridentitet kan åtkomst inte bevisas → inga träffar."""
    _use(FakeGraphClient([_doc("rutin.txt", "Distansarbete tillåts.", "https://sp/rutin")]))
    _perms(monkeypatch, allowed={"rutin.txt"})   # även om allt vore tillåtet
    res = sharepoint_live.answer("distans", k=5, user_token="")
    assert res["sources"] == []
    assert "hittar inget" in res["answer"].lower()
    assert FakeUserGraph.calls == []             # ingen Graph-koll ens gjord


def test_no_token_skips_index_build(monkeypatch):
    """Utan token blir svaret ändå tomt — då ska indexet inte byggas (bygget tar ~45 s)."""
    calls = []
    monkeypatch.setattr(sharepoint_live, "ensure_fresh",
                        lambda *a, **kw: calls.append("byggde"))
    res = sharepoint_live.answer("distans", k=5, user_token="")
    assert res["sources"] == [] and calls == []


def test_permission_answers_are_cached(monkeypatch):
    """Samma dokument + samma användare ska inte ge ett Graph-anrop per chunk."""
    _use(FakeGraphClient([_doc("rutin.txt", "Distansarbete tillåts. " * 200, "https://sp/rutin")]))
    _perms(monkeypatch, allowed={"rutin.txt"})
    monkeypatch.setattr(rag_answer, "_chat", lambda messages, model=None: "Svar.")
    sharepoint_live.answer("distans", k=5, user_token="TOKEN")
    first = len(FakeUserGraph.calls)
    sharepoint_live.answer("distans", k=5, user_token="TOKEN")
    assert first >= 1
    assert len(FakeUserGraph.calls) == first, "andra frågan ska svaras ur cachen"


def test_oversampling_surfaces_users_own_documents(monkeypatch):
    """En användare med smal access ska få SINA dokument, inte en tom lista bara för
    att andras dokument rankade högre."""
    docs = [_doc(f"annans{i}.txt", "Distansarbete distansarbete distans.", f"https://sp/a{i}")
            for i in range(8)]
    docs.append(_doc("min.txt", "Distansarbete nämns kort här.", "https://sp/min"))
    _use(FakeGraphClient(docs))
    _perms(monkeypatch, allowed={"min.txt"})
    hits = sharepoint_live._search_allowed("distansarbete", 3, FakeEmbedder(), "TOKEN")
    assert [h["doc"] for h in hits] == ["https://sp/min"]


# --- durabilitets-lås: INGET får skrivas till RAG_DIR -----------------------

def test_index_never_touches_disk():
    before = _rag_dir_snapshot()
    _use(FakeGraphClient([
        _doc("rutin.txt", "Distansarbete tillåts."),
        _doc("policy.txt", "Semester i Heroma."),
    ]))
    sharepoint_live._search("distans", 2, FakeEmbedder())
    after = _rag_dir_snapshot()
    assert before == after, "SharePoint-direktläsning får aldrig skriva till RAG_DIR"


# --- wiring: sharepoint.answer delegerar när SHAREPOINT_LIVE=1 ---------------

def test_sharepoint_module_delegates_to_live_when_enabled(monkeypatch):
    _use(FakeGraphClient([_doc("rutin.txt", "Distansarbete tillåts.", "https://sp/rutin")]))
    monkeypatch.setenv("SHAREPOINT_LIVE", "1")
    monkeypatch.setattr(rag_answer, "_chat", lambda m, model=None: "svar [1]")
    _perms(monkeypatch, allowed={"rutin.txt"})
    res = sharepoint.answer("distans?", k=4, user_token="TOKEN")
    assert res["ok"] is True and res["sources"][0]["url"] == "https://sp/rutin"
    assert res["model"] == sharepoint_live.ANSWER_MODEL


def test_mcp_tool_refuses_in_live_mode(monkeypatch):
    """MCP-anropare bär ingen användaridentitet → verktyget måste vägra i live-läget
    i stället för att svara med app-only-behörighet."""
    import asyncio

    import pytest

    # `importorskip("mcp")` räcker inte: paketet FINNS i mcp 2.x, men undermodulen
    # `mcp.server.fastmcp` togs bort där (se policy/requirements.txt). Hoppa därför på
    # den modul vi faktiskt behöver, annars blir det ett rött fel i stället för ett hopp
    # på en dev-maskin med fel mcp-version. Drift kör 1.x och testet körs på riktigt där.
    pytest.importorskip("mcp.server.fastmcp",
                        reason="kräver mcp 1.x (fastmcp) — som i containern")
    from app import mcp_server

    monkeypatch.setenv("SHAREPOINT_LIVE", "1")
    # FastMCP 1.x: `@mcp.tool()` returnerar själva funktionen; vissa versioner lindar in den
    # i ett objekt med `.fn`. Testet antog det senare och var rött i containern (upptäckt när
    # felfixarens testgrind körde policy-sviten 2026-11-09).
    verktyg = getattr(mcp_server.sok_sharepoint, "fn", mcp_server.sok_sharepoint)
    res = asyncio.run(verktyg("distans?"))
    assert res["ok"] is False and "behörighet" in res["reason"]
