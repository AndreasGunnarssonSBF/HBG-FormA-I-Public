"""Cf-Access-headern ger ingen identitet i app-sandbox (kodgenomgången 2026-11-21, F-SAK-01).

Bevisat lokalt före rättningen: en främling utan cookie som skickade ägarens adress i
`Cf-Access-Authenticated-User-Email` släpptes in i en privat app (grinden 204) och blev
"ägare" på /me. X-Auth-Request-Email skyddas i stället av Traefik-middlewaren
strip-identity (vaktas av policy/tests/test_traefik_identitet.py)."""
import asyncio

from fastapi.testclient import TestClient

from app import _common
from app import main as m

ADMIN = {"X-Admin-Key": "test-admin"}


def test_cf_access_ensam_ar_ingen_identitet(monkeypatch):
    async def _ingen(cookie):
        return ""
    monkeypatch.setattr(_common, "_email_ur_sso_session", _ingen)
    assert asyncio.run(_common._identitet(None, "agare@exempelby.se", None)) == ""


def test_grinden_slapper_inte_in_forfalskad_cf_access(monkeypatch):
    async def _ingen(cookie):
        return ""

    async def _prov(project_id):
        return {"project_id": project_id, "project_key": f"pk_{project_id}"}
    monkeypatch.setattr(_common, "_email_ur_sso_session", _ingen)
    monkeypatch.setattr(m.hd, "provision", _prov)
    c = TestClient(m.app)
    r = c.post("/apps/cf-privat", json={"title": "x"},
               headers={**ADMIN, "X-Auth-Request-Email": "anna@exempelby.se"})
    assert r.status_code == 200, r.text
    g = c.get("/access/gate", follow_redirects=False, headers={
        "X-Forwarded-Uri": "/app/cf-privat/", "X-Forwarded-Host": "forma.formai.example",
        "Cf-Access-Authenticated-User-Email": "anna@exempelby.se"})
    assert g.status_code == 303, "förfalskad Cf-Access-header släpptes in"
