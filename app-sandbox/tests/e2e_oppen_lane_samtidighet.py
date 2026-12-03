"""Klarar öppna lanen 15 samtidiga? — mät i stället för att påstå.

Bakgrund: i ANALYS_Samtidiga_anvandare.md stod att öppna lanen "klarar 15 samtidiga
redan i dag". Det var ett RESONEMANG (molnet har inget GPU-tak hos oss), inte en
mätning — och ett resonemang duger inte som underlag för att boka in en workshop.

Testet skickar N SMÅ samtidiga förfrågningar genom gatewayen (max_tokens är avsiktligt
minimalt — vi mäter samtidighet, inte genereringsfart) och svarar på tre frågor:

  1. Går de igenom parallellt, eller serialiseras de någonstans i kedjan?
  2. Kommer det 429/rate limit vid 15 samtidiga?
  3. Hur lång tid tar hela knippet jämfört med ett ensamt anrop?

⚠️ KOSTAR PENGAR. Varje körning är N anrop mot en molnmodell. Med max_tokens=8 är det
ören, men det är inte noll — kör inte i en loop.

    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 \
        python -B tests/e2e_oppen_lane_samtidighet.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import time

import httpx

from app.config import settings

ANTAL = int(os.environ.get("SAMTIDIGA", "15"))
MODELL = os.environ.get("LANE_MODELL", "formai-cloud")
MAX_TOKENS = 8

fel: list[str] = []
STEG: list[str] = []


def steg(namn: str, villkor: bool, extra: str = "") -> None:
    STEG.append(f"{'OK  ' if villkor else 'FEL '} {namn}{(' — ' + extra) if extra else ''}")
    if not villkor:
        fel.append(f"{namn} {extra}")


async def _ett(c: httpx.AsyncClient, i: int) -> dict:
    t0 = time.time()
    try:
        r = await c.post(
            settings.gateway_base_url.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {settings.gateway_api_key}",
                     "Content-Type": "application/json"},
            json={"model": MODELL, "max_tokens": MAX_TOKENS, "temperature": 0,
                  "messages": [{"role": "user", "content": f"Svara med ordet OK. ({i})"}]},
        )
        return {"i": i, "status": r.status_code, "start": t0, "slut": time.time(),
                "kropp": r.text[:120]}
    except Exception as e:  # noqa: BLE001
        return {"i": i, "status": 0, "start": t0, "slut": time.time(),
                "kropp": f"{type(e).__name__}: {e}"}


async def main() -> int:
    timeout = httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=30.0)
    limits = httpx.Limits(max_connections=ANTAL + 5, max_keepalive_connections=ANTAL + 5)
    async with httpx.AsyncClient(timeout=timeout, limits=limits) as c:
        # 1) Ett ensamt anrop som referens.
        ensam = await _ett(c, -1)
        ensam_tid = ensam["slut"] - ensam["start"]
        print(f"referens: ett ensamt anrop {ensam['status']} pa {ensam_tid:.2f} s", flush=True)

        # 2) N samtidiga.
        t0 = time.time()
        res = await asyncio.gather(*[_ett(c, i) for i in range(ANTAL)])
        total = time.time() - t0

    ok = [r for r in res if r["status"] == 200]
    rate = [r for r in res if r["status"] == 429]
    ovrigt = [r for r in res if r["status"] not in (200, 429)]

    # Överlappade de? Max antal anrop som var igang samtidigt.
    handelser = sorted([(r["start"], 1) for r in res] + [(r["slut"], -1) for r in res])
    nu = mest = 0
    for _t, d in handelser:
        nu += d
        mest = max(mest, nu)

    steg(f"alla {ANTAL} gick igenom", len(ok) == ANTAL,
         f"{len(ok)} OK, {len(rate)} rate-limit (429), {len(ovrigt)} ovrigt")
    if ovrigt:
        steg("inga ovantade fel", False, f"{ovrigt[0]['status']}: {ovrigt[0]['kropp']}")
    steg("de kordes PARALLELLT", mest >= max(2, ANTAL // 2),
         f"mest {mest} av {ANTAL} samtidigt")
    # Serialisering skulle ge ~ANTAL x ensam_tid. Parallellt ska det ligga nara ensam_tid.
    steg("knippet tog inte N x ett anrop", total < ensam_tid * max(2.0, ANTAL * 0.4),
         f"{total:.1f} s totalt mot {ensam_tid:.2f} s for ett")

    print("\n--- Resultat ---")
    for s in STEG:
        print("  " + s)
    print(f"\n  modell={MODELL} · {ANTAL} samtidiga pa {total:.1f} s "
          f"(ett ensamt: {ensam_tid:.2f} s, mest {mest} samtidigt)")
    print(f"  {len(STEG) - len(fel)} OK, {len(fel)} problem")
    for f in fel:
        print("  ! " + f)
    return 1 if fel else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
