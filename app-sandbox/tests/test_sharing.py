"""Tester för F-43 (delning med admin-godkännande) och F-44 (app-till-app-anrop)."""
from fastapi.testclient import TestClient

from app import main as m

ADMIN = {"X-Admin-Key": "test-admin"}
ANNA = {"X-Auth-Request-Email": "anna@exempelby.se"}
BJORN = {"X-Auth-Request-Email": "bjorn@exempelby.se"}

client = TestClient(m.app)


async def _fake_provision(project_id):
    return {"project_id": project_id, "project_key": f"pk_{project_id}"}


def _deploy(pid, owner_headers=None, monkeypatch=None):
    monkeypatch.setattr(m.hd, "provision", _fake_provision)
    r = client.post(f"/apps/{pid}", json={"title": pid},
                    headers={**ADMIN, **(owner_headers or {})})
    assert r.status_code == 200, r.text
    return r.json()


def test_share_flow_requires_admin_approval(monkeypatch):
    _deploy("annas-app", ANNA, monkeypatch)

    # Björn (ej ägare) får inte begära delning:
    r = client.post("/app/annas-app/share", json={"email": "bjorn@exempelby.se"}, headers=BJORN)
    assert r.status_code == 403

    # Anna (ägare) begär delning -> pending:
    r = client.post("/app/annas-app/share", json={"email": "bjorn@exempelby.se"}, headers=ANNA)
    assert r.status_code == 200 and r.json()["share"]["status"] == "pending"
    share_id = r.json()["share"]["id"]

    # Pending delning ger INTE åtkomst (fail-closed):
    g = client.get("/access/gate", headers={**BJORN, "X-Forwarded-Uri": "/app/annas-app/"})
    assert g.status_code == 403

    # Admin ser den väntande begäran och godkänner:
    pend = client.get("/shares", headers=ADMIN).json()["shares"]
    assert any(s["id"] == share_id for s in pend)
    r = client.post(f"/shares/{share_id}/approve", headers=ADMIN)
    assert r.json()["share"]["status"] == "approved"

    # Nu släpps Björn in; okänd användare nekas fortfarande:
    assert client.get("/access/gate",
                      headers={**BJORN, "X-Forwarded-Uri": "/app/annas-app/"}).status_code == 204
    assert client.get("/access/gate",
                      headers={"X-Auth-Request-Email": "cesar@exempelby.se",
                               "X-Forwarded-Uri": "/app/annas-app/"}).status_code == 403

    # Återkalla -> åtkomsten försvinner:
    r = client.request("DELETE", "/app/annas-app/share",
                       params={"email": "bjorn@exempelby.se"}, headers=ANNA)
    assert r.json()["revoked"] is True
    assert client.get("/access/gate",
                      headers={**BJORN, "X-Forwarded-Uri": "/app/annas-app/"}).status_code == 403


def test_gate_owner_and_legacy_apps(monkeypatch):
    _deploy("agarlos-app", None, monkeypatch)   # ingen ägare (F-40-bakåtkompatibelt)
    _deploy("annas-app2", ANNA, monkeypatch)

    # Ägaren kommer alltid in:
    assert client.get("/access/gate",
                      headers={**ANNA, "X-Forwarded-Uri": "/app/annas-app2/"}).status_code == 204
    # App utan ägare är öppen för inloggade:
    assert client.get("/access/gate",
                      headers={**BJORN, "X-Forwarded-Uri": "/app/agarlos-app/"}).status_code == 204
    # Icke-app-sökvägar släpps igenom (skyddas av andra regler):
    assert client.get("/access/gate",
                      headers={"X-Forwarded-Uri": "/welcome"}).status_code == 204


def test_deny_keeps_access_closed(monkeypatch):
    _deploy("annas-app3", ANNA, monkeypatch)
    r = client.post("/app/annas-app3/share", json={"email": "bjorn@exempelby.se"}, headers=ANNA)
    share_id = r.json()["share"]["id"]
    client.post(f"/shares/{share_id}/deny", headers=ADMIN)
    assert client.get("/access/gate",
                      headers={**BJORN, "X-Forwarded-Uri": "/app/annas-app3/"}).status_code == 403


def test_peer_proxy_requires_access_to_both(monkeypatch):
    _deploy("kalla-app", ANNA, monkeypatch)
    _deploy("mal-app", BJORN, monkeypatch)

    calls = []

    async def _fake_proxy(method, project_id, path, key, params=None, json_body=None, extra_headers=None):
        calls.append((method, project_id, path, key))
        return 200, {"rows": []}

    monkeypatch.setattr(m.hd, "proxy", _fake_proxy)

    # Anna har inte åtkomst till Björns app -> 403, inget anrop släpps vidare:
    r = client.get("/app/kalla-app/peer/mal-app/data/items", headers=ANNA)
    assert r.status_code == 403 and calls == []

    # Björn delar sin app till Anna och admin godkänner:
    r = client.post("/app/mal-app/share", json={"email": "anna@exempelby.se"}, headers=BJORN)
    client.post(f"/shares/{r.json()['share']['id']}/approve", headers=ADMIN)

    # Nu går anropet igenom — med MÅLAPPENS nyckel, injicerad serverside:
    r = client.get("/app/kalla-app/peer/mal-app/data/items", headers=ANNA)
    assert r.status_code == 200
    assert calls == [("GET", "mal-app", "items", "pk_mal-app")]
