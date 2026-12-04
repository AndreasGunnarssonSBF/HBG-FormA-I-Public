"""Hur länge ett bygge väntar på gatewayen utan att få något (FORMAI_MAX_STALL_SECS).

Bakgrund (provinstallation 2026-12-04): utan GPU läser modellen in byggprompten (~9k tokens)
på CPU i ~5 minuter innan första token. Med fasta 150 s gav varje bygge "svarade inte i tid".
Utan variabeln ska det vara exakt som förut.
"""
import pytest

from app import generate


@pytest.mark.parametrize("varde, vantat", [
    (None, 150.0),          # utan variabel: som förut
    ("", 150.0),
    ("1200", 1200.0),       # provläget på CPU
    (" 600 ", 600.0),
    ("5", 30.0),            # golv
    ("99999", 3600.0),      # tak
    ("abc", 150.0),         # fel form → standard
    ("nan", 150.0),
])
def test_stall_sekunder(varde, vantat):
    assert generate._stall_sekunder(varde) == vantat
