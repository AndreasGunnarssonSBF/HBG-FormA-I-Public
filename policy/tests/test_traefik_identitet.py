"""Identiteten får bara komma från SSO – aldrig från en header som klienten själv skickar.

Kodgenomgången 2026-11-21 (F-SAK-01/02/03, bevisat lokalt):
  * Traefik släpper igenom klientens `X-Auth-Request-Email` och `Cf-Access-…` oförändrade.
  * Cloudflare tar inte bort dem (Access står på Bypass för forma/skapa/fix).
  * Under /app/ (routern `apps`) finns ingen SSO-middleware alls → vem som helst kunde bli
    appens ägare. I policy vann Cf-Access-headern → en inloggad användare kunde bli admin.

Skyddet är två lager, och båda vaktas här:
  1. Traefik-middlewaren `strip-identity` står FÖRST på varje router och tömmer headrarna.
  2. policy läser bara X-Auth-Request-Email (som sso-headers skriver efter tömningen).

Compose-testerna läser filerna i repo-roten; i en container utan dem hoppas de över.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import _common
from app.main import app

ROT = Path(__file__).resolve().parents[2]
# Samma ordning som driftkommandot: senare fil vinner (overlay).
DRIFTFILER = [
    ROT / "docker-compose.yml",
    ROT / "deploy/skapa/compose.skapa.yml",
    ROT / "deploy/cutover/compose.forma-ui.yml",
    ROT / "deploy/felfixare/compose.felfixare.yml",
    ROT / "deploy/sso/compose.sso.yml",
]
IDENTITETSHEADERS = {
    "X-Auth-Request-Email", "X-Auth-Request-User", "X-Auth-Request-Access-Token",
    "Cf-Access-Authenticated-User-Email", "Cf-Access-Jwt-Assertion",
}
# Routrar som är avstängda med traefik.enable=false (tjänsten bolt).
AVSTANGDA = {"bolt"}

_RAD = re.compile(r'"traefik\.http\.routers\.([a-z0-9-]+)\.(rule|middlewares)=(.*)"\s*$')
_STRIP = re.compile(r'"traefik\.http\.middlewares\.strip-identity\.headers\.customrequestheaders\.([A-Za-z-]+)=(.*)"')


def _routrar() -> dict[str, dict[str, str]]:
    ut: dict[str, dict[str, str]] = {}
    for fil in DRIFTFILER:
        for rad in fil.read_text(encoding="utf-8").splitlines():
            m = _RAD.search(rad.strip())
            if m:
                ut.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
    return ut


saknas_filer = not all(f.exists() for f in DRIFTFILER)


@pytest.mark.skipif(saknas_filer, reason="compose-filerna finns inte i containern")
def test_varje_router_borjar_med_strip_identity():
    fel = []
    for namn, r in _routrar().items():
        if namn in AVSTANGDA or "rule" not in r:
            continue
        kedja = [m.strip() for m in r.get("middlewares", "").split(",") if m.strip()]
        if not kedja or kedja[0] != "strip-identity@docker":
            fel.append(f"{namn}: {kedja or 'inga middlewares'}")
    assert not fel, "Routrar utan strip-identity FÖRST (klienten kan förfalska identitet):\n" + "\n".join(fel)


@pytest.mark.skipif(saknas_filer, reason="compose-filerna finns inte i containern")
def test_strip_identity_tommer_alla_identitetsheaders():
    text = "\n".join(f.read_text(encoding="utf-8") for f in DRIFTFILER)
    tomda = {m.group(1) for m in _STRIP.finditer(text) if m.group(2) == ""}
    assert IDENTITETSHEADERS <= tomda, f"strip-identity saknar: {sorted(IDENTITETSHEADERS - tomda)}"


def test_cf_access_ger_ingen_identitet():
    assert _common._current_user("admin@exempelby.se", None) == ""
    assert _common._current_user("admin@exempelby.se", "vanlig@exempelby.se") == "vanlig@exempelby.se"


def test_forfalskad_cf_access_ger_inte_admin(monkeypatch):
    admin = "admin.test@exempelby.se"
    monkeypatch.setattr(_common, "is_admin", lambda e: e == admin)
    c = TestClient(app)
    vanlig = {"X-Auth-Request-Email": "vanlig.test@exempelby.se"}
    assert c.get("/consents", headers=vanlig).status_code == 403
    r = c.get("/consents", headers={**vanlig, "Cf-Access-Authenticated-User-Email": admin})
    assert r.status_code == 403, "förfalskad Cf-Access-header gav admin-åtkomst"
    assert c.get("/consents", headers={"X-Auth-Request-Email": admin}).status_code == 200
