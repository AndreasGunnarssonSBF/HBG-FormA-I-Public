"""Pilotbeslut 2026-09-30: allt som klassas ÖPPET går till OpenAI GPT-5.5 (formai-cloud).

Felet som föranledde det (sett flera gånger): säkra lanen var låst till den lokala modellen
för icke-admins, även när innehållet var öppet. Appar märktes "Dataklass: öppen" men
byggdes lokalt, tog 6–7 min och höll den enda GPU-strömmen så att chatt, intranät och
transkript stod i kö. Nu begär båda lanes GPT-5.5 — och klassningsgrinden byter ned till
lokalt för allt som inte är öppet. Den grinden testas i test_runtime_modellgrind och i
policy (test_guard_model); här låses att vi BEGÄR rätt modell.
"""
import pytest
from fastapi.testclient import TestClient

from app import generate, main as m, policy_client
from app.config import settings
from app.routers import manage, runtime

ADMIN = {"X-Admin-Key": "test-admin"}
ANNA = {"X-Auth-Request-Email": "anna@exempelby.se"}
client = TestClient(m.app)


def test_standardmodellen_ar_gpt55():
    assert settings.ai_standard_model == "formai-cloud"
    assert manage.OPPEN_STANDARD == "formai-cloud"
    assert settings.ai_chat_model == "formai-coder"          # lokala fallbacken är orörd


@pytest.fixture()
def fangad(monkeypatch):
    """Fånga vilken modell bygget begär, utan att bygga något."""
    sett = {}

    async def falsk_sse(**kw):
        sett.update(kw)
        yield "data: {}\n\n"

    async def inte_admin(email):
        return False

    async def ingen_dagbok(*a, **k):
        return None

    monkeypatch.setattr(generate, "generate_sse", falsk_sse)
    monkeypatch.setattr(policy_client, "is_admin", inte_admin)
    monkeypatch.setattr(policy_client, "ensure_project_md", ingen_dagbok)
    return sett


@pytest.mark.parametrize("open_lane", [False, True])
@pytest.mark.parametrize("begard", ["formai-coder", "formai-frontier", None])
def test_icke_admin_begar_alltid_gpt55(fangad, open_lane, begard):
    """Båda lanes, och även en gammal flik som skickar formai-coder."""
    body = {"prompt": "Bygg en sida om organisationens sommarlovsaktiviteter", "open_lane": open_lane}
    if begard:
        body["model"] = begard
    r = client.post("/apps/app-prov/generate", json=body, headers={**ADMIN, **ANNA})
    assert r.status_code == 200, r.text
    assert fangad["model"] == "formai-cloud"
    assert fangad["open_lane"] is open_lane                  # lanen styr fortfarande prompt/CSP


def test_admin_far_valja_lokalt(fangad, monkeypatch):
    async def ar_admin(email):
        return True
    monkeypatch.setattr(policy_client, "is_admin", ar_admin)
    client.post("/apps/app-prov/generate", json={"prompt": "x", "model": "formai-coder"}, headers={**ADMIN, **ANNA})
    assert fangad["model"] == "formai-coder"


# ---- Byggda appars ./ai/chat --------------------------------------------------------------

@pytest.mark.anyio
async def test_oppen_app_utan_modell_far_gpt55(monkeypatch):
    monkeypatch.setattr(runtime, "_dataklass", lambda pid: "öppen")

    async def tillatna(k):
        return (["formai-coder", "formai-cloud", "formai-frontier"], "formai-cloud")
    monkeypatch.setattr(runtime.policy_client, "tillatna_modeller", tillatna)
    assert await runtime._modell_for_klassen("app-x", settings.ai_standard_model) == "formai-cloud"


@pytest.mark.anyio
async def test_intern_app_nedgraderas_till_lokalt(monkeypatch):
    monkeypatch.setattr(runtime, "_dataklass", lambda pid: "intern")

    async def tillatna(k):
        return (["formai-coder"], "formai-coder")
    monkeypatch.setattr(runtime.policy_client, "tillatna_modeller", tillatna)
    assert await runtime._modell_for_klassen("app-x", settings.ai_standard_model) == "formai-coder"


# ---- Byggdagbokens översikt ------------------------------------------------------------------

@pytest.mark.anyio
@pytest.mark.parametrize("svar, vantat", [
    ({"changed": False, "klass": "öppen"}, "formai-cloud"),
    ({"changed": True, "effective_model": "formai-coder", "klass": "personuppgift"}, "formai-coder"),
    (None, "formai-coder"),                                           # policy nere → lokalt
])
async def test_oversikten_foljer_klassningen(monkeypatch, svar, vantat):
    class Svar:
        status_code = 200 if svar is not None else 503

        def json(self):
            return svar or {}

    class Klient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *e):
            return False

        async def post(self, url, json=None):
            return Svar()

    monkeypatch.setattr(policy_client.settings, "policy_url", "http://policy:8000")
    monkeypatch.setattr(policy_client.httpx, "AsyncClient", Klient)
    assert await policy_client._modell_for_text("Titel\nBeskrivning", "formai-cloud") == vantat
