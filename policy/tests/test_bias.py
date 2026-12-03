"""Tester för bias-kontroll (bias.py + endpoints + integration)."""
from fastapi.testclient import TestClient

from app import bias, project_md
from app.main import app

client = TestClient(app)


def test_checklist_endpoint():
    cl = client.get("/bias/checklist").json()["checklist"]
    assert any(item["id"] == "grupper" for item in cl)


def test_affects_people_detection():
    assert bias.affects_people("En app som rangordnar sökande till en tjänst")
    assert not bias.affects_people("En app som visar öppettider för biblioteket")


def test_check_flags_decision_app_without_assessment():
    r = bias.check_project("## Syfte\nRangordnar sökande och ger poäng.\n", "b-x")
    assert r.affects_people is True and r.assessed is False and r.ok is False


def test_declaration_line_satisfies():
    r = bias.check_project("## Syfte\nRangordnar sökande.\nRättvisa: utfall följs per grupp.", "b-d")
    assert r.ok is True


def test_record_assessment_satisfies_and_shows_in_status():
    project_md.write_project_md("b-assess", "## Syfte\nPrioriterar ärenden och ger poäng.\n")
    # Innan bedömning: saknas
    assert bias.status_for(project_md.read_project_md("b-assess"), "b-assess") == "saknas"
    client.post("/bias/b-assess/assessment", json={
        "answers": {"grupper": "ålder, språk", "risker": "språkbias"},
        "verdict": "ok", "by": "plattformsteamet"}, headers={"X-Auth-Request-Email": "gid@exempelby.se"})
    assert bias.status_for(project_md.read_project_md("b-assess"), "b-assess") == "bedömd"


def test_status_not_applicable_for_nondecision_app():
    assert bias.status_for("## Syfte\nVisar öppettider.\n", "b-na") == "ej tillämpligt"


PROJECT = """# Urvalsapp

## Syfte
En app som rangordnar och ger poäng till sökande.

## Datahantering
Dataklass: personuppgift
Ansökningar.

## Beroenden
inga

## Köra lokalt
docker compose up

## Ändringslogg
- 2026-06-15: skapad
"""


def test_deploy_gate_creates_bias_flag(som_admin):
    project_md.write_project_md("b-deploy", PROJECT)
    r = client.post("/deploy-gate/b-deploy").json()
    assert r["bias"]["affects_people"] is True and r["bias"]["ok"] is False
    flags = client.get("/reviews", params={"status": "pending"}, headers=som_admin).json()["reviews"]
    assert any(f["project_id"] == "b-deploy" and f["kind"] == "bias" for f in flags)


def test_deploy_gate_no_bias_flag_after_assessment():
    project_md.write_project_md("b-deploy2", PROJECT)
    client.post("/bias/b-deploy2/assessment", json={"answers": {"grupper": "x"}, "verdict": "ok"},
                headers={"X-Auth-Request-Email": "gid@exempelby.se"})
    r = client.post("/deploy-gate/b-deploy2").json()
    assert r["bias"]["ok"] is True


def test_bedomning_kraver_inloggning_och_by_kommer_fran_identiteten():
    """Kodgenomgången 2026-11-21 (F-SAK-10): `by` i kroppen kunde förfalskas."""
    project_md.write_project_md("b-vem", PROJECT)
    assert client.post("/bias/b-vem/assessment", json={"verdict": "ok"}).status_code == 401
    r = client.post("/bias/b-vem/assessment", json={"verdict": "ok", "by": "någon annan"},
                    headers={"X-Auth-Request-Email": "riktig@exempelby.se"})
    assert r.json()["assessment"]["by"] == "riktig@exempelby.se"
