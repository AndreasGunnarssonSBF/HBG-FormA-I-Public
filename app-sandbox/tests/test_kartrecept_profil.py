"""Kartreceptet i byggprompten följer kommunprofilen (paketeringen fas 1b, 2026-12-03)."""
from app import adresser, generate


def test_kartan_centreras_pa_profilens_ort():
    assert f"center [{adresser.KARTA_MITT}] ({adresser.ORG_ORT})" in generate._KARTRECEPT
    assert "[[" not in generate._KARTRECEPT
