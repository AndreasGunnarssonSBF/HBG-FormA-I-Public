"""Behovsregister (behov/utmaningar som organisationen vill lösa).

Den andra halvan av "portföljen": medan AI-registret (registry.py) listar appar som
BYGGTS, listar detta register de BEHOV/utmaningar som ännu inte är lösta. Ett
agentiskt flöde (n8n) kan då matcha inkommande signaler — trender, nyheter,
utlysningar — mot både behoven och de byggda apparna (se match.py).

Designval (samma anda som registry.py/reviews.py): fil-backat, fail-safe läsning,
atomiskt skrivande, persistent på 'projekt'-volymen. Byt till Postgres i Fas 2 om
volymen kräver det.

Fält per behov:
  id, titel, beskrivning, omrade (förvaltning/verksamhet), agare, nyckelord (lista),
  status (aktiv/parkerad/loest), created_at, updated_at.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone

from .config import settings

VALID_STATUS = ("aktiv", "parkerad", "loest")


def _path() -> str:
    # Tom needs_path => <projects_dir>/_needs.json (delas på persistent volym).
    path = getattr(settings, "needs_path", "") or os.path.join(settings.projects_dir, "_needs.json")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load() -> list[dict]:
    path = _path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001 — korrupt fil ska inte fälla tjänsten
        return []


def _save(items: list[dict]) -> None:
    path = _path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _norm_keywords(nyckelord) -> list[str]:
    if nyckelord is None:
        return []
    if isinstance(nyckelord, str):
        parts = re.split(r"[,;\n]+", nyckelord)
    else:
        parts = list(nyckelord)
    return [p.strip() for p in parts if p and p.strip()]


def add(
    titel: str,
    beskrivning: str = "",
    omrade: str = "",
    agare: str = "",
    nyckelord=None,
    status: str = "aktiv",
) -> dict:
    """Lägg till ett behov. Höjer ValueError vid ogiltig status eller tom titel."""
    if not (titel or "").strip():
        raise ValueError("titel krävs")
    if status not in VALID_STATUS:
        raise ValueError(f"status måste vara en av {VALID_STATUS}")
    items = _load()
    rec = {
        "id": uuid.uuid4().hex[:12],
        "titel": titel.strip(),
        "beskrivning": (beskrivning or "").strip(),
        "omrade": (omrade or "").strip(),
        "agare": (agare or "").strip(),
        "nyckelord": _norm_keywords(nyckelord),
        "status": status,
        "created_at": _now(),
        "updated_at": _now(),
    }
    items.append(rec)
    _save(items)
    return rec


def list_needs(status: str | None = None, q: str | None = None) -> list[dict]:
    items = _load()
    if status:
        items = [n for n in items if n.get("status") == status]
    if q:
        ql = q.lower()
        items = [
            n for n in items
            if ql in (n.get("titel", "") + " " + n.get("beskrivning", "") + " "
                      + " ".join(n.get("nyckelord", []))).lower()
        ]
    return sorted(items, key=lambda n: n.get("updated_at", ""), reverse=True)


def get(need_id: str) -> dict | None:
    return next((n for n in _load() if n.get("id") == need_id), None)


def set_status(need_id: str, status: str) -> dict | None:
    if status not in VALID_STATUS:
        raise ValueError(f"status måste vara en av {VALID_STATUS}")
    items = _load()
    for n in items:
        if n.get("id") == need_id:
            n["status"] = status
            n["updated_at"] = _now()
            _save(items)
            return n
    return None
