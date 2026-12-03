"""Tester för /moten — människo-ytan mot Lyssna (mötesboten).

Boten själv testas i `lyssna/tests/`. Här låses det som policy ansvarar för:
att sidan finns, att funktionsflaggan stänger den i endpointen (inte bara i
menyn), att beställaren kommer från SSO-identiteten och inte från klienten, och
att en nere-liggande bot ger ett begripligt besked i stället för ett anonymt 500.
"""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from app import funktioner, moten
from app.main import app

client = TestClient(app)

LANK = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc/0"
# Lyssna kräver numera medlemskap i Lyssna-gruppen. Admins är superset.
MEDLEM = {"X-Auth-Request-Email": "permanent.admin@exempelby.se"}
UTANFOR = {"X-Auth-Request-Email": "nagon.annan@exempelby.se"}


@pytest.fixture
def falsk_bot(monkeypatch):
    """Byt ut httpx.AsyncClient mot en som svarar som botcontainern."""
    sedd: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sedd["url"] = str(request.url)
        sedd["kropp"] = request.content and __import__("json").loads(request.content) or {}
        return httpx.Response(200, json={"id": "abc123", "status": "startar",
                                         "transkript": "", "fel": None})

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient

    class Patched(orig):  # type: ignore[misc,valid-type]
        def __init__(self, *a, **kw):
            kw["transport"] = transport
            super().__init__(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", Patched)
    return sedd


def test_sidan_svarar_och_forklarar_inslappet():
    r = client.get("/moten", headers=MEDLEM)
    assert r.status_code == 200
    assert "Lyssna" in r.text
    # Att någon måste släppa in boten är hela premissen — står det inte på sidan
    # kommer folk att tro att den är trasig när den står i lobbyn.
    assert "lobbyn" in r.text
    assert "raderas" in r.text          # ljudets livslängd ska framgå


def test_avstangd_funktion_stanger_endpointen_inte_bara_menyn(monkeypatch):
    monkeypatch.setattr(funktioner, "ar_pa", lambda fid: fid != "moten")
    assert client.get("/moten", headers=MEDLEM).status_code == 404
    r = client.post("/moten/starta", json={"lank": LANK}, headers=MEDLEM)
    assert r.status_code == 404


def test_bestallaren_kommer_fran_sso_inte_fran_klienten(falsk_bot):
    """Klienten får inte välja vem boten säger sig komma från — namnet i
    deltagarlistan ska gå att spåra till en riktig person."""
    r = client.post("/moten/starta", json={"lank": LANK, "sprak": "sv"},
                    headers={"X-Auth-Request-Email": "permanent.admin@exempelby.se"})
    assert r.status_code == 200, r.text
    assert falsk_bot["kropp"]["bestallare"] == "Permanent Admin"
    assert falsk_bot["kropp"]["lank"] == LANK
    assert falsk_bot["url"].endswith("/moten")


def test_bot_som_inte_svarar_ger_begripligt_besked(monkeypatch):
    async def dod(*a, **kw):
        raise moten.LyssnaNere("Mötesboten svarar inte: connection refused")

    monkeypatch.setattr(moten, "starta", dod)
    r = client.post("/moten/starta", json={"lank": LANK}, headers=MEDLEM)
    assert r.status_code == 502
    assert "svarar inte" in r.json()["detail"]


def test_stopp_fungerar_aven_nar_funktionen_stangts_av(monkeypatch):
    """Annars hade en avstängning lämnat boten kvar i ett pågående möte."""
    monkeypatch.setattr(funktioner, "ar_pa", lambda fid: fid != "moten")

    async def stoppad(sid):
        return {"id": sid, "status": "stoppar"}

    monkeypatch.setattr(moten, "stoppa", stoppad)
    assert client.post("/moten/abc123/stopp", headers=MEDLEM).status_code == 200


def test_stopp_kraver_lyssna_behorighet(monkeypatch):
    """Kodgenomgången 2026-11-21 (F-SAK-10): vem som helst kunde stoppa andras inspelning."""
    async def stoppad(sid):
        return {"id": sid, "status": "stoppar"}

    monkeypatch.setattr(moten, "stoppa", stoppad)
    assert client.post("/moten/abc123/stopp").status_code == 403
    assert client.post("/moten/abc123/stopp", headers=UTANFOR).status_code == 403


def test_funktionen_finns_i_katalogen():
    ids = [f["id"] for f in funktioner.FUNKTIONER]
    assert "moten" in ids


def test_lyssna_kraver_medlemskap_i_gruppen():
    """Att skicka in en bot i ett möte är inte som att sammanfatta en text: den
    sitter med bland människor och spelar in dem. Därför en avgränsad grupp —
    och grinden måste sitta i ENDPOINTEN. En dold meny är ingen behörighet."""
    assert client.get("/moten", headers=UTANFOR).status_code == 403
    r = client.post("/moten/starta", json={"lank": LANK}, headers=UTANFOR)
    assert r.status_code == 403
    assert "Lyssna-gruppen" in r.json()["detail"]


def test_transkriptet_ar_grindat_det_ar_motesinnehall():
    """Statussvaret innehåller transkriptet. Utan grind hade vem som helst med
    ett sessions-id kunnat läsa ett möte de inte var med på."""
    assert client.get("/moten/status/abc123", headers=UTANFOR).status_code == 403


def test_avstangd_funktion_ser_avstangd_ut_for_alla():
    """Funktionsflaggan går FÖRE gruppgrinden. Är funktionen av ska den se av ut
    (404) även för den som inte är med i gruppen — annars avslöjar 403:an att
    funktionen finns och att det bara är personen som saknas."""
    import app.funktioner as f
    orig = f.ar_pa
    try:
        f.ar_pa = lambda fid: fid != "moten"
        assert client.get("/moten", headers=UTANFOR).status_code == 404
    finally:
        f.ar_pa = orig


def test_gruppen_ar_stangd_nar_listan_ar_tom(monkeypatch):
    """En tom grupp släpper bara in admins. En ny installation ska inte råka stå
    öppen för hela organisationen bara för att ingen hunnit fylla i listan."""
    from app import lyssnagrupp

    monkeypatch.setattr(lyssnagrupp, "_seed", set)
    monkeypatch.setattr(lyssnagrupp, "_load", list)
    assert lyssnagrupp.far_anvanda_lyssna("okand@exempelby.se") is False
    assert lyssnagrupp.far_anvanda_lyssna("") is False


def test_bara_admins_far_se_och_andra_gruppen():
    """Listan är namngivna personer, inte menyval — den ska inte vara läsbar för
    alla inloggade så som /funktioner är."""
    assert client.get("/lyssnagrupp", headers=UTANFOR).status_code == 403
    assert client.post("/lyssnagrupp", json={"email": "x@exempelby.se"},
                       headers=UTANFOR).status_code == 403
    assert client.get("/lyssnagrupp", headers=MEDLEM).status_code == 200


def test_pagaende_mote_gar_att_hitta_efter_omladdning(falsk_bot, monkeypatch):
    """Regression: sid levde bara i den flik som startade mötet. Laddade man om
    sidan blev "Hämta hem den" död och boten gick inte att kalla hem alls — den
    satt kvar tills tystnadsvakten eller mötestaket löste ut."""
    async def lista():
        return {"moten": [{"id": "abc123", "status": "spelar_in",
                           "bestallare": "Alva Exempel1",
                           "mottagare": "permanent.admin@exempelby.se"}]}

    monkeypatch.setattr(moten, "lista", lista)
    r = client.get("/moten/aktivt", headers=MEDLEM)
    assert r.status_code == 200, r.text
    assert r.json()["aktivt"]["id"] == "abc123"
    assert r.json()["aktivt"]["ar_mitt"] is True


def test_aktivt_avslojar_aldrig_transkriptet():
    """Att hämta hem en bot någon annan skickat in ska gå — annars blockerar ett
    glömt möte alla, eftersom bara ett möte kan köras i taget. Att LÄSA mötet
    ska det inte."""
    import inspect

    from app.routers import pages

    kall = inspect.getsource(pages.moten_aktivt)
    assert "transkript" not in kall.split('"""')[2], "aktivt får inte returnera text"


def test_annans_mote_gar_att_stoppa_men_inte_lasa(falsk_bot, monkeypatch):
    """Gruppmedlemskap räcker för att stoppa, inte för att läsa någon annans
    mötesinnehåll. OBS: admins ÄR undantagna (superset) — därför en vanlig
    gruppmedlem här. Testet fångade själv att MEDLEM i den här filen är admin."""
    from app.routers import pages

    monkeypatch.setattr(pages, "far_anvanda_moteverktyg", lambda e: True)
    vanlig = {"X-Auth-Request-Email": "vanlig.medlem@exempelby.se"}

    async def status(sid):
        return {"id": sid, "status": "spelar_in", "transkript": "hemligt fran nagon annans mote",
                "mottagare": "nagon.annan@exempelby.se", "fel": None}

    monkeypatch.setattr(moten, "status", status)
    r = client.get("/moten/status/abc123", headers=vanlig)
    assert r.status_code == 200
    d = r.json()
    assert d["transkript"] == "", "annans mötesinnehåll läckte"
    assert d["ej_mitt_mote"] is True
    assert "mottagare" not in d, "adressen ska aldrig ut i webbläsaren"


# --- Mina tidigare möten (2026-09-18) ----------------------------------------
#
# Bakgrunden: ett komplett transkript låg på servern i timmar utan att gå att nå i
# gränssnittet. Sidan visade bara PÅGÅENDE möten, och texten fanns därefter bara i
# mejlet — som inte kom fram.

def _falsk_lista(monkeypatch, moten_lista):
    async def lista():
        return {"moten": moten_lista}
    monkeypatch.setattr(moten, "lista", lista)


MITT = {"id": "m1", "skapad": "2026-09-18 07:01:56", "andrad": "2026-09-18 08:08:31",
        "status": "klar", "transkript": "det här sades på mötet",
        "mottagare": "permanent.admin@exempelby.se", "mejlat": True,
        "slutorsak": "boten_ar_inte_kvar", "fel": None}
ANNANS = {"id": "m2", "skapad": "2026-09-17 09:00:00", "andrad": "2026-09-17 10:00:00",
          "status": "klar", "transkript": "någon annans möte",
          "mottagare": "nagon.annan@exempelby.se", "mejlat": True,
          "slutorsak": None, "fel": None}


def test_mina_moten_listar_mina_avslutade(monkeypatch):
    _falsk_lista(monkeypatch, [MITT, ANNANS])
    r = client.get("/moten/mina", headers=MEDLEM)
    assert r.status_code == 200
    rader = r.json()["moten"]
    assert [m["id"] for m in rader] == ["m1"]
    assert rader[0]["tecken"] == len(MITT["transkript"])
    assert rader[0]["mejlat"] is True


def test_listan_bar_aldrig_med_sig_sjalva_texten(monkeypatch):
    """Listan säger OM det finns något att hämta. Innehållet hämtas per möte, av den
    endpoint som har ägarkontrollen."""
    _falsk_lista(monkeypatch, [MITT])
    kropp = client.get("/moten/mina", headers=MEDLEM).text
    assert "det här sades" not in kropp
    assert "mottagare" not in kropp        # adressen ska inte ut i webbläsaren


def test_ingen_ser_nagon_annans_moten(monkeypatch):
    _falsk_lista(monkeypatch, [MITT, ANNANS])
    # Utanför Lyssna-gruppen: ingen lista alls.
    assert client.get("/moten/mina", headers=UTANFOR).status_code == 403


def test_mina_moten_sager_till_nar_boten_ar_nere(monkeypatch):
    async def trasig():
        raise moten.LyssnaNere("Mötesboten svarar inte")
    monkeypatch.setattr(moten, "lista", trasig)
    r = client.get("/moten/mina", headers=MEDLEM)
    assert r.status_code == 502
    assert "svarar inte" in r.json()["detail"]
