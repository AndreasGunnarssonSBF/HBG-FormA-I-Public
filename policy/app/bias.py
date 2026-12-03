"""Bias-kontroll — rättvisa för appar som påverkar människor (Digital Ethics).

Endast appar som FATTAR/STÖDJER beslut om människor behöver en full bias-bedömning.
bias.py avgör det via signaler (config/bias.yaml), tillhandahåller en checklista,
lagrar bedömningar (_bias.json) och kopplar till granskningsflödet: en
beslutsstödjande app utan bedömning flaggas i deploy-grinden (kind="bias").
Bedömningen syns i AI-registret.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import yaml

from . import project_md
from .config import settings

_DEFAULT = {
    "version": "0",
    "enforce": False,
    "beslutssignaler": ["beslut", "bedöm", "prioritera", "rangordna", "urval",
                        "tilldela", "poäng", "rekommendera", "neka", "avslå", "betyg"],
    "personsignaler": ["elev", "sökande", "medborgare", "invånare", "anställd",
                       "brukare", "patient", "barn", "person", "individ", "klient"],
    "checklista": [
        {"id": "grupper", "fraga": "Vilka grupper kan påverkas?"},
        {"id": "underlag", "fraga": "Vilken data används som underlag?"},
        {"id": "risker", "fraga": "Vilka snedvridningar kan uppstå?"},
        {"id": "testning", "fraga": "Hur testas rättvisa?"},
        {"id": "atgard", "fraga": "Vad händer vid bias över tröskel?"},
        {"id": "kontroll", "fraga": "Hur säkras mänsklig kontroll/överklagande?"},
    ],
}


def load_policy() -> dict:
    path = os.path.join(settings.config_dir, "bias.yaml")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            if data.get("checklista"):
                return {**_DEFAULT, **data}
        except Exception:  # noqa: BLE001
            pass
    return _DEFAULT


def checklist() -> list[dict]:
    return load_policy().get("checklista", [])


def _matches(text: str, words: list[str]) -> list[str]:
    low = (text or "").lower()
    return [w for w in words if w.lower() in low]


def detect_signals(text: str) -> dict[str, list[str]]:
    p = load_policy()
    return {
        "beslut": _matches(text, p.get("beslutssignaler", [])),
        "person": _matches(text, p.get("personsignaler", [])),
    }


def affects_people(text: str) -> bool:
    """En app behöver bias-bedömning om den fattar/stödjer beslut (beslutssignal)."""
    return bool(detect_signals(text)["beslut"])


# --- bedömningslagring (_bias.json) ------------------------------------------

def _store_path() -> str:
    path = os.path.join(settings.projects_dir, "_bias.json")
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


def record_assessment(
    project_id: str, answers: dict, verdict: str = "ok", by: str = ""
) -> dict:
    """Spara en bias-bedömning. verdict: 'ok' | 'atgard' (kräver åtgärd)."""
    rec = {
        "id": uuid.uuid4().hex[:12],
        "project_id": project_id,
        "answers": answers or {},
        "verdict": verdict,
        "by": by or "okänd",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    items = _load()
    items.append(rec)
    _save(items)
    return rec


def get_assessment(project_id: str) -> dict | None:
    items = [r for r in _load() if r.get("project_id") == project_id]
    return sorted(items, key=lambda r: r.get("created_at", ""))[-1] if items else None


def has_assessment(project_id: str) -> bool:
    return get_assessment(project_id) is not None


def project_declares(content: str) -> bool:
    """En 'Rättvisa:'- eller 'Bias:'-rad i project.md räknas som deklarerad bedömning."""
    return bool(re.search(r"(?im)^[ \t>*_-]*(rättvisa|rattvisa|bias)\s*[:：]\s*(?!<)\S.+$", content or ""))


@dataclass
class BiasResult:
    affects_people: bool
    assessed: bool
    ok: bool
    enforce: bool
    signals: dict

    @property
    def reason(self) -> str:
        if self.ok:
            return "Bias: inget att åtgärda."
        return ("Appen verkar fatta/stödja beslut om människor men saknar en "
                "bias-bedömning (lägg en bedömning eller en 'Rättvisa:'-rad i project.md).")

    def as_dict(self) -> dict:
        return {
            "affects_people": self.affects_people,
            "assessed": self.assessed,
            "ok": self.ok,
            "enforce": self.enforce,
            "signals": self.signals,
            "reason": self.reason,
        }


def check_project(content: str, project_id: str | None = None) -> BiasResult:
    enforce = bool(load_policy().get("enforce", False))
    sig = detect_signals(content or "")
    affects = bool(sig["beslut"])
    assessed = (has_assessment(project_id) if project_id else False) or project_declares(content or "")
    ok = (not affects) or assessed
    return BiasResult(affects_people=affects, assessed=assessed, ok=ok, enforce=enforce, signals=sig)


def status_for(content: str, project_id: str | None) -> str:
    """Kort status för AI-registret: 'bedömd' | 'saknas' | 'ej tillämpligt'."""
    r = check_project(content, project_id)
    if not r.affects_people:
        return "ej tillämpligt"
    return "bedömd" if r.assessed else "saknas"
