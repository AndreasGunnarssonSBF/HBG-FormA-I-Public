"""Ändringar i en befintlig app (2026-10-10, en pilotanvändare).

Rapporten: "jag vill lägga till frågor i självskattningen men då börjar den plötsligt
ändra i startsidan och lägga in promptar och svar". Prompten krävde ALLA filer i varje
svar och sa ingenting om iteration — modellen skrev om hela appen och lade dessutom in
utvecklartext ("hämtas från src/data/nis2Domains.ts") i gränssnittet.

Arbetsytan slår ihop filer per sökväg (Workspace.tsx handleEvent 'file'), så ett svar
med bara de ändrade filerna lämnar resten orörd. Testerna vaktar att reglerna finns i
BÅDA lanes och att undantaget för första bygget står kvar.
"""
from __future__ import annotations

from app import generate


def _p(open_lane: bool) -> str:
    return generate._system_prompt(open_lane)


def test_iterationsreglerna_finns_i_bada_lanes():
    for lane in (False, True):
        p = _p(lane)
        assert "ÄNDRA I EN BEFINTLIG APP" in p
        assert "Skriv BARA ut de filer du faktiskt ändrar" in p
        assert "Byt ALDRIG namn på collections eller fält i ./data" in p


def test_ingen_utvecklartext_i_appen():
    for lane in (False, True):
        p = _p(lane)
        assert "skriv ALDRIG utvecklartext i gränssnittet" in p
        assert "src/data/" in p          # exemplet ur rapporten står med


def test_forsta_bygget_kraver_fortfarande_alla_filer():
    p = _p(False)
    assert "Lägg ALLA projektets filer" in p
    assert "gäller bara när appen byggs första gången" in p


def test_utbrytning_ur_stor_fil_gors_direkt_utan_fraga():
    """2026-10-16, Sara igen: fyra svar i rad i prosa ("Nästa svar behöver innehålla
    både ändrad App.tsx och en ny datafil"). STORA FILER sa "bryt ut", men regeln om
    "stora delar skrivs om → fråga" tolkades som att utbrytningen kräver lov. Hennes
    App.tsx är 59 000 tecken på bara 331 rader — radgränsen ensam slog aldrig till."""
    for lane in (False, True):
        p = _p(lane)
        assert "30 000 tecken" in p
        assert "fråga INTE först" in p
        assert "räknas INTE hit" in p
        assert "Fråga aldrig samma sak två gånger" in p
