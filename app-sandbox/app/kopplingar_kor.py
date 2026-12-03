"""CLI för kopplingarna — körs av scripts/kopplingar.sh via `docker exec`.

    python -m app.kopplingar_kor                  alla AKTIVA kopplingar
    python -m app.kopplingar_kor --koppling=ID    bara den (även om den inte är aktiv)
    python -m app.kopplingar_kor --torr           hämta och visa, skriv ingenting

Exitkod: 0 = ok · 2 = någon koppling misslyckades eller konfigurationen har fel · 1 = kunde inte köra.
"""
from __future__ import annotations

import asyncio
import sys

from . import kopplingar


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    torr = "--torr" in args
    endast = next((a.split("=", 1)[1] for a in args if a.startswith("--koppling=")), None)
    alla, fel = kopplingar.las_konfig()
    for f in fel:
        print(f"KONFIGFEL: {f}", file=sys.stderr)
    valda = [k for k in alla if k["id"] == endast] if endast else [k for k in alla if k["aktiv"]]
    if endast and not valda:
        print(f"kopplingar: ingen giltig koppling med id '{endast}'", file=sys.stderr)
        return 1
    if not valda:
        print("kopplingar: ingen aktiv koppling")
        return 2 if fel else 0
    anmarkning = bool(fel)
    for k in valda:
        rap = asyncio.run(kopplingar.kor(k, torr=torr))
        rad = f"=== {k['id']} ({k['typ']} → {k['app'] or '-'}) {'OK' if rap['ok'] else 'FEL'}"
        print(rad + (" (torr — inget skrivet)" if torr else ""))
        for samling, s in rap["samlingar"].items():
            print(f"   {samling}: {s}")
        if rap["rensade_falt"]:
            print(f"   ⚠️ skyddsnätet tog bort {rap['rensade_falt']} fält som liknade personuppgifter")
        if rap["fel"]:
            print(f"   FEL: {rap['fel']}", file=sys.stderr)
            anmarkning = True
    return 2 if anmarkning else 0


if __name__ == "__main__":
    raise SystemExit(main())
