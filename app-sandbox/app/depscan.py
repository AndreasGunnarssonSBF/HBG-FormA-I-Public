"""Sårbarhetsskanning av appens beroenden (risk 5 i riskanalysen).

Svarar på: "Använder appen kända SÅRBARA npm-bibliotek?" Detta är ett komplement till
`appcheck.py` (som blockerar backend/native/fejk-paket) och `codereview.py` (som scannar
KÄLLKODEN). Här bedöms tredjepartsberoendena mot kända sårbarheter (CVE/GHSA).

Design (samma anda som codereview): en **auditbar verdikt** per app lagras och surfas i
admin. Skanningen är **best-effort** och **icke-blockerande** — en app med ett sårbart
transitivt beroende ska inte tyst stoppas, utan flaggas för mänsklig granskning. Runtime-CSP
(`connect-src 'self'`) + isolerat bygge neutraliserar dessutom mycket av exploaterbarheten.

Verdikt:
  * AVVISAD    — minst en KRITISK eller HÖG sårbarhet → kräver mänsklig granskning.
  * ANMÄRKNING — minst en MEDEL/LÅG sårbarhet.
  * GODKÄND    — inga kända sårbarheter.
  * EJ_KÖRD    — kunde inte verifiera (offline/ingen npm) → påverkar inte bygget.

Datakälla: `npm audit --json` (npm-registrets advisory-databas). Körs i byggboxen efter
`npm install` (build.sh, via npm-proxy) och lämnas i jobbkatalogen. Se `scan()`.
"""
from __future__ import annotations

import json
import os
import re
import time

_SEV_RANK = {"critical": 4, "high": 3, "moderate": 2, "low": 1, "info": 0}
_SEV_SV = {"critical": "KRITISK", "high": "HÖG", "moderate": "MEDEL", "low": "LÅG", "info": "INFO"}


def _safe(pid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", pid or "").strip("-") or "app"


def store_path(apps_dir: str, pid: str) -> str:
    return os.path.join(apps_dir, "_depscans", _safe(pid) + ".json")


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


def parse_audit(raw: str) -> dict:
    """Tolka `npm audit --json` (deterministisk, ren funktion → enhetstestbar).

    Stödjer npm v7+-schemat (nyckeln ``vulnerabilities`` som objekt). Faller tillbaka på
    v6-schemat (``advisories``) om det förekommer. Returnerar en auditbar verdikt-dict.
    """
    try:
        data = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return _report([], ran=False, note="npm audit gav inget giltigt JSON-svar.")

    if not isinstance(data, dict):
        return _report([], ran=False, note="npm audit gav ett oväntat svar.")
    # npm audit kan svara med {"error": {...}} (t.ex. nätfel eller ENOLOCK). Det är INTE
    # "inga sårbarheter" och får därför aldrig bli GODKÄND.
    if data.get("error"):
        err = data["error"]
        kod = str(err.get("code") or "") if isinstance(err, dict) else ""
        return _report([], ran=False, note=f"npm audit misslyckades{(' (' + kod + ')') if kod else ''}.")

    findings: list[dict] = []

    # npm v7+: {"vulnerabilities": {"<pkg>": {"severity": "...", "via": [...], ...}}}
    vulns = data.get("vulnerabilities")
    if isinstance(vulns, dict):
        for name, v in vulns.items():
            sev = str(v.get("severity") or "").lower()
            if sev not in _SEV_RANK:
                continue
            titles = []
            for via in (v.get("via") or []):
                if isinstance(via, dict) and via.get("title"):
                    titles.append(str(via["title"]))
            findings.append({
                "package": name,
                "severity": _SEV_SV[sev],
                "rank": _SEV_RANK[sev],
                "range": str(v.get("range") or ""),
                "title": "; ".join(sorted(set(titles)))[:200] or "Känd sårbarhet i beroendet.",
                "fix_available": bool(v.get("fixAvailable")),
            })
        return _report(findings, ran=True)

    # npm v6: {"advisories": {"<id>": {"module_name":..., "severity":..., "title":...}}}
    adv = data.get("advisories")
    if isinstance(adv, dict):
        for a in adv.values():
            sev = str(a.get("severity") or "").lower()
            if sev not in _SEV_RANK:
                continue
            findings.append({
                "package": str(a.get("module_name") or ""),
                "severity": _SEV_SV[sev],
                "rank": _SEV_RANK[sev],
                "range": str(a.get("vulnerable_versions") or ""),
                "title": str(a.get("title") or "Känd sårbarhet i beroendet.")[:200],
                "fix_available": bool(a.get("patched_versions") and a.get("patched_versions") != "<0.0.0"),
            })
        return _report(findings, ran=True)

    # Inga sårbarheter rapporterade (tomt/oväntat schema utan vuln-nycklar) → GODKÄND.
    return _report([], ran=True)


def _report(findings: list[dict], ran: bool, note: str = "") -> dict:
    findings = sorted(findings, key=lambda f: -f.get("rank", 0))
    counts = {"KRITISK": 0, "HÖG": 0, "MEDEL": 0, "LÅG": 0, "INFO": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    if not ran:
        verdict = "EJ_KÖRD"
    elif counts["KRITISK"] or counts["HÖG"]:
        verdict = "AVVISAD"
    elif counts["MEDEL"] or counts["LÅG"] or counts["INFO"]:
        verdict = "ANMÄRKNING"
    else:
        verdict = "GODKÄND"
    return {
        "verdict": verdict,
        "counts": counts,
        "summary": _summary(verdict, counts, note),
        "findings": findings,
        "scanned_at": round(time.time(), 1),
        "version": 1,
    }


def _summary(verdict: str, c: dict, note: str) -> str:
    if verdict == "EJ_KÖRD":
        return note or "Sårbarhetsskanningen kunde inte köras (påverkar inte bygget)."
    if verdict == "GODKÄND":
        return "Inga kända sårbarheter i beroendena."
    high = c["KRITISK"] + c["HÖG"]
    if verdict == "AVVISAD":
        return (f"{high} kritisk(a)/hög(a) sårbarhet(er) i beroendena — kräver mänsklig "
                "granskning innan publik drift.")
    low = c["MEDEL"] + c["LÅG"] + c["INFO"]
    return f"{low} sårbarhet(er) av lägre allvarlighet i beroendena — granska."


AUDIT_FIL = ".formai-audit.json"


async def scan(src_dir: str, timeout: int = 90) -> dict:
    """Läs byggboxens `npm audit --json` för appen i `src_dir` och returnera en verdikt-dict.

    T-2 (2026-11-23): audit körs nu i BYGGBOXEN (build.sh), där lockfilen redan finns efter
    `npm install` och npm når registret via npm-proxy. app-sandbox kör ingen npm och behöver
    inte Node. build.sh skriver `.formai-audit.json` i jobbkatalogen (skriver alltid över, så
    en fil med samma namn i appens källkod kan inte ge en falsk verdikt). Best-effort: saknas
    filen eller är den trasig → EJ_KÖRD (bygget rörs ej). `timeout` används inte längre.
    """
    if not os.path.exists(os.path.join(src_dir, "package.json")):
        return _report([], ran=False, note="Ingen package.json — hoppar sårbarhetsskanning.")
    try:
        with open(os.path.join(src_dir, AUDIT_FIL), encoding="utf-8", errors="replace") as fh:
            raw = fh.read()
    except OSError:
        return _report([], ran=False, note="Byggboxen lämnade ingen npm audit-rapport — kunde inte köra audit.")
    if not raw.strip():
        return _report([], ran=False, note="npm audit gav inget svar (tidsgräns eller nätfel).")
    return parse_audit(raw)
