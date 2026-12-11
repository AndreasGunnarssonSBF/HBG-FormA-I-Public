"""En NY app får den inloggade som ägare (2026-12-11).

`owner_email` i kroppen godtogs förut rakt av när appen inte fanns i registret. En inloggad
kunde då skapa en app med en kollegas e-post som ägare, så att appen dök upp i kollegans
Mina appar. Nu godtas ett annat värde bara från en admin; annars blir den inloggade ägare
och anropet går igenom som vanligt.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app import builder, obslog, policy_client
from app import formaidata_client as hd
from app._common import reg
from app.main import app
from app.routers import manage

client = TestClient(app)

NYCKEL = {"X-Admin-Key": "test-admin"}
ANVANDARE = "anvandare@exempelby.se"
ANNAN = "annan@exempelby.se"
ADMIN = "admin@exempelby.se"
INDEX = [{"path": "index.html", "content": "<html><body>hej</body></html>"}]


def _som(epost: str) -> dict:
    return {**NYCKEL, "X-Auth-Request-Email": epost}


def _ny() -> str:
    return f"agny-{uuid.uuid4().hex[:8]}"


@pytest.fixture(autouse=True)
def _stubbar(monkeypatch):
    async def _ar_admin(e):
        return e == ADMIN

    async def _provision(pid):
        return {"project_key": "nyckel"}

    async def _klassa(*a, **k):
        return None

    monkeypatch.setattr(policy_client, "is_admin", _ar_admin)
    monkeypatch.setattr(policy_client, "classify_app", _klassa)
    monkeypatch.setattr(hd, "provision", _provision)


@pytest.fixture()
def varningar(monkeypatch):
    fangade = []
    orig = obslog.log_event

    def _logga(kind, **kw):
        fangade.append({"kind": kind, **kw})
        return orig(kind, **kw)
    monkeypatch.setattr(obslog, "log_event", _logga)
    return fangade


def _publicera(pid: str, som: str, owner: str):
    return client.post(f"/apps/{pid}/files", headers=_som(som),
                       json={"title": "Test", "owner_email": owner, "files": INDEX})


def test_vanlig_anvandare_far_sig_sjalv_som_agare(varningar):
    pid = _ny()
    assert _publicera(pid, ANVANDARE, ANNAN).status_code == 200
    assert reg.get(pid)["owner_email"] == ANVANDARE
    assert any(v.get("stage") == "agare-ignorerad" and v.get("level") == "warn"
               for v in varningar)


def test_registrering_utan_bygge_samma_regel():
    pid = _ny()
    svar = client.post(f"/apps/{pid}", headers=_som(ANVANDARE),
                       json={"title": "Test", "owner_email": ANNAN})
    assert svar.status_code == 200
    assert reg.get(pid)["owner_email"] == ANVANDARE


def test_admin_far_ange_nagon_annan(varningar):
    pid = _ny()
    assert _publicera(pid, ADMIN, ANNAN).status_code == 200
    assert reg.get(pid)["owner_email"] == ANNAN
    assert not any(v.get("stage") == "agare-ignorerad" for v in varningar)


def test_samma_epost_med_andra_versaler_godtas(varningar):
    pid = _ny()
    assert _publicera(pid, ANVANDARE, "  Anvandare@Exempelby.SE ").status_code == 200
    assert reg.get(pid)["owner_email"] == ANVANDARE
    assert not any(v.get("stage") == "agare-ignorerad" for v in varningar)


def test_tom_owner_email_ger_den_inloggade():
    """Så anropar forma-ui (startBuild skickar en tom sträng)."""
    pid = _ny()
    assert _publicera(pid, ANVANDARE, "").status_code == 200
    assert reg.get(pid)["owner_email"] == ANVANDARE


def test_befintlig_app_behaller_sin_agare():
    pid = _ny()
    reg.upsert(pid, "Test", "nyckel", owner_email=ANVANDARE)
    # Ägaren själv försöker skriva in någon annan, och en admin bygger med sig själv.
    assert _publicera(pid, ANVANDARE, ANNAN).status_code == 200
    assert reg.get(pid)["owner_email"] == ANVANDARE
    assert _publicera(pid, ADMIN, ADMIN).status_code == 200
    assert reg.get(pid)["owner_email"] == ANVANDARE


def test_internt_anrop_utan_identitet_som_forut():
    """Skript med nyckeln och utan SSO-identitet sätter ägaren som förr."""
    pid = _ny()
    svar = client.post(f"/apps/{pid}/files", headers=NYCKEL,
                       json={"title": "Test", "owner_email": ANNAN, "files": INDEX})
    assert svar.status_code == 200
    assert reg.get(pid)["owner_email"] == ANNAN


def test_serverbygget_anvander_den_inloggade(monkeypatch):
    """POST /build: ägaren som går vidare till bygget (och funktionsflaggorna) är den inloggade."""
    fragade = []

    async def _har_funktion(flagga, vem):
        fragade.append(vem)
        return False

    async def _ingen_rod_linje(*a, **k):
        return None

    async def _stangd(*a, **k):
        return False

    monkeypatch.setattr(policy_client, "har_funktion", _har_funktion)
    monkeypatch.setattr(policy_client, "rod_linje", _ingen_rod_linje)
    monkeypatch.setattr(policy_client, "resolve_open_lane", _stangd)
    monkeypatch.setattr(builder, "start_build", lambda *a, **k: {"status": "queued"})
    pid = _ny()
    svar = client.post(f"/apps/{pid}/build", headers=_som(ANVANDARE),
                       json={"title": "Test", "owner_email": ANNAN,
                             "files": [{"path": "src/main.js", "content": "export const a = 1;\n"}]})
    assert svar.status_code == 200
    assert fragade == [ANVANDARE]


@pytest.mark.parametrize("begard,inloggad,vantat", [
    (ANNAN, ANVANDARE, ANVANDARE),          # vanlig användare → sig själv
    (ANNAN, ADMIN, ANNAN),                  # admin → får ange annan
    ("ANVANDARE@exempelby.se", ANVANDARE, "ANVANDARE@exempelby.se"),  # samma, andra versaler
    ("", ANVANDARE, ANVANDARE),             # tomt → den inloggade
    (ANNAN, None, ANNAN),                   # ingen identitet → som förut
])
def test_begard_agare(begard, inloggad, vantat):
    import asyncio
    assert asyncio.run(manage._begard_agare(_ny(), begard, inloggad)) == vantat
