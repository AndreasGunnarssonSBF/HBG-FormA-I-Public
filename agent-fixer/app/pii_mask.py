"""PII-maskning via Presidio före AI-leverantören — andra lagret efter `sanering.maska_text`.

Samma sidecars, entiteter och fail-closed-princip som `app-sandbox/app/pii.py`
(`maskera_text`). Synkron här, eftersom felfixarens worker är en vanlig tråd.

FAIL-CLOSED: `None` betyder att maskningen INTE gick att göra. Då skickas ingenting
till modellen — anroparen avslutar jobbet i stället. "Ingen PII hittades" ger texten
oförändrad, aldrig None.
"""
from __future__ import annotations

import os

import httpx

from . import sanering

ANALYZER_URL = os.environ.get("FIXER_PRESIDIO_ANALYZER_URL", "http://presidio-analyzer:3000")
ANONYMIZER_URL = os.environ.get("FIXER_PRESIDIO_ANONYMIZER_URL", "http://presidio-anonymizer:3000")

# Håll i takt med app-sandbox/app/pii.py PII_ENTITIES och litellm/config.yaml.
PII_ENTITIES: tuple[str, ...] = (
    "SE_PERSONNUMMER", "EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD", "IBAN_CODE",
    "SE_TELEFONNUMMER",
)


def presidio(text: str, timeout: float = 8.0) -> str | None:
    if not text or not text.strip():
        return text
    try:
        with httpx.Client(timeout=timeout) as c:
            r = c.post(ANALYZER_URL.rstrip("/") + "/analyze",
                       json={"text": text, "language": "en", "entities": list(PII_ENTITIES)})
            if r.status_code != 200:
                return None
            fynd = r.json()
            if not isinstance(fynd, list):
                return None
            if not fynd:
                return text
            r = c.post(ANONYMIZER_URL.rstrip("/") + "/anonymize",
                       json={"text": text, "analyzer_results": fynd})
            if r.status_code != 200:
                return None
            ut = r.json().get("text")
            return ut if isinstance(ut, str) else None
    except Exception:  # noqa: BLE001 — sidecar nere/långsam → fail-closed hos anroparen
        return None


def maska(text: str) -> str | None:
    """Båda lagren: regelbaserat först (alltid), sedan Presidio (fail-closed).
    Automatiska fel är redan hårdare sanerade vid intaget (`sanering.sanera`)."""
    return presidio(sanering.maska_personuppgifter(text) if text else text)
