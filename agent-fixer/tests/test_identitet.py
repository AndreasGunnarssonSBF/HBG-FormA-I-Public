"""Felfixarens identitet kommer bara ur X-Auth-Request-Email (2026-12-11).

Cf-Access-Authenticated-User-Email sätts inte av något sedan Cloudflare Access kopplades
bort (2026-09-04). Headern kan därför bara komma från klienten och får aldrig avgöra vem
som anmäler ett ärende eller vems ärenden som listas."""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("FIXER_DATA", tempfile.mkdtemp(prefix="fixer-test-"))
os.environ.setdefault("FIXER_WORKTREES_DIR", tempfile.mkdtemp(prefix="fixer-wt-"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402

client = TestClient(main.app)
ANNA, BO = "anna@exempelby.se", "bo@exempelby.se"


@pytest.fixture(autouse=True)
def tom_ko(monkeypatch):
    main._admin_cache.clear()
    monkeypatch.setattr(main, "_ar_admin", lambda e: False)
    while not main._jobs.empty():
        main._jobs.get_nowait()


def test_identitet_ar_bara_sso_headern():
    assert main._identity("Anna@Exempelby.se", None) == ANNA
    assert main._identity(None, BO) == ""
    assert main._identity(ANNA, BO) == ANNA


def test_cf_header_ensam_ger_ingen_inloggning():
    r = client.post("/report", headers={"Cf-Access-Authenticated-User-Email": BO},
                    data={"description": "fel"})
    assert r.status_code == 401
    assert client.get("/reports", headers={"Cf-Access-Authenticated-User-Email": BO}).status_code == 401


def test_cf_header_kan_inte_byta_anmalare():
    r = client.post("/report", headers={"X-Auth-Request-Email": ANNA,
                                        "Cf-Access-Authenticated-User-Email": BO},
                    data={"description": "Knappen gör inget"})
    assert r.status_code == 200
    con = main._db()
    rad = con.execute("SELECT user_email FROM reports WHERE id=?", (r.json()["id"],)).fetchone()
    con.close()
    assert rad["user_email"] == ANNA
