from app import classification, project_md
from app.classification import DataClass


def _md(datahantering: str) -> str:
    return (
        "# App\n"
        "## Syfte\nEn app.\n"
        f"## Datahantering\n{datahantering}\n"
        "## Beroenden\nReact.\n"
        "## Köra lokalt\nnpm run dev.\n"
        "## Ändringslogg\n- 2026-06-03: skapad\n"
    )


def test_sensitive_allows_only_local():
    d = classification.decide_model("känslig")
    assert d.allowed_models == ["formai-coder"]
    assert d.default_model == "formai-coder"


def test_personal_allows_only_local():
    d = classification.decide_model(DataClass.PERSONAL)
    assert d.allowed_models == ["formai-coder"]


def test_open_allows_cloud_models():
    d = classification.decide_model("öppen")
    assert "formai-cloud" in d.allowed_models
    assert "formai-frontier" in d.allowed_models


def test_unknown_class_falls_back_to_local_only():
    d = classification.decide_model(None)
    assert d.klass is None
    assert d.allowed_models == ["formai-coder"]


def test_extract_reads_dataklass_line():
    md = _md("Dataklass: intern\nIntern data, inga personuppgifter.")
    assert classification.extract_classification(md) == DataClass.INTERNAL


def test_extract_not_fooled_by_inga_personuppgifter():
    # 'inga personuppgifter' i brödtext får INTE klassas som personuppgift.
    md = _md("Dataklass: intern\nInnehåller inga personuppgifter.")
    assert classification.extract_classification(md) == DataClass.INTERNAL


def test_extract_returns_none_for_placeholder():
    md = project_md.PROJECT_MD_TEMPLATE.format(title="App", date="2026-06-03")
    assert classification.extract_classification(md) is None


def test_set_classification_replaces_placeholder():
    md = project_md.PROJECT_MD_TEMPLATE.format(title="App", date="2026-06-03")
    updated = classification.set_classification(md, "känslig")
    assert "Dataklass: känslig" in updated
    assert classification.extract_classification(updated) == DataClass.SENSITIVE


def test_is_model_allowed():
    assert classification.is_model_allowed("öppen", "formai-frontier")
    assert not classification.is_model_allowed("känslig", "formai-frontier")
