"""Gateway-klient för byggda appars AI-anrop (F-45).

Appen i webbläsaren anropar ./ai/chat och ./ai/embed (relativt sin egen bas
/app/<id>/). app-sandbox vidarebefordrar hit till LiteLLM-gatewayen med den
virtuella nyckeln injicerad serverside — nyckeln når ALDRIG webbläsaren.
"""
from __future__ import annotations

import httpx

from .config import settings
from .llm_user import pseudonym
from .pii import guardrails_for


# Modeller som TÄNKER inom samma token-budget som de svarar i.
# `formai-cloud` är gpt-5.5. Dess resonemang dras från max_tokens, så en svår
# uppgift med snäv budget kan brinna upp hela utrymmet och lämna ett TOMT svar:
# HTTP 200, finish_reason='length', reasoning_tokens=max_tokens, content=''.
# Uppmätt 2026-09-11 i omvärldsbevakningen: 4000/4000 tokens till resonemang,
# noll tecken svar — och flödet läste det som "hittade inget" och teg i veckor.
# Byggda appar via ./ai/chat har samma exponering (1024 tokens i default).
REASONING_MODELS = {"formai-cloud"}
# Utrymme ATT TÄNKA PÅ, utöver det svarsutrymme anroparen bad om. Låg
# reasoning_effort håller sig normalt under några hundra tokens (mätt: 0–380).
REASONING_RESERV = 1500

# Resonemang för lokala modeller. Den lokala Qwen-modellen resonerar som standard och lade
# 1 300–1 900 av 2 048 token på det i Yttrandebehandling, så sammanfattningar tog 4–5 minuter
# och klipptes. Mätt 2026-11-29 på samma fråga: standard 25,7 s / 1 019 token, "none" 3,5 s /
# 134 token; i policy samma kvalitet på chatt, RAG, flöden och mötesanteckningar. Appens eget
# val (fältet reasoning_effort i ./ai/chat) gäller; utan val → settings.ai_lokalt_resonemang.
TILLATNA_RESONEMANG = {"none", "low", "medium", "high"}


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {settings.gateway_api_key}",
        "Content-Type": "application/json",
    }


def svaret_tomt(data: object) -> bool:
    """Tomt svar från en resonerande modell — sant när budgeten tog slut i tanken.

    Skiljer det från ett ärligt kort svar: innehållet är tomt OCH modellen slutade
    för att den slog i taket. Det ska aldrig tolkas som "modellen hade inget att säga".
    """
    try:
        val = data["choices"][0]                      # type: ignore[index]
        tomt = not str(val.get("message", {}).get("content") or "").strip()
        return bool(tomt and val.get("finish_reason") == "length")
    except (KeyError, IndexError, TypeError, AttributeError):
        return False


async def chat(messages: list[dict], model: str, temperature: float, max_tokens: int,
               user_email: str | None = None,
               reasoning_effort: str | None = None) -> tuple[int, object]:
    """OpenAI-kompatibel chat/completions mot gatewayen.

    user_email används BARA för att räkna fram pseudonymen i `user` (kostnad per person i
    LiteLLM:s spend-logg) — adressen skickas aldrig vidare. Se llm_user.py.
    """
    url = settings.gateway_base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "user": pseudonym(user_email),
    }
    if model in REASONING_MODELS:
        # Håll tänkandet kort OCH ge det eget utrymme, så att anroparens
        # svarsbudget blir kvar till själva svaret.
        payload["reasoning_effort"] = "low"
        payload["max_tokens"] = max_tokens + REASONING_RESERV
    elif reasoning_effort in TILLATNA_RESONEMANG:
        payload["reasoning_effort"] = reasoning_effort
    elif not guardrails_for(model) and (settings.ai_lokalt_resonemang or "").strip():
        # Lokal modell utan eget val: standardvärdet (byggdagbokens översikt, "Förbättra
        # beskrivningen" och appar som inte sätter fältet – alla med snålt svarsutrymme).
        payload["reasoning_effort"] = settings.ai_lokalt_resonemang.strip()
    # Spår C (C2): PII-maskning före moln (endast molnmodeller; lokal formai-coder maskas ej).
    # Regeln är centraliserad i pii.py (fail-safe: nya molnmodeller maskas per default).
    gr = guardrails_for(model)
    if gr:
        payload["guardrails"] = gr
    async with httpx.AsyncClient(timeout=120.0) as c:
        r = await c.post(url, json=payload, headers=_headers())
        ct = r.headers.get("content-type", "")
        return r.status_code, (r.json() if ct.startswith("application/json") else {"error": r.text})


async def transcribe(filename: str, content: bytes, content_type: str) -> tuple[int, object]:
    """Transkribera ljud med den LOKALA whisper-tjänsten (KB-Whisper, svensk).

    Går INTE via LiteLLM (gatewayen har ingen ljud-route) utan direkt till
    faster-whisper-server på formai-net, vars API är OpenAI-kompatibelt
    (`POST /v1/audio/transcriptions`). Inget ljud lämnar servern.

    `verbose_json` ger `segments` med tidsstämplar. OBS: ingen diarization —
    fältet `speaker` finns inte, det kräver en pyannote-sidovagn.
    """
    url = settings.whisper_url.rstrip("/") + "/v1/audio/transcriptions"
    files = {"file": (filename, content, content_type or "application/octet-stream")}
    form = {"model": settings.whisper_model, "response_format": "verbose_json"}
    # Långa möten på CPU tar tid — betydligt generösare timeout än chat/embed.
    async with httpx.AsyncClient(timeout=900.0) as c:
        # Ingen nyckel behövs: whisper är intern på formai-net och exponeras aldrig ut.
        r = await c.post(url, files=files, data=form)
        ct = r.headers.get("content-type", "")
        return r.status_code, (r.json() if ct.startswith("application/json") else {"error": r.text})


async def embed(inputs: list[str], model: str, user_email: str | None = None) -> tuple[int, object]:
    """OpenAI-kompatibel embeddings mot gatewayen (lokal formai-embed)."""
    url = settings.gateway_base_url.rstrip("/") + "/embeddings"
    payload = {"model": model, "input": inputs, "user": pseudonym(user_email)}
    async with httpx.AsyncClient(timeout=120.0) as c:
        r = await c.post(url, json=payload, headers=_headers())
        ct = r.headers.get("content-type", "")
        return r.status_code, (r.json() if ct.startswith("application/json") else {"error": r.text})
