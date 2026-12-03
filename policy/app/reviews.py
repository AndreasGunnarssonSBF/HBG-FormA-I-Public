"""Granskningsflaggor för auto-klassning (F-11).

När AI:n klassar något som behöver mänsklig blick (personuppgift/känslig, en
framtvingad bekräftelse, eller en datainsamlande app som blev öppen/intern) skapas
en post här. plattformsteamet godkänner eller ratar den i admin-gränssnittet (/admin).

Enkel fil-backad lagring (JSON) — räcker för piloten och är lätt att testa/snapshotta.
Byt till Postgres i Fas 2 om volym/samtidighet kräver det."""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone

from .config import settings

VALID_DECISIONS = ("approved", "rejected")


def _store_path() -> str:
    path = settings.reviews_path or os.path.join(settings.projects_dir, "_reviews.json")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return path


def _load() -> list[dict]:
    path = _store_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001 — korrupt/halv fil ska inte krascha tjänsten
        return []


def _save(items: list[dict]) -> None:
    path = _store_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)  # atomiskt byte


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_review(
    project_id: str,
    klass: str,
    kind: str,
    rationale: str,
    signals: dict | None = None,
) -> dict:
    """Skapa en granskningsflagga. kind: 'klassning' | 'bekräftelse'."""
    items = _load()
    rec = {
        "id": uuid.uuid4().hex[:12],
        "project_id": project_id,
        "klass": klass,
        "kind": kind,
        "rationale": rationale,
        "signals": signals or {},
        "status": "pending",          # pending | approved | rejected
        "created_at": _now(),
        "decided_at": None,
        "decision_by": None,
        "comment": None,
    }
    items.append(rec)
    _save(items)
    return rec


def list_reviews(status: str | None = None) -> list[dict]:
    items = _load()
    if status:
        items = [r for r in items if r.get("status") == status]
    return sorted(items, key=lambda r: r.get("created_at", ""), reverse=True)


def get_review(review_id: str) -> dict | None:
    return next((r for r in _load() if r.get("id") == review_id), None)


def counts() -> dict:
    items = _load()
    return {
        "pending": sum(1 for r in items if r.get("status") == "pending"),
        "approved": sum(1 for r in items if r.get("status") == "approved"),
        "rejected": sum(1 for r in items if r.get("status") == "rejected"),
        "total": len(items),
    }


def decide_review(
    review_id: str,
    decision: str,
    comment: str = "",
    reviewer: str = "",
) -> dict | None:
    """Godkänn ('approved') eller rata ('rejected') en flagga, med kommentar."""
    if decision not in VALID_DECISIONS:
        raise ValueError("decision måste vara 'approved' eller 'rejected'")
    items = _load()
    found = None
    for r in items:
        if r.get("id") == review_id:
            r["status"] = decision
            r["decided_at"] = _now()
            r["decision_by"] = reviewer or "okänd"
            r["comment"] = comment
            found = r
            break
    if found is not None:
        _save(items)
    return found
