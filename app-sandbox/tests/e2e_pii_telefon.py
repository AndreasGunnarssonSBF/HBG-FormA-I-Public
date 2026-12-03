"""E2E: maskas svenska telefonnummer nu? Och maskas inte det som INTE ar nummer?

`070-123 45 67` gick rakt igenom Presidios inbyggda PhoneRecognizer (region `en`).
Luckan var lagprioriterad nar klassningen var strang; sedan oppen blev default bar
maskningen mer vikt.

Testet kor mot de RIKTIGA Presidio-sidovagnarna genom app-sandbox egen maskning — samma
vag som ett moln-anrop tar. Halften av fallen ar negativa: en maskning som ater
personnummer, belopp eller ordernummer skapar trasiga prompter i stallet for skydd.

    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 \
        python -B tests/e2e_pii_telefon.py
"""
from __future__ import annotations

import asyncio
import sys

from app.config import settings
from app.pii import maskera_text

# (text, ska maskeras?)
FALL: list[tuple[str, bool]] = [
    # Ska maskas — svenska nummer som folk faktiskt skriver dem.
    ("Ring mig pa 070-123 45 67 om det brinner.", True),
    ("Mobil: 0701234567", True),
    ("Kontakt 070 123 45 67", True),
    ("Vaxeln: 0123-45 67 89", True),
    ("Ring 08-123 456 78 for support.", True),
    ("Internationellt: +46 70 123 45 67", True),
    ("Skriv till +46701234567", True),
    ("031-12 34 56 ar receptionen", True),
    # Ska INTE maskas — en maskning som ater dessa gor prompten trasig.
    ("Personnummer 850101-1234 ska daremot fangas som personnummer.", True),
    ("Fakturan ar pa 1 234 567 kronor.", False),
    ("Ordernummer 20240115 ska sta kvar.", False),
    ("Aret 2026 och siffran 42.", False),
    ("Version 1.2.3 av appen.", False),
    ("Vi bygger 15 appar i piloten.", False),
]

fel: list[str] = []


async def main() -> int:
    print(f"analyzer={settings.presidio_analyzer_url}", flush=True)
    for text, ska in FALL:
        ut = await maskera_text(text, settings.presidio_analyzer_url,
                                settings.presidio_anonymizer_url)
        if ut is None:
            fel.append(f"maskningen svarade inte alls for {text!r}")
            print(f"  FEL  {text!r} -> None (sidovagn nere?)")
            continue
        maskad = ut != text
        ok = maskad == ska
        if not ok:
            fel.append(f"{text!r} -> {ut!r} (vantade {'maskning' if ska else 'orord'})")
        print(f"  {'OK  ' if ok else 'FEL '} {text[:44]:46} -> {ut[:52]}")

    print(f"\n  {len(FALL) - len(fel)} OK, {len(fel)} problem")
    for f in fel:
        print("  ! " + f)
    return 1 if fel else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
