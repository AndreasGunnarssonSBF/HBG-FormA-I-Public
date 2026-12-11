"""AI-kostnaden i en byggd app bokas på den inloggade, aldrig på Cf-Access-headern (2026-12-11).

./ai/chat och ./ai/embed slog upp identiteten med _identitet (SSO-headern eller SSO-cookien)
men skickade sedan `x_auth_request_email or cf_access_authenticated_user_email` som
kostnadsidentitet. Utan inloggning (en publik app) blev det Cf-Access-headern, som bara kan
komma från klienten sedan Cloudflare Access kopplades bort."""
import pytest

from app.routers import runtime

ANNA, BO = "anna@exempelby.se", "bo@exempelby.se"


@pytest.fixture()
def bokat(monkeypatch):
    anrop: list = []

    async def app_ok(project_id, email=None):
        return {"project_id": project_id}

    async def chat(messages, model, temperature, max_tokens, user_email=None, reasoning_effort=None):
        anrop.append(user_email)
        return 200, {"choices": [{"message": {"content": "svar"}}]}

    async def embed(inputs, model, user_email=None):
        anrop.append(user_email)
        return 200, {"data": []}

    async def modell(project_id, onskad):
        return onskad

    async def larm(project_id, texter):
        return None

    monkeypatch.setattr(runtime, "_ai_app_or_404", app_ok)
    monkeypatch.setattr(runtime.ai, "chat", chat)
    monkeypatch.setattr(runtime.ai, "embed", embed)
    monkeypatch.setattr(runtime, "_modell_for_klassen", modell)
    monkeypatch.setattr(runtime, "_larma_om_pii", larm)
    return anrop


def _chat(x_auth, cf):
    body = runtime.AiChatReq(messages=[runtime.AiMessage(role="user", content="hej")])
    return runtime.ai_chat("app-x", body, x_auth_request_email=x_auth,
                           cf_access_authenticated_user_email=cf, cookie=None)


def _embed(x_auth, cf):
    return runtime.ai_embed("app-x", runtime.AiEmbedReq(input="hej"), x_auth_request_email=x_auth,
                            cf_access_authenticated_user_email=cf, cookie=None)


@pytest.mark.anyio
async def test_chat_bokas_pa_den_inloggade(bokat):
    await _chat(ANNA, BO)
    assert bokat == [ANNA]


@pytest.mark.anyio
async def test_chat_utan_inloggning_bokas_inte_pa_cf_headern(bokat):
    await _chat(None, BO)
    assert bokat == [""]


@pytest.mark.anyio
async def test_embed_bokas_pa_den_inloggade_och_aldrig_pa_cf_headern(bokat):
    await _embed(ANNA, BO)
    await _embed(None, BO)
    assert bokat == [ANNA, ""]
