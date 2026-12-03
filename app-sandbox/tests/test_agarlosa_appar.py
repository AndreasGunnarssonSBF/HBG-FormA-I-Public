"""Appar utan ägare är inte längre öppna för alla inloggade (kodgenomgången 2026-11-21, F-SAK-09).

nginx lägger på admin-nyckeln för varje inloggad användare. För en app med ägare krävs
ägaren eller en admin – men för en app UTAN ägare räckte nyckeln, så vem som helst kunde
läsa källkoden, bygga om, skriva över eller radera (~54 äldre appar)."""
from fastapi.testclient import TestClient

from app import main as m
from app import policy_client

NYCKEL = {"X-Admin-Key": "test-admin"}
client = TestClient(m.app)


def _ingen_admin(monkeypatch, admin: str = ""):
    async def _ar(e):
        return e == admin
    monkeypatch.setattr(policy_client, "is_admin", _ar)


def _agarlos_app(monkeypatch, pid: str):
    async def _prov(project_id):
        return {"project_id": project_id, "project_key": f"pk_{project_id}"}
    monkeypatch.setattr(m.hd, "provision", _prov)
    r = client.post(f"/apps/{pid}", json={"title": pid}, headers=NYCKEL)  # ingen identitet = ingen ägare
    assert r.status_code == 200, r.text
    assert not (m.reg.get(pid) or {}).get("owner_email")


def test_vanlig_anvandare_kan_inte_radera_agarlos_app(monkeypatch):
    _ingen_admin(monkeypatch)
    _agarlos_app(monkeypatch, "agarlos-1")
    r = client.delete("/apps/agarlos-1", headers={**NYCKEL, "X-Auth-Request-Email": "vem.som.helst@exempelby.se"})
    assert r.status_code == 403
    assert m.reg.get("agarlos-1")


def test_admin_kan_hantera_agarlos_app(monkeypatch):
    _ingen_admin(monkeypatch, admin="admin@exempelby.se")
    _agarlos_app(monkeypatch, "agarlos-2")
    r = client.get("/apps/agarlos-2/source", headers={**NYCKEL, "X-Auth-Request-Email": "admin@exempelby.se"})
    assert r.status_code != 403


def test_improve_prompt_kraver_inloggning():
    r = client.post("/apps/x/improve-prompt", json={"prompt": "en app"}, headers=NYCKEL)
    assert r.status_code == 401
