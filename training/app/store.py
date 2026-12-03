"""Lagring av avklarade utbildningar (fil-backat, samma mönster som consent.py).

En post per (användare, spår, version) med testresultatet sparat. Höj
TRAINING_VERSION när innehållet ändras väsentligt → tidigare avklaranden räknas
inte längre och användaren får gå om utbildningen (och därmed återkrävs access
enligt grinden).

Nytt i v3:
  * `score`/`total` sparas — ett avklarande betyder numera "klarade kunskapstestet",
    inte "kryssade i en ruta".
  * Avklaranden kan <b>gå ut</b> (TRAINING_VALID_DAYS). Efter det måste utbildningen
    göras om. 0 = ingen förfallotid.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from .config import settings

# Höj vid väsentlig innehållsändring (kräver ny avklaring).
# 3.0 = kapitelindelning, nio säkerhetsanordningar, kunskapstest som grind.
TRAINING_VERSION = "3.0"
# 4.0 = utvecklarpaketet 2026-11-09: utbildningen i FormA(I), test och förbindelse.
ONBOARDING_VERSION = "4.0"
# Versioner som ger tillgång. 3.0 står kvar: den som redan klarat testet behåller sin
# tillgång (beslut 2026-11-09). Ta bort en version här för att kräva omtest.
GILTIGA_VERSIONER = (TRAINING_VERSION, ONBOARDING_VERSION)
# Ett godkänt test väntar så här länge på att förbindelsen godkänns.
TEST_GILTIGT_TIMMAR = 24

# Hur länge ett avklarande gäller. 0 = för alltid (inom samma version).
TRAINING_VALID_DAYS = settings.valid_days


def _path() -> str:
    p = settings.store_path or os.path.join("data", "_training.json")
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


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso() -> str:
    return _now().isoformat(timespec="seconds")


def _is_valid(rec: dict) -> bool:
    """Har posten gått ut? Ett oläsbart datum räknas som ogiltigt (fail-closed)."""
    if not TRAINING_VALID_DAYS:
        return True
    try:
        done = datetime.fromisoformat(rec.get("completed_at", ""))
    except ValueError:
        return False
    if done.tzinfo is None:
        done = done.replace(tzinfo=timezone.utc)
    return _now() - done <= timedelta(days=TRAINING_VALID_DAYS)


def record(user: str, track: str, score: int = 0, total: int = 0,
           version: str = TRAINING_VERSION) -> dict:
    """Spara att en användare klarat ett spårs kunskapstest.

    Ett nytt godkänt försök skriver över det gamla (färskt datum + nytt resultat),
    så att omcertifiering faktiskt förnyar giltigheten."""
    user = (user or "okänd").strip().lower()
    items = _load()
    items = [r for r in items
             if not (r.get("user") == user and r.get("track") == track
                     and r.get("version") == version)]
    rec = {"user": user, "track": track, "version": version,
           "completed_at": _iso(), "score": score, "total": total}
    items.append(rec)
    _save(items)
    return rec


def has_completed(user: str, track: str, version: str | None = None) -> bool:
    """Har användaren ett giltigt avklarande? Utan `version` räknas alla GILTIGA_VERSIONER."""
    return completion_for(user, track, version) is not None


def tracks_for(user: str) -> list[str]:
    user = (user or "").strip().lower()
    return sorted({r["track"] for r in _load()
                   if r.get("user") == user and r.get("version") in GILTIGA_VERSIONER
                   and _is_valid(r)})


def completion_for(user: str, track: str, version: str | None = None) -> dict | None:
    """Senaste giltiga avklarandet, nyast först."""
    user = (user or "").strip().lower()
    if not user:
        return None
    versioner = (version,) if version else GILTIGA_VERSIONER
    traffar = [r for r in _load()
               if r.get("user") == user and r.get("track") == track
               and r.get("version") in versioner and _is_valid(r)]
    return max(traffar, key=lambda r: r.get("completed_at", ""), default=None)


# ---- Onboarding v4: godkänt test väntar på förbindelsen ---------------------------

_TESTSPAR = "byggare:test"


def record_test_pass(user: str, score: int, total: int) -> dict:
    """Ett godkänt test ger inte tillgång i sig: förbindelsen ska godkännas först.
    Posten är beviset för att testet är klarat när förbindelsen kommer."""
    return record(user, _TESTSPAR, score=score, total=total, version=ONBOARDING_VERSION)


def test_pass_for(user: str) -> dict | None:
    rec = completion_for(user, _TESTSPAR, ONBOARDING_VERSION)
    if not rec:
        return None
    try:
        klar = datetime.fromisoformat(rec.get("completed_at", ""))
    except ValueError:
        return None
    if klar.tzinfo is None:
        klar = klar.replace(tzinfo=timezone.utc)
    return rec if _now() - klar <= timedelta(hours=TEST_GILTIGT_TIMMAR) else None


def record_pledge(user: str, track: str, score: int, total: int, pledge_version: str) -> dict:
    """Förbindelsen är godkänd: användaren är utbildad. Loggen (paketets avsnitt 5) är
    själva posten: vem, när, förbindelsens version och testresultatet."""
    user = (user or "okänd").strip().lower()
    items = [r for r in _load()
             if not (r.get("user") == user and r.get("track") in (track, _TESTSPAR)
                     and r.get("version") == ONBOARDING_VERSION)]
    rec = {"user": user, "track": track, "version": ONBOARDING_VERSION,
           "completed_at": _iso(), "score": score, "total": total,
           "pledge_version": pledge_version, "pledge_at": _iso()}
    items.append(rec)
    _save(items)
    return rec


def list_completions() -> list[dict]:
    return sorted(_load(), key=lambda r: r.get("completed_at", ""), reverse=True)
