"""Kommunprofilen i adresser.py (paketeringen fas 1, 2026-12-03).

Utan variabler ska allt vara precis som i Exempelbys drift. Med en annan kommuns
variabler ska namn, ort och mejldomäner följa med – och mejldomänkontrollen ska vara
exakt och fail-closed. Filen finns i fem identiska kopior; det kontrolleras också här.
"""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from app import adresser

VARIABLER = ("FORMAI_ORG_NAMN", "FORMAI_ORG_GENITIV", "FORMAI_ORG_ORT", "FORMAI_MEJLDOMANER", "FORMAI_OPEN_MODEL")


@pytest.fixture()
def profil(monkeypatch):
    """Laddar om adresser med en given profil och återställer efteråt. reload() skriver
    om samma modulobjekt, så andra moduler som gör `adresser.X` ser den nya profilen."""
    def satt(**env):
        for v in VARIABLER:
            monkeypatch.delenv(v, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        return importlib.reload(adresser)
    yield satt
    monkeypatch.undo()
    importlib.reload(adresser)


def test_utan_variabler_galler_exempelbys_varden(profil):
    a = profil()
    assert a.ORG_NAMN == "Exempelby kommun"
    assert a.ORG_GENITIV == "Exempelby kommuns"
    assert a.ORG_ORT == "Exempelby"
    assert a.MEJLDOMANER == ("kommun.example",)
    assert a.fyll("medarbetare i [[ORG_NAMN]], @[[MEJLDOMAN]]") == "medarbetare i Exempelby kommun, @kommun.example"


def test_annan_kommun(profil):
    a = profil(FORMAI_ORG_NAMN="Exempelby kommun", FORMAI_ORG_ORT="Exempelby",
               FORMAI_MEJLDOMANER=" exempelby.se, @Skola.Exempelby.se ")
    assert a.ORG_GENITIV == "Exempelby kommuns"
    assert a.MEJLDOMANER == ("exempelby.se", "skola.exempelby.se")
    assert a.MEJLDOMAN == "exempelby.se"
    assert a.exempel_mejl() == "fornamn.efternamn@exempelby.se"
    assert a.fyll("[[ORG_GENITIV]] plattform i [[ORG_ORT]]") == "Exempelby kommuns plattform i Exempelby"
    assert a.ar_org_mejl("Anna@Exempelby.se")
    assert a.ar_org_mejl("elev@skola.exempelby.se")
    assert not a.ar_org_mejl("anna@kommun.example")


@pytest.mark.parametrize("adress", [
    "x@sub.exempelby.se",          # underdomän räknas inte
    "x@exempelby.se.evil.com",     # suffixattack
    "x@notexempelby.se",           # samma slut, annan domän
    "", None,
])
def test_mejlkontrollen_ar_exakt(profil, adress):
    a = profil(FORMAI_MEJLDOMANER="exempelby.se")
    assert not a.ar_org_mejl(adress)


def test_tom_domanlista_slapper_inte_in_nagon(profil):
    a = profil(FORMAI_MEJLDOMANER=" , @ ")
    assert a.MEJLDOMANER == ()
    assert not a.ar_org_mejl("anna@kommun.example")
    assert not a.ar_org_mejl("anna@exempel.se")


def test_genitiv_efter_s_x_z(profil):
    assert profil(FORMAI_ORG_NAMN="Region Skåne Hus").ORG_GENITIV == "Region Skåne Hus"
    assert profil(FORMAI_ORG_NAMN="Vaxholms stad", FORMAI_ORG_GENITIV="Vaxholms stads").ORG_GENITIV == "Vaxholms stads"


def test_fem_identiska_kopior():
    rot = Path(__file__).resolve().parents[2]
    kopior = [rot / t / "app" / "adresser.py" for t in ("policy", "app-sandbox", "training", "agent-fixer", "lyssna")]
    finns = [k for k in kopior if k.exists()]
    if len(finns) < 2:
        pytest.skip("bara den egna tjänsten är monterad")
    texter = {k.read_bytes() for k in finns}
    assert len(texter) == 1, "adresser.py skiljer sig mellan tjänsterna – ändra alla fem lika"


def test_mejlvagen_foljer_profilen(profil, monkeypatch):
    """Utan NOTIFY_ALLOWED_DOMAINS ska mejlvägen bara släppa organisationens domäner."""
    monkeypatch.delenv("NOTIFY_ALLOWED_DOMAINS", raising=False)
    profil(FORMAI_MEJLDOMANER="exempelby.se")
    from app import mail
    mail = importlib.reload(mail)
    try:
        assert mail.TILLATNA_DOMANER == ("exempelby.se",)
    finally:
        monkeypatch.undo()
        importlib.reload(adresser)
        importlib.reload(mail)


def test_driftleverantor_och_kartans_mitt(profil, monkeypatch):
    a = profil()
    assert a.DRIFTLEVERANTOR == "er driftleverantör"
    assert a.KARTA_MITT == "62.387, 16.325"
    monkeypatch.setenv("FORMAI_DRIFTLEVERANTOR", "kommunens egen driftavdelning")
    monkeypatch.setenv("FORMAI_KARTA_MITT", " 59.33 , 18.07 ")
    a = importlib.reload(adresser)
    assert a.fyll("drivs av [[DRIFTLEVERANTOR]], karta [[[KARTA_MITT]]]") == \
        "drivs av kommunens egen driftavdelning, karta [59.33, 18.07]"


@pytest.mark.parametrize("varde", ["", "59.33", "a,b", "91,10", "10,181", "nan,1", "1,2,3"])
def test_kartans_mitt_faller_tillbaka_vid_fel(varde):
    assert adresser._karta_mitt(varde) == "62.387, 16.325"


@pytest.mark.parametrize("varde, vantat", [
    (None, "formai-cloud"),              # utan variabel: dagens drift
    ("formai-coder", "formai-coder"),          # lokalt läge
    (" qwen3:4b ", "qwen3:4b"),
    ("x; rm -rf /", "formai-cloud"),     # fel form → standard
    ("-x", "formai-cloud"),
    ("a" * 65, "formai-cloud"),
])
def test_oppna_sparets_modell(profil, varde, vantat):
    a = profil(**({"FORMAI_OPEN_MODEL": varde} if varde is not None else {}))
    assert a.OPPEN_MODELL == vantat
