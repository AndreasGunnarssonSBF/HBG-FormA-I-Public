"""Ledningsrapporten (bevakning_rapport.py) — statistik över bevakning, beslut och uppföljning.

Rapporten är ren statistik: inget test här får anropa en modell. Den ska räkna rätt på
det som ligger på disk, visa försenade uppföljningar, och månadsutskicket får bara gå
EN gång per person och månad.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import bevakning, bevakning_analys as an, bevakning_rapport as br, bevakning_tjanst as tj, funktioner, needs
from app.routers import bevakning as router_mod

from test_bevakning_analys import ANNA, BERTIL, analyssvar, logga  # noqa: F401 — samma hjälpare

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


def profil(**over) -> dict:
    u = {"namn": "Välfärdsteknik", "fragor": ["Vad gör andra kommuner?"],
         "kallval": [{"typ": "katalog", "id": "skr"}, {"typ": "katalog", "id": "voister"}],
         "analys": {"mall": "trendsyntes", "cykel": "veckovis"}, "medagare": [BERTIL]}
    u.update(over)
    return tj.hitta(tj.spara(u, ANNA)["id"])


@pytest.fixture()
def med_beslut():
    """Två dagars bevakning, en analys med tre punkter: agera (till behov), bevaka, obeslutad."""
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90), ("Sensorer", 75), ("Brus", 30)])
    logga(p["id"], IDAG - timedelta(days=1), [("Drönare", 80)])
    bevakning.satt_aterkoppling(p["id"], "https://x/Robotar", "Robotar", 1)
    c = an.analysera(p, "2026-W40", IDAG - timedelta(days=6), IDAG, anropa=analyssvar(
        {"rubrik": "Robotar", "text": "…", "kallor": [1]}, {"rubrik": "Sensorer", "text": "…", "kallor": [2]},
        {"rubrik": "Drönare", "text": "…", "kallor": [3]}))
    an.spara_cykel(p["id"], c)
    imorgon = (IDAG + timedelta(days=1)).isoformat()
    an.satt_beslut(p["id"], "2026-W40", "p1", "agera", ANNA, motivering="Pilot", uppfoljning=imorgon, till_behov=True)
    an.satt_beslut(p["id"], "2026-W40", "p2", "bevaka", BERTIL, motivering="Vänta")
    return p


def _forsena(pid: str, punkt: str = "p1"):
    """Flytta ett uppföljningsdatum bakåt — satt_beslut tillåter inte ett datum som varit."""
    c = an.las_cykel(pid, "2026-W40")
    next(x for x in c["punkter"] if x["id"] == punkt)["beslut"]["uppfoljning"] = (IDAG - timedelta(days=3)).isoformat()
    an.spara_cykel(pid, c)


# ---- Perioder ------------------------------------------------------------------------------

def test_perioder():
    assert br.period("forra_manaden", date(2026, 10, 1)) == ("2026-09", date(2026, 9, 1), date(2026, 9, 30))
    assert br.period("forra_kvartalet", date(2026, 10, 1)) == ("Kvartal 3 2026", date(2026, 7, 1), date(2026, 9, 30))
    assert br.period("forra_kvartalet", date(2026, 2, 15)) == ("Kvartal 4 2025", date(2025, 10, 1), date(2025, 12, 31))
    assert br.period("forra_kvartalet", date(2026, 5, 2))[1:] == (date(2026, 1, 1), date(2026, 3, 31))
    assert br.period("i_ar", date(2026, 10, 1))[1:] == (date(2026, 1, 1), date(2026, 10, 1))
    assert br.rapport([], "okand")["period"]["typ"] == "forra_manaden"


# ---- Statistiken -----------------------------------------------------------------------------

def test_kallor_doms_inte_pa_for_fa_korningar(med_beslut):
    """Två körningar räcker inte för att peka ut en källa som värdelös."""
    assert br.statistik(med_beslut, IDAG - timedelta(days=29), IDAG)["bevakning"]["kallor_utan_traff"] == []


def test_statistiken_raknar_ratt(med_beslut, monkeypatch):
    monkeypatch.setattr(br, "MIN_KORNINGAR_FOR_KALLDOM", 2)
    s = br.statistik(med_beslut, IDAG - timedelta(days=29), IDAG)
    b, a, be, u = s["bevakning"], s["analys"], s["beslut"], s["uppfoljning"]
    assert (b["bedomda"], b["traffar"], b["andel"], b["korningar"], b["tumme_upp"]) == (4, 3, 75, 2, 1)
    assert b["kallor"][0] == {"namn": "SKR", "traffar": 3}
    assert b["kallor_utan_traff"] == ["Voister (IT i offentlig sektor)"]          # kandidat att byta ut
    assert (a["analyser"], a["punkter"], a["beslutade"]) == (1, 3, 2)
    assert (be["totalt"], be["agera"], be["bevaka"], be["ingen"], be["till_behov"]) == (2, 1, 1, 0, 1)
    assert be["ledtid_median_dagar"] == 0
    assert (u["forsenade"], u["pagar"], u["uppfoljda"]) == (0, 1, 0)
    assert u["lista"][0]["rubrik"] == "Robotar" and u["lista"][0]["behov"] is True


def test_forsenad_uppfoljning_syns_och_hamnar_forst(med_beslut):
    _forsena(med_beslut["id"])
    u = br.statistik(med_beslut, IDAG - timedelta(days=29), IDAG)["uppfoljning"]
    assert u["forsenade"] == 1 and u["lista"][0]["status"] == "forsenad"
    an.markera_uppfoljd(med_beslut["id"], "2026-W40", "p1", ANNA, "Piloten startade")
    u = br.statistik(med_beslut, IDAG - timedelta(days=29), IDAG)["uppfoljning"]
    assert (u["forsenade"], u["uppfoljda"]) == (0, 1) and u["lista"][0]["kommentar"] == "Piloten startade"


def test_perioden_utan_aktivitet(med_beslut):
    """En period långt bak: inga träffar, inga beslut — men det öppna agera-beslutet syns
    ändå, för uppföljningsläget gäller i dag."""
    s = br.statistik(med_beslut, date(2020, 1, 1), date(2020, 1, 31))
    assert s["bevakning"]["bedomda"] == 0 and s["beslut"]["totalt"] == 0
    assert s["bevakning"]["kallor_utan_traff"] == []        # ingen körning = inget att döma källorna på
    assert s["uppfoljning"]["pagar"] == 1 and br.aktiv(s)


def test_summering_och_csv(med_beslut):
    rap = br.rapport([med_beslut], "30_dagar")
    assert rap["totalt"]["bevakningar"] == 1 and rap["totalt"]["traffar"] == 3 and rap["totalt"]["agera"] == 1
    text = br.csv_text(rap)
    assert text.startswith("﻿Period;Bevakning;") and "Välfärdsteknik;anna@exempelby.se;4;3;75" in text


def test_mejlet_escapar_och_visar_det_som_ar_oppet(med_beslut):
    c = an.las_cykel(med_beslut["id"], "2026-W40")
    c["punkter"][0]["rubrik"] = "<script>alert(1)</script>"
    an.spara_cykel(med_beslut["id"], c)
    _forsena(med_beslut["id"])
    brev = br.mejl(br.rapport([med_beslut], "30_dagar"))
    assert "<script>" not in brev["html"] and "&lt;script&gt;" in brev["html"]
    assert "Försenad" in brev["html"] and "[Försenad]" in brev["text"]
    assert "#ledningsrapport" in brev["html"]


# ---- Månadsutskicket -------------------------------------------------------------------------

def test_manadsutskick_en_gang_per_person_och_manad(monkeypatch):
    p = profil()
    logga(p["id"], date(2026, 9, 15), [("Robotar", 90)])
    tyst = profil(namn="Tyst bevakning", medagare=[])                       # ingen aktivitet → inget mejl
    skickat = []
    mejla = lambda till, amne, text, html=None: (skickat.append((till, amne)), (True, "ok"))[1]
    profiler = [tj.hitta(p["id"]), tj.hitta(tyst["id"])]
    assert br.manadsutskick(profiler, date(2026, 10, 2), mejla=mejla) == []      # bara den 1:a
    rader = br.manadsutskick(profiler, date(2026, 10, 1), mejla=mejla)
    assert sorted(t for t, _ in skickat) == [ANNA, BERTIL]                      # ägare + medägare
    assert all(r["bevakningar"] == [p["id"]] for r in rader)
    assert skickat[0][1] == "Omvärldsbevakning – ledningsrapport 2026-09"
    assert br.manadsutskick(profiler, date(2026, 10, 1), mejla=mejla) == []      # redan skickat


def test_misslyckat_utskick_forsoks_igen():
    p = profil()
    logga(p["id"], date(2026, 9, 15), [("Robotar", 90)])
    rader = br.manadsutskick([tj.hitta(p["id"])], date(2026, 10, 1), mejla=lambda *a, **k: (False, "SMTP nere"))
    assert rader and all(r["ok"] is False for r in rader)
    assert len(br.manadsutskick([tj.hitta(p["id"])], date(2026, 10, 1), mejla=lambda *a, **k: (True, "ok"))) == 2


def test_torr_skickar_inget():
    p = profil()
    logga(p["id"], date(2026, 9, 15), [("Robotar", 90)])
    rader = br.manadsutskick([tj.hitta(p["id"])], date(2026, 10, 1), torr=True,
                             mejla=lambda *a, **k: pytest.fail("torr körning ska inte mejla"))
    assert len(rader) == 2 and "ok" not in rader[0]


# ---- API ---------------------------------------------------------------------------------------

@pytest.fixture()
def klient() -> TestClient:
    app = FastAPI()
    app.include_router(router_mod.router)
    return TestClient(app)


def som(e):
    return {"X-Auth-Request-Email": e}


def test_api_rapport_bara_egna_bevakningar(klient, med_beslut):
    r = klient.get("/bevakning/api/rapport?period=30_dagar", headers=som(ANNA)).json()
    assert [s["id"] for s in r["profiler"]] == [med_beslut["id"]] and "forra_kvartalet" in r["perioder"]
    # Medägaren ser den; en utomstående får en tom rapport, och 403 på en namngiven bevakning.
    assert klient.get("/bevakning/api/rapport?period=30_dagar", headers=som(BERTIL)).json()["totalt"]["agera"] == 1
    assert klient.get("/bevakning/api/rapport", headers=som("caesar@exempelby.se")).json()["profiler"] == []
    assert klient.get(f"/bevakning/api/rapport?profil={med_beslut['id']}",
                      headers=som("caesar@exempelby.se")).status_code == 403
    csv = klient.get("/bevakning/api/rapport?period=30_dagar&format=csv", headers=som(ANNA))
    assert csv.headers["content-type"].startswith("text/csv") and "Välfärdsteknik" in csv.text


def test_api_mejla_bara_till_den_som_fragar(klient, med_beslut, monkeypatch):
    skickat = []
    monkeypatch.setattr(router_mod.mail, "skicka", lambda till, amne, text, html=None: (skickat.append(till), (True, "ok"))[1])
    r = klient.post("/bevakning/api/rapport/mejla", json={"period": "30_dagar"}, headers=som(BERTIL))
    assert r.json()["ok"] and skickat == [BERTIL]


def test_sidan_har_ledningsrapporten(klient):
    t = klient.get("/bevakning", headers=som(ANNA)).text
    assert 'id="v-ledning"' in t and "visaLedning" in t and "#ledningsrapport" in t and "innerHTML" not in t
