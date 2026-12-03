"""Röda linjer — det FormA(I) kategoriskt INTE bygger (Digital Ethics).

Sammanfaller med EU AI Act artikel 5 (förbjudna användningar) + organisationens egna
röda linjer. Reglerna ligger i config/redlines.yaml.

Flöde:
  • AI:n/bolt.diy bör anropa check_redlines TIDIGT (designfasen) med app-beskrivningen.
  • Deploy-grinden (request_deploy / /deploy-gate) kör check som FAIL-CLOSED backstop:
    en träff blockerar deploy om enforce=true.
  • Varje träff loggas (_redlines.json) för audit och för AI-registret/monitorering.

Detektionen är NYCKELORDSBASERAD (samma stil som klassningens signal-detektion).
Det är ett BACKSTOP / en tidig varning — INTE ett fullgott juridiskt avgörande.
Slutlig bedömning görs av människa (plattformsteamet/juridik). Håll nyckelorden i YAML levande.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

import yaml

from .config import settings

# Inbyggd minsta uppsättning om config/redlines.yaml saknas (fail-safe).
_DEFAULT_RULES: dict = {
    "version": "0",
    "enforce": True,
    "regler": [
        {
            "id": "social_scoring",
            "namn": "Social poängsättning",
            "kalla": "AI Act art. 5.1(c)",
            "beskrivning": "Social scoring av personer.",
            "nyckelord": ["social scoring", "social poäng", "rangordna medborgare"],
        },
        {
            "id": "realtids_biometri",
            "namn": "Realtids biometrisk fjärridentifiering",
            "kalla": "AI Act art. 5.1(h)",
            "beskrivning": "Realtids ansiktsigenkänning på allmän plats.",
            "nyckelord": ["realtids ansiktsigenkänning", "live ansiktsigenkänning"],
        },
    ],
}


def load_policy() -> dict:
    """Läs config/redlines.yaml; fall tillbaka på inbyggda regler om filen saknas."""
    path = os.path.join(settings.config_dir, "redlines.yaml")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            if data.get("regler"):
                return data
        except Exception:  # noqa: BLE001
            pass
    return _DEFAULT_RULES


@dataclass
class RedlineResult:
    blocked: bool                      # True = enforce och minst en träff
    hits: list[dict] = field(default_factory=list)  # [{id, namn, kalla, matchade}]
    enforce: bool = True
    version: str = ""

    @property
    def reason(self) -> str:
        if not self.hits:
            return "Inga röda linjer träffade."
        namn = ", ".join(h["namn"] for h in self.hits)
        return f"Träffar förbjuden användning: {namn}."

    def as_dict(self) -> dict:
        return {
            "blocked": self.blocked,
            "hits": self.hits,
            "enforce": self.enforce,
            "version": self.version,
            "reason": self.reason,
        }


def _norm(text: str) -> str:
    # Gör matchningen robust mot extra mellanslag/skiljetecken.
    return re.sub(r"\s+", " ", (text or "").lower())


def check(text: str) -> RedlineResult:
    """Matcha en app-beskrivning mot röda linjer. Returnerar träffar + om det blockerar."""
    policy = load_policy()
    enforce = bool(policy.get("enforce", True))
    low = _norm(text)
    hits: list[dict] = []
    for rule in policy.get("regler", []):
        matched = [kw for kw in rule.get("nyckelord", []) if _norm(kw) in low]
        if matched:
            hits.append({
                "id": rule.get("id"),
                "namn": rule.get("namn"),
                "kalla": rule.get("kalla"),
                "matchade": matched,
            })
    return RedlineResult(
        blocked=bool(hits) and enforce,
        hits=hits,
        enforce=enforce,
        version=str(policy.get("version", "")),
    )


# --- audit-logg (samma fil-mönster som reviews.py) ---------------------------

def _log_path() -> str:
    path = os.path.join(settings.projects_dir, "_redlines.json")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return path


def _load_log() -> list[dict]:
    path = _log_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def _save_log(items: list[dict]) -> None:
    path = _log_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def log_hit(project_id: str | None, result: RedlineResult, context: str = "") -> dict:
    """Logga en röd linje-träff för audit/monitorering. No-op om inga träffar."""
    if not result.hits:
        return {}
    rec = {
        "id": _new_id(),
        "project_id": project_id or "(ej kopplat)",
        "blocked": result.blocked,
        "hits": result.hits,
        "version": result.version,
        "context": context,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    items = _load_log()
    items.append(rec)
    _save_log(items)
    return rec


def _new_id() -> str:
    import uuid
    return uuid.uuid4().hex[:12]


def list_hits(project_id: str | None = None) -> list[dict]:
    items = _load_log()
    if project_id:
        items = [r for r in items if r.get("project_id") == project_id]
    return sorted(items, key=lambda r: r.get("created_at", ""), reverse=True)
