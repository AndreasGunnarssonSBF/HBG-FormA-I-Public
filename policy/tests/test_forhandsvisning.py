"""Förhandsvisningen i promptrutan: vilken klassning texten får, och varför.

Två saker måste hålla, annars är funktionen skadlig snarare än hjälpsam:

1. **Den får inte gå isär med verkligheten.** Visar rutan "öppen → moln" men bygget
   sedan klassas som personuppgift har vi lärt användaren att lita på fel siffra.
   Testerna jämför därför mot samma funktioner som beslutar i drift.
2. **Den får inte ha biverkningar.** Den anropas medan användaren skriver — en
   granskningspost eller en röd linje-loggrad per tangenttryck vore förödande.
"""
from __future__ import annotations

import asyncio

import pytest

from app import chatt, classification, redlines, reviews
from app.routers.classification import (
    ForhandsReq,
    GuardReq,
    classification_forhandsvisning,
    guard_model,
)


def _forh(text: str, oppet_lage: bool = False, lage: str = "bygg") -> dict:
    return asyncio.run(classification_forhandsvisning(
        ForhandsReq(text=text, oppet_lage=oppet_lage, lage=lage)))


PERSONUPPGIFT = "Ett register över medarbetares namn och personnummer"
KANSLIGT = "Journalanteckningar om brukares hälsa inom hemtjänsten"
INTERNT = "Ett internt planeringsverktyg för avdelningens möten"
OPPET = "En publik sida som visar öppettider för organisationens bibliotek"


# --- tom text ----------------------------------------------------------------

@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_tom_text_ger_ingen_klass(text):
    """Innan man skrivit något ska rutan vara tyst — inte gissa en klass."""
    assert _forh(text)["klass"] is None


# --- stämmer förhandsvisningen med det som faktiskt händer? ------------------

@pytest.mark.parametrize("text", [PERSONUPPGIFT, KANSLIGT, INTERNT, OPPET])
@pytest.mark.parametrize("oppet", [True, False])
def test_bygg_matchar_guard_model(text, oppet):
    """Bygg-förhandsvisningen måste ge samma klass som grinden som verkligen kör.

    guard-model är den som i drift avgör vilken modell bygget får. Går de isär
    visar promptrutan en klassning som inte gäller.
    """
    f = _forh(text, oppet_lage=oppet, lage="bygg")
    g = asyncio.run(guard_model(GuardReq(
        description=text,
        requested_model="",                       # tvinga fram klassens förval
        requested_class="öppen" if oppet else None,
    )))
    assert f["klass"] == g["klass"]
    assert f["modell"] == g["effective_model"]


@pytest.mark.parametrize("text", [PERSONUPPGIFT, KANSLIGT, INTERNT, OPPET])
@pytest.mark.parametrize("oppet", [True, False])
def test_chatt_matchar_valj_modell(text, oppet):
    """Chatt-förhandsvisningen måste ge exakt det chatten sedan gör."""
    f = _forh(text, oppet_lage=oppet, lage="chatt")
    v = chatt.valj_modell(text, oppet_lage=oppet)
    assert (f["klass"], f["modell"], f["tvingad"]) == (
        v["klass"], v["modell"], v["tvingad_lokal"])


# --- golvet syns även i förhandsvisningen ------------------------------------

@pytest.mark.parametrize("text", [PERSONUPPGIFT, KANSLIGT])
@pytest.mark.parametrize("lage", ["bygg", "chatt"])
def test_persondata_i_oppet_lage_visas_som_tvingad_lokal(text, lage):
    """Väljer man öppet läge men skriver persondata ska rutan säga ifrån DIREKT.

    Det är hela poängen: nedgraderingen skedde redan tidigare, men först efter att
    man tryckt skicka. Nu ska den synas medan man fortfarande kan ändra sig.
    """
    f = _forh(text, oppet_lage=True, lage=lage)
    assert f["tvingad"] is True
    assert f["lokal"] is True
    assert f["orsak"]                      # aldrig tyst nedgradering


@pytest.mark.parametrize("lage", ["bygg", "chatt"])
def test_oppen_text_i_oppet_lage_inte_tvingad(lage):
    """Utan signaler ska öppet läge få vara öppet — annars blir varningen brus."""
    f = _forh(OPPET, oppet_lage=True, lage=lage)
    assert f["tvingad"] is False


def test_lokal_flagga_foljer_policyn_inte_namnet():
    """'lokal' ska läsas ur policyn. Känslig klass får per definition bara lokalt."""
    f = _forh(KANSLIGT, lage="bygg")
    assert f["lokal"] is True
    assert f["modell"] == classification.decide_model(
        classification.DataClass.SENSITIVE).default_model


# --- biverkningsfrihet -------------------------------------------------------

def test_skapar_inga_granskningsposter():
    """Persondata ger normalt needs_review → granskningspost. Inte här."""
    innan = len(reviews.list_reviews())
    for _ in range(5):
        _forh(PERSONUPPGIFT, oppet_lage=True, lage="bygg")
        _forh(KANSLIGT, lage="bygg")
    assert len(reviews.list_reviews()) == innan


def test_loggar_inga_rodalinjetraffar(monkeypatch):
    """check() får anropas, log_hit() aldrig — annars växer loggen per tangenttryck."""
    anrop = []
    monkeypatch.setattr(redlines, "log_hit", lambda *a, **k: anrop.append(a))
    _forh("Ett system som rangordnar medborgare efter social poäng", lage="bygg")
    _forh(PERSONUPPGIFT, lage="chatt")
    assert anrop == []


def test_skriver_inte_project_md(monkeypatch):
    """Förhandsvisningen ska aldrig röra ett projekts klassning."""
    from app import project_md
    skrivningar = []
    if hasattr(project_md, "write_classification"):
        monkeypatch.setattr(project_md, "write_classification",
                            lambda *a, **k: skrivningar.append(a))
    _forh(PERSONUPPGIFT, lage="bygg")
    assert skrivningar == []
