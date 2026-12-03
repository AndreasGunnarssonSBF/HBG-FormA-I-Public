"""Chefsbekräftelsen (POST /apps/{id}/chefsbekraftelse), nya onboardingen 2026-11-09.

Det som MÅSTE hålla:
  * ingen identitet → ingen rad. En anonym rad ser i efterhand ut som ett intygande
    utan att vara ett;
  * raden knyter PERSON till APP, och serverns egen tid står i den — klientens klocka
    går att ställa om;
  * filen ligger utanför app-mapparna, så den överlever att appen raderas och följer
    inte med när källkoden läses;
  * varje bekräftelse blir en egen rad (bygger man två appar syns båda).
"""
from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from app import main as m, policy_client

ADMIN = {"X-Admin-Key": "test-admin"}
ANNA = {**ADMIN, "X-Auth-Request-Email": "anna@exempelby.se"}

client = TestClient(m.app)
LOGG = os.path.join(m.settings.apps_dir, "_chefsbekraftelser.jsonl")


@pytest.fixture(autouse=True)
def ingen_admin(monkeypatch):
    async def nej(email):
        return False
    monkeypatch.setattr(policy_client, "is_admin", nej)


@pytest.fixture(autouse=True)
def tom_logg():
    if os.path.exists(LOGG):
        os.remove(LOGG)
    yield


def rader() -> list[dict]:
    if not os.path.exists(LOGG):
        return []
    with open(LOGG, encoding="utf-8") as fh:
        return [json.loads(r) for r in fh if r.strip()]


def bekrafta(pid: str, headers=ANNA, tid: str = "2026-11-09T10:00:00.000Z", version: str = "1"):
    return client.post(f"/apps/{pid}/chefsbekraftelse", headers=headers,
                       json={"bekraftad": tid, "version": version})


def test_raden_knyter_person_till_app_och_har_serverns_tid():
    r = bekrafta("chef-app-1")
    assert r.status_code == 200, r.text
    (rad,) = rader()
    assert rad["app_id"] == "chef-app-1"
    assert rad["user"] == "anna@exempelby.se"
    assert rad["version"] == "1"
    # Klientens tid sparas BREDVID serverns, inte i stället för.
    assert rad["bekraftad"] == "2026-11-09T10:00:00.000Z"
    assert rad["tid"] and rad["tid"] != rad["bekraftad"]


def test_utan_identitet_sparas_ingenting():
    r = bekrafta("chef-app-2", headers=ADMIN)
    assert r.status_code == 401
    assert rader() == []


def test_utan_nyckel_slapps_ingen_in():
    r = bekrafta("chef-app-3", headers={"X-Auth-Request-Email": "anna@exempelby.se"})
    assert r.status_code in (401, 403)
    assert rader() == []


def test_varje_bekraftelse_blir_en_egen_rad():
    assert bekrafta("chef-app-4").status_code == 200
    assert bekrafta("chef-app-5").status_code == 200
    assert [r["app_id"] for r in rader()] == ["chef-app-4", "chef-app-5"]


def test_loggen_ligger_utanfor_appmapparna():
    # Annars hade raden försvunnit med appen — och följt med när källkoden läses.
    assert bekrafta("chef-app-6").status_code == 200
    assert os.path.dirname(LOGG) == m.settings.apps_dir.rstrip(os.sep)
    assert not os.path.exists(os.path.join(m.settings.apps_dir, "chef-app-6", "_chefsbekraftelser.jsonl"))


def test_langa_falt_kapas():
    # Fälten kommer från webbläsaren. Loggen ska inte kunna fyllas med en lång sträng.
    r = bekrafta("chef-app-7", tid="x" * 500, version="y" * 500)
    assert r.status_code == 200
    (rad,) = rader()
    assert len(rad["bekraftad"]) <= 40 and len(rad["version"]) <= 20
