"""Samtycke till villkoren på FormA(I):s första sida (F-25).

Innan en medarbetare börjar bygga måste hen godkänna att FormA(I) automatiskt läser
och klassar innehållet (auto-klassning + granskning) och att inga riktiga känsliga
personuppgifter matas in i piloten (endast testdata). Vi loggar vem som godkänt, när
och vilken version av villkoren — för spårbarhet/ansvar (juridik)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from .config import settings

# Höj versionen när villkorstexten ändras — då krävs ett nytt godkännande.
CONSENT_VERSION = "1.0"


def _path() -> str:
    p = settings.consent_path or os.path.join(settings.projects_dir, "_consents.json")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


def _load() -> list[dict]:
    p = _path()
    if not os.path.exists(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def _save(items: list[dict]) -> None:
    p = _path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record(user: str, version: str = CONSENT_VERSION) -> dict:
    """Spara (eller uppdatera) en användares godkännande av en villkorsversion."""
    user = (user or "okänd").strip().lower()
    items = _load()
    rec = next((r for r in items if r.get("user") == user and r.get("version") == version), None)
    if rec is None:
        rec = {"user": user, "version": version, "accepted_at": _now()}
        items.append(rec)
        _save(items)
    return rec


def has_consented(user: str, version: str = CONSENT_VERSION) -> bool:
    user = (user or "").strip().lower()
    if not user:
        return False
    return any(r.get("user") == user and r.get("version") == version for r in _load())


def list_consents() -> list[dict]:
    return sorted(_load(), key=lambda r: r.get("accepted_at", ""), reverse=True)
