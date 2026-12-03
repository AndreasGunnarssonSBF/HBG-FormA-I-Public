"""Proxy från det publika API:et till gatewayen (S2).

`/v1/ai/*` skickas vidare till LiteLLM med **konsumentens egna virtuella nyckel**, aldrig
med masternyckeln och aldrig med en delad nyckel. Konsumenten ser alltså aldrig någon
gateway-nyckel, och gatewayen ser en avsändare med eget budgettak och egen modellista.

Tre saker läggs på varje vidarebefordrat anrop:

1. **Modellgrind.** Modellen måste finnas i nyckelklassens `allowed_models`. Grinden finns
   redan i gatewayen (den virtuella nyckelns `models`), men vi svarar hellre med ett
   begripligt 403 än att låta konsumenten tolka ett gateway-fel.
2. **PII-guardrail.** Samma regel som resten av plattformen (`gateway.guardrails_for`):
   allt som inte är en lokal modell maskas. Fail-safe — en ny molnmodell maskas per default.
3. **Kostnad.** LiteLLM svarar med `x-litellm-response-cost`; värdet hamnar i
   revisionsraden. Saknas headern lämnas fältet tomt (ingen gissning).

Strömmande svar (SSE) skickas vidare rå, chunk för chunk. Vi tolkar inte innehållet: det
kan bära persondata och har inget att göra i vår process längre än nödvändigt.
"""
from __future__ import annotations

import json
import logging
from typing import AsyncIterator

import httpx

from . import gateway
from .config import settings

log = logging.getLogger(__name__)


class GatewayError(RuntimeError):
    """Gatewayen svarade fel eller gick inte att nå."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _url(path: str) -> str:
    return settings.gateway_base_url.rstrip("/") + "/" + path.lstrip("/")


def _headers(gateway_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {gateway_key}", "Content-Type": "application/json"}


def prepare_payload(payload: dict, *, model: str, end_user: str) -> dict:
    """Komplettera anropet med guardrails och avsändarpseudonym.

    `end_user` är nyckelns id — inte en e-postadress. Kostnaden per konsument går då att
    summera i vår spend-logg utan att någon personuppgift lämnar oss (samma princip som
    `llm_user.pseudonym`, men konsumenten här är ett system och inte en människa).
    """
    body = dict(payload)
    body["model"] = model
    body["user"] = f"api-{end_user}"
    gr = gateway.guardrails_for(model)
    if gr:
        body["guardrails"] = gr
    return body


def _cost(response: httpx.Response) -> float | None:
    raw = response.headers.get("x-litellm-response-cost")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


async def forward(path: str, payload: dict, *, gateway_key: str) -> tuple[dict, float | None]:
    """Skicka ett icke-strömmande anrop vidare. Returnerar (svar, kostnad).

    Gatewayens felkropp skickas vidare i sammandrag — konsumenten behöver veta att det var
    modellen som klagade, inte vi, men ska inte få en rå intern stacktrace.
    """
    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            r = await client.post(_url(path), json=payload, headers=_headers(gateway_key))
    except httpx.HTTPError as exc:
        raise GatewayError(f"Kunde inte nå AI-gatewayen: {exc}", 502) from exc

    if r.status_code >= 400:
        # 4xx från gatewayen är oftast konsumentens fel (okänd modell, för långt anrop) och
        # ska tillbaka som just det; 5xx är vårt.
        status = r.status_code if r.status_code < 500 else 502
        raise GatewayError(f"AI-gatewayen svarade {r.status_code}: {r.text[:300]}", status)

    try:
        return r.json(), _cost(r)
    except ValueError as exc:
        raise GatewayError("AI-gatewayen svarade med något som inte är JSON.", 502) from exc


async def forward_stream(path: str, payload: dict, *,
                         gateway_key: str) -> AsyncIterator[bytes]:
    """Strömma ett SSE-svar vidare, chunk för chunk.

    Klienten (httpx) hålls öppen inuti generatorn så länge strömmen läses.

    **Fel rapporteras i bandet, inte som HTTP-status.** När ett strömmande svar börjat är
    statuskoden redan skickad, och Starlette har inget sätt att ta tillbaka den. Alla fel
    — även ett 4xx från gatewayen — blir därför ett `data:`-event med plattformens
    felformat, följt av `[DONE]`. Konsumentens klient får något begripligt i stället för en
    tyst avhuggen ström, och det syns i loggen som ett 200-svar med noll innehåll.
    """
    def _fel_event(kod: str, meddelande: str) -> bytes:
        fel = {"error": {"code": kod, "message": meddelande}}
        return b"data: " + json.dumps(fel, ensure_ascii=False).encode("utf-8") + b"\n\n"

    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            async with client.stream("POST", _url(path), json=payload,
                                     headers=_headers(gateway_key)) as r:
                if r.status_code >= 400:
                    text = (await r.aread()).decode("utf-8", "replace")[:300]
                    log.warning("forward_stream: gatewayen svarade %s", r.status_code)
                    yield _fel_event("gateway_error",
                                     f"AI-gatewayen svarade {r.status_code}: {text}")
                    yield b"data: [DONE]\n\n"
                    return
                async for chunk in r.aiter_raw():
                    if chunk:
                        yield chunk
    except httpx.HTTPError as exc:
        log.error("forward_stream: %s", exc)
        yield _fel_event("gateway_error", f"Strömmen bröts: {exc}")
        yield b"data: [DONE]\n\n"
