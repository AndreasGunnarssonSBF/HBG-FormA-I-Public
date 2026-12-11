#!/usr/bin/env python3
"""Paketvakten: spärrar riktiga id, publika IP-adresser och personmejl i repot.

Körs av .github/workflows/paketvakt.yml vid varje push och PR, och går att köra lokalt:

    python3 tools/skanna_paketet.py                    # hela repot (katalogen du står i)
    python3 tools/skanna_paketet.py --katalog <dir>    # en annan katalog

Slutkod 1 vid träff. Utskriften visar bara fil, rad och mönster – inte radens innehåll,
eftersom loggen kan vara publik.

Egna mönster: sätt miljövariabeln PAKETVAKT_MONSTER till ett reguljärt uttryck (skiftlägesokänsligt),
t.ex. organisationens namn, domäner och medarbetarnas namn. I GitHub: lägg det som en
Actions-hemlighet med samma namn, så syns mönstret inte i repot eller i loggen. Utan hemligheten
körs bara de allmänna mönstren nedan.

Träffar som är rätt där de står (påhittade värden i prov) står i TILLATET med skäl.
Bara standardbiblioteket.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

# id, regex, strikt, förklaring – samma format som utgivarens egen skanner (som läser listan härifrån).
GENERISKA: list[tuple[str, str, bool, str]] = [
    ("personmejl", r"\b[a-zåäö]+\.[a-zåäö]+\d*@(?!(?:[a-z-]+\.)*(?:exempelby\.se|exempel\.se|kommun\.example|formai\.example|example\.(?:com|org|net))\b)[a-z0-9-]+(?:\.[a-z0-9-]+)+",
     True, "förnamn.efternamn@ utanför exempeldomänerna – en riktig person?"),
    ("riktig-ip", r"\b(?!127\.|0\.0\.0\.0|10\.|172\.(1[6-9]|2\d|3[01])\.|192\.168\.|169\.254\.|203\.0\.113\.|198\.51\.100\.|192\.0\.2\.|255\.)\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", True, "publik IP-adress"),
    ("guid-kort", r"\b[0-9a-f]{8}-(?:…|\.\.\.)", True, "förkortat id (t.ex. en app-registrering) – kontrollera"),
    ("guid", r"\b(?!00000000-)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", True, "id (tenant, tunnel, app) – kontrollera"),
]

# Träffar som är rätt där de står, med skäl. (mönster-id, fil)
TILLATET: dict[tuple[str, str], str] = {
    ("riktig-ip", "fn-gateway/tests/test_gateway.py"): "påhittad klient-IP",
    ("riktig-ip", "npm-proxy/tests/test_proxy.py"): "en publik DNS-adress som otillåtet mål",
    ("riktig-ip", "policy/tests/test_bevakning_kalla.py"): "example.com:s adress (IANA)",
    ("riktig-ip", "scripts/prov_serverfunktioner.sh"): "en publik DNS-adress som internetmål i spärrprovet",
    ("guid", "app-sandbox/tests/test_etiketter.py"): "påhittade etikett-id",
    ("guid", "policy/tests/test_etiketter.py"): "påhittade etikett-id",
    ("guid", "forma-ui/tests/etiketter.test.ts"): "påhittade etikett-id",
    ("guid", "policy/tests/test_vem_ar_jag.py"): "Microsoft Graphs publika app-id (samma för alla)",
    ("personmejl", "policy/tests/test_bevakning_inkorg.py"): "påhittad adress i ett nyhetsbrev som ska maskas",
}

BINART = {".png", ".jpg", ".jpeg", ".gif", ".mp3", ".woff", ".woff2", ".ttf", ".ico", ".zip", ".pdf", ".docx",
          ".xlsx", ".pptx", ".lock"}
HOPPA_OVER = {".git", "node_modules"}


def filer_i(bas: Path) -> list[str]:
    return sorted(p.relative_to(bas).as_posix() for p in bas.rglob("*")
                  if p.is_file() and not HOPPA_OVER.intersection(p.relative_to(bas).parts))


def skanna(bas: Path, monster: list[tuple[str, re.Pattern[str]]]) -> list[tuple[str, int, str]]:
    traffar = []
    for f in filer_i(bas):
        if Path(f).suffix.lower() in BINART:
            continue
        try:
            text = (bas / f).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for nr, rad in enumerate(text.splitlines(), 1):
            for i, rx in monster:
                if (i, f) not in TILLATET and rx.search(rad):
                    traffar.append((f, nr, i))
    return traffar


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--katalog", type=Path, default=Path("."), help="katalogen som skannas (standard: där du står)")
    a = ap.parse_args()
    monster = [(i, re.compile(r)) for i, r, _, _ in GENERISKA]
    egna = os.environ.get("PAKETVAKT_MONSTER", "").strip()
    if egna:
        monster.append(("egna", re.compile(egna, re.I)))
    traffar = skanna(a.katalog.resolve(), monster)
    for f, nr, i in traffar:
        print(f"{f}:{nr}: {i}")
    print(f"Paketvakten: {len(traffar)} träffar ({len(monster)} mönster"
          f"{', med egna' if egna else ', utan egna – PAKETVAKT_MONSTER är tom'}).")
    if traffar:
        print("SPÄRR: byt värdet mot en platshållare eller ett påhittat exempel, eller lägg filen i "
              "TILLATET i tools/skanna_paketet.py med skälet.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
