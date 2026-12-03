"""Kör HELA e2e-sviten inifrån app-sandbox-containern och skriv en sammanfattning.

Varför: de enskilda e2e-skripten körs sällan tillsammans, och var och en skriver ut sitt
eget format. Efter en driftsättning vill man ha ETT svar på frågan "fungerar allt?" —
inte åtta utskrifter att tolka var för sig.

Kör så här (skriptet ligger inte i imagen — kopiera in det):
    docker cp scripts/e2e_total.py formai-app-sandbox-1:/tmp/et.py
    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 python -B /tmp/et.py

Ordningen är billigast först: routing och granskning innan de test som genererar kod
(e2e_mallar kör lokala modellen, smoke_skapa kostar moln-tokens).

⚠️ EXIT-KODEN ÄR INTE HELA SANNINGEN. `e2e_mallar` avslutar ALLTID 0 — med flit, så
modellvarians inte bryter CI — och skulle därför visas som PASS även om varenda mall
misslyckades. Den sortens test måste läsas som en siffra, inte som en färg. Därför har
varje test ett valfritt `motto`: en regex som plockar ut testets egen resultatrad till
sammanfattningen, och en flagga `alltid_noll` som gör att status skrivs ut som
"SE SIFFRAN" i stället för "PASS". Loggarna sparas alltid i /tmp/e2e_total/.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time

# (namn, skript, timeout, resultatrad-regex eller None, avslutar-alltid-0, extra env)
#
# ⚠️ e2e_mallar kör 11 mallar × RUNS körningar genom den LOKALA modellen. Med default
# RUNS=3 blir det 33 genereringar à upp till 420 s — timmar, inte minuter. I sviten körs
# den därför med RUNS=1: alla mallar en gång var. Vill man mäta flakiness kör man den
# separat med RUNS=3.
TESTER = [
    ("e2e_kedja", "tests/e2e_kedja.py", 300, r"^\s*\d+ vagar OK.*$", False, {}),
    ("e2e_vendor", "tests/e2e_vendor.py", 900, r"^\s*\d+ OK, \d+ problem$", False, {}),
    ("e2e_byggko", "tests/e2e_byggko.py", 900, r"^\s*\d+ byggen pa .*$", False, {}),
    ("e2e_access_gate", "tests/e2e_access_gate.py", 900, r"^\s*\d+ OK, \d+ problem$", False, {}),
    ("e2e_larm", "tests/e2e_larm.py", 600, r"^\s*\d+ OK, \d+ problem$", False, {}),
    ("e2e_pii_telefon", "tests/e2e_pii_telefon.py", 300, r"^\s*\d+ OK, \d+ problem$", False, {}),
    ("e2e_chatt", "tests/e2e_chatt.py", 900, r"^\s*\d+ OK, \d+ problem$", False, {}),
    ("e2e_oppen_lane", "tests/e2e_oppen_lane_samtidighet.py", 600, r"^\s*\d+ OK, \d+ problem$", False, {}),
    ("e2e_codereview", "tests/e2e_codereview.py", 900, None, False, {}),
    # Mönstren får INTE ha grupper — findall returnerar då gruppen i stället för raden.
    # Min första variant plockade ut "88 88" ur "==== RESULTAT: 88/88 PASS ====".
    ("e2e_publish", "tests/e2e_publish.py", 1200, r"^=+ RESULTAT:.*$", False, {}),
    ("e2e_transcribe", "tests/e2e_transcribe.py", 600, r"^=+ (?:ALLT OK|\d+ FEL) =+$", False, {}),
    ("e2e_storskaligt", "tests/e2e_storskaligt.py", 1200, None, False, {}),
    ("e2e_mallar", "tests/e2e_mallar.py", 3600, r"^=+ TOTALT:.*$", True, {"RUNS": "1"}),
    ("smoke_cutover", "tests/smoke_cutover.py", 900, r"^=> ROKTEST .*$", False, {}),
    ("smoke_skapa", "tests/smoke_skapa.py", 900, r"^=> SKAPA-ROKTEST .*$", False, {}),
]


def _text(x) -> str:
    """subprocess ger bytes i TimeoutExpired.stdout ÄVEN med text=True. Att konkatenera
    den med en str kraschade hela sviten mitt i — ett timeout-fall som tog ner körningen
    i stället för att rapporteras."""
    if x is None:
        return ""
    return x.decode("utf-8", "replace") if isinstance(x, (bytes, bytearray)) else str(x)


def _motto(utdata: str, monster: str | None) -> str:
    """Testets egen resultatrad — den sista som matchar, så en sammanfattning vinner
    över en delrapport med samma form."""
    if not monster:
        return ""
    traffar = re.findall(monster, utdata, re.M)
    if not traffar:
        return ""
    sista = traffar[-1]
    return (sista if isinstance(sista, str) else " ".join(sista)).strip()

LOGGKATALOG = "/tmp/e2e_total"


def kor(namn: str, skript: str, timeout: int, monster: str | None = None,
        alltid_noll: bool = False, extra: dict | None = None) -> tuple[str, float, str, str]:
    """Returnerar (status, sekunder, loggfil, resultatrad)."""
    logg = os.path.join(LOGGKATALOG, namn + ".log")
    miljo = dict(os.environ, PYTHONPATH="/app", PYTHONUNBUFFERED="1", **(extra or {}))
    start = time.time()
    try:
        r = subprocess.run(
            [sys.executable, "-B", skript],
            cwd="/app", env=miljo, timeout=timeout,
            capture_output=True, text=True, errors="replace",
        )
        utdata = r.stdout + ("\n--- stderr ---\n" + r.stderr if r.stderr.strip() else "")
        # Exit 3 = testet hoppade över SIG SJÄLVT (saknad förutsättning, t.ex. ingen
        # SSO-session). Varken grönt eller rött: ett överhoppat test är inte godkänt,
        # och ett permanent rött slutar man läsa.
        if r.returncode == 3:
            status = "HOPPAT"
        else:
            status = "PASS" if r.returncode == 0 else f"FAIL (exit {r.returncode})"
    except subprocess.TimeoutExpired as e:
        utdata = _text(e.stdout) + f"\n[TIMEOUT efter {timeout} s]"
        status = "TIMEOUT"
    except Exception as e:  # noqa: BLE001
        utdata, status = repr(e), "KRASCH"
    sek = time.time() - start
    with open(logg, "w", encoding="utf-8") as fh:
        fh.write(utdata)
    if alltid_noll and status == "PASS":
        # Testet kan inte falla på exit-koden. Att kalla det PASS vore att hitta på ett
        # besked det aldrig gav.
        status = "SE SIFFRAN"
    return status, sek, logg, _motto(utdata, monster)


def main() -> int:
    os.makedirs(LOGGKATALOG, exist_ok=True)
    resultat = []
    for namn, skript, timeout, monster, alltid_noll, extra in TESTER:
        if not os.path.exists(os.path.join("/app", skript)):
            resultat.append((namn, "SAKNAS", 0.0, ""))
            print(f"[ {namn:16} ] SAKNAS ({skript} finns inte i imagen)", flush=True)
            continue
        print(f"[ {namn:16} ] kör ...", flush=True)
        # Ett fel i RUNNERN får inte ta ner körningen — då tappar man alla test efter
        # det som gick sönder, vilket är precis vad som hände en gång.
        try:
            status, sek, logg, rad = kor(namn, skript, timeout, monster, alltid_noll, extra)
        except Exception as e:  # noqa: BLE001
            status, sek, logg, rad = "RUNNER-FEL", 0.0, "-", repr(e)[:160]
        resultat.append((namn, status, sek, rad))
        print(f"[ {namn:16} ] {status} på {sek:.0f} s → {logg}"
              + (f"\n{'':20}{rad}" if rad else ""), flush=True)

    print("\n" + "=" * 70)
    print("SAMMANFATTNING")
    print("=" * 70)
    for namn, status, sek, rad in resultat:
        print(f"  {namn:18} {status:12} {sek:6.0f} s  {rad}")
    fel = [n for n, s, _, _ in resultat if s not in ("PASS", "SE SIFFRAN", "HOPPAT")]
    las_sjalv = [n for n, s, _, _ in resultat if s == "SE SIFFRAN"]
    hoppade = [n for n, s, _, _ in resultat if s == "HOPPAT"]
    print("=" * 70)
    if las_sjalv:
        print("LÄS SIFFRAN SJÄLV (testet avslutar alltid 0): " + ", ".join(las_sjalv))
    if hoppade:
        print("HOPPADE (kördes ALDRIG — inte godkända): " + ", ".join(hoppade))
    print("Loggar: " + LOGGKATALOG)
    if fel:
        print("EJ GRÖNA: " + ", ".join(fel))
        return 1
    print("INGA RÖDA")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
