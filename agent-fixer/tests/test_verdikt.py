"""Verdikten från agentens slutsvar, och vilka verdikt som får driftsättas automatiskt."""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("FIXER_DATA", tempfile.mkdtemp(prefix="fixer-test-"))
os.environ.setdefault("FIXER_WORKTREES_DIR", tempfile.mkdtemp(prefix="fixer-wt-"))

from app import runner  # noqa: E402


def test_funktion_tillagd_tolkas():
    v, f = runner._parse_verdict("VERDIKT: FUNKTION_TILLAGD\nFÖRKLARING: Plusknappen laddar nu upp filer.")
    assert v == "FUNKTION_TILLAGD"
    assert f.startswith("Plusknappen")


def test_alla_verdikt_i_prompten_ar_giltiga():
    for v in runner.VERDICTS:
        assert v in runner.SYSTEM_PROMPT


def test_bara_buggrattning_far_autodeployas():
    assert runner.far_autodeployas("BUGG_FIXAD")
    for v in ("FUNKTION_TILLAGD", "PLATTFORMSBEGRÄNSNING", "BUGG_EJ_FIXAD", "INTE_ETT_FEL", ""):
        assert not runner.far_autodeployas(v)


def test_prompten_forbjuder_att_forsvaga_skydd():
    assert "Försvaga ALDRIG ett skydd" in runner.SYSTEM_PROMPT
    assert "säg ALDRIG bara att det" in runner.SYSTEM_PROMPT
