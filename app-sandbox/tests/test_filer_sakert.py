"""Uppladdade filer får inte bli lagrad XSS, och appar får inte anropa plattformen.

Kodgenomgången 2026-11-21:
  * F-SAK-05: en fil med Content-Type text/html serverades som HTML från plattformens
    ursprung, utan CSP/nosniff – skript körde med den drabbades SSO-cookie.
  * F-SAK-06: appens CSP hade connect-src 'self' = hela plattformen (/admin, /apps …).
"""
from fastapi.testclient import TestClient

from app import main as m
from app.routers import runtime

ADMIN = {"X-Admin-Key": "test-admin"}
AGARE = {"X-Auth-Request-Email": "anna@exempelby.se"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
client = TestClient(m.app)


def _app_med_fil(monkeypatch, pid: str, innehall: bytes, typ: str):
    async def _prov(project_id):
        return {"project_id": project_id, "project_key": f"pk_{project_id}"}

    async def _hamta(project_id, project_key, file_id):
        return 200, innehall, typ
    monkeypatch.setattr(m.hd, "provision", _prov)
    monkeypatch.setattr(runtime.hd, "download_file", _hamta)
    r = client.post(f"/apps/{pid}", json={"title": pid}, headers={**ADMIN, **AGARE})
    assert r.status_code == 200, r.text
    return client.get(f"/app/{pid}/files/f1", headers=AGARE)


def test_html_fil_laddas_ned_och_kor_inte(monkeypatch):
    r = _app_med_fil(monkeypatch, "fil-html", b"<script>alert(1)</script>", "text/html")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/octet-stream")
    assert r.headers["content-disposition"] == "attachment"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in r.headers["content-security-policy"]


def test_svg_raknas_som_farlig(monkeypatch):
    r = _app_med_fil(monkeypatch, "fil-svg", b"<svg onload=alert(1)>", "image/svg+xml")
    assert r.headers["content-type"].startswith("application/octet-stream")
    assert r.headers["content-disposition"] == "attachment"


def test_riktig_bild_visas_inline(monkeypatch):
    r = _app_med_fil(monkeypatch, "fil-png", PNG, "image/png")
    assert r.headers["content-type"] == "image/png"
    assert r.headers["content-disposition"] == "inline"


def test_falsk_bild_laddas_ned(monkeypatch):
    r = _app_med_fil(monkeypatch, "fil-falsk", b"<html>inte en bild</html>", "image/png")
    assert r.headers["content-type"].startswith("application/octet-stream")
    assert r.headers["content-disposition"] == "attachment"


def test_app_csp_lases_till_appens_egen_sokvag():
    csp = runtime._csp_for("min-app")
    assert "connect-src 'self'" not in csp
    # Eget ursprung (F-SAK-06): appens egen värd, inte plattformens.
    assert "connect-src https://min-app-app.formai.example/app/min-app/;" in csp
    assert "form-action https://min-app-app.formai.example/app/min-app/" in csp
    assert "forma.formai.example/app/" not in csp
    # Förhandsvisningen i Skapa ramar in appen över ursprungsgränsen.
    assert "frame-ancestors 'self' https://forma.formai.example https://skapa.formai.example" in csp
