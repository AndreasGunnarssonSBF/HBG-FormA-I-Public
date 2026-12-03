from __future__ import annotations

import httpx

from .config import settings
from .llm_user import pseudonym

# Spår C (C2): samma PII-regel som app-sandbox/app/pii.py — allt som INTE är en lokal
# on-prem-modell maskas före moln (fail-safe: en ny bildmodell maskas per default).
# Bildvägen saknade tidigare guardrailen helt, så bildprompter gick omaskerade till
# molnleverantören trots att chatt-vägen maskade.
# formai-coder och formai-coder-l4 är L4:an på servern; formai-coder-mac är Mac Studio (organisationens interna nät),
# bara för prov. Alla tre är lokala: ingen maskning, inget resonemang som standard.
LOCAL_MODELS = frozenset({"formai-coder", "formai-coder-l4", "formai-coder-mac"})
PII_GUARDRAIL = "forma-pii-mask"


def guardrails_for(model: str | None) -> list[str]:
    """Guardrail-lista för ett gateway-anrop. Tom för lokal modell; annars PII-maskning."""
    return [] if (model or "") in LOCAL_MODELS else [PII_GUARDRAIL]


def resonemang_for(model: str | None, onskat: str | None = None) -> str | None:
    """reasoning_effort för ett gateway-anrop, eller None (skicka inget fält).

    Den lokala Qwen-modellen resonerar som standard. Mätt 2026-11-29 på policys egna anrop,
    med och utan resonemang: chatt med verktyg 3,7 → 0,8 s, RAG-svar 5,0 → 1,3 s,
    mötesanteckningar 20,9 → 4,0 s och flödesbygget 159 s med OGILTIG JSON → 38 s med giltigt
    flöde. Samma kvalitet i övrigt. Därför "none" för lokala modeller, om anroparen inte
    uttryckligen bett om något annat. Molnmodeller rörs inte här (de har egna regler).
    settings.lokalt_resonemang ändrar standardvärdet; tomt = skicka inget (som före 2026-11-29)."""
    if onskat:
        return onskat
    if (model or "") in LOCAL_MODELS:
        return (settings.lokalt_resonemang or "").strip() or None
    return None


def maska_for_strom(messages: list[dict], model: str | None) -> tuple[list[dict], list[str]]:
    """(meddelanden, guardrails) för ett STRÖMMANDE anrop.

    Gateway-guardrailen buffrar hela svaret (se pii.py), så för strömmar maskar vi lokalt
    i stället — samma sidecars, samma entiteter — och skickar då ingen guardrail.
    Lokal modell: oförändrat, ingen maskning. Går maskningen inte att göra: originalet
    OCH guardrailen, som förut (fail-closed — långsamt, men aldrig omaskat)."""
    gr = guardrails_for(model)
    if not gr:
        return messages, []
    from . import pii
    maskade = pii.maskera_meddelanden(messages, settings.presidio_analyzer_url, settings.presidio_anonymizer_url)
    if maskade is None:
        return messages, gr
    return maskade, []


async def generate_image(prompt: str, size: str = "1024x1024", n: int = 1,
                         user_email: str | None = None) -> dict:
    """Anropa gatewayens OpenAI-kompatibla images-endpoint (LiteLLM → bildmodell).
    Returnerar OpenAI-formatet: {"data": [{"url": ...} | {"b64_json": ...}]}.

    user_email blir en PSEUDONYM i `user` (kostnad per person i spend-loggen) — adressen
    skickas aldrig till bildleverantören. Se llm_user.py. Bilder är dyra per anrop, så
    detta är den väg där en enskild användare snabbast kan dra i väg kostnaden.
    """
    url = settings.gateway_base_url.rstrip("/") + "/images/generations"
    payload = {"model": settings.image_model, "prompt": prompt, "n": n, "size": size,
               "user": pseudonym(user_email)}
    gr = guardrails_for(settings.image_model)
    if gr:
        payload["guardrails"] = gr
    headers = {
        "Authorization": f"Bearer {settings.gateway_api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
        r = await client.post(url, json=payload, headers=headers)
        r.raise_for_status()
        return r.json()
