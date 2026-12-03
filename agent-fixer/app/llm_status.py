"""Läsbar modell-/budgetstatus från litellm-gatewayen — svarar på frågan
"har någon LLM slagit i taket?".

Använder BEFINTLIGA virtuella nycklar, INTE master-nyckeln: varje virtuell
nyckel kan läsa sin EGEN budget via `/key/info` (verifierat), och `/health`
visar vilka modeller som svarar. Master-nyckeln läggs alltså aldrig i
felfixar-containern. Resultatet cachas i 60s så att siduppdateringar inte
pingar modellerna i onödan (health gör riktiga anrop mot varje modell)."""
from __future__ import annotations

import json
import os
import time

import httpx

# Total-kostnad (all historik) skrivs av ett serverjobb som HAR master-nyckeln
# (felfixare_spend_snapshot.py via cron) till denna fil — så webb-appen slipper
# master-nyckeln. Saknas filen visas bara "denna period".
_SNAPSHOT = os.path.join(os.environ.get("FIXER_DATA", "/data"), "llm_spend.json")


def _read_snapshot() -> dict:
    try:
        with open(_SNAPSHOT, encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}

# key/info + health ligger på gateway-roten (inte under /v1).
_BASE = os.environ.get("GATEWAY_BASE_URL", "http://litellm:4000/v1").rsplit("/v1", 1)[0]

# Chat-nyckeln (felfixarens egen) + bygg/öppna-lane-nyckeln (för att se den STORA budgeten).
_FIXER_KEY = (os.environ.get("GATEWAY_API_KEY") or os.environ.get("LITELLM_MASTER_KEY") or "").strip()
_BOLT_KEY = os.environ.get("FIXER_STATUS_BOLT_KEY", "").strip()

# (etikett, nyckel, id) — id matchar snapshotens key_total för livstidssumma. Öppna lanen först.
_BUDGETS = [
    ("Byggen & öppna lanen (molnmodeller)", _BOLT_KEY, "bolt"),
    ("AI-felfixaren", _FIXER_KEY, "fixer"),
]

# Tekniskt modellnamn -> begripligt namn (visas i panelen). Övriga modeller döljs.
_MODEL_NAMES = {
    "openai/qwen3.8:27b": "Lokal kodmodell (Qwen3.8-27B)",
    "openai/codestral:22b": "Lokal kodmodell (Codestral)",   # historik/rollback (t.o.m. 2026-08-17)
    "openai/gpt-5.5": "Moln-EU (GPT-5.5)",
    "anthropic/claude-opus-5-5": "Frontier (Claude Opus 5.5)",
    "anthropic/claude-opus-4-8": "Frontier (Claude Opus 4.8)",   # historik (t.o.m. 2026-11-29)
    "openai/gpt-image-1.5": "Bildmodell",
}

_TTL = 60
_cache: dict = {"at": 0.0, "data": None}


def _budget_status(spend: float, budget: float) -> tuple[str, int]:
    """-> (status, procent). capped >=100%, warn >=80%, annars ok."""
    if not budget or budget <= 0:
        return "ok", 0
    pct = round(100 * spend / budget)
    if spend >= budget:
        return "capped", pct
    if pct >= 80:
        return "warn", pct
    return "ok", pct


def _budget_row(label: str, key: str, name: str, key_total: dict) -> dict | None:
    if not key:
        return None
    total = key_total.get(name)  # livstids-kostnad (från snapshot), None om okänd
    info: dict = {}
    try:
        with httpx.Client(timeout=15) as c:
            r = c.get(f"{_BASE}/key/info", headers={"Authorization": f"Bearer {key}"})
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("application/json"):
            info = r.json().get("info", {}) or {}
    except httpx.HTTPError:
        return {"label": label, "spend": None, "budget": None, "percent": 0,
                "status": "unknown", "reset": None, "total": total}
    spend = float(info.get("spend") or 0)
    budget = float(info.get("max_budget") or 0)
    status, pct = _budget_status(spend, budget)
    return {"label": label, "spend": round(spend, 2), "budget": budget,
            "percent": pct, "status": status, "reset": info.get("budget_reset_at"),
            "duration": info.get("budget_duration"), "last_active": info.get("last_active"),
            "total": total}


def _model_rows(key: str) -> list[dict]:
    """/health -> per modell: ok / down / unknown. Bildmodellens hälsokoll ger ett
    känt FALSKT larm (den stödjer inte parametern max_tokens i probningen) — det
    klassas som 'unknown', inte 'down', så panelen inte skrämmer i onödan."""
    if not key:
        return []
    j: dict = {}
    try:
        with httpx.Client(timeout=25) as c:
            r = c.get(f"{_BASE}/health", headers={"Authorization": f"Bearer {key}"})
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("application/json"):
            j = r.json()
    except httpx.HTTPError:
        return []
    by_name: dict[str, str] = {}
    for e in j.get("healthy_endpoints", []) or []:
        name = _MODEL_NAMES.get(e.get("model", ""))
        if name:
            by_name[name] = "ok"
    for e in j.get("unhealthy_endpoints", []) or []:
        name = _MODEL_NAMES.get(e.get("model", ""))
        if not name or by_name.get(name) == "ok":
            continue
        err = str(e.get("error", ""))
        by_name[name] = "unknown" if ("max_tokens" in err or "Unknown parameter" in err) else "down"
    return [{"name": n, "status": s} for n, s in by_name.items()]


def get_status(force: bool = False) -> dict:
    now = time.time()
    cached = _cache.get("data")
    if cached and not force and (now - _cache["at"]) < _TTL:
        return cached
    snap = _read_snapshot()
    key_total = snap.get("key_total") or {}
    budgets = [b for b in (_budget_row(lbl, key, name, key_total) for lbl, key, name in _BUDGETS) if b]
    models = _model_rows(_BOLT_KEY or _FIXER_KEY)
    note = ("'Denna period' är en rullande budget som nollställs automatiskt (se datum) och visar hur "
            "nära taket vi är JUST NU. 'Totalt' är hela historiken. Lokala byggen (Codestral) är "
            "GRATIS och räknas inte mot molnbudgeten — därför kan perioden visa lågt/$0 även när "
            "appar byggts, om de använt den lokala modellen.")
    data = {
        "budgets": budgets,
        "models": models,
        "note": note,
        "total_spend": snap.get("total_spend"),
        "per_model": snap.get("per_model") or [],
        "total_at": snap.get("snapshot_at"),
        "checked_at": int(now),
    }
    _cache.update(at=now, data=data)
    return data
