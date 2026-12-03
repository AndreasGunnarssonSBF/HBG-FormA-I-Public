"""Bara appar med öppen dataklass får ligga ute utan inloggning (2026-11-03).

Personuppgift och känslig kan aldrig bli publika. Klassad intern, eller inte klassad alls,
kan bli publik först när en admin intygat att appen bara har öppna uppgifter. Höjer ett
ombygge klassen stängs appen av sig själv.
"""
from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app import _common, policy_client
from app._common import reg, settings
from app.main import app
from app.routers import sharing

client = TestClient(app)

AGARE = "agare@exempelby.se"
ADMIN = "admin@exempelby.se"
KOLLEGA = "kollega@exempelby.se"


def _som(epost: str) -> dict:
    return {"X-Admin-Key": "test-admin", "X-Auth-Request-Email": epost}


@pytest.fixture(autouse=True)
def _publik_klass_av(monkeypatch):
    """Definierar om conftest-fixturen: här ska klasskravet vara PÅ, så som i drift."""
    monkeypatch.setattr(reg, "far_vara_publik", _common._far_vara_publik)
    monkeypatch.setattr(sharing, "_klass_for_publik", _common._dataklass)


@pytest.fixture(autouse=True)
def _admin(monkeypatch):
    async def _ar_admin(e):
        return e == ADMIN
    monkeypatch.setattr(policy_client, "is_admin", _ar_admin)


def _klassa(pid: str, klass: str | None) -> None:
    d = os.path.join(settings.apps_dir, pid)
    os.makedirs(d, exist_ok=True)
    rad = f"Dataklass: {klass}" if klass else "<vilka datakällor>"
    with open(os.path.join(d, "project.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# Test\n\n## Datahantering\n{rad}\n")


def _app(klass: str | None) -> str:
    pid = f"klass-{uuid.uuid4().hex[:8]}"
    reg.upsert(pid, "Test", "nyckel", owner_email=AGARE)
    _klassa(pid, klass)
    return pid


def _begar(pid: str, niva: str = "publik"):
    return client.post(f"/app/{pid}/publish", headers=_som(AGARE), json={"niva": niva, "manader": 3})


def _besluta(pid: str, **kropp):
    return client.post(f"/app/{pid}/publish/decide", headers=_som(ADMIN), json={"approve": True, **kropp})


@pytest.mark.parametrize("klass", ["personuppgift", "känslig"])
def test_personuppgift_och_kanslig_kan_inte_ens_begaras(klass):
    pid = _app(klass)
    svar = _begar(pid)
    assert svar.status_code == 422
    assert klass in svar.json()["detail"]
    assert reg.get(pid)["publish_status"] is None


@pytest.mark.parametrize("klass", ["personuppgift", "känslig"])
def test_hela_staden_gar_att_begara_for_alla_klasser(klass):
    assert _begar(_app(klass), "organisationen").status_code == 200


def test_oppen_app_kan_bli_publik_som_forut():
    pid = _app("öppen")
    assert _begar(pid).status_code == 200
    svar = _besluta(pid)
    assert svar.status_code == 200
    assert svar.json()["klass_ska_bekraftas"] is False
    assert reg.is_public(pid) is True


@pytest.mark.parametrize("klass", ["intern", None])
def test_intern_kraver_intygande_av_admin(klass):
    pid = _app(klass)
    assert _begar(pid).status_code == 200
    svar = _besluta(pid)
    assert svar.status_code == 409
    assert "öppna uppgifter" in svar.json()["detail"]
    assert reg.atkomstniva(pid) == "intern"


def test_intygat_beslut_ber_policy_skriva_klassen_och_appen_ar_stangd_tills_dess():
    pid = _app("intern")
    _begar(pid)
    svar = _besluta(pid, bekrafta_oppen=True)
    assert svar.status_code == 200
    assert svar.json()["klass_ska_bekraftas"] is True
    assert reg.is_public(pid) is False
    _klassa(pid, "öppen")          # det policy gör efter svaret
    assert reg.is_public(pid) is True


def test_intygande_hjalper_inte_mot_personuppgift():
    """En begäran kan ligga kvar från innan klassen höjdes."""
    pid = _app("öppen")
    _begar(pid)
    _klassa(pid, "personuppgift")
    assert _besluta(pid, bekrafta_oppen=True).status_code == 422
    assert reg.is_public(pid) is False


def test_avslag_stoppas_aldrig_av_klassen():
    """Att stänga får aldrig hänga på något."""
    pid = _app("personuppgift")
    svar = client.post(f"/app/{pid}/publish/decide", headers=_som(ADMIN), json={"approve": False})
    assert svar.status_code == 200


@pytest.mark.parametrize("klass", ["personuppgift", "känslig", "intern", None])
def test_ombygge_som_hojer_klassen_stanger_en_publik_app(klass):
    pid = _app("öppen")
    _begar(pid)
    _besluta(pid)
    assert reg.is_public(pid) is True
    _klassa(pid, klass)
    assert reg.is_public(pid) is False
    assert reg.atkomstniva(pid) == "intern"
    assert reg.publik_stoppad(pid) is True
    assert reg.has_access(pid, KOLLEGA) is False, "stängd betyder stängd även för organisationens konton"


def test_grinden_kraver_inloggning_nar_klassen_hojts():
    pid = _app("öppen")
    _begar(pid)
    _besluta(pid)
    gate = {"X-Forwarded-Uri": f"/app/{pid}/", "X-Forwarded-Host": "forma.formai.example", "X-Forwarded-Proto": "https"}
    assert client.get("/access/gate", headers=gate, follow_redirects=False).status_code == 204
    _klassa(pid, "personuppgift")
    assert client.get("/access/gate", headers=gate, follow_redirects=False).status_code == 303


def test_kon_visar_klassen():
    pid = _app("intern")
    _begar(pid)
    rader = client.get("/publish/requests", headers=_som(ADMIN)).json()["requests"]
    assert next(r for r in rader if r["project_id"] == pid)["dataklass"] == "intern"
