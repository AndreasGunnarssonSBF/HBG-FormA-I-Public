"""Tillgänglighetsgranskning (WCAG) av byggda appar — risk 13 i riskanalysen.

Rök-testet i byggboxen (`smoke.mjs`) kör axe-core mot den laddade appen och skriver ut
rader på formen ``SMOKE-A11Y: <impact>|<rule-id>|<help>`` (en per överträdelse-typ). Denna
modul tolkar raderna till en **auditbar verdikt** per app och lagrar den för admin.

ICKE-blockerande: tillgänglighetsbrister ska granskas och åtgärdas (checklista), inte tyst
stoppa ett bygge. Speglar riskanalysens föreslagna åtgärd för risk 13 (obligatorisk
granskning + checklista innan produktionssättning), fast automatiserad som ett stöd.

Verdikt:
  * AVVISAD    — minst en 'critical'/'serious' överträdelse → bör åtgärdas före publik drift.
  * ANMÄRKNING — minst en 'moderate'/'minor' överträdelse.
  * GODKÄND    — inga axe-överträdelser.
  * EJ_KÖRD    — axe kunde inte köras (ingen rad) → påverkar inte bygget.
"""
from __future__ import annotations

import json
import os
import re
import time

_IMPACT_RANK = {"critical": 4, "serious": 3, "moderate": 2, "minor": 1}
_IMPACT_SV = {"critical": "KRITISK", "serious": "ALLVARLIG", "moderate": "MEDEL", "minor": "LÄTT"}


def _safe(pid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", pid or "").strip("-") or "app"


def store_path(apps_dir: str, pid: str) -> str:
    return os.path.join(apps_dir, "_a11y", _safe(pid) + ".json")


def save(apps_dir: str, pid: str, report: dict) -> None:
    p = store_path(apps_dir, pid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False)


def load(apps_dir: str, pid: str) -> dict | None:
    try:
        with open(store_path(apps_dir, pid), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:  # noqa: BLE001
        return None


def parse_lines(lines: list[str]) -> dict:
    """Tolka axe-rader '<impact>|<rule-id>|<help>' → verdikt-dict (ren funktion, testbar).

    En tom lista ⇒ EJ_KÖRD (axe skrev inget, t.ex. äldre byggbox utan axe-core). En rad med
    literalen 'none' ⇒ GODKÄND (axe kördes, inga fynd)."""
    findings: list[dict] = []
    ran = False
    for raw in lines:
        raw = (raw or "").strip()
        if not raw:
            continue
        ran = True
        if raw.lower() == "none":
            continue
        parts = raw.split("|", 2)
        impact = parts[0].strip().lower()
        if impact not in _IMPACT_RANK:
            continue
        findings.append({
            "impact": _IMPACT_SV[impact],
            "rank": _IMPACT_RANK[impact],
            "rule": (parts[1].strip() if len(parts) > 1 else "")[:80],
            "help": (parts[2].strip() if len(parts) > 2 else "")[:200],
        })
    return _report(findings, ran)


def _report(findings: list[dict], ran: bool) -> dict:
    findings = sorted(findings, key=lambda f: -f.get("rank", 0))
    counts = {"KRITISK": 0, "ALLVARLIG": 0, "MEDEL": 0, "LÄTT": 0}
    for f in findings:
        counts[f["impact"]] = counts.get(f["impact"], 0) + 1
    if not ran:
        verdict = "EJ_KÖRD"
    elif counts["KRITISK"] or counts["ALLVARLIG"]:
        verdict = "AVVISAD"
    elif counts["MEDEL"] or counts["LÄTT"]:
        verdict = "ANMÄRKNING"
    else:
        verdict = "GODKÄND"
    return {
        "verdict": verdict,
        "counts": counts,
        "summary": _summary(verdict, counts),
        "findings": findings,
        "scanned_at": round(time.time(), 1),
        "version": 1,
    }


def _summary(verdict: str, c: dict) -> str:
    if verdict == "EJ_KÖRD":
        return "Tillgänglighetsgranskning kördes inte (påverkar inte bygget)."
    if verdict == "GODKÄND":
        return "Inga automatiskt upptäckta tillgänglighetsbrister (WCAG)."
    if verdict == "AVVISAD":
        n = c["KRITISK"] + c["ALLVARLIG"]
        return f"{n} allvarlig(a) tillgänglighetsbrist(er) (WCAG) — bör åtgärdas före publik drift."
    return f"{c['MEDEL'] + c['LÄTT']} tillgänglighetsbrist(er) att granska (WCAG)."
