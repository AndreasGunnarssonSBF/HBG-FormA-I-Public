"""Tester för behovsregister (needs.py) och matchning (match.py)."""
from __future__ import annotations

from app import match, needs
from app.config import settings


def _isolate(tmp_path):
    """Peka register-/behovsfiler till en tom temp-katalog."""
    settings.projects_dir = str(tmp_path)
    settings.needs_path = str(tmp_path / "_needs.json")


def test_add_and_list_needs(tmp_path):
    _isolate(tmp_path)
    rec = needs.add("Bättre medborgardialog", "Analysera synpunkter vid samråd",
                    omrade="Stadsbyggnad", nyckelord=["medborgardialog", "samråd", "synpunkter"])
    assert rec["id"] and rec["status"] == "aktiv"
    items = needs.list_needs()
    assert len(items) == 1 and items[0]["titel"] == "Bättre medborgardialog"
    assert needs.get(rec["id"])["omrade"] == "Stadsbyggnad"


def test_needs_keyword_string_is_split(tmp_path):
    _isolate(tmp_path)
    rec = needs.add("Test", nyckelord="a, b; c")
    assert rec["nyckelord"] == ["a", "b", "c"]


def test_add_need_requires_title(tmp_path):
    _isolate(tmp_path)
    try:
        needs.add("")
        assert False, "borde höjt ValueError"
    except ValueError:
        pass


def test_match_finds_relevant_need(tmp_path):
    _isolate(tmp_path)
    needs.add("Bättre medborgardialog", "Samla in och analysera synpunkter",
              nyckelord=["medborgardialog", "samråd", "synpunkter"])
    needs.add("Effektivare avfallshantering", "Optimera sophämtningsrutter",
              nyckelord=["avfall", "sophämtning", "rutter"])

    res = match.match("Vinnova utlyser medel för medborgardialog och samråd",
                      sources=["behov"], top_k=3)
    assert res["count"] >= 1
    top = res["matches"][0]
    assert top["kind"] == "behov"
    assert "Bättre medborgardialog" == top["titel"]
    assert "medborgardialog" in top["matched_terms"]
    assert top["score"] > 0
    assert "motivering" in top


def test_match_ranks_by_score(tmp_path):
    _isolate(tmp_path)
    needs.add("Medborgardialog samråd synpunkter", nyckelord=["medborgardialog", "samråd"])
    needs.add("Helt orelaterat behov", "handlar om något annat")
    res = match.match("medborgardialog samråd", sources=["behov"], top_k=5)
    # Det mest överlappande behovet ska rankas först.
    assert res["matches"][0]["titel"].startswith("Medborgardialog")


def test_match_empty_when_no_overlap(tmp_path):
    _isolate(tmp_path)
    needs.add("Avfallshantering", nyckelord=["avfall", "sophämtning"])
    res = match.match("kvantfysik och astronomi", sources=["behov"], top_k=3)
    assert res["count"] == 0
