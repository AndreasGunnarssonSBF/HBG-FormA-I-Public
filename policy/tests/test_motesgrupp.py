"""Mötesgruppen ("Meetings") — en avgränsad krets för mötesboten Lyssna.

**Ändrat 2026-11-02 (beslut):** Transkribering och Transkript ligger i en egen
funktionsgrupp och vaktas i test_funktionsgrupper.py. Här är de öppna (conftest öppnar
alla grupper utom Lyssna) — testerna nedan visar att mötesgruppen inte styr dem längre.

Beställarrapport 2026-09-09: *"Lyssna-gruppen fungerar inte, alla ser Lyssna fast det
är endast jag som är med i den gruppen."* Gruppen fungerade — men bara i endpointen.
Menyn frågade aldrig efter medlemskapet, så länken stod kvar för alla och gav 403
först vid klick. Filtreringen ligger nu i /funktioner, som BÅDA menyerna läser.

Testerna nedan vaktar tre saker:
  1. att icke-medlemmar inte ser posterna i menyn (kosmetik, men det var felet),
  2. att de inte heller kommer in via adressen (grinden, som ska hålla),
  3. att medlemmar och admins kommer in som förut.
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from app import funktioner, lyssnagrupp
from app.main import app
from app.routers import admin as admin_rutt

client = TestClient(app)

MEDLEM = "medlem@exempelby.se"
UTANFOR = "pilot@exempelby.se"
H_MEDLEM = {"X-Auth-Request-Email": MEDLEM}
H_UTANFOR = {"X-Auth-Request-Email": UTANFOR}

# Verktyget som gruppen grindar, och de två som styrs av en annan grupp.
SIDOR = [("/moten", "moten")]
OPPNA = [("/transkribering", "transkribering"), ("/transkript", "transkript")]


@pytest.fixture(autouse=True)
def _grupp(monkeypatch):
    """Bara MEDLEM är med. Ingen av testerna ska råka köra som admin (superset)."""
    monkeypatch.setattr(lyssnagrupp, "_seed", lambda: {MEDLEM})
    monkeypatch.setattr(lyssnagrupp, "_load", list)
    monkeypatch.setattr(lyssnagrupp.admins, "is_admin", lambda e: False)


def _flaggor(headers) -> dict[str, bool]:
    svar = client.get("/funktioner", headers=headers)
    assert svar.status_code == 200
    return {f["id"]: f["pa"] for f in svar.json()["funktioner"]}


def test_utanfor_gruppen_ser_inga_motesverktyg_i_menyn():
    """Det rapporterade felet: posterna stod kvar i menyn för alla."""
    flaggor = _flaggor(H_UTANFOR)
    for fid in lyssnagrupp.MOTESFUNKTIONER:
        assert flaggor[fid] is False, f"{fid} syns fortfarande för den som står utanför"
    # Övriga funktioner rörs inte — det är en filtrering, inte en avstängning.
    assert flaggor["bygg"] is True
    assert flaggor["mina-appar"] is True


def test_utanfor_gruppen_ser_transkriberingen_i_menyn():
    flaggor = _flaggor(H_UTANFOR)
    assert flaggor["transkribering"] is True and flaggor["transkript"] is True


def test_medlem_ser_alla_tre():
    flaggor = _flaggor(H_MEDLEM)
    for fid in lyssnagrupp.MOTESFUNKTIONER:
        assert flaggor[fid] is True


def test_admin_ser_alla_tre(monkeypatch):
    """Admins är superset — de ska aldrig behöva lägga till sig själva."""
    monkeypatch.setattr(lyssnagrupp.admins, "is_admin", lambda e: e == "chef@exempelby.se")
    flaggor = _flaggor({"X-Auth-Request-Email": "chef@exempelby.se"})
    for fid in lyssnagrupp.MOTESFUNKTIONER:
        assert flaggor[fid] is True


@pytest.mark.parametrize("vag,fid", SIDOR)
def test_sidan_ar_stangd_for_den_som_star_utanfor(vag, fid):
    """En dold meny är ingen behörighetskontroll — adressen är gissningsbar."""
    assert funktioner.ar_pa(fid) is True, "testet förutsätter att funktionen är påslagen"
    assert client.get(vag, headers=H_UTANFOR).status_code == 403


@pytest.mark.parametrize("vag,fid", SIDOR)
def test_sidan_ar_oppen_for_medlem(vag, fid):
    assert client.get(vag, headers=H_MEDLEM).status_code == 200


@pytest.mark.parametrize("vag,fid", OPPNA)
def test_transkriberingen_styrs_inte_av_motesgruppen(vag, fid):
    """Att stå utanför mötesgruppen ska inte stänga transkriberingen."""
    assert client.get(vag, headers=H_UTANFOR).status_code == 200


def test_uppladdningen_ar_oppen_for_alla():
    files = {"file": ("anteckning.txt", io.BytesIO(b"hej"), "text/plain")}
    assert client.post("/transcribe", files=files, headers=H_UTANFOR).status_code == 200


def test_motesanteckningarna_ar_oppna_for_alla(monkeypatch):
    from app import transkript

    async def _falsk(text, user):
        return "Beslut: något."
    monkeypatch.setattr(transkript, "summarize", _falsk)
    svar = client.post("/transkript/summarize", json={"text": "Vi beslutade något."},
                       headers=H_UTANFOR)
    assert svar.status_code == 200 and svar.json()["model"] == "lokal"


def test_avstangd_funktion_ser_avstangd_ut_for_alla(monkeypatch):
    """Ordningen: funktionsflaggan FÖRST. En avstängd funktion ska svara 404 även för
    en medlem — annars läcker 403:an att funktionen finns men är stängd för dig."""
    monkeypatch.setattr(funktioner, "ar_pa", lambda fid: fid != "transkribering")
    monkeypatch.setattr(funktioner, "krav_pa", admin_rutt.funktioner.krav_pa)
    svar = client.get("/transkribering", headers=H_MEDLEM)
    assert svar.status_code == 404


# ── Policy-sidornas EGEN meny ────────────────────────────────────────────────
# forma-ui:s banner filtreras via /funktioner. Policy-sidorna bygger sin navbar
# själva i welcome._nav_html() och läste bara de globala flaggorna — de tre
# länkarna stod alltså kvar för alla, trots att SPA:n dolde dem. Halva lösningen
# är vad som fick gruppen att se trasig ut från början; det här testet vaktar
# andra halvan.

# Policy-menyn (_NAV_LANKAR i welcome.py) listar bara Transkribering av mötes-
# verktygen — Transkript och Lyssna nås via forma-ui:s meny. Mötesgruppen styr inte
# Transkribering, så den ska synas här när dess egen grupp är öppen.
MOTESNAMN = ("Transkribering",)


def test_policymenyn_visar_transkribering_for_alla():
    html = client.get("/welcome", headers=H_UTANFOR).text
    nav = html.split('class="fnav"', 1)[1].split("</div></div>", 1)[0]
    for namn in MOTESNAMN:
        assert namn in nav, f"{namn} saknas i policy-menyn för den som står utanför"
    assert "Bygg" in nav and "Hjälp" in nav


def test_policymenyn_visar_motesverktygen_for_medlem():
    html = client.get("/welcome", headers=H_MEDLEM).text
    nav = html.split('class="fnav"', 1)[1].split("</div></div>", 1)[0]
    for namn in MOTESNAMN:
        assert namn in nav, f"{namn} saknas i policy-menyn för en medlem"


def test_sidorna_far_designtokens_exakt_en_gang():
    """Tokenblocket injiceras i with_nav. Vakten mot dubbelinjicering letade förut
    efter ett variabelNAMN som sidorna själva använder — och hoppade då tyst över
    fyra sidor, som stod helt utan palett."""
    from app.tokens import MARKOR
    for vag in ("/welcome", "/help", "/bild", "/chatt", "/intranet", "/sharepoint"):
        html = client.get(vag, headers=H_MEDLEM).text
        assert html.count(MARKOR) == 1, f"{vag} har {html.count(MARKOR)} tokenblock"
        assert "Roboto:wght" in html, f"{vag} saknar typsnittslänken"
