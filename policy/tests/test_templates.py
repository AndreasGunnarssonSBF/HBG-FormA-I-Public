import os

from app import classification, project_md, templates
from app.config import settings

# Peka config_dir mot repots config/ så de riktiga mallarna testas.
CONFIG_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "config"))


def setup_module(module):  # noqa: ARG001
    settings.config_dir = CONFIG_DIR


def test_templates_match_index_and_folders():
    """Mallarna i index.yaml ska finnas som mappar med project.md — och inget därutöver.

    (Ersätter den hårdkodade fyra-mallar-kontrollen: mallkatalogen byttes
    2026-06-07/09 till de nya pilotmallarna, se 'Nya Pilotmallar för Vibe Coding.md'.)
    """
    listed = {t.id for t in templates.list_templates()}
    assert listed, "index.yaml ska innehålla minst en mall"
    mallar_dir = os.path.join(CONFIG_DIR, "mallar")
    folders = {
        d
        for d in os.listdir(mallar_dir)
        if os.path.isdir(os.path.join(mallar_dir, d))
    }
    assert listed == folders, (
        f"index.yaml och mappstrukturen är osynkade: "
        f"saknar mapp={listed - folders}, saknas i index={folders - listed}"
    )


def test_every_template_project_md_is_valid():
    for t in templates.list_templates():
        content = templates.read_template_project_md(t.id)
        assert content is not None, t.id
        v = project_md.validate_structure(content)
        assert v.ok, (t.id, v.issues)


def test_template_class_matches_manifest():
    for t in templates.list_templates():
        content = templates.read_template_project_md(t.id)
        klass = classification.extract_classification(content)
        assert klass is not None, t.id
        assert klass.value == t.dataklass, (t.id, klass.value, t.dataklass)


def test_instantiate_writes_project_md(tmp_path):
    settings.projects_dir = str(tmp_path)
    res = templates.instantiate("proj-1", "infosida")
    assert res["ok"]
    assert res["klass"] == "öppen"
    # Öppen klass -> molnmodeller tillåts.
    assert "formai-cloud" in res["allowed_models"]
    assert project_md.read_project_md("proj-1") is not None


def test_instantiate_unknown_template():
    res = templates.instantiate("proj-x", "finns-inte")
    assert not res["ok"]


def test_instantiate_skriver_inte_over_befintlig_project_md(tmp_path):
    """Kodgenomgången 2026-11-21 (F-SAK-10): project.md bär dataklassen."""
    settings.projects_dir = str(tmp_path)
    templates.instantiate("proj-befintlig", "infosida")
    project_md.write_project_md("proj-befintlig", "## Dataklass" + chr(10) + "personuppgift" + chr(10))
    res = templates.instantiate("proj-befintlig", "infosida")
    assert res["ok"] is False
    assert "personuppgift" in project_md.read_project_md("proj-befintlig")


def test_exakt_mall_har_skelett_och_ar_oppen():
    """En exakt mall byggs utan modell: den MÅSTE ha ett skelett med index.html och vara
    klassad öppen (demomallen visas publikt). exakt utan skelett ignoreras."""
    exakta = [t for t in templates.list_templates() if t.exakt]
    if not exakta:
        import pytest
        pytest.skip("inga exakta mallar – kommunpaketet har inte organisationens demomallar")
    for t in exakta:
        assert t.dataklass in ("öppen", "oppen"), t.id
        filer = templates.read_template_scaffold(t.id) or []
        sokvagar = {f["path"] for f in filer}
        assert {"index.html", "package.json", "src/main.jsx"} <= sokvagar, t.id
        # Bara relativa plattformsvägar – inga externa adresser i koden. En vanlig länk
        # (href, t.ex. bildlicensen i sidfoten) och en SVG-namnrymd (xmlns) är inga anrop.
        import re
        for f in filer:
            utan_lankar = re.sub(r"""(href|xmlns(:\w+)?)=["']https?://[^"']*["']""", "", f["content"])
            assert "http://" not in utan_lankar and "https://" not in utan_lankar, (t.id, f["path"])
