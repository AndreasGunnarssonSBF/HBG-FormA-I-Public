"""Tester för röda linjer (redlines.py + endpoints + integration)."""
from fastapi.testclient import TestClient

from app import project_md, redlines
from app.main import app

client = TestClient(app)


def test_clean_description_passes():
    r = redlines.check("En app som bokar mötesrum åt medarbetare.")
    assert r.hits == []
    assert r.blocked is False


def test_social_scoring_blocked():
    r = redlines.check("Ett system för social poängsättning som rangordnar medborgare.")
    assert r.blocked is True
    assert any(h["id"] == "social_scoring" for h in r.hits)
    assert "art. 5" in r.hits[0]["kalla"]


def test_realtime_biometrics_blocked():
    r = redlines.check("Använd realtids ansiktsigenkänning på allmän plats.")
    assert r.blocked is True
    assert any(h["id"] == "realtids_biometri" for h in r.hits)


def test_municipal_redline_child_profiling():
    r = redlines.check("En app som ska profilera barn i skolan.")
    assert r.blocked is True
    assert any(h["id"] == "profilering_barn" for h in r.hits)


def test_check_endpoint_logs_hit():
    client.post("/redlines/check", json={"description": "social scoring av invånare",
                                         "project_id": "rl-test"})
    log = client.get("/redlines/log", params={"project_id": "rl-test"}).json()["hits"]
    assert len(log) >= 1
    assert log[0]["blocked"] is True


def test_policy_endpoint_lists_rules():
    pol = client.get("/redlines/policy").json()
    assert pol["regler"]
    assert any(r["id"] == "social_scoring" for r in pol["regler"])


def test_deploy_gate_blocks_on_redline():
    content = """# Förbjuden app

## Syfte
Ett system för social poängsättning som rangordnar medborgare.

## Datahantering
Dataklass: intern
Beteendedata.

## Beroenden
inga

## Köra lokalt
docker compose up

## Ändringslogg
- 2026-06-15: skapad
"""
    project_md.write_project_md("rl-deploy", content)
    r = client.post("/deploy-gate/rl-deploy").json()
    assert r["allowed"] is False
    assert r["redlines"]["blocked"] is True


def test_auto_classify_blocked_by_redline():
    r = client.post("/classification/auto",
                    json={"description": "förutsäga brott utifrån profilering av personer"}).json()
    assert r.get("blocked_by_redlines") is True
