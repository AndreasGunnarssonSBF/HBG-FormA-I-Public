"""Larm när en app motsäger sin egen klassning.

Inriktningen 2026-09-10: *"använd öppna lanen så mycket som möjligt, och stäng om vi ser
att appen gör något konstigt."* Verktyget för att stänga fanns (`/archive`) — det som
saknades var att någon **ser** det.

Signalen är avsiktligt smal: appen är klassad `öppen`/`intern` (= inga personuppgifter)
men skickar personuppgifter mot molnet. Testerna nedan låser de fyra sätt ett sådant larm
blir värdelöst: det tjuter på rätt appar men inte fel, det lagrar inte det det larmar om,
det räknar rätt, och det stänger inte ner något av sig självt utan att någon bett om det.
"""
from __future__ import annotations

import json
import os

import pytest

from app import larm


@pytest.fixture()
def katalog(tmp_path):
    return str(tmp_path)


def test_klassen_avgor_om_pii_ar_ovantat():
    # öppen/intern LOVAR inga personuppgifter → PII där är en motsägelse.
    assert larm.klass_lovar_inga_personuppgifter("öppen")
    assert larm.klass_lovar_inga_personuppgifter("intern")
    # Är appen redan klassad för persondata är PII förväntat och inget att larma om.
    assert not larm.klass_lovar_inga_personuppgifter("personuppgift")
    assert not larm.klass_lovar_inga_personuppgifter("känslig")
    assert not larm.klass_lovar_inga_personuppgifter(None)


def test_registrerar_traff_och_rakna_upp(katalog):
    p1 = larm.registrera(katalog, "app1", "öppen", {"EMAIL_ADDRESS": 2})
    assert p1["traffar"] == 1 and p1["typer"] == {"EMAIL_ADDRESS": 2}
    p2 = larm.registrera(katalog, "app1", "öppen", {"EMAIL_ADDRESS": 1, "SE_PERSONNUMMER": 1})
    assert p2["traffar"] == 2
    assert p2["typer"] == {"EMAIL_ADDRESS": 3, "SE_PERSONNUMMER": 1}


def test_lagrar_ALDRIG_varden_bara_typer(katalog):
    """Ett larm om personuppgifter får inte självt bli ett register över
    personuppgifter. Det här testet finns för att den gränsen ska vara svår att råka
    flytta."""
    larm.registrera(katalog, "app1", "öppen", {"SE_PERSONNUMMER": 1})
    with open(os.path.join(katalog, "_pii_larm.json"), encoding="utf-8") as fh:
        pa_disk = fh.read()
    assert "SE_PERSONNUMMER" in pa_disk
    for lackande in ("850101", "@", "070-", "0701"):
        assert lackande not in pa_disk, f"{lackande!r} hamnade i larmfilen"
    post = json.loads(pa_disk)["app1"]
    assert set(post) <= {"traffar", "typer", "forsta", "senaste", "dataklass", "bor_arkiveras"}


def test_troskeln_styr_atgarden_inte_larmet(katalog, monkeypatch):
    """Ett enstaka klipp-och-klistra ska LARMA men inte slacka appen."""
    monkeypatch.setattr(larm, "TROSKEL", 3)
    for i in range(1, 3):
        post = larm.registrera(katalog, "app1", "öppen", {"EMAIL_ADDRESS": 1})
        assert post["bor_arkiveras"] is False, f"traff {i} foreslog redan atgard"
    post = larm.registrera(katalog, "app1", "öppen", {"EMAIL_ADDRESS": 1})
    assert post["bor_arkiveras"] is True


def test_tomt_fynd_registreras_inte(katalog):
    assert larm.registrera(katalog, "app1", "öppen", {}) == {}
    assert larm.flaggade(katalog) == []


def test_auto_arkivering_ar_AVSTANGD_som_standard():
    """En falsk positiv skulle slacka en app en larare star och anvander. Automatiken
    ska darfor vara ett medvetet val, inte ett standardlage."""
    assert larm.AUTO_ARKIVERA is False


def test_flaggade_listar_nyast_forst(katalog):
    larm.registrera(katalog, "gammal", "öppen", {"EMAIL_ADDRESS": 1})
    larm.registrera(katalog, "ny", "intern", {"IBAN_CODE": 1})
    lista = larm.flaggade(katalog)
    assert [p["project_id"] for p in lista][0] == "ny"
    assert len(lista) == 2


def test_rensa_kvitterar(katalog):
    larm.registrera(katalog, "app1", "öppen", {"EMAIL_ADDRESS": 1})
    assert larm.rensa(katalog, "app1") is True
    assert larm.flaggade(katalog) == []
    assert larm.rensa(katalog, "app1") is False


def test_trasig_larmfil_ger_tomt_lage_inte_krasch(katalog):
    with open(os.path.join(katalog, "_pii_larm.json"), "w", encoding="utf-8") as fh:
        fh.write("{trasig json")
    assert larm.flaggade(katalog) == []
    # ...och nästa träff ska gå att skriva ändå.
    assert larm.registrera(katalog, "app1", "öppen", {"EMAIL_ADDRESS": 1})["traffar"] == 1


def test_larmlistans_route_ligger_fore_app_catch_allen():
    """`/apps/_pii_larm` maste sta FORE `/apps/{project_id}` - annars laser FastAPI
    "_pii_larm" som ett projekt-id och svarar 404 "Appen finns inte". Det hande i drift
    forsta gangen (samma falla som /app/_vendor/), och 404 ser precis ut som "inga larm"."""
    from app.routers import manage

    # Jämför bara GET-routerna. `/apps/{project_id}` finns även som POST (deploy) och
    # den ligger tidigt i filen — men FastAPI matchar på sökväg OCH metod, så en POST
    # skuggar aldrig en GET. Ett test som jämför alla routes mäter fel sak och blir
    # rött av ett skäl som inte finns.
    get_vagar = [r.path for r in manage.router.routes if "GET" in getattr(r, "methods", set())]
    assert get_vagar.index("/apps/_pii_larm") < get_vagar.index("/apps/{project_id}")


def test_okand_klass_larmar():
    """Den farligaste tolkningen hade varit att tiga om oklassade appar: en app som
    aldrig fick en klass kunde da skicka personuppgifter i evighet utan ett ljud.
    Larmet blockerar ingenting, sa priset for en onodig traff ar en rad i en lista -
    priset for en missad ar en lacka."""
    assert larm.bor_larma(None) is True
    assert larm.bor_larma("") is True
    assert larm.bor_larma("   ") is True


def test_bor_larma_tiger_om_appar_som_redan_ar_klassade_for_persondata():
    assert larm.bor_larma("personuppgift") is False
    assert larm.bor_larma("känslig") is False
    assert larm.bor_larma("öppen") is True
    assert larm.bor_larma("intern") is True


def test_dataklassen_lases_ur_project_md_inte_ur_registret():
    """Buggen som e2e_larm hittade: forsta versionen las reg.get(...)["dataklass"], som
    ALLTID ar None - klassen bor i appens project.md. Larmet kunde darfor aldrig utlosas.
    Enhetstesterna sag det inte, for de anropade larm.py direkt."""
    import inspect

    from app.routers import runtime

    kod = inspect.getsource(runtime._larma_om_pii)
    assert "_dataklass(project_id)" in kod
    assert 'rec.get("dataklass")' not in kod
