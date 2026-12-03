"""Skickar förfallna påminnelser. Körs av cron på värden (scripts/paminnelser.sh).

    */15 * * * *  /opt/formai/scripts/paminnelser.sh >> /opt/formai/paminnelser.log 2>&1

Mejlvägen är plattformens enda: `POST policy:8000/notify/mejl` med NOTIFY_TOKEN. Samma
väg som n8n-flödena använder, samma domänspärr, samma journal. Appen får aldrig en egen
mejlkanal — då hade domänspärren varit ett löfte utan lås.

Torrkörning är standard. `--kor` skickar på riktigt, precis som livscykelvakten:
en vakt som mejlar direkt vid första körningen mejlar fel människor.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone

import httpx

from . import atkomstpaminnelse, paminnelser, rum
from .config import settings

NOTIFY_URL = os.environ.get("NOTIFY_URL", "http://policy:8000/notify/mejl")
NOTIFY_TOKEN = os.environ.get("NOTIFY_TOKEN", "")

# Tak per körning. En app som lagt en trasig upprepning ska inte kunna skicka tusen
# mejl innan någon hinner reagera.
MAX_PER_KORNING = 50


def _skicka(rad: dict) -> tuple[bool, str]:
    # Plattformens egna mejl om åtkomstperioder (atkomstpaminnelse.py) kommer från
    # FormA(I), inte från appen — signaturen och källan säger det.
    atkomst = rad.get("typ") in ("fore", "utgang")
    kropp = {
        "till": rad["till"],
        "amne": rad["amne"],
        "text": (rad.get("text") or "").strip()
                + ("\n\n— FormA(I)" if atkomst
                   else f"\n\n— Påminnelse från appen {rad['app_id']} i FormA(I)."),
        "kalla": f"{'atkomst' if atkomst else 'paminnelse'}:{rad['app_id']}",
    }
    try:
        r = httpx.post(NOTIFY_URL, json=kropp,
                       headers={"X-Notify-Token": NOTIFY_TOKEN}, timeout=30)
    except Exception as e:  # noqa: BLE001
        return False, f"kunde inte nå notis-tjänsten: {type(e).__name__}"
    if r.status_code != 200:
        return False, f"notis-tjänsten svarade {r.status_code}: {r.text[:120]}"
    d = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    return bool(d.get("ok", True)), str(d.get("notis") or "skickat")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--kor", action="store_true", help="skicka på riktigt")
    p.add_argument("--max", type=int, default=MAX_PER_KORNING)
    args = p.parse_args(argv)

    nu = datetime.now(timezone.utc)
    forfallna_rader = paminnelser.forfallna(nu)
    # Påminnelser om åtkomstperioder (2026-10-13) går samma väg, i samma körning.
    atkomst_rader = atkomstpaminnelse.att_skicka(nu)
    print(f"{nu.isoformat(timespec='seconds')} · förfallna: {len(forfallna_rader)} "
          f"· åtkomst: {len(atkomst_rader)} "
          f"· läge: {'SKARPT' if args.kor else 'torrkörning'}")
    # Rum vars gallringsdatum passerat (2026-10-20, ./rum). Raderas i samma körning —
    # innan mejlen, så att ett fel i utskicket aldrig låter gamla retrolappar ligga kvar.
    rum_gallrade = rum.gallra(nu, torr=not args.kor)
    print(f"  rum att gallra: {rum_gallrade}{'' if args.kor else ' (torrkörning, inget raderat)'}")
    if not args.kor:
        for rad in forfallna_rader[:args.max]:
            print(f"  skulle skicka → {rad['till']} · {rad['amne']} "
                  f"· ({rad['upprepning']}, app {rad['app_id']})")
        for rad in atkomst_rader[:args.max]:
            print(f"  skulle skicka (åtkomst) → {rad['till']} · {rad['amne']}")
        return 0
    if not NOTIFY_TOKEN:
        print("FEL: NOTIFY_TOKEN saknas — inga mejl skickade.", file=sys.stderr)
        return 1

    ok = fel = 0
    for rad in forfallna_rader[:args.max]:
        lyckades, besked = _skicka(rad)
        paminnelser.kvittera(rad["id"], lyckades, nu)
        if lyckades:
            ok += 1
            print(f"  skickat → {rad['till']} · {rad['amne']}")
        else:
            fel += 1
            print(f"  FEL → {rad['till']} · {besked}", file=sys.stderr)
    for rad in atkomst_rader[:args.max]:
        lyckades, besked = _skicka(rad)
        if lyckades:
            atkomstpaminnelse.kvittera(rad)      # bara vid lyckat utskick — annars nytt försök
            ok += 1
            print(f"  skickat (åtkomst) → {rad['till']} · {rad['amne']}")
        else:
            fel += 1
            print(f"  FEL (åtkomst) → {rad['till']} · {besked}", file=sys.stderr)
    print(f"klart: {ok} skickade, {fel} fel (apps_dir={settings.apps_dir})")
    return 1 if fel else 0


if __name__ == "__main__":
    sys.exit(main())
