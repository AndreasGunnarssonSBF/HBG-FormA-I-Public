"""Nya onboardingen (utvecklarpaketet 2026-11-09): test, förbindelse och spärren."""
from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app import onboarding, store
from app.config import settings
from app.main import app

client = TestClient(app)


def _h(user: str) -> dict:
    return {"X-Auth-Request-Email": user}


def _ny() -> str:
    return f"ny-{uuid.uuid4().hex[:8]}@exempelby.se"


@pytest.fixture(autouse=True)
def _forhandsvisning(monkeypatch):
    monkeypatch.setattr(settings, "onboarding_v2", "pa")


def _alla_ratt(utom: set[int] = frozenset()) -> dict:
    svar = {}
    for q in onboarding.FRAGOR:
        ratt = next(o["id"] for o in q["options"] if o["correct"])
        fel = next(o["id"] for o in q["options"] if not o["correct"])
        svar[str(q["id"])] = fel if q["id"] in utom else ratt
    return svar


def _gate(user: str, uri: str, accept: str = "application/json", metod: str = "GET"):
    return client.get("/gate", headers={**_h(user), "X-Forwarded-Uri": uri, "Accept": accept,
                                        "X-Forwarded-Method": metod}, follow_redirects=False)


# --- innehållet ----------------------------------------------------------------

def test_paketets_regler():
    assert len(onboarding.FRAGOR) == 21
    assert onboarding.minsta_antal_ratt() == 17
    assert sum(1 for q in onboarding.FRAGOR if q.get("important")) == 12


def test_ratta_svar_lamnar_aldrig_servern():
    text = json.dumps(client.get("/api/onboarding/test", headers=_h(_ny())).json())
    assert "correct" not in text and "explanation" not in text and "forklaring" not in text


# --- rättningen ----------------------------------------------------------------

def test_alla_ratt_ar_godkant():
    r = client.post("/api/onboarding/test", headers=_h(_ny()), json={"svar": _alla_ratt()}).json()
    assert r["godkand"] and r["ratt"] == 21 and r["fel"] == []


def test_fyra_fel_utan_viktiga_ar_godkant_och_fel_visas():
    ovik = [q["id"] for q in onboarding.FRAGOR if not q.get("important")][:4]
    r = client.post("/api/onboarding/test", headers=_h(_ny()), json={"svar": _alla_ratt(set(ovik))}).json()
    assert r["godkand"] and r["ratt"] == 17
    assert {f["id"] for f in r["fel"]} == set(ovik)
    assert all(f["ditt_svar"] and f["ratt_svar"] for f in r["fel"])


def test_fem_fel_ar_underkant():
    ovik = [q["id"] for q in onboarding.FRAGOR if not q.get("important")][:5]
    r = client.post("/api/onboarding/test", headers=_h(_ny()), json={"svar": _alla_ratt(set(ovik))}).json()
    assert not r["godkand"] and r["ratt"] == 16 and r["missade_viktiga"] == 0


def test_ett_fel_pa_viktig_fraga_faller():
    vik = next(q["id"] for q in onboarding.FRAGOR if q.get("important"))
    r = client.post("/api/onboarding/test", headers=_h(_ny()), json={"svar": _alla_ratt({vik})}).json()
    assert not r["godkand"] and r["ratt"] == 20 and r["missade_viktiga"] == 1


def test_obesvarade_fragor_namns():
    svar = _alla_ratt()
    del svar["3"], svar["7"]
    r = client.post("/api/onboarding/test", headers=_h(_ny()), json={"svar": svar})
    assert r.status_code == 422
    assert r.json()["detail"]["obesvarade"] == [3, 7]


def test_utan_inloggning_ingen_rattning():
    assert client.post("/api/onboarding/test", json={"svar": _alla_ratt()}).status_code == 401


# --- förbindelsen --------------------------------------------------------------

def test_forbindelse_kraver_godkant_test():
    u = _ny()
    r = client.post("/api/onboarding/forbindelse", headers=_h(u),
                    json={"version": onboarding.FORBINDELSE_VERSION})
    assert r.status_code == 409
    assert not store.has_completed(u, "byggare")


def test_godkant_test_ger_ingen_tillgang_forran_forbindelsen():
    u = _ny()
    client.post("/api/onboarding/test", headers=_h(u), json={"svar": _alla_ratt()})
    assert client.get("/api/onboarding/status", headers=_h(u)).json() == {
        "nya_onboardingen": True, "utbildad": False, "utbildad_tid": None, "version": None,
        "test_godkant": True}
    assert _gate(u, "/apps").status_code == 403


def test_forbindelse_loggas_och_oppnar_formai():
    u = _ny()
    client.post("/api/onboarding/test", headers=_h(u), json={"svar": _alla_ratt()})
    r = client.post("/api/onboarding/forbindelse", headers=_h(u),
                    json={"version": onboarding.FORBINDELSE_VERSION})
    assert r.status_code == 200
    rec = store.completion_for(u, "byggare")
    assert rec["version"] == "4.0" and rec["score"] == 21 and rec["total"] == 21
    assert rec["pledge_version"] == onboarding.FORBINDELSE_VERSION and rec["pledge_at"]
    assert _gate(u, "/apps").status_code == 204


def test_andrad_forbindelse_maste_lasas_om():
    u = _ny()
    client.post("/api/onboarding/test", headers=_h(u), json={"svar": _alla_ratt()})
    r = client.post("/api/onboarding/forbindelse", headers=_h(u), json={"version": "gammal"})
    assert r.status_code == 409


# --- spärren ---------------------------------------------------------------------

def test_den_som_klarat_gamla_testet_behaller_tillgangen():
    u = _ny()
    store.record(u, "byggare", score=20, total=22)          # version 3.0
    assert _gate(u, "/apps").status_code == 204
    assert client.get("/api/onboarding/status", headers=_h(u)).json()["utbildad"] is True


@pytest.mark.parametrize("uri", ["/", "/index.html", "/assets/index-abc.js", "/utbildning/svg/steg-11.svg",
                                 "/utbildning-api/status", "/welcome", "/funktioner"])
def test_outbildad_nar_utbildningen(uri):
    assert _gate(_ny(), uri).status_code == 204


@pytest.mark.parametrize("uri", ["/apps", "/apps/x/generate", "/chatt/stream", "/images", "/appar/x",
                                 "/indexhtml", "/utbildningX"])
def test_outbildad_nar_inget_annat(uri):
    r = _gate(_ny(), uri)
    assert r.status_code == 403
    assert "utbildningen" in r.json()["detail"]


def test_outbildad_som_oppnar_en_sida_skickas_till_utbildningen():
    r = _gate(_ny(), "/chatt", accept="text/html,application/xhtml+xml")
    assert r.status_code == 303 and r.headers["location"].endswith("/")


def test_utan_identitet_ar_allt_stangt():
    r = client.get("/gate", headers={"X-Forwarded-Uri": "/apps"}, follow_redirects=False)
    assert r.status_code in (303, 403)


def test_gamla_flodet_for_den_som_inte_ar_med_i_forhandsvisningen(monkeypatch):
    monkeypatch.setattr(settings, "onboarding_v2", "forhandsvisning")
    monkeypatch.setattr(settings, "onboarding_forhandsvisning", "provare@exempelby.se")
    r = _gate(_ny(), "/")
    assert r.status_code == 303 and "utbildning" in r.headers["location"]
    assert _gate("provare@exempelby.se", "/").status_code == 204
    assert client.get("/api/onboarding/status", headers=_h(_ny())).json()["nya_onboardingen"] is False


# --- Gamla byggartestet efter go-live (2026-11-11) ----------------------------------

def test_gamla_byggartestet_ar_ingen_vag_runt_forbindelsen():
    u = _ny()
    for vag in ("/utbildning/byggare", "/utbildning/byggare/test"):
        r = client.get(vag, headers=_h(u), follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("/")
    r = client.post("/test", headers=_h(u), data={"track": "byggare", "ack": "on"}, follow_redirects=False)
    assert r.status_code == 303
    assert not store.has_completed(u, "byggare")


def test_granskarsparet_finns_kvar():
    assert client.get("/utbildning/granskare", headers=_h(_ny())).status_code == 200


# --- Listan över utbildade är bara för admins (2026-11-11) ---------------------------

def test_listan_over_utbildade_ar_stangd_for_vanliga_anvandare(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "_ar_admin", lambda u: False)
    assert client.get("/completions", headers=_h(_ny())).status_code == 403
    assert client.get("/completions").status_code == 403


def test_admin_ser_listan(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "_ar_admin", lambda u: u == "admin@exempelby.se")
    r = client.get("/completions", headers=_h("admin@exempelby.se"))
    assert r.status_code == 200 and "completions" in r.json()


def test_policy_som_inte_svarar_ger_ingen_atkomst(monkeypatch):
    monkeypatch.setattr(settings, "policy_url", "http://127.0.0.1:9")
    from app import main
    assert main._ar_admin("admin@exempelby.se") is False


def test_adminsidans_lista_kraver_admin_och_visar_forbindelsen(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "_ar_admin", lambda u: u == "admin@exempelby.se")
    assert client.get("/api/onboarding/utbildade", headers=_h(_ny())).status_code == 403
    u = _ny()
    client.post("/api/onboarding/test", headers=_h(u), json={"svar": _alla_ratt()})
    client.post("/api/onboarding/forbindelse", headers=_h(u), json={"version": onboarding.FORBINDELSE_VERSION})
    rader = client.get("/api/onboarding/utbildade", headers=_h("admin@exempelby.se")).json()["rader"]
    rad = next(r for r in rader if r["user"] == u)
    assert rad["forbindelse_tid"] and rad["forbindelse_version"] == onboarding.FORBINDELSE_VERSION
    assert rad["ratt"] == 21 and rad["giltig"] is True
