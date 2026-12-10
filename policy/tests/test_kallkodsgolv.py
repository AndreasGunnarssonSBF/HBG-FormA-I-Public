"""Importerad kod: personfälten i källkoden höjer klassen (LOGG #227, 2026-12-08).

"Lägg in den som den är" skickar bara appens namn som beskrivning. Planner-förberedaren tog
namn och e-post till handläggare men blev `öppen`, och appens ./ai/chat hade gått till molnet.
App-sandbox skickar nu fälten den hittar i koden (`kallkod_falt`); de kan bara höja klassen.
"""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app import classification, project_md, reviews
from app.main import app
from app.routers.classification import KALLKOD_FALT

client = TestClient(app)


def _klassa(pid: str, beskrivning: str, **extra) -> dict:
    svar = client.post("/classification/classify-app",
                       json={"project_id": pid, "title": "App", "description": beskrivning, **extra})
    assert svar.status_code == 200
    return svar.json()


def _sparad(pid: str) -> str:
    return classification.extract_classification(project_md.read_project_md(pid)).value


def _pid() -> str:
    return f"import-{uuid.uuid4().hex[:8]}"


def test_planner_fallet_blir_personuppgift():
    pid = _pid()
    svar = _klassa(pid, "Planner-förberedaren", kallkod_falt=["e-post"])
    assert svar["klass"] == "personuppgift"
    assert _sparad(pid) == "personuppgift"
    assert svar["signals"]["kallkod"] == ["e-post"]
    assert "importerade källkoden har fält för e-post" in svar["rationale"]
    # Höjningen ska granskas av en människa, precis som när beskrivningen har signalord.
    assert svar["review_id"]
    assert svar["needs_confirmation"] is False


def test_utan_falt_som_forut():
    pid = _pid()
    svar = _klassa(pid, "Planner-förberedaren")
    assert svar["klass"] == "öppen"
    assert "kallkod" not in svar["signals"]


def test_oppen_lane_hedras_inte_med_personfalt():
    pid = _pid()
    svar = _klassa(pid, "Kontaktlista", requested_class="öppen", kallkod_falt=["namn", "telefon"])
    assert svar["klass"] == "personuppgift"


def test_kanslig_beskrivning_sanks_inte_av_falten():
    """Fälten ger ett golv på personuppgift. En beskrivning som redan säger känslig står kvar."""
    pid = _pid()
    svar = _klassa(pid, "Journal med diagnos", kallkod_falt=["namn"])
    assert svar["klass"] == "känslig"


def test_okanda_falt_ignoreras():
    """Bara kategorier ur listan räknas: fältet är ingen väg att skriva fri text i rationalen."""
    pid = _pid()
    svar = _klassa(pid, "Visa vädret", kallkod_falt=["<script>", "favoritfärg"])
    assert svar["klass"] == "öppen"
    assert "kallkod" not in svar["signals"]


def test_golvet_hanger_inte_pa_signalorden(monkeypatch):
    """En DS-Admin som tömmer signallistan ska inte kunna öppna en app med ett e-postfält."""
    monkeypatch.setattr(classification, "_signals_cfg",
                        lambda: {"personal": (), "sensitive": (), "collection": ()})
    pid = _pid()
    assert _klassa(pid, "Planner-förberedaren", kallkod_falt=["e-post"])["klass"] == "personuppgift"


def test_ett_senare_bygge_utan_falt_sanker_inte():
    """'Öppna & fortsätt redigera' skickar inga fält. Klassgolvet håller klassen."""
    pid = _pid()
    _klassa(pid, "Planner-förberedaren", kallkod_falt=["e-post"])
    assert _klassa(pid, "Planner-förberedaren")["klass"] == "personuppgift"
    assert _sparad(pid) == "personuppgift"


def test_listan_foljer_app_sandbox():
    """Samma kategorier som app-sandbox/app/kallsignaler.py KATEGORIER (testas där också)."""
    assert KALLKOD_FALT == ("personnummer", "namn", "e-post", "telefon", "hemadress", "födelsedatum")


def test_granskningen_far_signalerna():
    pid = _pid()
    svar = _klassa(pid, "Planner-förberedaren", kallkod_falt=["e-post", "namn"])
    rec = reviews.get_review(svar["review_id"])
    assert rec["klass"] == "personuppgift"
    assert rec["signals"]["kallkod"] == ["e-post", "namn"]
