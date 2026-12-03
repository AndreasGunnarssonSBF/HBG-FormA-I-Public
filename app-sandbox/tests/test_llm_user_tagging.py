"""Kostnadsuppföljning per användare (`user` → LiteLLM end_user).

Två saker ska hålla, annars går uppföljningen inte att lita på:
  1) Varje gateway-anrop bär ett `user`-fält — utan det klumpas all spend på nyckeln.
  2) Fältet innehåller en PSEUDONYM, aldrig e-postadressen. `user` vidarebefordras till
     moln-leverantören, och en kommun-e-post är personuppgift.
"""
import asyncio

from app import ai_client, generate
from app.llm_user import ANONYMOUS, SYSTEM, pseudonym

EMAIL = "Anna.Andersson@exempelby.se"


class _Resp:
    status_code = 200
    headers = {"content-type": "application/json"}

    def json(self):
        return {"choices": [{"message": {"content": "ok"}}]}


class _Client:
    """Fångar payloaden i stället för att gå ut på nätet."""

    def __init__(self, sink):
        self._sink = sink

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, json=None, headers=None):
        self._sink.update(json or {})
        return _Resp()


def _capture(monkeypatch, module):
    sink: dict = {}
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda *a, **kw: _Client(sink))
    return sink


def test_chat_sends_pseudonym_not_email(monkeypatch):
    sink = _capture(monkeypatch, ai_client)
    asyncio.run(ai_client.chat([{"role": "user", "content": "hej"}], "formai-coder", 0.2, 100,
                               user_email=EMAIL))
    assert sink["user"] == pseudonym(EMAIL)
    assert "@" not in sink["user"] and "anna" not in sink["user"].lower()


def test_embed_sends_pseudonym(monkeypatch):
    sink = _capture(monkeypatch, ai_client)
    asyncio.run(ai_client.embed(["text"], "formai-embed", user_email=EMAIL))
    assert sink["user"] == pseudonym(EMAIL)


def test_missing_identity_gets_own_bucket(monkeypatch):
    """Anrop utan identitet ska hamna i en EGEN post, inte tyst försvinna: en växande
    formai-okand betyder att någon väg glömt skicka vidare användaren."""
    sink = _capture(monkeypatch, ai_client)
    asyncio.run(ai_client.chat([{"role": "user", "content": "hej"}], "formai-coder", 0.2, 100))
    assert sink["user"] == ANONYMOUS


def test_system_label_passes_through():
    """Systemjobb (byggdagboken) taggas med sin etikett, inte som en hashad person."""
    assert pseudonym(SYSTEM) == SYSTEM


def test_build_stream_tags_user(monkeypatch):
    """Byggen är den dyraste vägen (frontier + långa prompter) — SSE-payloaden måste bära
    pseudonymen, annars är det just den kostnaden vi inte kan härleda."""
    seen: dict = {}

    async def fake_effective(description, requested, requested_class=None, etiketter=None, project_id=None):
        return "formai-coder", "öppen"

    class _Stream:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def aiter_lines(self):
            yield "data: [DONE]"

    class _StreamClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def stream(self, method, url, json=None, headers=None):
            seen.update(json or {})
            return _Stream()

    monkeypatch.setattr(generate, "_effective_model", fake_effective)
    monkeypatch.setattr(generate.httpx, "AsyncClient", lambda *a, **kw: _StreamClient())

    async def _drain():
        async for _ in generate.generate_sse(prompt="bygg en app", model="formai-coder",
                                             app_id="p1", user=EMAIL):
            pass

    asyncio.run(_drain())
    assert seen.get("user") == pseudonym(EMAIL)
    assert "@" not in seen.get("user", "@")
