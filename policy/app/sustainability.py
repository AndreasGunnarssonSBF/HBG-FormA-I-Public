"""Hållbarhetsmätning — gör resurs-/energiåtgång synlig per app (Digital Ethics).

Registrerar körningar (tokens och/eller genererade bilder) per projekt och skattar
energi via grova schabloner (config/hallbarhet.yaml). Aggregeras per app och visas
i AI-registret så att resurstunga appar syns. I drift bör litellm-gatewayens
callback anropa record() — det är den naturliga, centrala loggpunkten.

Energisiffrorna är PROXY för att göra förbrukning synlig, inte exakt mätning.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone

import yaml

from .config import settings

_DEFAULT = {
    "version": "0",
    "enhet": "Wh",
    "faktor_per_1k_tokens": {"formai-coder": 0.4, "formai-cloud": 0.3,
                             "formai-frontier": 0.6, "default": 0.4},
    "faktor_per_bild_wh": 2.5,
    "hog_forbrukning_wh": 500,
}


def load_policy() -> dict:
    path = os.path.join(settings.config_dir, "hallbarhet.yaml")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            if data.get("faktor_per_1k_tokens"):
                return {**_DEFAULT, **data}
        except Exception:  # noqa: BLE001
            pass
    return _DEFAULT


def factor_for(model: str) -> float:
    fac = load_policy().get("faktor_per_1k_tokens", {})
    return float(fac.get(model, fac.get("default", 0.4)))


def estimate_wh(model: str, tokens: int = 0, images: int = 0) -> float:
    p = load_policy()
    wh = (tokens / 1000.0) * factor_for(model)
    wh += images * float(p.get("faktor_per_bild_wh", 2.5))
    return round(wh, 3)


# --- händelselagring (_sustainability.json) ----------------------------------

def _store_path() -> str:
    path = os.path.join(settings.projects_dir, "_sustainability.json")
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
    except Exception:  # noqa: BLE001
        return []


def _save(items: list[dict]) -> None:
    path = _store_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def record(project_id: str | None, model: str, tokens: int = 0,
           images: int = 0, calls: int = 1) -> dict:
    """Registrera en körning och skatta energin. Returnerar posten."""
    wh = estimate_wh(model, tokens, images)
    rec = {
        "id": uuid.uuid4().hex[:12],
        "project_id": project_id or "(ej kopplat)",
        "model": model,
        "tokens": int(tokens),
        "images": int(images),
        "calls": int(calls),
        "energy_wh": wh,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    items = _load()
    items.append(rec)
    _save(items)
    return rec


def summary(project_id: str) -> dict:
    items = [r for r in _load() if r.get("project_id") == project_id]
    by_model: dict[str, float] = {}
    tokens = images = calls = 0
    energy = 0.0
    for r in items:
        by_model[r["model"]] = round(by_model.get(r["model"], 0.0) + r.get("energy_wh", 0.0), 3)
        tokens += r.get("tokens", 0)
        images += r.get("images", 0)
        calls += r.get("calls", 0)
        energy += r.get("energy_wh", 0.0)
    hog = float(load_policy().get("hog_forbrukning_wh", 500))
    return {
        "project_id": project_id,
        "calls": calls,
        "tokens": tokens,
        "images": images,
        "energy_wh": round(energy, 3),
        "by_model": by_model,
        "hog_forbrukning": energy >= hog,
    }


def energy_for(project_id: str) -> float:
    return summary(project_id)["energy_wh"]


def totals() -> dict:
    items = _load()
    return {
        "calls": sum(r.get("calls", 0) for r in items),
        "tokens": sum(r.get("tokens", 0) for r in items),
        "images": sum(r.get("images", 0) for r in items),
        "energy_wh": round(sum(r.get("energy_wh", 0.0) for r in items), 3),
    }


def top(n: int = 10) -> list[dict]:
    """Mest energikrävande projekt (för översikt/vägledning)."""
    pids = {r.get("project_id") for r in _load()}
    rows = [summary(pid) for pid in pids if pid]
    return sorted(rows, key=lambda s: s["energy_wh"], reverse=True)[:n]
