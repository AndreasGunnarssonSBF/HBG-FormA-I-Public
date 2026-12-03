"""Grinden /classification/guard-model ska verkställa klassning.yaml för ALLA klasser.

Bakgrund: grinden kontrollerade tidigare bara personuppgift/känslig och släppte igenom den
begärda modellen orört för 'intern' och 'öppen'. Regeln att 'intern' inte får gå till
formai-frontier (USA-infra) fanns därför bara i UI:t — is_model_allowed() anropades aldrig.
"""
import asyncio

import pytest

from app import classification
from app.routers.classification import GuardReq, guard_model


def _guard(description: str, requested_model: str, requested_class: str | None = None) -> dict:
    return asyncio.run(guard_model(GuardReq(
        description=description,
        requested_model=requested_model,
        requested_class=requested_class,
    )))


PERSONUPPGIFT = "Ett register över medarbetares namn och e-post"
KANSLIGT = "Journalanteckningar om brukares hälsa inom hemtjänsten"
INTERNT = "Ett internt planeringsverktyg för avdelningens möten"
OPPET = "En publik sida som visar öppettider"


@pytest.mark.parametrize("description", [PERSONUPPGIFT, KANSLIGT])
@pytest.mark.parametrize("requested", ["formai-frontier", "formai-cloud", "formai-image"])
def test_persondata_tvingas_till_lokal_modell(description: str, requested: str) -> None:
    r = _guard(description, requested)
    assert r["effective_model"] == "formai-coder"
    assert r["changed"] is True


def test_intern_far_inte_ga_till_frontier() -> None:
    """Kärnan i regressionen: intern klass + frontier ska bytas ned, inte släppas igenom."""
    r = _guard(INTERNT, "formai-frontier")
    assert r["klass"] == "intern"
    assert "formai-frontier" not in r["allowed_models"]
    assert r["effective_model"] != "formai-frontier"
    assert r["changed"] is True


def test_intern_ar_eu_resident_endast_lokal_modell() -> None:
    """Beslut 2026-08-31: intern klass ska behandlas EU-resident.

    Ingen molnmodell i gatewayen är EU-resident (formai-cloud = OpenAI/USA trots namnet),
    därför får intern bara den lokala modellen. Testet ska börja fallera den dag en
    riktig EU-modell läggs tillbaka i klassen — det är avsikten: då ska beslutet omprövas
    medvetet, inte glida igenom.
    """
    r = _guard(INTERNT, "formai-cloud")
    assert r["klass"] == "intern"
    assert r["allowed_models"] == ["formai-coder"]
    assert r["effective_model"] == "formai-coder"
    assert r["changed"] is True


@pytest.mark.parametrize("molnmodell", ["formai-cloud", "formai-frontier", "formai-image"])
def test_ingen_molnmodell_slapps_in_pa_intern(molnmodell: str) -> None:
    r = _guard(INTERNT, molnmodell)
    assert r["effective_model"] == "formai-coder"


def test_oppen_far_behalla_frontier() -> None:
    r = _guard(OPPET, "formai-frontier", requested_class="öppen")
    assert r["klass"] == "öppen"
    assert r["effective_model"] == "formai-frontier"
    assert r["changed"] is False


def test_okand_modell_byts_ned() -> None:
    """En modell som inte finns i klassens lista släpps aldrig igenom, oavsett klass."""
    r = _guard(INTERNT, "nagon-ny-molnmodell")
    assert r["effective_model"] in r["allowed_models"]
    assert r["changed"] is True


def test_tom_modell_ger_klassens_forval() -> None:
    r = _guard(INTERNT, "")
    assert r["effective_model"] == classification.decide_model("intern").default_model


@pytest.mark.parametrize("description,requested", [
    (PERSONUPPGIFT, "formai-frontier"),
    (KANSLIGT, "formai-image"),
    (INTERNT, "formai-frontier"),
    (OPPET, "formai-frontier"),
    ("", "formai-frontier"),
])
def test_effektiv_modell_ar_alltid_tillaten(description: str, requested: str) -> None:
    """Invariant: grinden får aldrig returnera en modell som klassen inte tillåter."""
    r = _guard(description, requested)
    assert classification.is_model_allowed(r["klass"], r["effective_model"])
