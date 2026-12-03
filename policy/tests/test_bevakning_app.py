"""Bevakningen som data för appar (bevakning_app.py, /bevakning/api/app/...) + trender (B8).

Det som ska hålla:
- datan följer den som TITTAR: ägare och medägare ser, alla andra får 403 — även en admin
  (en app är inget förvaltningsverktyg),
- inga e-postadresser lämnar policy den här vägen (appen är öppen klass),
- tema = bevakningsfrågan som urvalet angav; en enfrågeprofil får tema 1 utan fältet,
- trenderna räknar bedömt och träffar per period, och en period utan körning saknas.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import bevakning, bevakning_analys as an, bevakning_app as ba, bevakning_tjanst as tj, funktioner, needs
from app.routers import bevakning as router_mod

ANNA = "anna@exempelby.se"
BERTIL = "bertil@exempelby.se"
CAESAR = "caesar@exempelby.se"
IDAG = date.today()


@pytest.fixture(autouse=True)
def miljo(tmp_path, monkeypatch):
    for mod in (bevakning, funktioner):
        monkeypatch.setattr(mod.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "funktioner_path", "", raising=False)
    monkeypatch.setattr(needs.settings, "needs_path", "", raising=False)
    for mod in (tj, router_mod):
        monkeypatch.setattr(mod, "is_admin", lambda e: e == CAESAR)
    tj._anrop.clear()
    return tmp_path


def profil(**over) -> dict:
    u = {"namn": "Välfärdsteknik", "fragor": ["Vad gör andra kommuner?", "Vad säger forskningen?"],
         "kallval": [{"typ": "katalog", "id": "skr"}], "medagare": [BERTIL],
         "mottagare": [ANNA, BERTIL]}
    u.update(over)
    return tj.hitta(tj.spara(u, ANNA)["id"])


def logga(pid: str, dag: date, poster: list[tuple[str, int, object]], kalla: str = "SKR"):
    """(titel, relevans, fraga) — fraga som modellen skrev den (int, sträng eller None)."""
    bevakning.spara_logg(pid, dag, {
        "troskel": 70,
        "poster": [{"kalla": kalla, "titel": t, "lank": f"https://x/{t}", "publicerad": dag.isoformat(),
                    "text": f"Originaltext om {t}. " * 80} for t, _, _ in poster]
                  + [{"kalla": kalla, "titel": "Ointressant", "lank": f"https://x/brus-{dag}", "text": ""}],
        "bedomda": [{"titel": t, "lank": f"https://x/{t}", "relevans": r, "varfor": f"Därför {t}",
                     **({"fraga": f} if f is not None else {})} for t, r, f in poster]})


@pytest.fixture()
def klient() -> TestClient:
    app = FastAPI()
    app.include_router(router_mod.router)
    return TestClient(app)


def som(e):
    return {"X-Auth-Request-Email": e}


# ---- Temat ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("v,ut", [(1, 1), ("2", 2), ("fråga 3", 3), (0, None), (None, None), ("x", None), (-1, None)])
def test_fraga_nr_tolkar_modellens_varianter(v, ut):
    assert bevakning.fraga_nr(v) == ut


def test_traffar_far_tema_och_kapad_text(klient):
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90, 1), ("Studie", 80, "2"), ("Okopplad", 75, None), ("Svag", 50, 1)])
    r = klient.get(f"/bevakning/api/app/{p['id']}/traffar?dagar=7", headers=som(ANNA)).json()
    rader = {x["titel"]: x for x in r["rader"]}
    assert set(rader) == {"Robotar", "Studie", "Okopplad"}          # dold och ej_relevant lämnas ute
    assert rader["Robotar"]["tema"] == 1 and rader["Studie"]["temanamn"] == "Vad säger forskningen?"
    assert rader["Okopplad"]["tema"] is None and rader["Okopplad"]["temanamn"] == ba.OVRIGT
    assert len(rader["Robotar"]["text"]) == ba.TEXT_TAK
    alla = klient.get(f"/bevakning/api/app/{p['id']}/traffar?dagar=7&alla=true", headers=som(ANNA)).json()
    assert {x["titel"] for x in alla["rader"]} == {"Robotar", "Studie", "Okopplad", "Svag"}


def test_enfrageprofil_far_tema_ett_utan_faltet(klient):
    p = profil(fragor=["Vilka event om AI?"])
    logga(p["id"], IDAG, [("Konferens", 90, None)])
    rad = klient.get(f"/bevakning/api/app/{p['id']}/traffar", headers=som(ANNA)).json()["rader"][0]
    assert rad["tema"] == 1 and rad["temanamn"] == "Vilka event om AI?"


# ---- Trender (B8) --------------------------------------------------------------------------------

def test_trender_per_dag_raknar_bedomt_traffar_och_teman(klient):
    p = profil()
    logga(p["id"], IDAG, [("A", 90, 1), ("B", 80, 2), ("C", 50, 1)])
    logga(p["id"], IDAG - timedelta(days=3), [("D", 95, 1)], kalla="Voister")
    r = klient.get(f"/bevakning/api/app/{p['id']}/trender?dagar=30&per=dag", headers=som(ANNA)).json()
    perioder = {s["period"]: s for s in r["perioder"]}
    # Dag -1 och -2 hade ingen körning: de saknas, de är inte noll.
    assert sorted(perioder) == sorted([IDAG.isoformat(), (IDAG - timedelta(days=3)).isoformat()])
    idag = perioder[IDAG.isoformat()]
    assert idag["bedomda"] == 4 and idag["traffar"] == 2 and idag["andel"] == 0.5   # 3 bedömda + 1 brus
    assert idag["per_tema"] == {"Vad gör andra kommuner?": 1, "Vad säger forskningen?": 1}
    assert idag["snittrelevans"] == 85.0
    assert r["teman"] == [{"tema": 1, "namn": "Vad gör andra kommuner?", "traffar": 2},
                          {"tema": 2, "namn": "Vad säger forskningen?", "traffar": 1}]
    assert r["kallor"][0] == {"kalla": "SKR", "traffar": 2} and r["totalt"] == {"bedomda": 6, "traffar": 3}


def test_trender_per_manad_och_vecka(klient):
    p = profil()
    logga(p["id"], IDAG, [("A", 90, 1)])
    m = klient.get(f"/bevakning/api/app/{p['id']}/trender", headers=som(ANNA)).json()
    assert m["per"] == "manad" and m["perioder"][0]["period"] == IDAG.isoformat()[:7]
    v = klient.get(f"/bevakning/api/app/{p['id']}/trender?per=vecka", headers=som(ANNA)).json()
    assert v["perioder"][0]["period"].startswith(f"{IDAG.isocalendar()[0]}-W")
    assert klient.get(f"/bevakning/api/app/{p['id']}/trender?per=ar", headers=som(ANNA)).status_code == 422


def test_ovrigt_syns_som_eget_tema_bara_nar_det_finns(klient):
    p = profil()
    logga(p["id"], IDAG, [("A", 90, 1)])
    assert [t["namn"] for t in klient.get(f"/bevakning/api/app/{p['id']}/trender",
                                          headers=som(ANNA)).json()["teman"]] == p["fragor"]
    logga(p["id"], IDAG - timedelta(days=1), [("B", 90, 7)])          # fråga 7 finns inte
    teman = klient.get(f"/bevakning/api/app/{p['id']}/trender", headers=som(ANNA)).json()["teman"]
    assert teman[-1] == {"tema": None, "namn": ba.OVRIGT, "traffar": 1}


# ---- Behörighet och adresser ---------------------------------------------------------------------

def test_lista_bara_egna_och_utan_adresser(klient):
    p = profil()
    profil(namn="Någon annans", medagare=[])          # Annas, men Bertil är inte medägare
    for vem, antal in ((ANNA, 2), (BERTIL, 1), (CAESAR, 0)):     # CAESAR är admin: ser ändå inget
        r = klient.get("/bevakning/api/app", headers=som(vem))
        assert r.status_code == 200 and len(r.json()["bevakningar"]) == antal
    text = klient.get("/bevakning/api/app", headers=som(ANNA)).text
    assert "@" not in text
    b = next(x for x in klient.get("/bevakning/api/app", headers=som(BERTIL)).json()["bevakningar"])
    assert b["id"] == p["id"] and b["roll"] == "medagare"


def test_andras_bevakning_ger_403_aven_for_admin(klient):
    p = profil()
    logga(p["id"], IDAG, [("A", 90, 1)])
    for vag in ("traffar", "trender", "analyser", "beslut"):
        assert klient.get(f"/bevakning/api/app/{p['id']}/{vag}", headers=som(CAESAR)).status_code == 403
        assert klient.get(f"/bevakning/api/app/{p['id']}/{vag}", headers=som(BERTIL)).status_code == 200
    assert klient.get("/bevakning/api/app/finns-inte/trender", headers=som(ANNA)).status_code == 404
    assert klient.get("/bevakning/api/app").status_code == 401


def test_analys_och_beslut_utan_adresser(klient):
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90, 1), ("Sensorer", 80, 2)])
    c = an.analysera(p, "2026-W40", IDAG - timedelta(days=6), IDAG, anropa=lambda *a: (json.dumps({
        "sammanfattning": "Kort.", "saknas": "",
        "punkter": [{"rubrik": "Robotar", "text": "…", "kallor": [1]}]}), "stop"))
    an.spara_cykel(p["id"], c)
    imorgon = (IDAG + timedelta(days=1)).isoformat()
    an.satt_beslut(p["id"], "2026-W40", "p1", "agera", ANNA, motivering="Pilot", ansvarig=BERTIL, uppfoljning=imorgon)
    an.markera_uppfoljd(p["id"], "2026-W40", "p1", BERTIL, "Klart")
    lst = klient.get(f"/bevakning/api/app/{p['id']}/analyser", headers=som(ANNA)).json()
    assert lst["analyser"][0]["id"] == "2026-W40" and lst["analyser"][0]["beslutade"] == 1
    en = klient.get(f"/bevakning/api/app/{p['id']}/analyser/2026-W40", headers=som(ANNA))
    assert en.status_code == 200 and "@" not in en.text
    assert en.json()["punkter"][0]["beslut"]["beslut"] == "agera"
    assert en.json()["punkter"][0]["beslut"]["har_ansvarig"] is True
    bes = klient.get(f"/bevakning/api/app/{p['id']}/beslut", headers=som(ANNA))
    assert "@" not in bes.text
    rad = bes.json()["beslut"][0]
    assert rad["beslut"] == "agera" and rad["rubrik"] == "Robotar" and rad["uppfoljd"]["kommentar"] == "Klart"
    assert klient.get(f"/bevakning/api/app/{p['id']}/analyser/2026-W41", headers=som(ANNA)).status_code == 404


def test_dagar_kapas_till_ett_ar(klient):
    p = profil()
    r = klient.get(f"/bevakning/api/app/{p['id']}/traffar?dagar=5000", headers=som(ANNA)).json()
    assert r["dagar"] == ba.MAX_DAGAR


def test_avstangd_funktion_ger_404(klient, monkeypatch):
    monkeypatch.setattr(funktioner, "ar_pa", lambda fid: False)
    from fastapi import HTTPException

    def nej(fid):
        raise HTTPException(status_code=404, detail="Av.")
    monkeypatch.setattr(funktioner, "krav_pa", nej)
    assert klient.get("/bevakning/api/app", headers=som(ANNA)).status_code == 404


# ---- Träfflistan som fil (/bevakning, format=csv) -----------------------------------------------

def test_traffar_csv_har_tema_status_och_oskadliga_celler(klient):
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90, 1), ("=HYPERLINK(1)", 80, "2"), ("Svag", 50, None)])
    r = klient.get(f"/bevakning/api/profiler/{p['id']}/traffar?format=csv&dagar=180", headers=som(ANNA))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert f'traffar-{p["id"]}.csv' in r.headers["content-disposition"]
    text = r.content.decode("utf-8")
    assert text.startswith("﻿")                       # svenskt Excel
    rader = [x.split(";") for x in text.lstrip("﻿").strip().splitlines()]
    assert rader[0][:4] == ["Datum", "Status", "Relevans", "Tema"]
    per_titel = {x[6]: x for x in rader[1:]}
    assert set(per_titel) == {"Robotar", "'=HYPERLINK(1)", "Svag"}   # brus (ej_relevant) lämnas ute
    assert per_titel["Robotar"][1] == "Träff" and per_titel["Robotar"][3] == "Vad gör andra kommuner?"
    assert per_titel["'=HYPERLINK(1)"][3] == "Vad säger forskningen?"
    assert per_titel["Svag"][1] == "Under tröskeln" and per_titel["Svag"][3] == ba.OVRIGT


def test_traffar_csv_kraver_lasratt(klient):
    p = profil(medagare=[])
    assert klient.get(f"/bevakning/api/profiler/{p['id']}/traffar?format=csv",
                      headers=som(BERTIL)).status_code in (403, 404)
