"""Ett ombygge får inte sänka en app som är klassad personuppgift eller känslig (2026-11-02).

Forma-ui skickar bara appens namn som beskrivning vid bygget. Utan golvet blev en sådan app
"öppen" vid nästa bygge om namnet saknade signalord, och nästa ändring fick gå till moln.
"""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app import classification, project_md
from app.main import app

client = TestClient(app)


def _klassa(pid: str, beskrivning: str) -> str:
    svar = client.post("/classification/classify-app",
                       json={"project_id": pid, "title": "App", "description": beskrivning})
    assert svar.status_code == 200
    return svar.json()["klass"]


def _sparad(pid: str) -> str:
    return classification.extract_classification(project_md.read_project_md(pid)).value


def test_personuppgift_sanks_inte_av_ombygge():
    pid = f"golv-{uuid.uuid4().hex[:8]}"
    assert _klassa(pid, "Register med personnummer") == "personuppgift"
    assert _klassa(pid, "Ändra färgen") == "personuppgift"
    assert _sparad(pid) == "personuppgift"


def test_kanslig_sanks_inte_och_personuppgift_kan_hojas():
    pid = f"golv-{uuid.uuid4().hex[:8]}"
    assert _klassa(pid, "Register med personnummer") == "personuppgift"
    assert _klassa(pid, "Lägg till diagnos") == "känslig"
    assert _klassa(pid, "Register med personnummer") == "känslig"
    assert _sparad(pid) == "känslig"


def test_oppen_app_kan_fortfarande_bli_oppen():
    """Golvet gäller personuppgift och känslig, inte en app som bara råkade stå på intern."""
    pid = f"golv-{uuid.uuid4().hex[:8]}"
    assert _klassa(pid, "Visa vädret") == "öppen"
    assert _klassa(pid, "Ändra färgen") == "öppen"
