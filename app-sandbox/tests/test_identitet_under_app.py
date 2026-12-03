"""Regressionstest (2026-10-14, en pilotanvändare: "Jag kan inte spara ned hållplatser").

Under /app/ finns ALDRIG headern X-Auth-Request-Email — routern har bara grinden
(app-access) som middleware, och den skickar inte vidare några headers. Data-, fil- och
AI-handlarna läste ändå bara headern, så en inloggad användare blev anonym och fick 403
så fort appen hade en ägare. Webbläsaren skickar bara SSO-cookien; den måste räcka.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import _common, policy_client
from app._common import reg
from app.main import app
from app.routers import runtime

client = TestClient(app)
PID = "test-identitet-under-app"
AGARE = "kim@exempelby.se"


@pytest.fixture(autouse=True)
def _upplagg(monkeypatch):
    reg.upsert(PID, "Skolskjutskarta", "nyckel", owner_email=AGARE)

    async def sso(cookie):
        return AGARE if cookie and "_forma_oauth2=kim" in cookie else ""
    monkeypatch.setattr(_common, "_email_ur_sso_session", sso)

    async def nej(e):
        return False
    monkeypatch.setattr(policy_client, "is_admin", nej)

    sparat = {}

    async def proxy(method, pid, path, key, params=None, json_body=None, extra_headers=None):
        sparat.update(method=method, path=path, body=json_body)
        return 201, {"id": "1", "data": json_body}
    monkeypatch.setattr(runtime.hd, "proxy", proxy)
    return sparat


def test_agaren_kan_spara_med_bara_cookien(_upplagg):
    r = client.post(f"/app/{PID}/data/stops", json={"namn": "test"},
                    headers={"cookie": "_forma_oauth2=kim"})
    assert r.status_code == 201, r.text
    assert _upplagg["method"] == "POST" and _upplagg["path"] == "stops"


def test_samma_sak_fran_utkastet(_upplagg):
    """Förhandsvisningens anrop går via /_utkast/ och skrivs om — samma regel ska gälla."""
    r = client.post(f"/app/{PID}/_utkast/data/stops", json={"namn": "test"},
                    headers={"cookie": "_forma_oauth2=kim"})
    assert r.status_code == 201, r.text


def test_utan_inloggning_fortfarande_nej():
    assert client.post(f"/app/{PID}/data/stops", json={}).status_code == 403


def test_fel_person_fortfarande_nej(monkeypatch):
    async def annan(cookie):
        return "annan@exempelby.se"
    monkeypatch.setattr(_common, "_email_ur_sso_session", annan)
    assert client.post(f"/app/{PID}/data/stops", json={},
                       headers={"cookie": "_forma_oauth2=annan"}).status_code == 403
