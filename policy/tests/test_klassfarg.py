"""Trafikljuset följer pilotguiden (2026-11-12): grön = öppen eller intern utan
personuppgifter, gul = personuppgifter, röd = känsliga uppgifter. Förut visades en
kontaktlista som röd, fast utbildningen säger att röd betyder "byggs inte"."""
from app import klassfarg


def test_pilotguidens_skala():
    assert klassfarg.farg("öppen") == "grön"
    assert klassfarg.farg("intern") == "grön"
    assert klassfarg.farg("personuppgift") == "gul"
    assert klassfarg.farg("känslig") == "röd"


def test_okand_klass_ar_inte_gron():
    assert klassfarg.farg(None) == "grå"
    assert klassfarg.farg("hittepå") == "grå"


def test_gul_sager_vad_som_kravs_fore_riktiga_uppgifter():
    text = klassfarg.bedom("personuppgift")["innebord"]
    assert "DPIA" in text and "fiktiv" in text
