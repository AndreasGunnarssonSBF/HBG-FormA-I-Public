"""Inmatning av en integritetskörning: `docker exec -i policy python -m app.integrity_ingest`.

Läser rapporten som JSON på stdin (se scripts/integritetsvakt.sh) och lämnar den till
integrity.ingest(). Ingen HTTP, ingen nyckel — den som redan får köra `docker exec` på
värden har högre behörighet än något API vi kunde skydda med en token.

Exitkod: 0 = oförändrat/baslinje satt · 2 = AVVIKELSE **eller PII-larm** (cron mailar då
även själv om MAILTO är satt) · 1 = trasig indata.

PII-larmen (appar klassade öppen/intern som skickat personuppgifter) räknas som något
att agera på — inte som en baslinje-avvikelse. De kan aldrig godkännas bort; de
försvinner när någon kvitterar dem i app-sandbox.
"""
from __future__ import annotations

import json
import sys

from . import integrity


def main() -> int:
    raw = sys.stdin.read()
    try:
        rapport = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"integritetsvakt: kunde inte tolka JSON på stdin: {e}", file=sys.stderr)
        return 1
    try:
        korning = integrity.ingest(rapport)
    except ValueError as e:
        print(f"integritetsvakt: {e}", file=sys.stderr)
        return 1
    larm = korning.get("pii_larm") or []
    print(f"{korning['status']}: {len(korning['avvikelser'])} avvikelse(r), "
          f"{len(larm)} PII-larm, {korning['antal_poster']} poster kontrollerade"
          + (f" · {korning.get('mejlnotis', '')}" if korning.get("mejlnotis") else ""))
    # Exit 2 även för PII-larm: annars hade cron-loggen sagt "oförändrat" en dag när en
    # app faktiskt skickat personuppgifter, och den som läser loggen i stället för
    # mejlet hade missat det helt.
    return 2 if (korning["avvikelser"] or larm) else 0


if __name__ == "__main__":
    raise SystemExit(main())
