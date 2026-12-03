"""K-2 (kodgenomgången 2026-11-21): en byggprompt med FAKTISKA personuppgifter höjer appens
sparade klass, så att nästa ändring inte går till molnet med historiken och appens kod.

Bara hårda träffar höjer (ämnesord gör det inte — felet från 2026-09-25), höjningen sänker
aldrig, och bara interna anrop (utan identitetsheader) får skriva.
"""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app import classification, project_md
from app.main import app

client = TestClient(app)


def _ny_app(klass: str) -> str:
    pid = f"hoj-{uuid.uuid4().hex[:8]}"
    project_md.ensure_project_md(pid, "App")
    project_md.write_project_md(pid, classification.set_classification(
        project_md.read_project_md(pid), klass))
    return pid


def _sparad(pid: str) -> str:
    return classification.extract_classification(project_md.read_project_md(pid)).value


def _iteration(pid: str, app_klass: str, text: str, headers: dict | None = None) -> dict:
    r = client.post("/classification/iteration", headers=headers or {},
                    json={"app_klass": app_klass, "text": text, "requested_model": "formai-cloud",
                          "project_id": pid})
    assert r.status_code == 200
    return r.json()


def test_iteration_med_personnummer_hojer_appens_klass():
    pid = _ny_app("öppen")
    svar = _iteration(pid, "öppen", "Lägg in Anna, 19850312-1234, i listan.")
    assert svar["app_klass_hojd"] == "personuppgift"
    assert _sparad(pid) == "personuppgift"
    # Nästa, harmlösa ändring: appens klass är nu golvet → lokal modell.
    nasta = _iteration(pid, _sparad(pid), "Gör knappen blå.")
    assert nasta["klass"] == "personuppgift"
    assert nasta["effective_model"] != "formai-cloud"


def test_halsoord_hojer_till_kanslig():
    pid = _ny_app("intern")
    assert _iteration(pid, "intern", "Patienten har diabetes, lägg till det.")["app_klass_hojd"] == "känslig"
    assert _sparad(pid) == "känslig"


def test_amnesord_hojer_inte():
    """En app OM dataskydd ska fortsätta kunna byggas i molnet (felet 2026-09-25)."""
    pid = _ny_app("öppen")
    svar = _iteration(pid, "öppen", "Lägg till en bild om personuppgifter och GDPR.")
    assert svar["app_klass_hojd"] is None
    assert _sparad(pid) == "öppen"


def test_hojning_sanker_aldrig():
    pid = _ny_app("känslig")
    assert _iteration(pid, "känslig", "Mejla anna@example.com.")["app_klass_hojd"] is None
    assert _sparad(pid) == "känslig"


def test_anrop_utifran_far_inte_hoja():
    """Inloggade når /classification utifrån; de får inte kunna avpublicera någon annans app."""
    pid = _ny_app("öppen")
    svar = _iteration(pid, "öppen", "19850312-1234", headers={"X-Auth-Request-Email": "x@exempelby.se"})
    assert svar["app_klass_hojd"] is None
    assert _sparad(pid) == "öppen"


def test_guard_model_hojer_vid_forsta_bygget():
    pid = _ny_app("öppen")
    r = client.post("/classification/guard-model",
                    json={"description": "Register med Kalle, 19800101-1234.",
                          "requested_model": "formai-cloud", "project_id": pid})
    assert r.status_code == 200
    assert r.json()["app_klass_hojd"] == "personuppgift"
    assert _sparad(pid) == "personuppgift"


def test_guard_model_utan_project_id_skriver_inget():
    r = client.post("/classification/guard-model",
                    json={"description": "Register med 19800101-1234.", "requested_model": "formai-cloud"})
    assert r.status_code == 200 and r.json()["app_klass_hojd"] is None


def test_testdata_hojer_inte():
    """'Bygg med påhittade testdata' (2026-11-06) ska fortsätta fungera i molnet."""
    pid = _ny_app("öppen")
    text = f"Elevfrånvaro med påhittade namn. {classification.TESTDATA_MENING}"
    assert _iteration(pid, "öppen", text)["app_klass_hojd"] is None
    assert _sparad(pid) == "öppen"
