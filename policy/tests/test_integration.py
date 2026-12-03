"""Integrationstester för policy-tjänstens HTTP-kontrakt.

Använder httpx.MockTransport för att simulera gatewayen (LiteLLM) och Eneo —
deterministiskt, utan nätverk och utan GPU. Verifierar att vår klientkod skickar
rätt anrop och tolkar svaren rätt, samt att deploy-grinden hänger ihop."""
from __future__ import annotations

import asyncio
import json

import httpx
from fastapi.testclient import TestClient

from app import eneo, gateway, project_md
from app.config import settings
from app.eneo import ReviewResult
from app.main import app

FULL_MD = (
    "# App\n"
    "## Syfte\nEn app.\n"
    "## Datahantering\nDataklass: intern\nIntern data.\n"
    "## Beroenden\nReact.\n"
    "## Köra lokalt\nnpm run dev.\n"
    "## Ändringslogg\n- 2026-06-03: skapad\n"
)


def _mock_async_client(monkeypatch, module, handler):
    """Byt ut module.httpx.AsyncClient mot en som använder MockTransport."""
    real_client = httpx.AsyncClient

    def factory(*args, **kwargs):
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(module.httpx, "AsyncClient", factory)


# ---- gateway.py (bildgenerering via LiteLLM) --------------------------------

def test_generate_image_calls_correct_endpoint(monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"data": [{"b64_json": "AAAA"}]})

    _mock_async_client(monkeypatch, gateway, handler)
    settings.gateway_base_url = "http://litellm:4000/v1"
    settings.gateway_api_key = "sk-test"
    settings.image_model = "formai-image"

    res = asyncio.run(gateway.generate_image("en stuga", size="512x512", n=2))

    assert res["data"][0]["b64_json"] == "AAAA"
    assert captured["url"].endswith("/v1/images/generations")
    assert captured["body"]["model"] == "formai-image"
    assert captured["body"]["n"] == 2
    assert captured["auth"] == "Bearer sk-test"


# ---- eneo.py (granskning av project.md) -------------------------------------

def _eneo_config(assistant: str = "a-1", service: str = ""):
    settings.eneo_base_url = "http://eneo.local"
    settings.eneo_api_key = "key"
    settings.eneo_assistant_id = assistant
    settings.eneo_service_id = service


def test_eneo_skipped_when_not_configured():
    settings.eneo_base_url = ""
    settings.eneo_api_key = ""
    r = asyncio.run(eneo.review_project_md(FULL_MD))
    assert r.reviewed is False
    assert r.verdict == "skipped"


def test_eneo_skipped_without_assistant_or_service():
    """Nyckel + adress räcker inte — Eneo behöver veta VILKEN resurs som granskar."""
    _eneo_config(assistant="", service="")
    r = asyncio.run(eneo.review_project_md(FULL_MD))
    assert r.reviewed is False
    assert r.verdict == "skipped"


def test_eneo_pass_via_assistant(monkeypatch):
    """Eneos assistent-API: POST /assistants/{id}/sessions/ -> {"answer": ...}."""
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers.get("x-api-key")
        captured["body"] = json.loads(request.content)
        content = json.dumps({"verdict": "pass", "feedback": "Ser bra ut."})
        return httpx.Response(200, json={"answer": content, "session_id": "s-1"})

    _mock_async_client(monkeypatch, eneo, handler)
    _eneo_config()

    r = asyncio.run(eneo.review_project_md(FULL_MD))
    assert r.reviewed is True
    assert r.verdict == "pass"
    assert "bra" in r.feedback.lower()
    # Rätt väg, rätt autentisering, och strömning avstängd.
    assert captured["url"] == "http://eneo.local/api/v1/assistants/a-1/sessions/"
    assert captured["key"] == "key"
    assert captured["body"]["stream"] is False
    assert "Datahantering" in captured["body"]["question"]


def test_eneo_pass_via_service(monkeypatch):
    """Eneos service-API: POST /services/{id}/run/ -> {"output": ...}."""
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        # En service med json_schema svarar med ett färdigt objekt.
        return httpx.Response(200, json={"output": {"verdict": "pass", "feedback": "Ok."}})

    _mock_async_client(monkeypatch, eneo, handler)
    _eneo_config(assistant="", service="s-9")

    r = asyncio.run(eneo.review_project_md(FULL_MD))
    assert r.verdict == "pass"
    assert captured["url"] == "http://eneo.local/api/v1/services/s-9/run/"
    assert "input" in captured["body"]


def test_eneo_fail(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        content = json.dumps({"verdict": "fail", "feedback": "Datahantering otydlig."})
        return httpx.Response(200, json={"answer": content})

    _mock_async_client(monkeypatch, eneo, handler)
    _eneo_config()

    r = asyncio.run(eneo.review_project_md(FULL_MD))
    assert r.verdict == "fail"


def test_eneo_tolererar_text_runt_json(monkeypatch):
    """Assistenter svarar ofta med kodstaket eller en inledande mening."""
    def handler(request: httpx.Request) -> httpx.Response:
        svar = (
            "Här är min bedömning:\n"
            "```json\n"
            '{"verdict": "fail", "feedback": "Saknar dataklass."}\n'
            "```"
        )
        return httpx.Response(200, json={"answer": svar})

    _mock_async_client(monkeypatch, eneo, handler)
    _eneo_config()

    r = asyncio.run(eneo.review_project_md(FULL_MD))
    assert r.reviewed is True
    assert r.verdict == "fail"
    assert "dataklass" in r.feedback.lower()


# ---- deploy-grinden (REST, hela kedjan struktur + Eneo) ---------------------

def test_deploy_gate_allows_complete_project(monkeypatch, tmp_path):
    settings.projects_dir = str(tmp_path)
    project_md.write_project_md("p-ok", FULL_MD)

    async def fake_review(content: str) -> ReviewResult:
        return ReviewResult(False, "skipped", "")

    monkeypatch.setattr("app.main.eneo.review_project_md", fake_review)

    client = TestClient(app)
    r = client.post("/deploy-gate/p-ok")
    assert r.status_code == 200
    assert r.json()["allowed"] is True


def test_deploy_gate_blocks_incomplete_project(monkeypatch, tmp_path):
    settings.projects_dir = str(tmp_path)
    project_md.write_project_md("p-bad", "# App\n## Syfte\nNågot.\n")

    client = TestClient(app)
    r = client.post("/deploy-gate/p-bad")
    assert r.status_code == 200
    assert r.json()["allowed"] is False
