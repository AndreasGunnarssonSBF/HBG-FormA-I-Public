"""./ai/chat: appen kan stänga av den lokala modellens resonemang (2026-11-29).

Yttrandebehandling tog 4–5 minuter per yttrande och fick avklippta svar eftersom Qwen
resonerade bort 1 300–1 900 av 2 048 token. reasoning_effort="none" mättes till 3,5 s mot
25,7 s på samma fråga. Utan fältet ska beteendet vara exakt som förut."""
import pytest

from app import ai_client


class _Svar:
    status_code = 200
    headers = {"content-type": "application/json"}

    def json(self):
        return {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}


@pytest.fixture()
def skickat(monkeypatch):
    payloads = []

    class Klient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            payloads.append(json)
            return _Svar()

    monkeypatch.setattr(ai_client.httpx, "AsyncClient", Klient)
    return payloads


@pytest.mark.anyio
async def test_lokal_modell_far_none(skickat):
    await ai_client.chat([{"role": "user", "content": "x"}], "formai-coder", 0, 100, reasoning_effort="none")
    assert skickat[0]["reasoning_effort"] == "none" and skickat[0]["max_tokens"] == 100


@pytest.mark.anyio
async def test_utan_falt_far_lokal_modell_standardvardet(skickat):
    """Byggdagbokens översikt och 'Förbättra beskrivningen' (700 token) och appar som inte
    sätter fältet fick tomma eller långsamma svar när resonemanget åt upp utrymmet."""
    await ai_client.chat([{"role": "user", "content": "x"}], "formai-coder", 0, 100)
    assert skickat[0]["reasoning_effort"] == "none"


@pytest.mark.anyio
async def test_appens_eget_val_vinner(skickat):
    await ai_client.chat([{"role": "user", "content": "x"}], "formai-coder", 0, 100, reasoning_effort="medium")
    assert skickat[0]["reasoning_effort"] == "medium"


@pytest.mark.anyio
async def test_tomt_standardvarde_skickar_inget(skickat, monkeypatch):
    monkeypatch.setattr(ai_client.settings, "ai_lokalt_resonemang", "")
    await ai_client.chat([{"role": "user", "content": "x"}], "formai-coder", 0, 100)
    assert "reasoning_effort" not in skickat[0]


@pytest.mark.anyio
async def test_okant_varde_ger_standardvardet(skickat):
    await ai_client.chat([{"role": "user", "content": "x"}], "formai-coder", 0, 100, reasoning_effort="max; drop")
    assert skickat[0]["reasoning_effort"] == "none"


@pytest.mark.anyio
async def test_molnmodellens_regel_ligger_fast(skickat):
    """gpt-5.5 behåller 'low' + reserv, oavsett vad appen ber om."""
    await ai_client.chat([{"role": "user", "content": "x"}], "formai-cloud", 1, 100, reasoning_effort="none")
    assert skickat[0]["reasoning_effort"] == "low" and skickat[0]["max_tokens"] == 100 + ai_client.REASONING_RESERV
