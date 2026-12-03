"""Admin-listan över intyganden om chefssamtal (2026-11-11)."""
from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from app import policy_client
from app._common import reg, settings
from app.main import app

client = TestClient(app)
NYCKEL = {"X-Admin-Key": "test-admin"}


@pytest.fixture(autouse=True)
def _admin(monkeypatch):
    async def _ar_admin(e):
        return e == "admin@exempelby.se"
    monkeypatch.setattr(policy_client, "is_admin", _ar_admin)
    fil = os.path.join(settings.apps_dir, "_chefsbekraftelser.jsonl")
    reg.upsert("chef-lista-app", "Lekplatskartan", "nyckel", owner_email="anna@exempelby.se")
    with open(fil, "w", encoding="utf-8") as f:
        f.write(json.dumps({"app_id": "chef-lista-app", "user": "anna@exempelby.se", "tid": "2026-11-11T08:00:00+00:00", "version": "1"}) + "\n")
        f.write("trasig rad\n")
        f.write(json.dumps({"app_id": "borta", "user": "bo@exempelby.se", "tid": "2026-11-11T09:00:00+00:00", "version": "1"}) + "\n")
    yield
    os.remove(fil)


def test_admin_ser_listan_nyast_forst_med_appens_namn():
    r = client.get("/apps/_chefsbekraftelser", headers={**NYCKEL, "X-Auth-Request-Email": "admin@exempelby.se"})
    assert r.status_code == 200
    rader = r.json()["rader"]
    assert [x["user"] for x in rader] == ["bo@exempelby.se", "anna@exempelby.se"]
    assert rader[1]["app_titel"] == "Lekplatskartan" and rader[0]["app_finns"] is False


@pytest.mark.parametrize("headers", [
    {**NYCKEL, "X-Auth-Request-Email": "anna@exempelby.se"},
    NYCKEL,                                  # nyckeln ensam (nginx lägger på den åt alla) räcker inte
])
def test_andra_nekas(headers):
    assert client.get("/apps/_chefsbekraftelser", headers=headers).status_code == 403
