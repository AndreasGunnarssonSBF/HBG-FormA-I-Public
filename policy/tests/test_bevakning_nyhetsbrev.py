"""Nyhetsbrevsutkast (bevakning_nyhetsbrev.py).

Det som MÅSTE hålla: länkar och källor kommer från underlaget och aldrig från modellen,
allt som kommer tillbaka från sidan escapas och kontrolleras igen, och plattformen mejlar
bara till den som bad om utkastet.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import bevakning, bevakning_analys as an, bevakning_nyhetsbrev as nb, bevakning_tjanst as tj, funktioner, needs
from app.routers import bevakning as router_mod

from test_bevakning_analys import ANNA, BERTIL, logga  # noqa: F401

IDAG = date.today()


@pytest.fixture(autouse=True)
def miljo(tmp_path, monkeypatch):
    for mod in (bevakning, funktioner):
        monkeypatch.setattr(mod.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "funktioner_path", "", raising=False)
    monkeypatch.setattr(needs.settings, "needs_path", str(tmp_path / "needs.json"), raising=False)
    for mod in (tj, router_mod):
        monkeypatch.setattr(mod, "is_admin", lambda e: False)
    tj._anrop.clear()
    return tmp_path


def profil() -> dict:
    u = {"namn": "Välfärdsteknik", "beskrivning": "verksamhetsutvecklare", "fragor": ["Vad gör andra kommuner?"],
         "kallval": [{"typ": "katalog", "id": "skr"}], "medagare": [BERTIL]}
    p = tj.hitta(tj.spara(u, ANNA)["id"])
    logga(p["id"], IDAG, [("Robotar", 90), ("Sensorer", 80), ("Drönare", 75), ("Brus", 20)])
    return p


def modellsvar(**over):
    data = {"rubrik": "Veckans spaning", "ingress": "Robotar och sensorer.",
            "val": {"n": 1, "rubrik": "Robotarna kommer", "text": "Flera kommuner testar.", "lank": "https://ond.example/"},
            "puffar": [{"n": 2, "rubrik": "Sensorer", "text": "Kort."},
                       {"n": 1, "rubrik": "Dubblett", "text": "Samma post igen."},
                       {"n": 99, "rubrik": "Påhittad", "text": "Finns inte."},
                       {"n": 3, "rubrik": "Drönare", "text": "Kort."}],
            "avslutning": "Hör av dig!"}
    data.update(over)
    return lambda *a: (json.dumps(data), "stop")


def test_utkastet_tar_lankarna_ur_underlaget_aldrig_ur_modellen():
    p = profil()
    sett = {}

    def anropa(modell, system, anv, *a):
        sett.update(modell=modell, system=system, anv=anv)
        return modellsvar()()

    b = nb.utkast(p, 7, "chefer inom äldreomsorgen", "lattsam", 5, anropa=anropa)
    assert sett["modell"] == "formai-cloud" and "chefer inom äldreomsorgen" in sett["system"]
    assert "Lättsam" in sett["system"] and "Brus" not in sett["anv"]                  # under tröskeln
    assert b["val"]["lank"] == "https://x/Robotar" and b["val"]["kalla"] == "SKR"       # inte ond.example
    # Dubbletten och det påhittade numret faller bort.
    assert [x["rubrik"] for x in b["puffar"]] == ["Sensorer", "Drönare"]
    assert b["puffar"][0]["originaltitel"] == "Sensorer" and b["underlag"] == 3


def test_utan_underlag_och_med_olasligt_svar():
    p = tj.hitta(tj.spara({"namn": "Tom", "fragor": ["a?"], "kallval": [{"typ": "katalog", "id": "skr"}]}, ANNA)["id"])
    with pytest.raises(ValueError, match="Inga träffar"):
        nb.utkast(p, anropa=lambda *a: pytest.fail("ingen modell utan underlag"))
    p = profil()
    with pytest.raises(RuntimeError, match="gick inte att läsa"):
        nb.utkast(p, anropa=lambda *a: ("", "length"))
    with pytest.raises(RuntimeError, match="hittade inget"):
        nb.utkast(p, anropa=modellsvar(val=None, puffar=[{"n": 42, "rubrik": "x"}]))


def test_personuppgift_i_malgruppen_stoppas():
    with pytest.raises(ValueError, match="personuppgifter"):
        nb.utkast(profil(), malgrupp="till anna.svensson@exempelby.se", anropa=modellsvar())


def test_periodens_beslut_foljer_med():
    p = profil()
    c = an.analysera(p, "2026-W40", IDAG - timedelta(days=6), IDAG,
                     anropa=lambda *a: (json.dumps({"sammanfattning": "", "punkter": [{"rubrik": "Pilot med robotar", "text": "", "kallor": [1]}]}), "stop"))
    an.spara_cykel(p["id"], c)
    an.satt_beslut(p["id"], "2026-W40", "p1", "agera", ANNA, uppfoljning=(IDAG + timedelta(days=9)).isoformat())
    sett = {}
    b = nb.utkast(p, anropa=lambda m, s, *a: (sett.update(s=s), modellsvar()())[1])
    assert b["beslut"] == [{"rubrik": "Pilot med robotar", "beslut": "agera", "motivering": ""}]
    assert "Pilot med robotar → agera" in sett["s"]
    assert nb.utkast(p, med_beslut=False, anropa=modellsvar())["beslut"] == []


def test_redigerat_utkast_escapas_och_kontrolleras():
    b = nb.utkast(profil(), anropa=modellsvar())
    b["rubrik"] = "<script>alert(1)</script>"
    b["puffar"][0]["lank"] = "javascript:alert(1)"
    b["puffar"][0]["text"] = "Ny text <b>fet</b>"
    r = nb.rendera(nb.rensa(b))
    assert "<script>" not in r["html"] and "&lt;script&gt;" in r["html"]
    assert "javascript:" not in r["html"] and "&lt;b&gt;fet" in r["html"]
    assert "Redaktörens val" in r["html"] and "https://x/Robotar" in r["html"]
    assert "Sammanställt med stöd av AI" in r["html"] and "REDAKTÖRENS VAL: Robotarna kommer" in r["text"]
    b["ingress"] = "Ring 19800101-1234"
    with pytest.raises(ValueError, match="personuppgifter"):
        nb.rensa(b)


def test_spara_lista_och_skriva_over():
    p = profil()
    b = nb.spara(p["id"], nb.utkast(p, anropa=modellsvar()), ANNA)
    assert b["id"] and b["sparad_av"] == ANNA
    b["rubrik"] = "Ändrad"
    b2 = nb.spara(p["id"], b, BERTIL)
    assert b2["id"] == b["id"]                                         # samma utkast, inte ett nytt
    (rad,) = nb.lista(p["id"])
    assert rad["rubrik"] == "Ändrad" and rad["sparad_av"] == BERTIL and rad["puffar"] == 3
    assert nb.las(p["id"], "../../etc") is None


# ---- API ---------------------------------------------------------------------------------------

@pytest.fixture()
def klient() -> TestClient:
    app = FastAPI()
    app.include_router(router_mod.router)
    return TestClient(app)


def som(e):
    return {"X-Auth-Request-Email": e}


def test_api_hela_flodet(klient, monkeypatch):
    p = profil()
    monkeypatch.setattr(bevakning, "anropa_gateway", modellsvar())
    skickat = []
    monkeypatch.setattr(router_mod.mail, "skicka", lambda till, amne, text, html=None: (skickat.append((till, amne)), (True, "ok"))[1])
    bas = f"/bevakning/api/profiler/{p['id']}/nyhetsbrev"
    assert klient.post(bas, json={}, headers=som("caesar@exempelby.se")).status_code == 403
    b = klient.post(bas, json={"dagar": 7}, headers=som(BERTIL)).json()            # medägaren får
    assert b["val"]["rubrik"] == "Robotarna kommer"
    f = klient.post(f"{bas}/forhandsgranska", json={"brev": b}, headers=som(BERTIL)).json()
    assert f["amne"] == "Veckans spaning" and "Redaktörens val" in f["html"]
    s = klient.post(f"{bas}/spara", json={"brev": b}, headers=som(BERTIL)).json()
    assert klient.get(bas, headers=som(ANNA)).json()["utkast"][0]["id"] == s["id"]
    assert klient.get(f"{bas}/{s['id']}", headers=som(ANNA)).json()["rubrik"] == "Veckans spaning"
    m = klient.post(f"{bas}/mejla", json={"brev": b}, headers=som(BERTIL)).json()
    assert m["ok"] and skickat == [(BERTIL, "Utkast: Veckans spaning")]             # bara till den som frågar
    assert klient.post(f"{bas}/okand", json={"brev": b}, headers=som(ANNA)).status_code == 404


def test_sidan_har_nyhetsbrevet(klient):
    t = klient.get("/bevakning", headers=som(ANNA)).text
    assert 'id="v-brev"' in t and 'sandbox=""' in t and "visaBrev" in t and "innerHTML" not in t
