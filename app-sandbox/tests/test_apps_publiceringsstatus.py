"""Mina appar måste få veta att en publiceringsbegäran ligger och väntar.

Rapporterat i drift 2026-09-09: appen visades som "Intern" och knappen sa fortfarande
"Begär publicering" trots att begäran registrerats. Vyn kunde rendera båda lägena —
fälten nådde den bara aldrig, eftersom /apps byggde svaret ur _public()."""
from fastapi.testclient import TestClient

from app import main as m
from app import policy_client

ADMIN = {"X-Admin-Key": "test-admin"}
ANNA = {"X-Auth-Request-Email": "anna@exempelby.se"}
client = TestClient(m.app)


def _app(monkeypatch, pid):
    async def fake_provision(project_id):
        return {"project_id": project_id, "project_key": "pk"}
    monkeypatch.setattr(m.hd, "provision", fake_provision)

    async def fake_is_admin(email):
        return False
    monkeypatch.setattr(policy_client, "is_admin", fake_is_admin)
    r = client.post(f"/apps/{pid}", json={"title": pid}, headers={**ADMIN, **ANNA})
    assert r.status_code == 200, r.text


def _min_app(pid):
    r = client.get("/apps?mine=1", headers={**ADMIN, **ANNA})
    assert r.status_code == 200
    return next(a for a in r.json()["apps"] if a["project_id"] == pid)


def test_falten_finns_i_svaret(monkeypatch):
    _app(monkeypatch, "pub-a")
    a = _min_app("pub-a")
    # Nycklarna måste finnas även när inget begärts — annars kan vyn inte skilja
    # "inte begärd" från "servern berättade inte".
    assert "visibility" in a and "publish_status" in a


def test_vantande_begaran_syns(monkeypatch):
    """Hela flödet: ägaren begär publicering → vyn måste kunna säga att den väntar."""
    _app(monkeypatch, "pub-b")
    assert _min_app("pub-b")["publish_status"] is None      # inget begärt än
    m.reg.request_publish("pub-b", "anna@exempelby.se")
    a = _min_app("pub-b")
    assert a["publish_status"] == "pending"
    assert a["visibility"] != "publik"                      # ännu inte godkänd


def test_godkand_publicering_syns_som_publik(monkeypatch):
    _app(monkeypatch, "pub-c")
    m.reg.request_publish("pub-c", "anna@exempelby.se")
    m.reg.decide_publish("pub-c", True, "boss@exempelby.se")
    a = _min_app("pub-c")
    assert a["visibility"] == "publik" and a["publish_status"] == "approved"
