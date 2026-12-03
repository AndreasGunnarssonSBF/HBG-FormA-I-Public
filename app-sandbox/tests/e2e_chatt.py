"""E2E för chatten (`/chatt/stream`) — strömmar den, eller buffrar den?

Öppen fråga sedan 2026-09-09: byggen buffrade hela svaret för att gateway-guardrailen
var aktiv (åtgärdat i `79bc146` genom att maska lokalt i stället). Policy skickar
fortfarande guardrails per request via `gateway.guardrails_for`, så chatten *borde*
buffra likadant — men det var en **gissning**, och en gissning duger inte som
backlog-punkt i evighet.

Testet mäter tre saker per läge:
  1. Kommer det ett svar alls?
  2. Hur lång tid till FÖRSTA tecknet (tystnaden är det användaren märker)?
  3. Hur många chunkar? En enda chunk = buffrat.

Två lägen körs: öppet (moln, maskas → misstänkt) och stängt (lokal modell, maskas ej).
Skillnaden mellan dem är själva beviset.

    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 \
        python -B tests/e2e_chatt.py
"""
from __future__ import annotations

import json
import os
import sys
import time

import httpx

POLICY = os.environ.get("POLICY_INTERNAL_URL", "http://policy:8000")
FRAGA = os.environ.get("CHATT_FRAGA", "Förklara kort vad en detaljplan är.")

fel: list[str] = []
STEG: list[str] = []


def steg(namn: str, villkor: bool, extra: str = "") -> None:
    STEG.append(f"{'OK  ' if villkor else 'FEL '} {namn}{(' — ' + extra) if extra else ''}")
    if not villkor:
        fel.append(f"{namn} {extra}")


def kor(oppet: bool) -> dict:
    """Returnerar {modell, chunkar, forsta_tecken_s, total_s, tecken}."""
    t0 = time.time()
    forsta = None
    chunkar = 0
    tecken = 0
    modell = None
    with httpx.Client(timeout=httpx.Timeout(connect=15.0, read=240.0, write=30.0, pool=10.0)) as c:
        with c.stream("POST", f"{POLICY}/chatt/stream",
                      json={"fraga": FRAGA, "historik": [], "oppet_lage": oppet}) as r:
            if r.status_code != 200:
                return {"fel": f"HTTP {r.status_code}", "kropp": r.text[:200]}
            for rad in r.iter_lines():
                if not rad or not rad.startswith("data:"):
                    continue
                try:
                    ev = json.loads(rad[5:].strip())
                except Exception:  # noqa: BLE001
                    continue
                typ = ev.get("type")
                if typ in ("model", "start", "modell"):
                    modell = ev.get("model") or ev.get("modell") or modell
                bit = ev.get("text") or ev.get("delta") or ev.get("content") or ""
                if bit:
                    chunkar += 1
                    tecken += len(bit)
                    if forsta is None:
                        forsta = time.time() - t0
                if typ in ("done", "slut"):
                    break
    return {"modell": modell, "chunkar": chunkar, "tecken": tecken,
            "forsta_tecken_s": forsta, "total_s": time.time() - t0}


print(f"--- Chatten, tva lagen. Fraga: {FRAGA!r} ---", flush=True)
resultat = {}
for namn, oppet in (("stangt (lokal modell)", False), ("oppet (moln)", True)):
    r = kor(oppet)
    resultat[namn] = r
    if r.get("fel"):
        steg(f"{namn}: svarar", False, f"{r['fel']} {r.get('kropp','')}")
        continue
    print(f"  {namn}: modell={r['modell']} chunkar={r['chunkar']} "
          f"forsta={r['forsta_tecken_s']} total={r['total_s']:.1f}s tecken={r['tecken']}",
          flush=True)
    steg(f"{namn}: nagot kom tillbaka", r["tecken"] > 0,
         f"{r['tecken']} tecken i {r['chunkar']} chunkar")

# ---- Slutsatsen: buffrar den? ------------------------------------------------
# En buffrad strom kanns igen pa att ALLT kommer i en (eller ett par) chunkar OCH att
# forsta tecknet dyker upp lika sent som svaret ar klart.
for namn, r in resultat.items():
    if r.get("fel") or not r.get("tecken"):
        continue
    buffrad = r["chunkar"] <= 2 and (r["forsta_tecken_s"] or 0) > 0.6 * r["total_s"]
    STEG.append(f"i    {namn}: {'BUFFRAR' if buffrad else 'strommar'} "
                f"({r['chunkar']} chunkar, forsta tecknet efter "
                f"{(r['forsta_tecken_s'] or 0):.1f}s av {r['total_s']:.1f}s)")

print("\n--- Resultat ---")
for s in STEG:
    print("  " + s)
print(f"\n  {len([s for s in STEG if s.startswith('OK')])} OK, {len(fel)} problem")
for f in fel:
    print("  ! " + f)
# Buffring ar ett FYND att rapportera, inte ett testfel — testet falls bara om chatten
# inte svarar alls. Att gora buffring rott hade gjort sviten rod tills nagon hinner
# fixa den, och da slutar farger betyda nagot (se E2E_TACKNING.md).
sys.exit(1 if fel else 0)
