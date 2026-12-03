from app import project_md


def test_filled_template_passes():
    md = """# Min app
## Syfte
En enkel formulärapp för intern bokning.
## Datahantering
Intern data, inga personuppgifter.
## Beroenden
React, Tailwind.
## Köra lokalt
npm run dev.
## Ändringslogg
- 2026-06-03: skapad
"""
    v = project_md.validate_structure(md)
    assert v.ok, v.issues


def test_missing_section_fails():
    md = "# App\n## Syfte\nNågot.\n"
    v = project_md.validate_structure(md)
    assert not v.ok
    assert "Datahantering" in v.missing_sections


def test_placeholder_counts_as_empty():
    md = project_md.PROJECT_MD_TEMPLATE.format(title="App", date="2026-06-03")
    v = project_md.validate_structure(md)
    # Mallen har kvar <platshållare> → ska inte godkännas förrän den fyllts i.
    assert not v.ok
    assert v.empty_sections
