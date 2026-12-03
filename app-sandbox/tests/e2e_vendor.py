"""E2E för de delade biblioteken: /app/_vendor/ (i dag GeoGebra).

Poängen med hela konstruktionen är att `script-src` får förbli `'self'` — biblioteket
flyttades hit i stället för att gränsen öppnades. Det här testet kör den vägen på
riktigt, genom nginx och Traefik-routingen, för det som enhetstesterna inte kan visa:

  1. Filen serveras, med rätt Content-Type.
  2. Den serveras UTAN inloggning (publika lärarsidor har ingen).
  3. Sökvägen går inte att ta sig ut ur.
  4. En app som faktiskt laddar biblioteket byggs och serveras.
  5. En app som laddar GeoGebra från deras server stoppas — med det RIKTADE beskedet
     som säger vilken rad som ska ändras, inte ett allmänt "importera från npm".

Körs inifrån app-sandbox-containern:
    docker cp app-sandbox/tests/e2e_vendor.py formai-app-sandbox-1:/tmp/ev.py
    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 python -B /tmp/ev.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BAS = os.environ.get("KEDJA_BAS", "http://forma-ui:80")
MIG = os.environ.get("KEDJA_EPOST", "e2e-vendor@exempelby.se")
H = {"X-Auth-Request-Email": MIG, "Cf-Access-Authenticated-User-Email": MIG,
     "Content-Type": "application/json"}
VENDOR = "/app/_vendor/geogebra"

fel: list[str] = []
STEG: list[str] = []


def steg(namn: str, villkor: bool, extra: str = "") -> None:
    STEG.append(f"{'OK  ' if villkor else 'FEL '} {namn}{(' — ' + extra) if extra else ''}")
    if not villkor:
        fel.append(f"{namn} {extra}")


def _hamta(vag: str, metod: str = "GET", kropp: dict | None = None,
           headers: dict | None = None) -> tuple[int, dict, str]:
    data = json.dumps(kropp).encode() if kropp is not None else None
    req = urllib.request.Request(BAS + vag, data=data,
                                 headers=H if headers is None else headers, method=metod)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, dict(r.headers), r.read(20000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read(20000).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return 0, {}, f"{type(e).__name__}: {e}"


# ------------------------------------------------------------------ 1-3. filen
print("\n--- 1. Biblioteket serveras ---", flush=True)

k, h, t = _hamta(f"{VENDOR}/deployggb.js")
steg("deployggb.js serveras", k == 200 and len(t) > 500, f"status {k}, {len(t)} tecken")
steg("rätt Content-Type", "javascript" in h.get("Content-Type", "").lower(),
     h.get("Content-Type", "(ingen)"))

# Ingen identitet alls — så ser en publik lärarsidas besökare ut.
k, _h, _t = _hamta(f"{VENDOR}/deployggb.js", headers={"Content-Type": "application/json"})
steg("serveras UTAN inloggning", k == 200,
     f"status {k} (publika appar har ingen identitet — 30x/403 här bryter dem)")

print("\n--- 2. Sökvägen går inte att ta sig ut ur ---", flush=True)
# ⚠️ Det HÄR testet bevisar kedjan, inte koden. Uppmätt: både rå `..` och den
# procentkodade varianten stoppas redan av klientens/nginx normalisering — ingen av dem
# når fram till `vendor.sok_fil()`. Det är bra (två lager), men det betyder att ett grönt
# svar här INTE säger något om spärren i koden. Den täcks av `test_vendor.py`, som anropar
# `sok_fil()` direkt med `..` och med en symlänk ut ur katalogen.
for elak in ("/app/_vendor/../../etc/passwd",
             "/app/_vendor/geogebra/../../../../etc/passwd",
             "/app/_vendor/%2e%2e%2f%2e%2e%2fetc%2fpasswd",
             "/app/_vendor/geogebra%2f%2e%2e%2f%2e%2e%2f%2e%2e%2fetc%2fpasswd",
             "/app/_vendor/../app-sandbox"):
    k, _h, t = _hamta(elak)
    lackte = k == 200 and ("root:" in t or "/bin/" in t)
    steg(f"blockerar {elak}", not lackte, f"status {k}")

# ------------------------------------------------------- 4. en app som använder det
print("\n--- 3. En app som faktiskt laddar biblioteket ---", flush=True)
PID = f"e2e-vendor-{int(time.time())}"
SIDA = (
    "<!doctype html><html lang=sv><head><meta charset=utf-8>"
    "<title>GeoGebra-prov</title></head><body>"
    "<h1>Ritverktyg</h1><div id=ggb></div>"
    f'<script src="{VENDOR}/deployggb.js"></script>'
    "<script>window.addEventListener('load',function(){"
    "var a=new GGBApplet({appName:'graphing',width:600,height:400},true);"
    f"a.setHTML5Codebase('{VENDOR}/HTML5/5.0/web3d/');"
    "a.inject('ggb');});</script>"
    "</body></html>"
)
PAKET = {
    "title": "E2E vendor-prov",
    "description": "Ett ritverktyg for matematik utan personuppgifter i innehallet.",
    "open_lane": True,
    "owner_email": MIG,
    "files": [
        {"path": "index.html", "content": SIDA},
        {"path": "package.json", "content": json.dumps(
            {"name": "e2e-vendor", "private": True, "version": "0.0.0",
             "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^7.0.0"}})},
    ],
}

k, _h, t = _hamta(f"/apps/{PID}/build", "POST", PAKET)
steg("bygget startar", k == 200, f"status {k} {t[:120]}")

status = ""
if k == 200:
    for _ in range(120):
        time.sleep(5)
        k2, _h2, t2 = _hamta(f"/apps/{PID}/build/status")
        try:
            status = json.loads(t2).get("status", "")
        except Exception:  # noqa: BLE001
            status = "?"
        if status in ("done", "error"):
            break
    steg("bygget blir klart", status == "done", f"status={status}")

if status == "done":
    k, _h, t = _hamta(f"/app/{PID}/")
    steg("appen serveras", k == 200 and "Ritverktyg" in t, f"status {k}")
    steg("sidan pekar på den LOKALA kopian", VENDOR in t,
         "annars laddar den ingenting — CSP:n stoppar externa skript")

# ------------------------------------------- 5. extern GeoGebra ska stoppas, med råd
print("\n--- 4. Extern GeoGebra stoppas med ett riktat besked ---", flush=True)
PID2 = PID + "-extern"
PAKET2 = dict(PAKET)
PAKET2["title"] = "E2E vendor-prov (extern)"
PAKET2["files"] = [
    {"path": "index.html", "content": SIDA.replace(
        f"{VENDOR}/deployggb.js", "https://www.geogebra.org/apps/deployggb.js")},
    PAKET["files"][1],
]
k, _h, t = _hamta(f"/apps/{PID2}/build", "POST", PAKET2)
status2, detalj = "", ""
if k == 200:
    for _ in range(60):
        time.sleep(5)
        k2, _h2, t2 = _hamta(f"/apps/{PID2}/build/status")
        try:
            d = json.loads(t2)
            status2, detalj = d.get("status", ""), json.dumps(d, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            status2 = "?"
        if status2 in ("done", "error"):
            break
steg("externt GeoGebra-skript UNDERKÄNNS", status2 == "error", f"status={status2}")
steg("felet pekar på den lokala kopian", "_vendor" in detalj,
     "ett allmänt 'importera från npm' hjälper inte den som klistrat in en GeoGebra-sida")

# ------------------------------------------------------------------------ städa
for p in (PID, PID2):
    _hamta(f"/apps/{p}", "DELETE")

print("\n--- Resultat ---")
for s in STEG:
    print("  " + s)
print(f"\n  {len(STEG) - len(fel)} OK, {len(fel)} problem")
for f in fel:
    print("  ! " + f)
sys.exit(1 if fel else 0)
