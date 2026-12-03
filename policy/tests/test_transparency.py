"""Tester för transparensmärkning (transparency.py + endpoints + integration)."""
import base64
from io import BytesIO

from fastapi.testclient import TestClient

from app import project_md, transparency
from app.main import app

client = TestClient(app)


def _png_bytes(color=(120, 130, 140)) -> bytes:
    from PIL import Image
    im = Image.new("RGB", (200, 120), color)
    buf = BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_standard_endpoint():
    s = client.get("/transparency/policy").json()
    assert "upplysning" in s and "bild_etikett" in s


def test_guidance_has_snippet():
    g = client.get("/transparency/guidance").json()
    assert "html_snippet" in g and g["regler"]


def test_produces_ai_content_detection():
    assert transparency.produces_ai_content("En app som genererar text åt användaren")
    assert not transparency.produces_ai_content("En app som bokar mötesrum")


def test_project_declares_marking():
    declared = "## Syfte\nx\nTransparens: AI-innehåll märks med en tydlig etikett."
    assert transparency.project_declares_marking(declared) is True
    assert transparency.project_declares_marking("## Syfte\nx") is False


def test_check_project_flags_generating_app_without_declaration():
    r = transparency.check_project("## Syfte\nEn chatbot som genererar svar.\n")
    assert r.needs_marking is True and r.declared is False and r.ok is False


def test_check_project_ok_when_declared():
    r = transparency.check_project(
        "## Syfte\nEn chatbot som genererar svar.\nTransparens: svar märks som AI-genererade."
    )
    assert r.ok is True


PROJECT = """# Sammanfattningsapp

## Syfte
En app som sammanfattar och genererar text åt handläggare.

## Datahantering
Dataklass: intern
Texter.

## Beroenden
inga

## Köra lokalt
docker compose up

## Ändringslogg
- 2026-06-15: skapad
"""


def test_deploy_gate_creates_transparency_flag(som_admin):
    project_md.write_project_md("tr-deploy", PROJECT)
    r = client.post("/deploy-gate/tr-deploy").json()
    assert r["transparency"]["needs_marking"] is True
    assert r["transparency"]["ok"] is False
    # Enforce=false i piloten → tillåts, men en flagga ska finnas i granskningsflödet.
    flags = client.get("/reviews", params={"status": "pending"}, headers=som_admin).json()["reviews"]
    assert any(f["project_id"] == "tr-deploy" and f["kind"] == "transparens" for f in flags)


def test_deploy_gate_no_duplicate_flags(som_admin):
    project_md.write_project_md("tr-dupe", PROJECT)
    client.post("/deploy-gate/tr-dupe")
    client.post("/deploy-gate/tr-dupe")
    flags = client.get("/reviews", params={"status": "pending"}, headers=som_admin).json()["reviews"]
    n = sum(1 for f in flags if f["project_id"] == "tr-dupe" and f["kind"] == "transparens")
    assert n == 1


def test_check_endpoint_with_content():
    r = client.post("/transparency/check", json={"content": "## Syfte\nGenererar bild.\n"}).json()
    assert r["needs_marking"] is True


def test_mark_png_embeds_metadata():
    raw = _png_bytes()
    out, marked = transparency.mark_png_bytes(raw)
    assert marked is True
    from PIL import Image
    im = Image.open(BytesIO(out))
    # Metadata ska finnas inbäddad.
    assert im.info.get("AI-Generated") == "true"
    assert "FormA(I)" in im.info.get("Comment", "")


def test_mark_image_payload_marks_b64():
    raw = _png_bytes()
    payload = {"data": [{"b64_json": base64.b64encode(raw).decode("ascii")}]}
    out = transparency.mark_image_payload(payload)
    assert out["ai_generated"] is True
    assert out["marked_images"] == 1
    assert out["data"][0]["ai_generated"] is True
    assert "disclosure" in out
