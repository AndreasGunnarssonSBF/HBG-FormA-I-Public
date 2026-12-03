"""E2E för byggkön: fyra samtidiga byggen mot den RIKTIGA kedjan.

Enhetstesterna (`test_byggko.py`) visar att semaforen håller när bygget är en stub.
De kan inte visa att kön håller när byggena är riktiga containrar som konkurrerar om
6 vCPU — och det var precis där det gick fel: utan tak blev allt långsammare samtidigt
tills 600 s-timeouten slog till, och en pilotanvändare fick "gateway time-out 504".

Testet bygger fyra små appar samtidigt och kräver att:
  * ingen tidpunkt har fler än `queue_concurrency` byggen igång,
  * den som väntar FÅR en köplats att visa (annars ser väntan ut som en hängning),
  * alla fyra blir klara — köad väntan får aldrig bli ett fel.

Körs inifrån app-sandbox-containern:
    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 \
        python -B tests/e2e_byggko.py
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

BAS = os.environ.get("KEDJA_BAS", "http://forma-ui:80")
MIG = os.environ.get("KEDJA_EPOST", "e2e-ko@exempelby.se")
H = {"X-Auth-Request-Email": MIG, "Cf-Access-Authenticated-User-Email": MIG,
     "Content-Type": "application/json"}
ANTAL = int(os.environ.get("KO_ANTAL", "4"))

fel: list[str] = []
STEG: list[str] = []
_las = threading.Lock()


def steg(namn: str, villkor: bool, extra: str = "") -> None:
    with _las:
        STEG.append(f"{'OK  ' if villkor else 'FEL '} {namn}{(' — ' + extra) if extra else ''}")
        if not villkor:
            fel.append(f"{namn} {extra}")


def _hamta(vag: str, metod: str = "GET", kropp: dict | None = None) -> tuple[int, str]:
    data = json.dumps(kropp).encode() if kropp is not None else None
    req = urllib.request.Request(BAS + vag, data=data, headers=H, method=metod)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read(20000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(20000).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return 0, f"{type(e).__name__}: {e}"


def _paket(pid: str) -> dict:
    sida = (f"<!doctype html><html lang=sv><head><meta charset=utf-8><title>{pid}</title>"
            f"</head><body><h1>Kotest {pid}</h1></body></html>")
    return {
        "title": f"Kotest {pid}",
        "description": "En liten testsida for koen, utan personuppgifter.",
        "open_lane": True,
        "owner_email": MIG,
        "files": [
            {"path": "index.html", "content": sida},
            {"path": "package.json", "content": json.dumps(
                {"name": pid, "private": True, "version": "0.0.0",
                 "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^7.0.0"}})},
        ],
    }


stickprov: list[dict] = []      # observationer: hur många byggde samtidigt?
resultat: dict[str, str] = {}
sag_koplats: dict[str, int] = {}


def kor(pid: str) -> None:
    k, t = _hamta(f"/apps/{pid}/build", "POST", _paket(pid))
    if k != 200:
        resultat[pid] = f"start-fel {k} {t[:80]}"
        return
    for _ in range(240):
        time.sleep(2.5)
        k2, t2 = _hamta(f"/apps/{pid}/build/status")
        try:
            d = json.loads(t2)
        except Exception:  # noqa: BLE001
            continue
        plats = d.get("queue_position")
        if plats:
            sag_koplats[pid] = plats
        with _las:
            stickprov.append({"pid": pid, "plats": plats, "status": d.get("status"),
                              "tak": d.get("queue_concurrency"), "t": time.time()})
        if d.get("status") in ("done", "error"):
            resultat[pid] = d.get("status") + (f" ({d.get('stage')})" if d.get("status") == "error" else "")
            return
    resultat[pid] = "timeout"


print(f"--- Startar {ANTAL} byggen samtidigt ---", flush=True)
pids = [f"e2e-ko-{int(time.time())}-{i}" for i in range(ANTAL)]
tradar = [threading.Thread(target=kor, args=(p,)) for p in pids]
t0 = time.time()
for tr in tradar:
    tr.start()
for tr in tradar:
    tr.join()
tid = time.time() - t0

# ---- 1. Taket hölls -------------------------------------------------------
tak = next((s["tak"] for s in stickprov if s.get("tak")), None)
# Vid varje mättillfälle: hur många av apparna var IGÅNG (status building, ingen köplats)?
per_tid: dict[int, int] = {}
for s in stickprov:
    if s["status"] == "building" and not s["plats"]:
        per_tid[int(s["t"])] = per_tid.get(int(s["t"]), 0) + 1
max_samtidigt = max(per_tid.values()) if per_tid else 0

steg("taket rapporteras", bool(tak), f"queue_concurrency={tak}")
steg("aldrig fler igang an taket", tak is not None and max_samtidigt <= tak,
     f"mest {max_samtidigt} samtidigt, tak {tak}")

# ---- 2. Väntan syntes -----------------------------------------------------
steg("nagon fick en synlig koplats", len(sag_koplats) > 0,
     f"{len(sag_koplats)} av {ANTAL} sag en koplats: {sag_koplats}")

# ---- 3. Ingen straffades med ett fel --------------------------------------
klara = [p for p, r in resultat.items() if r == "done"]
steg("alla byggen blev klara", len(klara) == ANTAL,
     f"{len(klara)}/{ANTAL} done — {resultat}")

for p in pids:
    _hamta(f"/apps/{p}", "DELETE")

print("\n--- Resultat ---")
for s in STEG:
    print("  " + s)
print(f"\n  {ANTAL} byggen pa {tid:.0f} s, mest {max_samtidigt} samtidigt (tak {tak})")
print(f"  {len(STEG) - len(fel)} OK, {len(fel)} problem")
for f in fel:
    print("  ! " + f)
sys.exit(1 if fel else 0)
