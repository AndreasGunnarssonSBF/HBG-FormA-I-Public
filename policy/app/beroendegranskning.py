"""Veckans beroendegranskning: kända sårbarheter i plattformens låsfiler.

Värden kör `scripts/beroendegranskning.sh` (cron måndagar 06:45): pip-audit på varje
requirements.lock och npm audit (höga och kritiska) på varje package-lock.json, i slängbara
containrar. Resultatet skickas in hit med
`docker exec -i policy python -m app.beroendegranskning` och sparas i
<projects_dir>/_beroendegranskning.json. Driftläget (halsa.py) läser det.

Varför på servern och inte bara i GitHub Actions: CI:s veckokörning startade aldrig
(2026-11-23), och ingen märkte det. En cron på värden kör alltid, och Driftläget larmar
om den uteblir. CI:s veckokörning finns kvar som en extra kontroll.

Samma mönster som integritetsvakten: värden samlar in, policy bedömer. Ingen HTTP och
ingen nyckel; den som får köra `docker exec` har redan högre behörighet.

Exitkod: 0 = inga fynd · 2 = fynd eller verktygsfel · 1 = trasig indata.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone

from .config import settings

MAX_DAGAR = 8          # körs varje måndag; äldre än så = den har uteblivit


def _path() -> str:
    p = os.path.join(settings.projects_dir, "_beroendegranskning.json")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


def _lista(v, falt: str) -> list:
    if not isinstance(v, list):
        raise ValueError(f"'{falt}' ska vara en lista")
    return v


def spara(rapport: dict) -> dict:
    """Validerar och sparar en körning. Kastar ValueError vid trasig indata."""
    if not isinstance(rapport, dict):
        raise ValueError("rapporten ska vara ett JSON-objekt")
    granskade = [str(x) for x in _lista(rapport.get("granskade"), "granskade")]
    if not granskade:
        raise ValueError("inga låsfiler granskades")
    fynd = []
    for f in _lista(rapport.get("fynd", []), "fynd"):
        if not isinstance(f, dict):
            raise ValueError("varje fynd ska vara ett objekt")
        fynd.append({k: str(f.get(k, ""))[:200] for k in ("fil", "paket", "version", "id", "allvar", "fix")})
    fel = [str(x)[:300] for x in _lista(rapport.get("fel", []), "fel")]
    korning = {
        "tid": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "granskade": granskade,
        "fynd": fynd,
        "fel": fel,
    }
    p = _path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(korning, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, p)
    return korning


def status() -> dict | None:
    """Senaste körningen, eller None om den aldrig har körts (eller filen är trasig)."""
    try:
        with open(_path(), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) and d.get("tid") else None
    except Exception:  # noqa: BLE001 — saknad eller trasig fil ska inte fälla Driftläget
        return None


def alder_dagar(s: dict, nu: datetime | None = None) -> float:
    t = datetime.fromisoformat(str(s["tid"]).replace("Z", "+00:00"))
    return ((nu or datetime.now(timezone.utc)) - t).total_seconds() / 86400


def main() -> int:
    try:
        korning = spara(json.loads(sys.stdin.read()))
    except (json.JSONDecodeError, ValueError) as e:
        print(f"beroendegranskning: trasig indata: {e}", file=sys.stderr)
        return 1
    print(f"{len(korning['granskade'])} låsfiler granskade, {len(korning['fynd'])} fynd, "
          f"{len(korning['fel'])} verktygsfel")
    for f in korning["fynd"][:20]:
        print(f"  FYND {f['fil']}: {f['paket']} {f['version']} {f['id']} {f['allvar']} fix={f['fix']}")
    for e in korning["fel"]:
        print(f"  FEL  {e}")
    return 2 if (korning["fynd"] or korning["fel"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
