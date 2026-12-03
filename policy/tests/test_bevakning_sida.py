"""Självbetjäningen för omvärldsbevakningen (Fas 2): /bevakning och dess API.

Låser det som gör sidan säker att släppa till alla: bara öppen data (personuppgifter i
fritext stoppas, ämnesord gör det inte), modellen kan inte hitta på en källa, bara
ägaren ändrar sin bevakning, systemprofiler går inte att ändra här, och taken håller.
Inget test går ut på nätet eller anropar en modell.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import bevakning, bevakning_tjanst as tj, funktioner
from app.routers import bevakning as router_mod

ANNA = "anna@exempelby.se"
BERTIL = "bertil@exempelby.se"


def utkast(**over) -> dict:
    u = {"namn": "Välfärdsteknik", "beskrivning": "verksamhetsutvecklare inom äldreomsorgen",
         "fragor": ["Vad gör andra kommuner med välfärdsteknik?"],
         "kallval": [{"typ": "katalog", "id": "skr"}, {"typ": "nyheter", "sok": "välfärdsteknik kommun", "sprak": "sv"}],
         "kadens": "vardagar", "troskel": 70}
    u.update(over)
    return u


@pytest.fixture(autouse=True)
def miljo(tmp_path, monkeypatch):
    monkeypatch.setattr(bevakning.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "funktioner_path", "", raising=False)
    for mod in (tj, router_mod):
        monkeypatch.setattr(mod, "is_admin", lambda e: False)
    tj._anrop.clear()
    return tmp_path


@pytest.fixture()
def klient() -> TestClient:
    app = FastAPI()
    app.include_router(router_mod.router)
    return TestClient(app)


def som(epost: str) -> dict:
    return {"X-Auth-Request-Email": epost}


# ---- Öppen del ----------------------------------------------------------------

def test_personnummer_i_en_fraga_stoppas():
    with pytest.raises(ValueError, match="personuppgifter"):
        tj.bygg_profil(utkast(fragor=["Vad händer med 19800101-1234?"]), ANNA, "u-x-0001")


def test_e_post_i_beskrivningen_stoppas():
    with pytest.raises(ValueError, match="e-postadress"):
        tj.bygg_profil(utkast(beskrivning="åt kalle@exempel.se"), ANNA, "u-x-0001")


def test_amnesord_om_halsa_ar_oppen_data():
    """Att bevaka nyheter OM vård och hälsa är öppen data — det får inte stoppas."""
    p = tj.bygg_profil(utkast(fragor=["Hur används AI inom hälsa och sjukvård i kommunerna?"]), ANNA, "u-x-0001")
    assert p["klass"] == "oppen"


# ---- Källor: modellen får aldrig hitta på en adress --------------------------------

def test_kallval_blir_riktiga_adresser():
    p = tj.bygg_profil(utkast(kallval=[
        {"typ": "katalog", "id": "voister"},
        {"typ": "katalog", "id": "pahittad-kalla"},                 # finns inte i katalogen
        {"typ": "nyheter", "sok": "AI i skolan", "sprak": "en"},
        {"typ": "forskning", "sok": "AI in schools"},
        {"typ": "rss", "url": "https://ondskefull.example/feed"},   # okänd typ — ignoreras
    ]), ANNA, "u-x-0001")
    adresser = [k.get("url") or k.get("sok") for k in p["kallor"]]
    assert adresser[0] == "https://www.voister.se/rss"
    assert adresser[1].startswith("https://news.google.com/rss/search?q=AI+i+skolan+when%3A30d")
    assert "hl=en-GB" in adresser[1]
    assert p["kallor"][2] == {"namn": "Forskning: AI in schools", "typ": "openalex", "sok": "AI in schools", "tak": 10}
    assert len(p["kallor"]) == 3


def test_utan_kallor_eller_fragor_ger_begripligt_fel():
    with pytest.raises(ValueError) as e:
        tj.bygg_profil(utkast(fragor=[], kallval=[]), ANNA, "u-x-0001")
    assert "minst en bevakningsfråga" in str(e.value) and "minst en källa" in str(e.value)


def test_mottagare_bara_inom_staden():
    with pytest.raises(ValueError, match="tillåten mottagare"):
        tj.bygg_profil(utkast(mottagare=["extern@gmail.com"]), ANNA, "u-x-0001")
    p = tj.bygg_profil(utkast(), ANNA, "u-x-0001")
    assert p["mottagare"] == [ANNA]                                 # standard: ägaren själv


def test_forslag_valjer_bara_ur_katalogen():
    svar = json.dumps({"namn": "AI i skolan", "beskrivning": "rektor", "fragor": ["a", "b"],
                       "nyheter": [{"sok": "AI skola", "sprak": "sv"}],
                       "katalog": ["skr", "https://hittepa.example/rss", "finns-inte"],
                       "forskning": "AI education"})
    u = tj.forslag("Jag är rektor och vill följa AI i skolan", anropa=lambda *a: ("Här: " + svar, "stop"))
    assert u["kallval"] == [{"typ": "katalog", "id": "skr"},
                            {"typ": "nyheter", "sok": "AI skola", "sprak": "sv"},
                            {"typ": "forskning", "sok": "AI education"}]


def test_forslag_utan_json_ger_fel():
    with pytest.raises(RuntimeError):
        tj.forslag("Jag vill följa AI i skolan", anropa=lambda *a: ("Jag kan tyvärr inte", "stop"))


# ---- Egna profiler i motorn -------------------------------------------------------

def test_egen_profil_kors_av_motorn_med_mallprompt(miljo):
    sammanf = tj.spara(utkast(), ANNA)
    profiler, fel = bevakning.las_profiler()
    assert fel == []
    egen = next(p for p in profiler if p["id"] == sammanf["id"])
    assert egen["ursprung"] == "egen" and egen["agare"] == ANNA
    assert "{idag}" in egen["urval"]["prompt"]
    assert "1. Vad gör andra kommuner med välfärdsteknik?" in egen["urval"]["prompt"]
    assert any(p["id"] == "exempel_forskning" and p["ursprung"] == "system" for p in profiler)


def test_bara_agaren_andrar_och_tar_bort(klient):
    pid = klient.post("/bevakning/api/profiler", json={"utkast": utkast()}, headers=som(ANNA)).json()["id"]
    r = klient.put(f"/bevakning/api/profiler/{pid}", json={"utkast": utkast(namn="Kapad")}, headers=som(BERTIL))
    assert r.status_code == 403
    assert klient.delete(f"/bevakning/api/profiler/{pid}", headers=som(BERTIL)).status_code == 403
    assert klient.get(f"/bevakning/api/profiler/{pid}/traffar", headers=som(BERTIL)).status_code == 403
    r = klient.put(f"/bevakning/api/profiler/{pid}", json={"utkast": utkast(namn="Nytt namn")}, headers=som(ANNA))
    assert r.status_code == 200 and r.json()["namn"] == "Nytt namn"
    assert klient.delete(f"/bevakning/api/profiler/{pid}", headers=som(ANNA)).status_code == 200
    assert klient.get(f"/bevakning/api/profiler/{pid}/traffar", headers=som(ANNA)).status_code == 404


def test_borttagen_profil_arkiveras_inte_raderas(miljo):
    pid = tj.spara(utkast(), ANNA)["id"]
    tj.ta_bort(pid, ANNA)
    arkiv = list((miljo / "_bevakning" / "arkiv").iterdir())
    assert len(arkiv) == 1 and arkiv[0].name.startswith(pid)


def test_systemprofil_gar_inte_att_andra_har(klient, monkeypatch):
    monkeypatch.setattr(tj, "is_admin", lambda e: True)
    r = klient.put("/bevakning/api/profiler/exempel_forskning", json={"utkast": utkast()}, headers=som(ANNA))
    assert r.status_code == 403 and "repot" in r.json()["detail"]


def test_tak_pa_antal_bevakningar():
    for i in range(tj.TAK_PROFILER_PER_PERSON):
        tj.spara(utkast(namn=f"B{i}"), ANNA)
    with pytest.raises(tj.Nekad, match="redan"):
        tj.spara(utkast(namn="En för mycket"), ANNA)
    tj.spara(utkast(namn="Bertils första"), BERTIL)                # taket är per person


def test_tak_per_timme():
    for _ in range(tj.ANROPSTAK["snabbrapport"]):
        tj.krav_tak(ANNA, "snabbrapport")
    with pytest.raises(tj.Nekad, match="taket"):
        tj.krav_tak(ANNA, "snabbrapport")
    tj.krav_tak(BERTIL, "snabbrapport")


# ---- API-grindar ------------------------------------------------------------------

def test_utan_identitet_401(klient):
    assert klient.get("/bevakning/api/start").status_code == 401


def test_start_visar_bara_mina(klient):
    klient.post("/bevakning/api/profiler", json={"utkast": utkast()}, headers=som(ANNA))
    klient.post("/bevakning/api/profiler", json={"utkast": utkast(namn="Bertils")}, headers=som(BERTIL))
    j = klient.get("/bevakning/api/start", headers=som(ANNA)).json()
    assert [p["namn"] for p in j["profiler"]] == ["Välfärdsteknik"]
    assert j["epost"] == ANNA and any(k["id"] == "skr" for k in j["katalog"])


def test_avstangd_funktion_stoppar_sida_och_api(klient):
    funktioner.satt("bevakning", False)
    assert klient.get("/bevakning", headers=som(ANNA)).status_code == 404
    assert klient.get("/bevakning/api/start", headers=som(ANNA)).status_code == 404


def test_sidan_serveras_och_skriver_aldrig_innerhtml(klient):
    r = klient.get("/bevakning", headers=som(ANNA))
    assert r.status_code == 200 and "Omvärldsbevakning" in r.text and 'class="fnav"' in r.text
    # Rubriker och modellsvar är inte betrodda — sidan får bara använda textContent.
    assert "innerHTML" not in r.text


# ---- Provkörning, träffar och återkoppling -------------------------------------------------

RSS = ("<rss><channel>"
       "<item><title>Kommun inför AI-stöd i hemtjänsten</title><link>https://x.example/1</link>"
       "<pubDate>Mon, 28 Sep 2026 08:00:00 GMT</pubDate></item>"
       "<item><title>Fotbollsresultat</title><link>https://x.example/2</link>"
       "<pubDate>Mon, 28 Sep 2026 08:00:00 GMT</pubDate></item></channel></rss>")


def test_provkorning_skickar_och_sparar_inget(miljo):
    svar = json.dumps([{"titel": "Kommun inför AI-stöd i hemtjänsten", "relevans": 88, "lank": "https://x.example/1"}])
    r = tj.provkor(utkast(), ANNA, hamta=lambda u: (200, RSS), anropa=lambda *a: (svar, "stop"))
    assert r["troskel"] == 70 and r["bedomda"][0]["relevans"] == 88
    assert not (miljo / "_bevakning").exists()


def test_traffar_dolda_och_betyg(miljo):
    bevakning._skriv_json(str(miljo / "_bevakning" / "p1" / "logg" / "2026-09-29.json"), {
        "troskel": 70,
        "poster": [{"titel": "A", "lank": "https://x/a"}, {"titel": "B", "lank": "https://x/b"},
                   {"titel": "C", "lank": "https://x/c"}],
        "bedomda": [{"titel": "A", "lank": "https://x/a", "relevans": 85},
                    {"titel": "B", "lank": "https://x/b", "relevans": 50}]})
    bevakning.satt_aterkoppling("p1", "https://x/b", "B", 1)
    rader = bevakning.las_traffar("p1", 14, date(2026, 9, 30))
    status = {r["titel"]: (r["status"], r["betyg"]) for r in rader}
    assert status == {"A": ("traff", 0), "B": ("dold", 1), "C": ("ej_relevant", 0)}
    assert bevakning.las_traffar("p1", 0, date(2026, 9, 30)) == []           # utanför fönstret


def test_aterkoppling_blir_exempel_i_prompten(miljo):
    pid = tj.spara(utkast(), ANNA)["id"]
    bevakning.satt_aterkoppling(pid, "https://x/bra", "Robotar i äldreomsorgen", 1)
    bevakning.satt_aterkoppling(pid, "https://x/dalig", "Ny mobiltelefon lanserad", -1)
    sett = []

    def anropa(modell, system, *a):
        sett.append(system)
        return "[]", "stop"

    p = tj.hitta(pid)
    bevakning.kor_profil(p, date(2026, 9, 30), hamta=lambda u: (200, RSS), anropa=anropa, torr=True)
    assert "Sådant här var RELEVANT:\n- Robotar i äldreomsorgen" in sett[0]
    assert "INTE relevant:\n- Ny mobiltelefon lanserad" in sett[0]
    bevakning.satt_aterkoppling(pid, "https://x/bra", "", 0)                   # ångra
    assert "https://x/bra" not in bevakning.las_aterkoppling(pid)


def test_aterkoppling_via_api_kraver_agare(klient):
    pid = klient.post("/bevakning/api/profiler", json={"utkast": utkast()}, headers=som(ANNA)).json()["id"]
    b = {"lank": "https://x/1", "titel": "T", "betyg": 1}
    assert klient.post(f"/bevakning/api/profiler/{pid}/aterkoppling", json=b, headers=som(BERTIL)).status_code == 403
    assert klient.post(f"/bevakning/api/profiler/{pid}/aterkoppling", json=b, headers=som(ANNA)).status_code == 200


# ---- Snabbrapport -------------------------------------------------------------------

def test_snabbrapport_numrerar_kallor_och_rensar_ogiltiga():
    svar = json.dumps({"sammanfattning": "Kort.", "saknas": "Bara rubriker.",
                       "teman": [{"rubrik": "AI i hemtjänsten", "text": "En kommun…", "kallor": [1, 99, "x"]}]})
    r = tj.snabbrapport("AI i hemtjänsten", 30, hamta=lambda u: (200, RSS), anropa=lambda *a: (svar, "stop"))
    assert r["teman"][0]["kallor"] == [1]
    assert r["kallor"][0] == {"n": 1, "titel": "Kommun inför AI-stöd i hemtjänsten",
                              "lank": "https://x.example/1", "publicerad": "2026-09-28"}
    assert len(r["kallor"]) == 2                     # sv och en gav samma två poster → deduplicerat


def test_snabbrapport_stoppar_personuppgifter():
    with pytest.raises(ValueError, match="personuppgifter"):
        tj.snabbrapport("vad skrivs om 19800101-1234", 30, hamta=lambda u: (200, RSS), anropa=lambda *a: ("{}", "stop"))


def test_snabbrapport_utan_underlag_skriver_ingen_rapport():
    def anropa(modell, system, *a):
        if "lägesbild" in system:
            pytest.fail("ingen rapport utan underlag")
        return "topic", "stop"
    r = tj.snabbrapport("ämne", 7, hamta=lambda u: (200, "<rss><channel></channel></rss>"), anropa=anropa)
    assert r["teman"] == [] and "inga nyheter" in r["sammanfattning"].lower()


def test_snabbrapportens_engelska_sokning_ar_pa_engelska():
    """'AI i skolan' i en engelsk nyhetssökning gav vietnamesiska skolnyheter."""
    hamtade = []

    def anropa(modell, system, anvandare, *a):
        return ("AI in schools", "stop") if "engelska sökord" in system else ('{"sammanfattning":"x","teman":[]}', "stop")

    tj.snabbrapport("AI i skolan", 30, hamta=lambda u: (hamtade.append(u) or (200, RSS)), anropa=anropa)
    assert "q=AI+i+skolan" in hamtade[0] and "hl=sv" in hamtade[0]
    assert "q=AI+in+schools" in hamtade[1] and "hl=en-GB" in hamtade[1]
