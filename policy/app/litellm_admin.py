"""Skapa och ta bort **virtuella gateway-nycklar** i LiteLLM (S2).

Det andra taket i PLAN §4d. Varje godkänd API-konsument får en egen virtuell nyckel i
gatewayen med `models` (enligt dataklassen) och `max_budget` (enligt beslutet). Vår egen
nyckel styr *behörighet*; den virtuella styr *pengar och modeller*, en nivå ner. En
spärrad nyckel dör direkt hos oss — och budgettaket finns kvar i gatewayen även om något
i vårt lager skulle missa.

## Masternyckeln lämnar aldrig hosten

`/key/generate` kräver `LITELLM_MASTER_KEY`. Den läses ur miljön av **policy-tjänsten**,
som ligger på `formai-net` och pratar med `litellm:4000` internt. Ingen klient, ingen
webbläsare och inget svar från vårt API ser den någonsin. Är variabeln inte satt kan
inga AI-scopes beviljas — `available()` är falsk och admin-sidan säger varför, i stället
för att ge ut en nyckel som inte fungerar.

## Var nyckelvägarna ligger

Gateway-anropen (chat, embeddings, images) går mot `.../v1/...`. Administrations-
endpointerna (`/key/generate`, `/key/delete`) ligger i **roten**, utan `/v1`. Därför
härleder vi admin-basen ur `gateway_base_url` genom att kapa ett avslutande `/v1` —
annars blir det 404 och felsökningen leder fel.
"""
from __future__ import annotations

import logging

import httpx

from .config import settings

log = logging.getLogger(__name__)


class LiteLLMError(RuntimeError):
    """Gatewayen svarade fel, gick inte att nå, eller är inte konfigurerad."""


def admin_base_url() -> str:
    """Bas-URL för LiteLLM:s administrations-endpoints (utan `/v1`)."""
    if settings.litellm_admin_base_url:
        return settings.litellm_admin_base_url.rstrip("/")
    base = (settings.gateway_base_url or "").rstrip("/")
    return base[: -len("/v1")] if base.endswith("/v1") else base


def available() -> bool:
    """Kan vi alls skapa virtuella nycklar? (Masternyckeln satt + en bas-URL.)"""
    return bool((settings.litellm_master_key or "").strip() and admin_base_url())


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {settings.litellm_master_key.strip()}",
        "Content-Type": "application/json",
    }


async def create_virtual_key(
    *,
    alias: str,
    models: list[str],
    max_budget: float,
    metadata: dict | None = None,
    budget_duration: str | None = "30d",
) -> dict:
    """Skapa en virtuell nyckel. Returnerar `{"key": …, "key_alias": …}`.

    `models` sätts från nyckelns dataklass — gatewayen blir alltså en andra spärr på
    modellvalet, oberoende av vår egen kontroll. `budget_duration="30d"` gör budgeten
    rullande månadsvis i stället för en engångspott som tar slut för alltid.

    Kastar `LiteLLMError` vid allt som inte är ett tydligt OK. Fail-closed: ett
    godkännande ska inte kunna resultera i en nyckel utan tak.
    """
    if not available():
        raise LiteLLMError(
            "LITELLM_MASTER_KEY är inte satt i policy-tjänsten — kan inte skapa en "
            "virtuell gateway-nyckel. Sätt den i compose och starta om policy."
        )
    if not models:
        raise LiteLLMError("Inga modeller angivna — dataklassen tillåter ingen modell.")

    payload: dict = {
        "key_alias": alias,
        "models": models,
        "max_budget": float(max_budget),
        "metadata": {"kalla": "formai-publikt-api", **(metadata or {})},
    }
    if budget_duration:
        payload["budget_duration"] = budget_duration

    url = admin_base_url() + "/key/generate"
    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            r = await client.post(url, json=payload, headers=_headers())
    except httpx.HTTPError as exc:
        raise LiteLLMError(f"Kunde inte nå gatewayen ({url}): {exc}") from exc

    if r.status_code >= 400:
        # Svaret kan innehålla vår payload i klartext men aldrig masternyckeln
        # (den ligger i headern) — det är därför texten får loggas.
        raise LiteLLMError(f"Gatewayen nekade nyckelskapandet ({r.status_code}): {r.text[:300]}")

    try:
        data = r.json()
    except ValueError as exc:
        raise LiteLLMError("Gatewayen svarade med något som inte är JSON.") from exc

    key = (data.get("key") or "").strip()
    if not key:
        raise LiteLLMError(f"Gatewayen returnerade ingen nyckel: {str(data)[:200]}")
    return {"key": key, "key_alias": data.get("key_alias") or alias}


async def delete_virtual_key(*, alias: str | None = None, key: str | None = None) -> bool:
    """Ta bort en virtuell nyckel. `True` om gatewayen bekräftade.

    Anropas vid spärr och vid städning efter ett misslyckat godkännande. Returnerar
    `False` i stället för att kasta: en spärr i VÅRT lager ska aldrig blockeras av att
    gatewayen inte svarar. Misslyckandet loggas, och nyckeln är ändå oanvändbar utifrån
    (vår grind släpper inte igenom den spärrade API-nyckeln).

    Alias-vägen kräver en LiteLLM-version som stödjer `key_aliases`; därför skickar vi
    hellre själva nyckeln när vi har den sparad.
    """
    if not available():
        log.warning("delete_virtual_key: masternyckel saknas, hoppar över gateway-städning")
        return False
    payload: dict = {}
    if key:
        payload["keys"] = [key]
    elif alias:
        payload["key_aliases"] = [alias]
    else:
        return False

    url = admin_base_url() + "/key/delete"
    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            r = await client.post(url, json=payload, headers=_headers())
        if r.status_code >= 400:
            log.error("delete_virtual_key: gatewayen svarade %s: %s", r.status_code, r.text[:200])
            return False
        return True
    except httpx.HTTPError as exc:
        log.error("delete_virtual_key: kunde inte nå gatewayen: %s", exc)
        return False
