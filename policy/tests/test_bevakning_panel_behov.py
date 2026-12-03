"""Granskningspanelen (hattar) och behov → utlysningar → projektidéer (2026-11-18).

Panelen: varje hatt får sin modell och läser originaltexten; reglerna kommentar/snitt/
majoritet gör det de säger; en hatt som faller räknas inte, och faller ALLA gäller urvalet.
Behoven: de blir frågorna i samma ordning, projektidéer går till BEHOVSÄGAREN (inte till
alla mottagare), dokumentet maskas innan modellen läser och personnummer stoppar.
Inget test går ut på nätet.
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from app import bevakning, bevakning_behov as bb, bevakning_panel as bp, bevakning_tjanst as tj, funktioner, needs

IDAG = date(2026, 11, 18)
ANNA = "anna@exempelby.se"
BERTIL = "bertil@exempelby.se"


@pytest.fixture(autouse=True)
def miljo(tmp_path, monkeypatch):
    for mod in (bevakning, funktioner):
        monkeypatch.setattr(mod.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "funktioner_path", "", raising=False)
    monkeypatch.setattr(needs.settings, "needs_path", "", raising=False)
    monkeypatch.setattr(tj, "is_admin", lambda e: False)
    tj._anrop.clear()
    return tmp_path


def rss(*poster):
    items = "".join(f"<item><title>{t}</title><link>{l}</link><pubDate>Tue, 17 Nov 2026 08:00:00 GMT</pubDate>"
                    f"<description>Originaltext om {t} som är lång nog.</description></item>" for t, l in poster)
    return f"<?xml version='1.0'?><rss><channel>{items}</channel></rss>"


def profil(**over):
    data = {"id": "pp", "namn": "Panelprov", "agare": ANNA, "mottagare": [ANNA],
            "fragor": ["Vad gör andra kommuner med AI?"],
            "kallor": [{"namn": "A", "url": "https://a.example/feed", "tak": 5}],
            "urval": {"troskel": 70, "sats": 10}}
    data.update(over)
    return bevakning.validera(data, "pp.yaml")


class Modell:
    """Svarar efter vilken prompt som kommer: urval, hatt, sammanfattning eller idé."""

    def __init__(self, urval, hattar=None, ideer=None, sammanf="Kort sammanfattning."):
        self.urval, self.hattar, self.ideer, self.sammanf = urval, hattar or {}, ideer, sammanf
        self.anrop = []

    def __call__(self, modell, system, anvandare, *a):
        self.anrop.append((modell, system, anvandare))
        if "granskningspanel" in system:
            namn = next(n for n in self.hattar if f"DIN ROLL: {n}." in system)
            v = self.hattar[namn]
            if isinstance(v, Exception):
                raise v
            return json.dumps(v), "stop"
        if "dagens sammanfattning" in system:
            return self.sammanf, "stop"
        if "projektidéer av utlysningar" in system:
            return json.dumps(self.ideer or []), "stop"
        return json.dumps(self.urval), "stop"


def kor(p, modell, **kw):
    mejl = []

    def mejla(till, amne, text, html=None):
        mejl.append({"till": till, "amne": amne, "text": text, "html": html})
        return True, "ok"

    def hamta(url):
        return 200, rss(("Robotar i hemtjänsten", "https://x/1"), ("Sensorer", "https://x/2"))

    rap = bevakning.kor_profil(p, IDAG, hamta=hamta, anropa=modell, mejla=mejla, **kw)
    return rap, mejl


URVAL = [{"titel": "Robotar i hemtjänsten", "relevans": 90, "fraga": 1, "varfor": "Konkret.", "lank": "https://x/1"},
         {"titel": "Sensorer", "relevans": 75, "fraga": 1, "varfor": "Kanske.", "lank": "https://x/2"}]


def panel(regel="kommentar", sammanfatta=True, hattar=("Skeptikern", "Nyttan")):
    modeller = ["formai-frontier", "formai-cloud", "formai-coder"]
    return {"hattar": [{"namn": n, "instruktion": f"Titta som {n}.", "modell": modeller[i]} for i, n in enumerate(hattar)],
            "regel": regel, "sammanfatta": sammanfatta}


# ---- Validering -------------------------------------------------------------------

def test_panel_valideras():
    fel = []
    g = bp.validera({"hattar": [{"namn": "A", "instruktion": "x", "modell": "formai-image"},
                                {"namn": "", "instruktion": "y"},
                                {"namn": "B", "instruktion": "z"}], "regel": "lottning"}, fel)
    assert g["hattar"] == [{"namn": "B", "instruktion": "z", "modell": "formai-cloud"}] and g["regel"] == "kommentar"
    assert any("formai-image" in f for f in fel) and any("namn och instruktion" in f for f in fel) and any("regel" in f for f in fel)
    assert bp.validera({}, []) == {} and bp.validera({"hattar": []}, []) == {}


def test_hattmallarna_anvander_tillatna_modeller():
    assert all(h["modell"] in bp.MODELLER for h in bp.HATTMALLAR)
    from app.classification import is_model_allowed
    assert all(is_model_allowed("öppen", m) for m in bp.MODELLER)


# ---- Panelen i körningen ------------------------------------------------------------

def test_kommentar_hattar_far_sina_modeller_och_originaltexten():
    m = Modell(URVAL, hattar={"Skeptikern": [{"n": 1, "relevans": 40, "kommentar": "Tunt."}, {"n": 2, "relevans": 80, "kommentar": "Bra."}],
                              "Nyttan": [{"n": 1, "relevans": 95, "kommentar": "Användbart."}, {"n": 2, "relevans": 60, "kommentar": "Oklart."}]})
    rap, mejl = kor(profil(granskning=panel()), m)
    hatt_anrop = [a for a in m.anrop if "granskningspanel" in a[1]]
    assert [a[0] for a in hatt_anrop] == ["formai-frontier", "formai-cloud"]
    assert "Originaltext om Robotar" in hatt_anrop[0][2]
    assert [o["relevans"] for o in rap["traffar"]] == [90, 75]          # kommentar: urvalet bestämmer
    assert rap["traffar"][0]["granskning"][0] == {"hatt": "Skeptikern", "modell": "formai-frontier", "relevans": 40, "kommentar": "Tunt."}
    (brev,) = mejl
    assert "Dagens sammanfattning" in brev["html"] and "Kort sammanfattning." in brev["text"]
    assert "Skeptikern" in brev["html"] and "Claude Opus" in brev["html"]
    logg = bevakning.las_traffar("pp", 3, IDAG)
    assert logg[0]["granskning"] and logg[0]["relevans_urval"] == 90


def test_snitt_kan_sanka_under_troskeln():
    m = Modell(URVAL, hattar={"Skeptikern": [{"n": 1, "relevans": 90}, {"n": 2, "relevans": 50}],
                              "Nyttan": [{"n": 1, "relevans": 90}, {"n": 2, "relevans": 50}]})
    rap, _ = kor(profil(granskning=panel("snitt", sammanfatta=False)), m)
    assert [o["titel"] for o in rap["traffar"]] == ["Robotar i hemtjänsten"]
    assert rap["panel"]["avvisade"] == 1
    # Den avvisade är dold i träfflistan, inte borta.
    rader = {r["titel"]: r for r in bevakning.las_traffar("pp", 3, IDAG)}
    assert rader["Sensorer"]["status"] == "dold" and rader["Sensorer"]["relevans"] == 58
    assert not any("dagens sammanfattning" in a[1] for a in m.anrop)


def test_majoritet_kraver_halften():
    m = Modell(URVAL, hattar={"Skeptikern": [{"n": 1, "relevans": 30}, {"n": 2, "relevans": 80}],
                              "Nyttan": [{"n": 1, "relevans": 20}, {"n": 2, "relevans": 40}],
                              "Juristen": [{"n": 1, "relevans": 90}, {"n": 2, "relevans": 85}]})
    rap, _ = kor(profil(granskning=panel("majoritet", hattar=("Skeptikern", "Nyttan", "Juristen"))), m)
    assert [o["titel"] for o in rap["traffar"]] == ["Sensorer"]
    rader = {r["titel"]: r for r in bevakning.las_traffar("pp", 3, IDAG)}
    assert rader["Robotar i hemtjänsten"]["status"] == "dold" and rader["Robotar i hemtjänsten"]["panel_avvisad"]


def test_en_hatt_som_faller_raknas_inte():
    m = Modell(URVAL, hattar={"Skeptikern": RuntimeError("timeout"),
                              "Nyttan": [{"n": 1, "relevans": 20}, {"n": 2, "relevans": 20}]})
    rap, mejl = kor(profil(granskning=panel("majoritet")), m)
    assert rap["traffar"] == [] and rap["panel"]["hattar_svar"] == 1
    assert any("Skeptikern" in f for f in rap["panel"]["fel"])


def test_faller_alla_hattar_galler_urvalet():
    m = Modell(URVAL, hattar={"Skeptikern": RuntimeError("x"), "Nyttan": RuntimeError("y")})
    rap, mejl = kor(profil(granskning=panel("majoritet")), m)
    assert [o["relevans"] for o in rap["traffar"]] == [90, 75]
    assert "Ingen hatt i panelen svarade" in mejl[0]["text"]
    assert "granskning" not in rap["traffar"][0]


def test_utan_panel_som_forut():
    m = Modell(URVAL)
    rap, _ = kor(profil(), m)
    assert len(m.anrop) == 1 and "panel" not in rap and rap["sammanfattning"] == ""


# ---- Behov → utlysningar → projektidéer ---------------------------------------------

BEHOV = [{"titel": "Färre fallolyckor", "beskrivning": "Hemtjänsten vill minska fall.", "agare": BERTIL},
         {"titel": "Digitala möten", "beskrivning": "", "agare": ""}]


def test_behoven_blir_fragorna_och_far_egen_prompt():
    p = profil(behov=BEHOV)
    assert p["fragor"] == ["Färre fallolyckor — Hemtjänsten vill minska fall.", "Digitala möten"]
    assert "SISTA ANSÖKNINGSDAG" in p["urval"]["prompt"] and "{idag}" in p["urval"]["prompt"]
    assert p["projektideer"] is True
    assert profil()["projektideer"] is False


def test_projektide_mejlas_till_behovsagaren():
    ideer = [{"n": 1, "passar": True, "titel": "Fallsensorer i hemtjänsten", "ide": "Pröva sensorer.",
              "varfor": "Utlysningen gäller välfärdsteknik.", "nasta_steg": "Kontakta Vinnova.", "sista_dag": "2027-01-12"},
             {"n": 2, "passar": False, "ide": "x"}]
    m = Modell(URVAL, ideer=ideer)
    rap, mejl = kor(profil(behov=BEHOV), m)
    idé_anrop = [a for a in m.anrop if "projektidéer av utlysningar" in a[1]]
    assert len(idé_anrop) == 1 and "Färre fallolyckor" in idé_anrop[0][2]
    assert BERTIL not in idé_anrop[0][2]                           # adresser går aldrig till modellen
    till = sorted(b["till"] for b in mejl)
    assert till == [ANNA, BERTIL]
    bertil = next(b for b in mejl if b["till"] == BERTIL)
    assert "Fallsensorer i hemtjänsten" in bertil["amne"] and "2027-01-12" in bertil["html"]
    anna = next(b for b in mejl if b["till"] == ANNA)
    assert "1 projektidéer" in anna["text"]
    sparade = bb.lista("pp", 30, IDAG)
    assert [i["titel"] for i in sparade] == ["Fallsensorer i hemtjänsten"] and sparade[0]["skickad_till"] == BERTIL


def test_provmejl_far_projektideerna_i_stallet_for_behovsagaren():
    m = Modell(URVAL, ideer=[{"n": 1, "titel": "Idé", "ide": "Gör så.", "varfor": "", "nasta_steg": ""}])
    rap, mejl = kor(profil(behov=BEHOV), m, testmottagare=ANNA, alla_poster=True)
    assert {b["till"] for b in mejl} == {ANNA} and len(mejl) == 2
    assert bb.lista("pp", 30, IDAG) == []


def test_torr_korning_visar_ideer_men_skickar_inget():
    m = Modell(URVAL, ideer=[{"n": 1, "titel": "Idé", "ide": "Gör så."}])
    rap, mejl = kor(profil(behov=BEHOV), m, torr=True)
    assert mejl == [] and rap["projektideer"][0]["behovsagare"] == BERTIL


def test_behov_i_sjalvbetjaningen():
    utkast = {"namn": "Utlysningar", "behov": BEHOV, "kallval": [{"typ": "katalog", "id": "vinnova-utlysningar"}],
              "granskning": panel()}
    sp = tj.spara(utkast, ANNA)
    p = tj.hitta(sp["id"])
    assert p["behov"][1]["agare"] == ANNA                         # tomt = ägaren
    assert p["kallor"][0]["typ"] == "vinnova" and p["kallor"][0]["tak"] == 40
    assert sp["granskning"]["hattar"][0]["namn"] == "Skeptikern"
    with pytest.raises(ValueError, match="behovsägare"):
        tj.bygg_profil({**utkast, "behov": [{"titel": "X", "agare": "x@gmail.com"}]}, ANNA, "u-x")


# ---- Vinnova --------------------------------------------------------------------------

def test_vinnova_bara_oppna_och_kommande():
    data = [{"Titel": "Stängd", "Stangningsdatum": "2026-01-01T14:00:00", "Oppningsdatum": "2025-10-01T00:00:00", "Publik": 1},
            {"Titel": "Öppen sedan länge", "Stangningsdatum": "2026-12-31T14:00:00", "Oppningsdatum": "2023-11-22T00:00:00",
             "Beskrivning": "<p>Om elektronik</p>", "LankLista": [], "Publik": 1},
            {"Titel": "Kommande", "Stangningsdatum": "2027-01-12T14:00:00", "Oppningsdatum": "2026-12-01T00:00:00",
             "LankLista": [{"URL": "https://ansok.vinnova.se/utlysning/abc"}], "Publik": 1}]
    poster, stangda = bevakning.parsa_vinnova(data, 40, IDAG)
    assert stangda == 1 and [p["titel"] for p in poster] == ["Kommande", "Öppen sedan länge"]
    assert poster[0]["lank"] == "https://ansok.vinnova.se/utlysning/abc" and "öppnar 2026-12-01" in poster[0]["text"]
    assert poster[1]["lank"].startswith("https://www.vinnova.se/sok-finansiering/?q=")
    assert "sista ansökningsdag 2026-12-31" in poster[1]["text"] and "<p>" not in poster[1]["text"]
    assert poster[1]["alder_dagar"] == 0                           # öppen = aktuell, inte fossil


def test_vinnova_kalla_hamtar_med_datum():
    sett = []
    k = {"namn": "Vinnova", "typ": "vinnova", "adress": bevakning.VINNOVA_API, "tak": 40}
    res = bevakning.hamta_kalla(k, IDAG, lambda u: (sett.append(u), (200, "[]"))[1], {})
    assert sett[0] == f"{bevakning.VINNOVA_API}/2026-07-21" and res["poster"] == []


# ---- Behov ur dokument ---------------------------------------------------------------

def _las(text):
    return lambda data, namn: {"text": text, "pages": 3}


def test_dokument_maskas_innan_modellen_laser():
    text = ("Verksamhetsplan 2027. Förvaltningschef Anna Svensson, anna.svensson@exempelby.se, 0123-45 67 89. "
            "Medarbetare ska arbeta förebyggande mot fall i hemtjänsten. " * 5)
    sett = []

    def anropa(modell, system, anvandare, *a):
        sett.append(anvandare)
        return json.dumps([{"titel": "Färre fall", "beskrivning": "Förebyggande arbete.", "avsnitt": "Mål 2"}]), "stop"
    r = bb.behov_ur_dokument(b"x", "vp.pdf", anropa=anropa, las=_las(text))
    assert r["behov"][0]["titel"] == "Färre fall" and r["maskerade"] >= 15
    assert "Anna Svensson" not in sett[0] and "@" not in sett[0] and "0123-45 67 89" not in sett[0]
    assert "[namn]" in sett[0] and "fall i hemtjänsten" in sett[0]


def test_personnummer_stoppar_dokumentet():
    with pytest.raises(ValueError, match="personnummer"):
        bb.behov_ur_dokument(b"x", "vp.pdf", anropa=lambda *a: pytest.fail("modellen"),
                             las=_las("Text om verksamheten. " * 20 + "19800101-1234"))


def test_tomt_dokument_ger_besked():
    with pytest.raises(ValueError, match="nästan ingen text"):
        bb.behov_ur_dokument(b"x", "bild.pdf", anropa=lambda *a: pytest.fail("modellen"), las=_las("kort"))


def test_api_behov_ur_dokument(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routers import bevakning as router_mod
    monkeypatch.setattr(router_mod, "is_admin", lambda e: False)
    monkeypatch.setattr(bb, "behov_ur_dokument", lambda data, namn: {"behov": [{"titel": namn}], "tecken": len(data)})
    app = FastAPI()
    app.include_router(router_mod.router)
    k = TestClient(app)
    r = k.post("/bevakning/api/behov-ur-dokument", files={"fil": ("vp.pdf", b"%PDF-1", "application/pdf")},
               headers={"X-Auth-Request-Email": ANNA})
    assert r.status_code == 200 and r.json()["behov"][0]["titel"] == "vp.pdf"
    assert k.post("/bevakning/api/behov-ur-dokument", files={"fil": ("vp.pdf", b"x")}).status_code == 401
    start = k.get("/bevakning/api/start", headers={"X-Auth-Request-Email": ANNA}).json()
    assert start["panel"]["modeller"]["formai-frontier"].startswith("Claude") and start["tak"]["hattar"] == 3
