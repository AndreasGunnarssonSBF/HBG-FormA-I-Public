"""Bara ägaren eller en admin får läsa källkoden, ändra eller radera en app (2026-11-02).

nginx lägger på admin-nyckeln åt alla inloggade. Utan ägarkontroll kunde vem som helst med
ett app-id radera, skriva över eller ta över en annans app med ett direktanrop.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app import policy_client
from app.main import app
from app.routers import manage
from app._common import reg

client = TestClient(app)

NYCKEL = {"X-Admin-Key": "test-admin"}
AGARE = "agare@exempelby.se"
ANNAN = "annan@exempelby.se"
ADMIN = "admin@exempelby.se"


def _som(epost: str) -> dict:
    return {**NYCKEL, "X-Auth-Request-Email": epost}


@pytest.fixture(autouse=True)
def _admin(monkeypatch):
    async def _ar_admin(e):
        return e == ADMIN
    monkeypatch.setattr(policy_client, "is_admin", _ar_admin)


@pytest.fixture()
def appen():
    pid = f"agar-{uuid.uuid4().hex[:8]}"
    reg.upsert(pid, "Test", "nyckel", owner_email=AGARE)
    return pid


@pytest.mark.parametrize("metod,vag,kropp", [
    ("DELETE", "", None),
    ("GET", "/source", None),
    ("POST", "/build", {"files": []}),
    ("POST", "/files", {"files": []}),
    ("POST", "/generate", {"prompt": "x"}),
    ("POST", "/resume", None),
    ("POST", "", {"title": "x"}),
])
def test_annan_anvandare_nekas(appen, metod, vag, kropp):
    svar = client.request(metod, f"/apps/{appen}{vag}", json=kropp, headers=_som(ANNAN))
    assert svar.status_code == 403
    assert reg.get(appen)["owner_email"] == AGARE


def test_agaren_kan_lasa_kallkoden(appen):
    assert client.get(f"/apps/{appen}/source", headers=_som(AGARE)).status_code == 200


def test_admin_kan_lasa_kallkoden(appen):
    assert client.get(f"/apps/{appen}/source", headers=_som(ADMIN)).status_code == 200


def test_agaren_kan_radera(appen):
    assert client.delete(f"/apps/{appen}", headers=_som(AGARE)).status_code == 200
    assert reg.get(appen) is None


def test_admin_kan_radera(appen):
    assert client.delete(f"/apps/{appen}", headers=_som(ADMIN)).status_code == 200


def test_ny_app_far_byggas_av_den_som_startar_den():
    """En app utan post i registret har ingen ägare än."""
    pid = f"agar-{uuid.uuid4().hex[:8]}"
    assert client.get(f"/apps/{pid}/source", headers=_som(ANNAN)).status_code != 403


def test_internt_anrop_utan_identitet_slapps(appen):
    assert client.get(f"/apps/{appen}/source", headers=NYCKEL).status_code == 200


def test_utan_nyckel_nekas(appen):
    assert client.delete(f"/apps/{appen}").status_code == 401


def test_ett_bygge_byter_inte_agare(appen):
    assert manage._agare_vid_bygge(appen, ADMIN) is None
    assert manage._agare_vid_bygge("finns-inte", ADMIN) == ADMIN
