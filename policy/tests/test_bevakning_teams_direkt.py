"""Teams i självbetjäningen, direktnotisen och förvaltningsvyn.

Det som MÅSTE hålla:
  * Servern postar bara till Microsofts Workflows-värdar — aldrig till en godtycklig adress.
  * Teams-adressen (en nyckel till kanalen) lämnar aldrig servern: inte till sidan, inte till chatten.
  * Den timvisa körningen skickar det brådskande EN gång, rör inte morgonens utskick, och
    morgonen återanvänder bedömningarna i stället för att fråga modellen igen.
  * En död källa syns för ägaren och larmar exakt en gång.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import bevakning, bevakning_analys as an, bevakning_kor, bevakning_tjanst as tj, bevakning_verktyg as bv, funktioner, needs
from app.routers import bevakning as router_mod

IDAG = date(2026, 10, 1)
ANNA, BERTIL = "anna@exempelby.se", "bertil@exempelby.se"
TEAMS = "https://prod-12.westeurope.logic.azure.com:443/workflows/abc/triggers/manual/paths/invoke?sig=HEMLIG123456"
PROMPT = "Bedöm. DAGENS DATUM: {idag}. Svara med JSON."


@pytest.fixture(autouse=True)
def miljo(tmp_path, monkeypatch):
    for mod in (bevakning, funktioner):
        monkeypatch.setattr(mod.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "funktioner_path", "", raising=False)
    monkeypatch.setattr(needs.settings, "needs_path", str(tmp_path / "needs.json"), raising=False)
    for mod in (tj, router_mod):
        monkeypatch.setattr(mod, "is_admin", lambda e: e == "admin@exempelby.se")
    tj._anrop.clear()
    return tmp_path


def rss(*poster):
    items = "".join(f"<item><title>{t}</title><link>{l}</link><pubDate>Wed, 30 Sep 2026 08:00:00 GMT</pubDate>"
                    "<description>En beskrivning som är lång nog att räknas.</description></item>" for t, l in poster)
    return f"<rss><channel>{items}</channel></rss>"


def motorprofil(**over):
    data = {"id": "test", "namn": "Test", "agare": ANNA, "format": "signal", "mottagare": [ANNA],
            "kallor": [{"namn": "A", "url": "https://a.example/feed", "tak": 5}],
            "urval": {"prompt": PROMPT, "troskel": 70, "sats": 10}, "direkt_troskel": 90}
    data.update(over)
    return bevakning.validera(data, "test.yaml")


def egen(**over):
    u = {"namn": "Välfärdsteknik", "fragor": ["Vad gör andra kommuner?"], "kallval": [{"typ": "katalog", "id": "skr"}]}
    u.update(over)
    return tj.hitta(tj.spara(u, ANNA)["id"])


# ---- Teams-adressen -----------------------------------------------------------------------

@pytest.mark.parametrize("url, ok", [
    (TEAMS, True),
    ("https://default123.environment.api.powerplatform.com/powerautomate/automations/direct/workflows/x", True),
    ("https://kommun.webhook.office.com/webhookb2/abc", True),
    ("http://prod-12.westeurope.logic.azure.com/workflows/x", False),           # inte https
    ("https://evil.example/workflows/x", False),
    ("https://logic.azure.com.evil.example/x", False),                          # värden slutar inte rätt
    ("https://user:pw@prod-12.westeurope.logic.azure.com/x", False),            # inloggning i adressen
    ("https://prod-12.westeurope.logic.azure.com:8443/x", False),               # annan port
    ("inte en adress", False),
])
def test_bara_microsofts_workflows_varder(url, ok):
    assert bevakning.teams_ok(url) is ok


def test_teams_adressen_sparas_behalls_och_kopplas_bort():
    p = egen(teams_webhook=TEAMS)
    assert p["teams_webhook"] == TEAMS
    s = tj.sammanfattning(p, {})
    assert s["teams"] == {"kopplad": True, "via": "profil", "slut": "…123456"}
    assert "HEMLIG" not in json.dumps(s)                                    # adressen lämnar aldrig servern
    # Ett utkast UTAN fältet (sidan, chatten) behåller adressen.
    u = bv._utkast(s) | {"namn": "Nytt namn"}
    assert "teams_webhook" not in u
    assert tj.hitta(tj.spara(u, ANNA, p["id"])["id"])["teams_webhook"] == TEAMS
    # "" kopplar bort.
    assert tj.hitta(tj.spara(u | {"teams_webhook": ""}, ANNA, p["id"])["id"])["teams_webhook"] == ""
    with pytest.raises(ValueError, match="Workflows-adress"):
        egen(teams_webhook="https://evil.example/hook")


def test_morgonens_traffar_postas_i_profilens_kanal():
    poster = []
    p = motorprofil(teams_webhook=TEAMS, direkt_troskel=0)
    rap = bevakning.kor_profil(p, IDAG, hamta=lambda u: (200, rss(("Robotar", "https://x/1"))),
                               anropa=lambda *a: (json.dumps([{"titel": "Robotar", "relevans": 85, "lank": "https://x/1"}]), "stop"),
                               mejla=lambda *a, **k: (True, "ok"), teams=lambda url, kort: (poster.append(url), (True, "ok"))[1])
    assert poster == [TEAMS] and any(d["till"] == "Teams" for d in rap["leveranser"])


def test_provmeddelande_ny_eller_sparad_adress():
    skickat = []
    skicka = lambda url, kort: (skickat.append((url, kort["attachments"][0]["content"]["body"][0]["text"])), (True, "ok"))[1]
    assert tj.teams_test(ANNA, url=TEAMS, skicka=skicka)["ok"]
    with pytest.raises(ValueError, match="ingen Workflows-adress"):
        tj.teams_test(ANNA, url="https://evil.example/x", skicka=skicka)
    p = egen(teams_webhook=TEAMS)
    tj.teams_test(ANNA, pid=p["id"], skicka=skicka)
    with pytest.raises(tj.Nekad):
        tj.teams_test(BERTIL, pid=p["id"], skicka=skicka)                    # inte hans bevakning
    assert [u for u, _ in skickat] == [TEAMS, TEAMS] and "kopplad hit" in skickat[0][1]


def test_analysen_postas_i_teams():
    p = egen(teams_webhook=TEAMS, analys={"mall": "trendsyntes", "cykel": "veckovis"})
    bevakning.spara_logg(p["id"], date(2026, 9, 30), {"troskel": 70, "poster": [{"titel": "Robotar", "lank": "https://x/1"}],
                                                      "bedomda": [{"titel": "Robotar", "lank": "https://x/1", "relevans": 90}]})
    kort = []
    an.kor_cykler([p], date(2026, 10, 5), mejla=lambda *a, **k: (True, "ok"),
                  anropa=lambda *a: (json.dumps({"sammanfattning": "Robotar.", "punkter": [{"rubrik": "R", "text": "", "kallor": [1]}]}), "stop"),
                  teams=lambda url, k: (kort.append((url, k)), (True, "ok"))[1])
    (url, k), = kort
    assert url == TEAMS and "#cykel=" in json.dumps(k)


# ---- Direktnotisen ----------------------------------------------------------------------------

def _kor_direkt(p, feed, svar, *, mejl=None, teams=None):
    mejl = [] if mejl is None else mejl
    anrop = []

    def anropa(*a):
        anrop.append(a[2])
        return json.dumps(svar), "stop"

    rap = bevakning.kor_direkt(p, IDAG, hamta=lambda u: (200, feed), anropa=anropa,
                               mejla=lambda till, amne, text, html=None: (mejl.append((till, amne, html)), (True, "ok"))[1],
                               teams=teams or (lambda url, kort: (True, "ok")))
    return rap, anrop, mejl


def test_direktnotis_skickar_det_bradskande_en_gang_och_morgonen_ateranvander():
    p = motorprofil(teams_webhook=TEAMS)
    feed = rss(("Robotar", "https://x/1"), ("Sensorer", "https://x/2"), ("Brus", "https://x/3"))
    svar = [{"titel": "Robotar", "relevans": 95, "lank": "https://x/1"}, {"titel": "Sensorer", "relevans": 75, "lank": "https://x/2"}]
    kort = []
    rap, anrop, mejl = _kor_direkt(p, feed, svar, teams=lambda url, k: (kort.append(k), (True, "ok"))[1])
    assert [o["titel"] for o in rap["bradskande"]] == ["Robotar"]
    (till, amne, html), = mejl
    assert till == ANNA and amne == "⚡ Test: Robotar" and "Brådskande" in html
    assert "⚡ Brådskande" in json.dumps(kort, ensure_ascii=False)
    # Timmen efter: inget nytt → ingen modell, inget mejl.
    rap2, anrop2, mejl2 = _kor_direkt(p, feed, svar)
    assert rap2["nya"] == 0 and anrop2 == [] and mejl2 == []
    # Morgonen: allt redan bedömt → ingen modell; det brådskande kommer med igen, märkt ⚡.
    morgon = []
    r = bevakning.kor_profil(p, IDAG, hamta=lambda u: (200, feed), anropa=lambda *a: pytest.fail("ska återanvända"),
                             mejla=lambda till, amne, text, html=None: (morgon.append(html), (True, "ok"))[1])
    assert r["fran_direkt"] == 3 and [o["titel"] for o in r["traffar"]] == ["Robotar", "Sensorer"]
    assert r["traffar"][0]["direkt"] is True and r["traffar"][1]["direkt"] is False
    assert "⚡ Robotar" in morgon[0] and "skickades redan som direktnotis" in morgon[0]
    assert bevakning.las_direkt("test")["bedomda"] == {}                     # förbrukat
    assert set(bevakning.las_sedda("test")) == {"https://x/1", "https://x/2", "https://x/3"}


def test_direktnotis_rors_inte_av_ett_olasligt_svar():
    p = motorprofil()
    rap = bevakning.kor_direkt(p, IDAG, hamta=lambda u: (200, rss(("Robotar", "https://x/1"))),
                               anropa=lambda *a: ("", "length"), mejla=lambda *a, **k: pytest.fail("inget mejl"))
    assert rap["fel"] and bevakning.las_direkt("test")["bedomda"] == {}
    # Morgonen bedömer då allt själv.
    anrop = []
    bevakning.kor_profil(p, IDAG, hamta=lambda u: (200, rss(("Robotar", "https://x/1"))),
                         anropa=lambda *a: (anrop.append(1), (json.dumps([]), "stop"))[1], mejla=lambda *a, **k: (True, "ok"))
    assert anrop == [1]


def test_utan_direktnotis_eller_pausad_kors_inget():
    assert bevakning.kor_direkt(motorprofil(direkt_troskel=0), IDAG) is None
    assert bevakning.kor_direkt(motorprofil(aktiv=False), IDAG) is None
    with pytest.raises(ValueError, match="direkt_troskel"):
        motorprofil(direkt_troskel=50)


def test_direktnotis_hoppar_over_en_sida_som_aldrig_lasts():
    """En ny sidkälla är en baslinje i morgonkörningen — dess gamla nyheter är inte 'brådskande'."""
    p = motorprofil(kallor=[{"namn": "DIGG", "typ": "sida", "url": "https://www.digg.se/nyheter", "monster": "/nyheter/", "tak": 5}])
    sida = '<main><a href="/nyheter/2026-09-29-ny">En helt ny nyhet från myndigheten</a></main>'
    rap = bevakning.kor_direkt(p, IDAG, hamta=lambda u: (200, sida), anropa=lambda *a: pytest.fail("baslinje"))
    assert rap["nya"] == 0


def test_cli_direkt(monkeypatch, capsys):
    monkeypatch.setattr(bevakning, "las_profiler", lambda: ([motorprofil()], []))
    monkeypatch.setattr(bevakning, "kor_direkt", lambda p, idag, **k: {"nya": 2, "bedomda": 2, "bradskande": [
        {"titel": "Robotar", "relevans": 96}], "leveranser": [{"till": ANNA, "ok": True}], "fel": []})
    assert bevakning_kor.main(["--direkt"]) == 0
    assert "⚡ 96%  Robotar" in capsys.readouterr().out


# ---- Källhälsa -------------------------------------------------------------------------------

def _journal(*doda_per_korning, pid="test"):
    for i, doda in enumerate(doda_per_korning):        # äldst först → journalfor lägger nyast överst
        bevakning.journalfor({"tid": f"2026-09-{20 + i:02d}T06:30:00", "profil": pid, "doda_kallor": list(doda)})


def test_kallhalsa_raknar_korningar_i_rad():
    _journal(["A"], [], ["A", "B"], ["A", "B"])
    assert bevakning.kallhalsa("test") == {"A": 2, "B": 2}
    _journal([])
    assert bevakning.kallhalsa("test") == {}


def test_kallhalsolarm_exakt_en_gang(monkeypatch):
    skickat = []
    monkeypatch.setattr(bevakning_kor.__dict__["bevakning"], "_korlogg", bevakning._korlogg)
    from app import mail
    monkeypatch.setattr(mail, "skicka", lambda till, amne, text, html=None: (skickat.append((till, amne)), (True, "ok"))[1])
    p = motorprofil(medagare=[BERTIL])
    _journal(["A"], ["A"])
    bevakning_kor._kallhalsolarm([p])
    assert skickat == []
    _journal(["A"])                                                         # tredje gången i rad
    bevakning_kor._kallhalsolarm([p])
    assert sorted(t for t, _ in skickat) == [ANNA, BERTIL] and "svarar inte" in skickat[0][1]
    _journal(["A"])                                                         # fjärde: inget nytt larm
    bevakning_kor._kallhalsolarm([p])
    assert len(skickat) == 2


def test_agaren_ser_doda_kallor_pa_kortet():
    p = egen()
    _journal(["SKR"], ["SKR"], pid=p["id"])
    (rad,) = tj.mina(ANNA)
    assert rad["doda_kallor"] == {"SKR": 2}


# ---- Förvaltningsvyn ----------------------------------------------------------------------------

@pytest.fixture()
def klient() -> TestClient:
    app = FastAPI()
    app.include_router(router_mod.router)
    return TestClient(app)


def som(e):
    return {"X-Auth-Request-Email": e}


def test_forvaltningen_bara_for_admin(klient):
    p = egen(teams_webhook=TEAMS, direkt_troskel=95, medagare=[BERTIL])
    _journal(["SKR"], pid=p["id"])
    assert klient.get("/bevakning/api/forvaltning", headers=som(ANNA)).status_code == 403
    d = klient.get("/bevakning/api/forvaltning", headers=som("admin@exempelby.se")).json()
    rad = next(r for r in d["profiler"] if r["id"] == p["id"])
    assert rad["teams"]["kopplad"] and rad["direkt_troskel"] == 95 and rad["doda_kallor"] == {"SKR": 1}
    assert rad["korningar_30"] == (1 if date.today() - date(2026, 9, 20) <= timedelta(days=30) else 0)
    assert d["totalt"]["med_teams"] >= 1 and d["totalt"]["personer"] >= 2
    assert "HEMLIG" not in json.dumps(d)


def test_pausa_och_aktivera(klient):
    p = egen()
    assert klient.post(f"/bevakning/api/profiler/{p['id']}/aktiv", json={"aktiv": False}, headers=som(BERTIL)).status_code == 403
    r = klient.post(f"/bevakning/api/profiler/{p['id']}/aktiv", json={"aktiv": False}, headers=som("admin@exempelby.se"))
    assert r.status_code == 200 and tj.hitta(p["id"])["aktiv"] is False
    assert tj.hitta(p["id"])["fragor"] == ["Vad gör andra kommuner?"]           # inget annat rört


def test_api_teams_test(klient, monkeypatch):
    monkeypatch.setattr(tj.bevakning, "skicka_teams", lambda url, kort: (True, "Teams HTTP 202"))
    monkeypatch.setattr(tj, "teams_test", lambda epost, url=None, pid=None, skicka=None: {"ok": True, "besked": url})
    r = klient.post("/bevakning/api/teams-test", json={"url": TEAMS}, headers=som(ANNA))
    assert r.status_code == 200 and r.json()["ok"]


def test_sidan_har_teams_direkt_och_forvaltning(klient):
    t = klient.get("/bevakning", headers=som(ANNA)).text
    for bit in ('id="f-teams"', 'id="f-direkt"', 'id="v-forvaltning"', "kallvarning", "teams-test", "innerHTML"):
        assert (bit in t) is (bit != "innerHTML"), bit
