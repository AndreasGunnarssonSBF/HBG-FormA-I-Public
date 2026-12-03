"""litellm-gateway-klient (OpenAI-kompatibel) med tool-use, för agent-loopen.

Samma mönster som app-sandbox/app/ai_client.py (Bearer-nyckel mot
http://litellm:4000/v1/chat/completions) — men med `tools` för funktionsanrop
och stöd för bild (vision) i användarmeddelandet.
"""
from __future__ import annotations

import os

import httpx

from .llm_user import pseudonym

GATEWAY_BASE_URL = os.environ.get("GATEWAY_BASE_URL", "http://litellm:4000/v1")
# Chat körs med felfixarens SCOPE:ade virtuella nyckel (endast formai-frontier, egen budget) —
# ALDRIG master-nyckeln. Föredra GATEWAY_API_KEY; behåll LITELLM_MASTER_KEY som bakåt-
# kompatibel fallback (i äldre uppsättning bar den env-variabeln den virtuella nyckelns värde).
GATEWAY_API_KEY = (os.environ.get("GATEWAY_API_KEY") or os.environ.get("LITELLM_MASTER_KEY") or "").strip()
MODEL = os.environ.get("FIXER_MODEL", "formai-frontier")
TIMEOUT_SEC = float(os.environ.get("FIXER_GATEWAY_TIMEOUT_SEC", "180"))


class GatewayError(RuntimeError):
    pass


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {GATEWAY_API_KEY}",
        "Content-Type": "application/json",
    }


def chat(messages: list[dict], tools: list[dict] | None = None,
         max_tokens: int = 4096, temperature: float = 0,
         user_email: str | None = None, tool_choice: str = "auto") -> dict:
    """Ett varv chat/completions. Returnerar hela JSON-svaret (choices[0].message
    kan ha `content` och/eller `tool_calls`).

    user_email = den som gjorde felanmälan; skickas som PSEUDONYM i `user` (llm_user.py).
    En agent-loop kan kosta många varv på Opus — varje varv ska gå att härleda till en
    anmälan, annars syns bara en klump på felfixarens nyckel.
    """
    url = GATEWAY_BASE_URL.rstrip("/") + "/chat/completions"
    payload: dict = {
        "model": MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "user": pseudonym(user_email),
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice
    try:
        with httpx.Client(timeout=TIMEOUT_SEC) as c:
            r = c.post(url, json=payload, headers=_headers())
    except httpx.HTTPError as e:
        raise GatewayError(f"kunde inte nå gatewayen ({GATEWAY_BASE_URL}): {e}") from e
    if r.status_code != 200:
        raise GatewayError(f"gateway {r.status_code}: {r.text[:500]}")
    return r.json()


def image_content_block(image_bytes: bytes, mime: str = "image/png") -> dict:
    """OpenAI-format image_url-block (base64 data-URI) för vision-anrop."""
    import base64
    b64 = base64.b64encode(image_bytes).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
