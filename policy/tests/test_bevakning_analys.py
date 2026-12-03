"""Omvärldsbevakningens analys och beslut (Fas 3).

Låser det som gör cykeln till en cykel och besluten till något man kan stå för: perioderna
stängs en gång, analysen bygger bara på underlaget och säger till när den inte går att läsa,
beslutet fattas med originalkällan i underlaget, ett ändrat beslut skriver inte över det
gamla, "agera" kräver uppföljning och påminns om, och ingenting raderas.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import bevakning, bevakning_analys as an, bevakning_tjanst as tj, bevakning_verktyg as bv, funktioner, needs
from app.routers import bevakning as router_mod

ANNA = "anna@exempelby.se"
BERTIL = "bertil@exempelby.se"
IDAG = date.today()


@pytest.fixture(autouse=True)
def miljo(tmp_path, monkeypatch):
    for mod in (bevakning, funktioner):
        monkeypatch.setattr(mod.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "funktioner_path", "", raising=False)
    monkeypatch.setattr(needs.settings, "needs_path", "", raising=False)
    for mod in (tj, router_mod):
        monkeypatch.setattr(mod, "is_admin", lambda e: False)
    tj._anrop.clear()
    return tmp_path


def profil(**over) -> dict:
    u = {"namn": "Välfärdsteknik", "beskrivning": "verksamhetsutvecklare", "fragor": ["Vad gör andra kommuner?"],
         "kallval": [{"typ": "katalog", "id": "skr"}], "analys": {"mall": "trendsyntes", "cykel": "veckovis"}}
    u.update(over)
    return tj.hitta(tj.spara(u, ANNA)["id"])


def logga(pid: str, dag: date, poster: list[tuple[str, int]]):
    """Skriv en daglogg: (titel, relevans). Länken blir https://x/<titel>."""
    bevakning.spara_logg(pid, dag, {
        "troskel": 70,
        "poster": [{"kalla": "SKR", "titel": t, "lank": f"https://x/{t}", "publicerad": dag.isoformat(),
                    "text": f"Originaltext om {t}."} for t, _ in poster],
        "bedomda": [{"titel": t, "lank": f"https://x/{t}", "relevans": r, "varfor": f"Därför {t}"}
                    for t, r in poster]})


def analyssvar(*punkter, sammanfattning="Perioden i korthet."):
    return lambda *a: (json.dumps({"sammanfattning": sammanfattning, "saknas": "",
                                   "punkter": list(punkter)}), "stop")


# ---- Perioder ---------------------------------------------------------------------------

def test_veckocykeln_stangs_pa_mandag():
    cid, fran, till = an.period_for("veckovis", date(2026, 10, 5))           # måndag
    assert (cid, fran, till) == ("2026-W40", date(2026, 9, 28), date(2026, 10, 4))
    assert an.period_for("veckovis", date(2026, 10, 6)) is None


def test_manadscykeln_stangs_den_forsta():
    assert an.period_for("manadsvis", date(2026, 10, 1)) == ("2026-09", date(2026, 9, 1), date(2026, 9, 30))
    assert an.period_for("manadsvis", date(2026, 10, 2)) is None


def test_manuell_analys_skriver_aldrig_over_en_cykel():
    a = an.manuell_period("veckovis", datetime(2026, 9, 30, 10, 0, 0))[0]
    b = an.manuell_period("veckovis", datetime(2026, 9, 30, 10, 0, 1))[0]
    assert a != b and a.startswith("2026-09-30-manuell")


# ---- Analysen ---------------------------------------------------------------------------

def test_analysen_bygger_pa_underlaget_med_originalet():
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90), ("Brus", 40), ("Sensorer", 75)])
    bevakning.satt_aterkoppling(p["id"], "https://x/Brus", "Brus", 1)          # 👍 under tröskeln → med
    sett = {}

    def anropa(modell, system, anvandare, *a):
        sett.update(system=system, underlag=anvandare, modell=modell)
        return analyssvar({"rubrik": "Robotar breder ut sig", "text": "…", "kallor": [1, 99, "x"],
                           "forslag": "Pröva", "koppling": ""})()

    c = an.analysera(p, "2026-W40", IDAG - timedelta(days=6), IDAG, anropa=anropa)
    assert sett["modell"] == "formai-cloud"
    assert "Utdrag: Originaltext om Robotar." in sett["underlag"]
    assert {u["titel"] for u in c["underlag"]} == {"Robotar", "Brus", "Sensorer"}
    assert c["punkter"][0]["kallor"] == [1] and c["punkter"][0]["beslut"] is None
    assert c["underlag"][0]["text"].startswith("Originaltext")                 # originalet sparas


def test_tumme_ner_stryks_ur_underlaget():
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90), ("Fotboll", 80)])
    bevakning.satt_aterkoppling(p["id"], "https://x/Fotboll", "Fotboll", -1)
    assert [u["titel"] for u in an.underlag(p["id"], IDAG - timedelta(days=6), IDAG)] == ["Robotar"]


def test_tomt_underlag_anropar_ingen_modell():
    p = profil()
    c = an.analysera(p, "2026-W40", IDAG - timedelta(days=6), IDAG,
                     anropa=lambda *a: pytest.fail("ingen modell utan underlag"))
    assert c["punkter"] == [] and "Inga träffar" in c["sammanfattning"]


def test_olasligt_svar_larmar():
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90)])
    with pytest.raises(RuntimeError, match="gick inte att läsa"):
        an.analysera(p, "c1-test", IDAG - timedelta(days=6), IDAG, anropa=lambda *a: ("", "length"))


def test_tidigare_beslut_foljer_med_in_i_nasta_analys():
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90)])
    c = an.analysera(p, "2026-W39", IDAG - timedelta(days=6), IDAG,
                     anropa=analyssvar({"rubrik": "Robotar breder ut sig", "text": "…", "kallor": [1]}))
    an.spara_cykel(p["id"], c)
    an.satt_beslut(p["id"], "2026-W39", "p1", "bevaka", ANNA, motivering="Vänta på utvärderingen")
    sett = {}
    an.analysera(p, "2026-W40", IDAG - timedelta(days=6), IDAG,
                 anropa=lambda m, system, *a: (sett.update(s=system) or analyssvar()()))
    assert 'TIDIGARE BESLUT' in sett["s"] and '"Robotar breder ut sig" → BEVAKA VIDARE' in sett["s"]


# ---- Beslut --------------------------------------------------------------------------------

@pytest.fixture()
def cykel_med_punkt():
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90)])
    c = an.analysera(p, "2026-W40", IDAG - timedelta(days=6), IDAG,
                     anropa=analyssvar({"rubrik": "Robotar breder ut sig", "text": "Flera kommuner…", "kallor": [1]}))
    an.spara_cykel(p["id"], c)
    return p


def test_agera_kraver_framtida_uppfoljning(cykel_med_punkt):
    pid = cykel_med_punkt["id"]
    with pytest.raises(ValueError, match="uppföljningsdatum"):
        an.satt_beslut(pid, "2026-W40", "p1", "agera", ANNA)
    with pytest.raises(ValueError, match="redan varit"):
        an.satt_beslut(pid, "2026-W40", "p1", "agera", ANNA, uppfoljning="2020-01-01")


def test_personuppgift_i_motiveringen_stoppas(cykel_med_punkt):
    with pytest.raises(ValueError, match="personuppgifter"):
        an.satt_beslut(cykel_med_punkt["id"], "2026-W40", "p1", "bevaka", ANNA, motivering="Ring 19800101-1234")


def test_ansvarig_bara_inom_staden(cykel_med_punkt):
    with pytest.raises(ValueError, match="giltig ansvarig"):
        an.satt_beslut(cykel_med_punkt["id"], "2026-W40", "p1", "bevaka", ANNA, ansvarig="x@gmail.com")


def test_andrat_beslut_sparar_historiken_och_agera_hamnar_i_behovsregistret(cykel_med_punkt):
    pid = cykel_med_punkt["id"]
    an.satt_beslut(pid, "2026-W40", "p1", "bevaka", ANNA, motivering="Först vänta")
    uppf = (IDAG + timedelta(days=30)).isoformat()
    p = an.satt_beslut(pid, "2026-W40", "p1", "agera", ANNA, motivering="Pilot i hemtjänsten",
                       uppfoljning=uppf, till_behov=True, omrade="Vård och omsorg")
    assert p["beslut"]["beslut"] == "agera" and [h["beslut"] for h in p["historik"]] == ["bevaka"]
    behov = needs.get(p["beslut"]["behov_id"])
    assert behov["titel"] == "Robotar breder ut sig" and behov["agare"] == ANNA
    assert "omvärldsbevakning" in behov["nyckelord"] and "Robotar" in behov["beskrivning"]
    # Ett nytt beslut skapar inte ett andra behov.
    p2 = an.satt_beslut(pid, "2026-W40", "p1", "agera", ANNA, uppfoljning=uppf, till_behov=True)
    assert p2["beslut"]["behov_id"] == p["beslut"]["behov_id"] and len(needs.list_needs()) == 1


def test_beslutslogg_och_csv(cykel_med_punkt):
    pid = cykel_med_punkt["id"]
    an.satt_beslut(pid, "2026-W40", "p1", "ingen", ANNA, motivering="Inte vårt område")
    logg = an.alla_beslut(pid)
    assert [(b["rubrik"], b["beslut"]) for b in logg] == [("Robotar breder ut sig", "ingen")]
    csv = an.beslutslogg_csv(pid)
    assert csv.startswith("﻿Beslutsdatum;") and "Inte vårt område" in csv


# ---- Morgonkörningen -------------------------------------------------------------------------

def test_cykeln_stangs_en_gang_och_mejlas_till_ratt_niva():
    p = profil(mottagare=[ANNA, BERTIL, "cecilia@exempelby.se"],
               mottagare_niva={BERTIL: "signaler", "cecilia@exempelby.se": "analys"})
    mandag = date(2026, 10, 5)
    logga(p["id"], date(2026, 10, 1), [("Robotar", 90)])
    skickat = []
    mejla = lambda till, amne, text, html=None: (skickat.append(till) or (True, "ok"))
    anropa = analyssvar({"rubrik": "Robotar", "text": "…", "kallor": [1]})
    r1 = an.kor_cykler([p], mandag, anropa=anropa, mejla=mejla)
    assert [x["cykel"] for x in r1] == ["2026-W40"] and r1[0]["underlag"] == 1
    assert sorted(skickat) == [ANNA, "cecilia@exempelby.se"]                 # inte Bertil (bara signaler)
    assert an.kor_cykler([p], mandag, anropa=lambda *a: pytest.fail("redan gjord"), mejla=mejla) == []
    assert an.kor_cykler([p], mandag + timedelta(days=1), anropa=anropa, mejla=mejla) == []   # tisdag


def test_dagliga_traffar_gar_inte_till_den_som_bara_vill_ha_analysen():
    p = bevakning.validera({"id": "t1", "namn": "T", "agare": ANNA, "mottagare": [ANNA, BERTIL],
                            "mottagare_niva": {BERTIL: "analys"}, "kallor": [{"url": "https://a.example/f"}],
                            "urval": {"prompt": "{idag}"}}, "t1.yaml")
    skickat = []
    bevakning.kor_profil(p, IDAG, hamta=lambda u: (200, "<rss><channel><item><title>K</title><link>https://x/1</link>"
                                                          f"<pubDate>{IDAG:%a, %d %b %Y} 08:00:00 GMT</pubDate></item></channel></rss>"),
                         anropa=lambda *a: ('[{"titel":"K","relevans":95,"lank":"https://x/1"}]', "stop"),
                         mejla=lambda till, *a, **k: (skickat.append(till) or (True, "ok")))
    assert skickat == [ANNA]


def test_profil_utan_analys_far_ingen_cykel():
    p = tj.hitta(tj.spara({"namn": "Utan", "fragor": ["a?"], "kallval": [{"typ": "katalog", "id": "skr"}]}, ANNA)["id"])
    assert an.kor_cykler([p], date(2026, 10, 5), anropa=lambda *a: pytest.fail("ingen analys")) == []


def test_uppfoljning_paminns_och_slutar_tjata(cykel_med_punkt):
    pid = cykel_med_punkt["id"]
    uppf = IDAG + timedelta(days=1)
    an.satt_beslut(pid, "2026-W40", "p1", "agera", ANNA, ansvarig=BERTIL, uppfoljning=uppf.isoformat())
    skickat = []
    mejla = lambda till, amne, text, html=None: (skickat.append((till, amne)) or (True, "ok"))
    prof = [cykel_med_punkt]
    assert an.paminn_uppfoljningar(prof, IDAG, mejla=mejla) == []              # inte än
    an.paminn_uppfoljningar(prof, uppf, mejla=mejla)
    an.paminn_uppfoljningar(prof, uppf + timedelta(days=3), mejla=mejla)       # för tätt
    an.paminn_uppfoljningar(prof, uppf + timedelta(days=7), mejla=mejla)
    an.paminn_uppfoljningar(prof, uppf + timedelta(days=14), mejla=mejla)
    an.paminn_uppfoljningar(prof, uppf + timedelta(days=21), mejla=mejla)      # max tre
    assert [t for t, _ in skickat] == [BERTIL] * 3 and skickat[0][1].startswith("Följ upp:")
    an.markera_uppfoljd(pid, "2026-W40", "p1", ANNA, "Piloten startade")
    assert an.las_cykel(pid, "2026-W40")["punkter"][0]["beslut"]["uppfoljd"]["kommentar"] == "Piloten startade"


# ---- Profil och chatt tappar inte inställningarna -----------------------------------------------

def test_ogiltig_analysmall_stoppas():
    with pytest.raises(ValueError, match="analysmall"):
        tj.spara({"namn": "X", "fragor": ["a?"], "kallval": [{"typ": "katalog", "id": "skr"}],
                  "analys": {"mall": "horoskop"}}, ANNA)


def test_chatten_raderar_inte_analysinstallningarna():
    p = profil(mottagare=[ANNA, BERTIL], mottagare_niva={BERTIL: "analys"})
    res = bv.kor(ANNA, "andra_installning", {"bevakning": p["namn"], "kadens": "dagligen"})
    bv.bekrafta(ANNA, res["bekrafta"]["id"])
    efter = tj.hitta(p["id"])
    assert efter["analys"]["mall"] == "trendsyntes" and efter["mottagare_niva"] == {BERTIL: "analys"}


# ---- API ---------------------------------------------------------------------------------------

@pytest.fixture()
def klient() -> TestClient:
    app = FastAPI()
    app.include_router(router_mod.router)
    return TestClient(app)


def som(e):
    return {"X-Auth-Request-Email": e}


def test_api_beslut_bara_agaren(klient, cykel_med_punkt):
    pid = cykel_med_punkt["id"]
    bas = f"/bevakning/api/profiler/{pid}/cykler"
    assert klient.get(bas, headers=som(BERTIL)).status_code == 403
    assert [c["id"] for c in klient.get(bas, headers=som(ANNA)).json()["cykler"]] == ["2026-W40"]
    c = klient.get(f"{bas}/2026-W40", headers=som(ANNA)).json()
    assert c["mallnamn"] == "Trendsyntes" and c["underlag"][0]["text"].startswith("Originaltext")
    b = {"punkt": "p1", "beslut": "bevaka", "motivering": "Vänta"}
    assert klient.post(f"{bas}/2026-W40/beslut", json=b, headers=som(BERTIL)).status_code == 403
    r = klient.post(f"{bas}/2026-W40/beslut", json=b, headers=som(ANNA))
    assert r.status_code == 200 and r.json()["beslut"]["beslut"] == "bevaka"
    fel = klient.post(f"{bas}/2026-W40/beslut", json={"punkt": "p1", "beslut": "agera"}, headers=som(ANNA))
    assert fel.status_code == 422 and "uppföljningsdatum" in fel.json()["detail"]
    csv = klient.get(f"/bevakning/api/profiler/{pid}/beslutslogg?format=csv", headers=som(ANNA))
    assert csv.headers["content-type"].startswith("text/csv") and "Vänta" in csv.text


def test_api_analys_nu_kraver_analysmall(klient):
    pid = tj.spara({"namn": "Utan", "fragor": ["a?"], "kallval": [{"typ": "katalog", "id": "skr"}]}, ANNA)["id"]
    r = klient.post(f"/bevakning/api/profiler/{pid}/cykler", headers=som(ANNA))
    assert r.status_code == 422 and "analysmall" in r.json()["detail"]


def test_sidan_har_beslutsvyn_och_ingen_innerhtml(klient):
    r = klient.get("/bevakning", headers=som(ANNA))
    assert "Originalkällor" in r.text and "Beslutslogg" in r.text and "innerHTML" not in r.text


@pytest.mark.parametrize("mall, maste_innehalla", [("framsyn", "Drivkraft:"), ("aktorer", "aldrig enskilda privatpersoner")])
def test_framsyn_och_aktorsanalys(mall, maste_innehalla):
    """Mallarna från jämförelsen med Epigram (aktörsanalys) och GR:s framsynsarbete."""
    p = profil(analys={"mall": mall, "cykel": "manadsvis"})
    assert p["analys"]["mall"] == mall
    logga(p["id"], IDAG, [("Robotar", 90)])
    sett = {}

    def anropa(modell, system, *a):
        sett["system"] = system
        return analyssvar({"rubrik": "Scenario: robotar överallt", "text": "…", "kallor": [1]})()

    c = an.analysera(p, "2026-09", IDAG - timedelta(days=29), IDAG, anropa=anropa)
    assert maste_innehalla in sett["system"] and c["punkter"][0]["kallor"] == [1]


# ---- Medägare (team) ------------------------------------------------------------------------

CAESAR = "caesar@exempelby.se"


def test_medagare_ser_andrar_och_beslutar_men_tar_inte_bort():
    p = profil(medagare=[BERTIL, ANNA, "BERTIL@exempelby.se"])
    assert p["medagare"] == [BERTIL]                                  # ägaren och dubbletter rensas
    assert tj.krav_lasratt(p["id"], BERTIL)["id"] == p["id"]
    assert [x["roll"] for x in tj.mina(BERTIL)] == ["medagare"]
    assert [x["roll"] for x in tj.mina(ANNA)] == ["agare"]
    with pytest.raises(tj.Nekad):
        tj.krav_lasratt(p["id"], CAESAR)
    # Bertil ändrar — men kan inte ta bort sig själv ur listan eller lägga till någon.
    u = bv._utkast(tj.sammanfattning(p, {})) | {"namn": "Nytt namn", "medagare": [CAESAR]}
    sparad = tj.spara(u, BERTIL, p["id"])
    assert sparad["namn"] == "Nytt namn" and sparad["medagare"] == [BERTIL] and sparad["agare"] == ANNA
    with pytest.raises(tj.Nekad, match="Bara ägaren"):
        tj.ta_bort(p["id"], BERTIL)
    tj.ta_bort(p["id"], ANNA)


def test_medagare_bara_inom_staden():
    with pytest.raises(ValueError, match="medägare"):
        profil(medagare=["nagon@gmail.com"])


def test_chatten_raderar_inte_medagarna():
    p = profil(medagare=[BERTIL])
    assert bv._utkast(tj.sammanfattning(p, {}))["medagare"] == [BERTIL]


def test_api_medagare_far_besluta(klient, cykel_med_punkt):
    pid = cykel_med_punkt["id"]
    u = bv._utkast(tj.sammanfattning(tj.hitta(pid), {})) | {"medagare": [BERTIL]}
    tj.spara(u, ANNA, pid)
    r = klient.post(f"/bevakning/api/profiler/{pid}/cykler/2026-W40/beslut",
                    json={"punkt": "p1", "beslut": "bevaka"}, headers=som(BERTIL))
    assert r.status_code == 200 and r.json()["beslut"]["beslutad_av"] == BERTIL
    assert klient.delete(f"/bevakning/api/profiler/{pid}", headers=som(BERTIL)).status_code == 403


# ---- Fråga bevakningen --------------------------------------------------------------------------

from app import bevakning_fraga as bf  # noqa: E402


def test_sokord_stammar_och_korta_ord():
    assert bf.ord_i("Vad gör andra kommuner med AI och robotarna?") == ["kommu", "ai", "robot"]
    rad = {"titel": "Larsson om nyheter", "text": "", "varfor": "", "kalla": ""}
    assert bf._poang(rad, ["rss"]) == 0                            # ordgräns: "rss" bor i Larsson
    assert bf._poang({"titel": "AI-strategi", "text": "", "varfor": "", "kalla": ""}, ["ai"]) > 0
    assert bf._poang({"titel": "Aimed at", "text": "", "varfor": "", "kalla": ""}, ["ai"]) == 0


def test_fraga_hittar_aven_dolda_och_hanvisar_till_kallan():
    p = profil()
    logga(p["id"], IDAG, [("Robotar i hemtjänsten", 90), ("Robotisering i skolan", 40), ("Fotboll", 80)])
    sett = {}

    def anropa(modell, system, anv, *a):
        sett.update(modell=modell, anv=anv)
        return json.dumps({"svar": "Två kommuner testar robotar [1].", "kallor": [1, 2, 99], "saknas": ""}), "stop"

    r = bf.fraga([p["id"]], "Vad händer med robotar?", anropa=anropa)
    assert sett["modell"] == "formai-cloud"
    assert "Fotboll" not in sett["anv"] and "Robotisering i skolan" in sett["anv"]   # även under tröskeln
    assert r["underlag"] == 2 and [k["n"] for k in r["kallor"]] == [1, 2]
    assert r["kallor"][0]["lank"].startswith("https://x/")


def test_fraga_utan_ordtraff_tar_de_senaste_traffarna():
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90), ("Brus", 40)])
    sett = {}
    bf.fraga([p["id"]], "Vad har hänt senaste veckan?",
             anropa=lambda m, s, anv, *a: (sett.update(anv=anv), (json.dumps({"svar": "Lite.", "kallor": []}), "stop"))[1])
    assert "Robotar" in sett["anv"] and "Brus" not in sett["anv"]


def test_fraga_tom_bevakning_och_personuppgifter():
    p = profil()
    r = bf.fraga([p["id"]], "Vad händer?", anropa=lambda *a: pytest.fail("ingen modell utan underlag"))
    assert "inte samlat in" in r["svar"]
    with pytest.raises(ValueError, match="personuppgifter"):
        bf.fraga([p["id"]], "Vad vet vi om 19800101-1234?")


def test_fraga_olasligt_svar_larmar():
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90)])
    with pytest.raises(RuntimeError, match="gick inte att läsa"):
        bf.fraga([p["id"]], "robotar", anropa=lambda *a: ("", "length"))


def test_api_fraga_bara_egna_bevakningar(klient, monkeypatch):
    p = profil()
    logga(p["id"], IDAG, [("Robotar", 90)])
    monkeypatch.setattr(bevakning, "anropa_gateway",
                        lambda *a: (json.dumps({"svar": "Robotar [1].", "kallor": [1]}), "stop"))
    assert klient.post("/bevakning/api/fraga", json={"fraga": "robotar", "profil": p["id"]},
                       headers=som(BERTIL)).status_code == 403
    r = klient.post("/bevakning/api/fraga", json={"fraga": "robotar"}, headers=som(ANNA))
    assert r.status_code == 200 and r.json()["kallor"][0]["titel"] == "Robotar"
    assert klient.post("/bevakning/api/fraga", json={"fraga": "robotar"}, headers=som(BERTIL)).json()["svar"].startswith("Bevakningen har inte")


def test_sidan_har_fragavyn_och_medagare(klient):
    r = klient.get("/bevakning", headers=som(ANNA))
    assert 'id="v-fraga"' in r.text and 'id="f-med"' in r.text and "visaFraga" in r.text
