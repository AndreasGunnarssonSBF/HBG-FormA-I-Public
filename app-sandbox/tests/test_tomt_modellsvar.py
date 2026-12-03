"""Tomt svar från en resonerande modell får ALDRIG se ut som ett svar.

Bakgrunden är skarp: `formai-cloud` är gpt-5.5 och tänker inom samma token-budget
som den svarar i. En svår uppgift med snäv budget gav HTTP 200, finish_reason
'length', reasoning_tokens = hela taket och NOLL tecken innehåll. Omvärlds-
bevakningen läste det som "hittade inget" och teg i veckor (2026-09-11).

Testerna är offline: de kollar payloaden vi skickar och tolkningen av svaret.
"""
import asyncio
import json

from app import ai_client


def test_reasoning_modell_far_eget_tankeutrymme(monkeypatch):
    """formai-cloud ska få reasoning_effort low + budget utöver anroparens."""
    skickat = {}

    class FakeResponse:
        headers = {"content-type": "application/json"}
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "hej"}, "finish_reason": "stop"}]}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            skickat.update(json or {})
            return FakeResponse()

    monkeypatch.setattr(ai_client.httpx, "AsyncClient", lambda **kw: FakeClient())
    asyncio.run(ai_client.chat([{"role": "user", "content": "hej"}], "formai-cloud", 0.4, 700))

    assert skickat["reasoning_effort"] == "low"
    assert skickat["max_tokens"] == 700 + ai_client.REASONING_RESERV


def test_lokal_modell_ror_vi_inte(monkeypatch):
    """Lokal modell: ingen reserv läggs på – budgeten ska vara exakt den begärda."""
    skickat = {}

    class FakeResponse:
        headers = {"content-type": "application/json"}
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "hej"}}]}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            skickat.update(json or {})
            return FakeResponse()

    monkeypatch.setattr(ai_client.httpx, "AsyncClient", lambda **kw: FakeClient())
    asyncio.run(ai_client.chat([{"role": "user", "content": "hej"}], "formai-coder", 0.2, 512))

    # formai-coder (Qwen3.8) RESONERAR som standard – det visade sig 2026-11-29. Budgeten ska
    # fortfarande vara exakt den begärda, men resonemanget stängs av så att den räcker.
    assert skickat["reasoning_effort"] == "none"
    assert skickat["max_tokens"] == 512


def test_tomt_svar_med_length_flaggas():
    """Det verkliga felläget: inget innehåll OCH avhugget vid taket."""
    svar = {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
    assert ai_client.svaret_tomt(svar) is True


def test_arligt_kort_svar_flaggas_inte():
    """Ett kort men färdigt svar är inte ett fel — annars larmar vi på friska svar."""
    assert ai_client.svaret_tomt(
        {"choices": [{"message": {"content": "Ja."}, "finish_reason": "stop"}]}) is False
    # Avhugget MEN med innehåll: användaren fick något, det är inte samma fel.
    assert ai_client.svaret_tomt(
        {"choices": [{"message": {"content": "Det bör..."}, "finish_reason": "length"}]}) is False
    # Tomt utan 'length' (t.ex. innehållsfilter) hanteras på annat håll.
    assert ai_client.svaret_tomt(
        {"choices": [{"message": {"content": ""}, "finish_reason": "content_filter"}]}) is False


def test_trasigt_svar_kraschar_inte():
    """Gatewayen kan svara med fel form — kontrollen får inte bli ett nytt fel."""
    for trasigt in ({}, {"choices": []}, {"choices": [None]}, {"error": "nej"},
                    json.loads("[]")):
        assert ai_client.svaret_tomt(trasigt) is False
