"""edit_file och felhanteringen i dispatch (2026-11-30).

Bakgrund: ett riktigt prov av "Laga direkt" föll med "Internt fel: 'content'". Agenten skulle
ändra policy/app/halsa.py (~650 rader) med write_file, svaret blev avhugget mitt i filen och
verktygsanropet kom utan `content`. KeyError var inte ett ToolError och stoppade hela jobbet.
"""
from __future__ import annotations

import pytest

from app import tools
from app.tools import ToolError


@pytest.fixture
def rot(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("def f():\n    return 1\n\n\ndef g():\n    return 1\n", encoding="utf-8")
    return str(tmp_path)


def test_edit_file_ersatter_ett_unikt_stycke(rot):
    svar = tools.dispatch(rot, "edit_file", {"path": "pkg/a.py", "gammal": "def g():\n    return 1",
                                              "ny": "def g():\n    return 2"})
    assert "ändrade pkg/a.py" in svar
    text = open(f"{rot}/pkg/a.py", encoding="utf-8").read()
    assert "def f():\n    return 1" in text and "def g():\n    return 2" in text


def test_edit_file_vagrar_tvetydigt_och_saknat_stycke(rot):
    with pytest.raises(ToolError, match="2 gånger"):
        tools.dispatch(rot, "edit_file", {"path": "pkg/a.py", "gammal": "return 1", "ny": "return 3"})
    with pytest.raises(ToolError, match="finns inte i"):
        tools.dispatch(rot, "edit_file", {"path": "pkg/a.py", "gammal": "return 9", "ny": "return 3"})
    with pytest.raises(ToolError, match="tom"):
        tools.dispatch(rot, "edit_file", {"path": "pkg/a.py", "gammal": "", "ny": "x"})
    assert open(f"{rot}/pkg/a.py", encoding="utf-8").read().count("return 1") == 2   # orörd


def test_edit_file_klarar_crlf_i_filen(rot):
    with open(f"{rot}/pkg/b.py", "w", encoding="utf-8", newline="") as f:
        f.write("x = 1\r\ny = 2\r\n")
    tools.dispatch(rot, "edit_file", {"path": "pkg/b.py", "gammal": "x = 1\ny = 2", "ny": "x = 1\ny = 3"})
    with open(f"{rot}/pkg/b.py", encoding="utf-8", newline="") as f:
        assert f.read() == "x = 1\r\ny = 3\r\n"


def test_edit_file_stannar_i_worktree_och_skapar_inga_filer(rot):
    with pytest.raises(ToolError, match="utanför worktree"):
        tools.dispatch(rot, "edit_file", {"path": "../ute.py", "gammal": "a", "ny": "b"})
    with pytest.raises(ToolError, match="write_file"):
        tools.dispatch(rot, "edit_file", {"path": "pkg/ny.py", "gammal": "a", "ny": "b"})


def test_saknat_argument_blir_verktygsfel_inte_krasch(rot):
    # Exakt det som fällde provet: write_file utan content.
    with pytest.raises(ToolError, match="saknar argumentet 'content'.*edit_file"):
        tools.dispatch(rot, "write_file", {"path": "policy/app/halsa.py"})
    with pytest.raises(ToolError, match="saknar argumentet 'ny'"):
        tools.dispatch(rot, "edit_file", {"path": "pkg/a.py", "gammal": "def f"})


def test_edit_file_finns_i_schemat_och_prompten():
    namn = [t["function"]["name"] for t in tools.TOOL_SCHEMAS]
    assert "edit_file" in namn and namn.index("edit_file") < namn.index("write_file")
    from app import runner
    assert "edit_file" in runner.SYSTEM_PROMPT
