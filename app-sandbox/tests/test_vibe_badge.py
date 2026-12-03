"""Tester för "Vibekodad app"-märket på serverade appar.

Märket sätts vid servering (runtime.serve), inte vid bygget — poängen är att det
gäller ALLA appar direkt, även de som byggdes innan märkningen fanns, och att en
app inte kan bygga bort det. Testerna vaktar just det: HTML märks, statiska filer
lämnas orörda, och CSP:n följer med som förut.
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


def _publicera(pid, monkeypatch, html="<html><body><h1>Hej</h1></body></html>", extra=None):
    """Registrera appen och lägg filerna där servern letar (dist/)."""
    monkeypatch.setattr(m.hd, "provision", _fake_provision)
    r = client.post(f"/apps/{pid}", json={"title": pid}, headers={**ADMIN, **ANNA})
    assert r.status_code == 200, r.text
    root = runtime._app_root(pid)
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(html)
    for namn, innehall in (extra or {}).items():
        with open(os.path.join(root, namn), "w", encoding="utf-8") as fh:
            fh.write(innehall)
    return root


def test_html_far_vibekodad_markning(monkeypatch):
    _publicera("markt-app", monkeypatch)
    r = client.get("/app/markt-app/", headers=ADMIN)
    assert r.status_code == 200
    assert "Vibekodad app" in r.text
    # Märket ska ligga sist i body — inte före appens eget innehåll.
    assert r.text.index("<h1>Hej</h1>") < r.text.index("Vibekodad app")
    # CSP:n får inte tappas bort när HTML går via HTMLResponse i stället för FileResponse.
    # Sedan 2026-11-21 (F-SAK-06) låst till appens egen sökväg i stället för 'self'.
    assert "connect-src https://markt-app-app.formai.example/app/markt-app/" in r.headers["content-security-policy"]


def test_statiska_filer_lamnas_orerda(monkeypatch):
    css = "body { color: red; }"
    _publicera("css-app", monkeypatch, extra={"style.css": css})
    r = client.get("/app/css-app/style.css", headers=ADMIN)
    assert r.status_code == 200
    assert r.text == css and "Vibekodad" not in r.text


def test_html_utan_body_tagg_marks_anda(monkeypatch):
    _publicera("naken-app", monkeypatch, html="<h1>Bara detta</h1>")
    r = client.get("/app/naken-app/", headers=ADMIN)
    assert "Vibekodad app" in r.text


def test_markningen_dubbleras_inte():
    en_gang = runtime._with_badge("<html><body>x</body></html>")
    assert en_gang.count("Vibekodad app") == 1
    assert runtime._with_badge(en_gang) == en_gang
