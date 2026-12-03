"""Ohanterade undantag loggas som kind=server, och obslog skickar fel vidare till
AI-felfixaren utan e-post och utan app-id (2026-11-09)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import main, obslog


def test_ohanterat_undantag_blir_500_med_fel_id_och_routemall(monkeypatch):
    loggat: list[dict] = []
    original = obslog.log_event

    def fanga(kind, **kw):
        loggat.append({"kind": kind, **kw})
        return original(kind, **kw)

    monkeypatch.setattr(main._obslog, "log_event", fanga)

    @main.app.get("/_test_kraschar/{nagot_id}")
    async def _kraschar(nagot_id: str):
        raise KeyError("nyckel")

    try:
        c = TestClient(main.app, raise_server_exceptions=False)
        r = c.get("/_test_kraschar/abc123def456")
        assert r.status_code == 500
        assert r.json()["error_id"]
        ev = loggat[-1]
        assert ev["kind"] == "server" and ev["level"] == "error"
        assert ev["stage"] == "GET /_test_kraschar/{nagot_id}"   # mallen, inte id:t
        assert "abc123def456" not in ev["stage"]
        assert 'File "' in ev["stack"] and "_kraschar" in ev["stack"]
    finally:
        main.app.router.routes = [r for r in main.app.router.routes
                                  if getattr(r, "path", "") != "/_test_kraschar/{nagot_id}"]


def test_vidarebefordran_utan_epost_och_bara_fel(monkeypatch):
    monkeypatch.setattr(obslog, "_FIXER_URL", "http://agent-fixer:8080/intake/obs")
    monkeypatch.setattr(obslog, "_FIXER_KEY", "k")
    monkeypatch.setattr(obslog, "_trad_startad", True)      # ingen riktig tråd i testet
    while not obslog._UT.empty():
        obslog._UT.get_nowait()

    obslog.log_event("client", level="error", user="anna@exempelby.se", app_id="abc",
                     stage="react.render", message="x is undefined")
    obslog.log_event("client", level="info", user="anna@exempelby.se", message="info")
    obslog.log_event("generate", level="error", message="tomt svar")

    assert obslog._UT.qsize() == 1
    ev = obslog._UT.get_nowait()
    assert "user" not in ev and "app_id" not in ev
    assert "anna" not in str(ev)
    assert ev["kind"] == "client"


def test_ingen_vidarebefordran_utan_nyckel(monkeypatch):
    monkeypatch.setattr(obslog, "_FIXER_URL", "http://agent-fixer:8080/intake/obs")
    monkeypatch.setattr(obslog, "_FIXER_KEY", "")
    while not obslog._UT.empty():
        obslog._UT.get_nowait()
    obslog.log_event("server", level="error", message="KeyError: x")
    assert obslog._UT.empty()
