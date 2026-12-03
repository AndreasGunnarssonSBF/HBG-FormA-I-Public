"""Sidan på fix.formai.example: inklistrade felmeddelanden och skärmbilder ska alltid gå fram."""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("FIXER_DATA", tempfile.mkdtemp(prefix="fixer-test-"))
os.environ.setdefault("FIXER_WORKTREES_DIR", tempfile.mkdtemp(prefix="fixer-wt-"))

from app import main  # noqa: E402


def test_kort_text_lamnas_orord():
    assert main._korta_ner("TypeError: x is undefined") == "TypeError: x is undefined"


def test_jattelogg_kortas_men_borjan_och_slutet_finns_kvar():
    logg = "BÖRJAN" + "x" * 200_000 + "SLUTET"
    ut = main._korta_ner(logg)
    assert len(ut) < main.MAX_BESKRIVNING + 200
    assert ut.startswith("BÖRJAN") and ut.endswith("SLUTET") and "borttagna" in ut


def test_sidan_tar_emot_inklistrade_skarmbilder():
    assert "addEventListener('paste'" in main.PAGE
    assert "Windows+Shift+S" in main.PAGE
    assert "fixa-utkast" in main.PAGE          # texten överlever en utloggning
    # PAGE är en vanlig Python-sträng: ett bakåtsnedstreck i skriptets källkod hade tolkats
    # av Python (t.ex. blir backslash-n en riktig radbrytning mitt i en JS-sträng) och stoppat
    # hela skriptet.
    kalla = open(main.__file__, encoding="utf-8").read()
    skript = kalla.split("<script>", 1)[1].split("</script>", 1)[0]
    assert chr(92) not in skript
