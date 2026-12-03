"""Knappen "Skicka till Fixa" (2026-11-20): ett skript som BARA visar en knapp när något går fel.

Skriptet serveras från appens egen origin (så appernas CSP släpper igenom det) och läggs in i
varje app vid servering, precis som märket.
"""
import os

from fastapi.testclient import TestClient

from app import main as m
from app.routers import runtime

ADMIN = {"X-Admin-Key": "test-admin"}
ANNA = {"X-Auth-Request-Email": "anna@exempelby.se"}

client = TestClient(m.app)


async def _fake_provision(project_id):
    return {"project_id": project_id, "project_key": f"pk_{project_id}"}


def test_skriptet_serveras_utan_inloggning_som_javascript():
    r = client.get("/app/_vendor/fixa-knapp.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/javascript")
    # Knappen visas bara vid problem — det finns ingen kod som visar den direkt vid start.
    assert "function visa()" in r.text and "addEventListener('unhandledrejection'" in r.text
    assert "#text=" in r.text


def test_appen_far_skriptet_en_gang(monkeypatch):
    monkeypatch.setattr(m.hd, "provision", _fake_provision)
    assert client.post("/apps/fixa-app", json={"title": "x"}, headers={**ADMIN, **ANNA}).status_code == 200
    root = runtime._app_root("fixa-app")
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "index.html"), "w", encoding="utf-8") as fh:
        fh.write("<html><body><h1>Hej</h1></body></html>")
    r = client.get("/app/fixa-app/", headers=ADMIN)
    assert r.text.count(runtime.FIXA_SKRIPT) == 1
    assert r.text.index("<h1>Hej</h1>") < r.text.index(runtime.FIXA_SKRIPT)
    # CSP:n ändras inte: skriptet kommer från 'self'.
    assert "script-src 'self'" in r.headers["content-security-policy"]


def test_gammal_markt_sida_far_skriptet_men_inget_dubbelt_marke():
    gammal = "<html><body>x" + runtime.VIBE_BADGE + "</body></html>"
    ny = runtime._with_badge(gammal)
    assert ny.count("Vibekodad app") == 1 and ny.count(runtime.FIXA_SKRIPT) == 1
    assert runtime._with_badge(ny) == ny
