"""E2E för åtkomstgrinden (`/access/gate`) GENOM Traefik.

Det här är plattformens känsligaste gräns, och den som faktiskt läckte: 2026-09-07 hade
grinden en "degraderad öppning" — saknades identitet släpptes anropet igenom, och efter
SSO-cutovern satte ingen längre headern. **Varje appsida serverades till hela internet**,
bevisat med en oinloggad begäran.

`test_publik_intern.py` täcker logiken, men anropar funktionen direkt. Det som INTE var
täckt är kedjan: Traefik → forwardauth → app-sandbox. Det är där felet satt.

Testet bygger två appar (en publik, en intern) och frågar dem **utan identitet**, genom
Traefik, precis som en främling på internet:

  * publik app   → 200, hela sidan (det är hela poängen med öppna lanen)
  * intern app   → 30x mot inloggningen (INTE 200, och inte 401 — se sharing.py)
  * okänd app    → 404 (läcker inte att sökvägen finns)
  * `/app/_vendor/` → 200 (biblioteket måste nås av publika appar)

    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 \
        python -B tests/e2e_access_gate.py
"""
from __future__ import annotations

import json
import sys
import time

import httpx

TRAEFIK = "http://traefik"
HOST = "forma.formai.example"
MIG = "e2e-gate@exempelby.se"
# Med identitet (agaren) — for att bygga och publicera.
H_AGARE = {"X-Auth-Request-Email": MIG, "Cf-Access-Authenticated-User-Email": MIG,
           "Content-Type": "application/json"}
# UTAN identitet — sa ser en framling pa internet ut.
H_FRAMLING = {"Host": HOST}

fel: list[str] = []
STEG: list[str] = []


def steg(namn: str, villkor: bool, extra: str = "") -> None:
    STEG.append(f"{'OK  ' if villkor else 'FEL '} {namn}{(' — ' + extra) if extra else ''}")
    if not villkor:
        fel.append(f"{namn} {extra}")


def _bygg(pid: str, titel: str) -> bool:
    """Bygg en liten app via forma-ui (som injicerar admin-nyckeln)."""
    sida = (f"<!doctype html><html lang=sv><head><meta charset=utf-8><title>{titel}</title>"
            f"</head><body><h1>{titel}</h1><p>GATE-TEST-INNEHALL</p></body></html>")
    paket = {
        "title": titel,
        "description": "En liten testsida for atkomstgrinden, utan personuppgifter.",
        "open_lane": True, "owner_email": MIG,
        "files": [
            {"path": "index.html", "content": sida},
            {"path": "package.json", "content": json.dumps(
                {"name": pid, "private": True, "version": "0.0.0",
                 "scripts": {"build": "vite build"},
                 "devDependencies": {"vite": "^7.0.0"}})},
        ],
    }
    with httpx.Client(timeout=60.0) as c:
        r = c.post(f"http://forma-ui:80/apps/{pid}/build", headers=H_AGARE, json=paket)
        if r.status_code != 200:
            return False
        for _ in range(120):
            time.sleep(2.5)
            s = c.get(f"http://forma-ui:80/apps/{pid}/build/status", headers=H_AGARE)
            try:
                if s.json().get("status") in ("done", "error"):
                    return s.json().get("status") == "done"
            except Exception:  # noqa: BLE001
                continue
    return False


PID_PUB = f"e2e-gate-pub-{int(time.time())}"
PID_INT = f"e2e-gate-int-{int(time.time())}"

print("--- Bygger tva appar (en ska publiceras, en forblir intern) ---", flush=True)
ok_pub = _bygg(PID_PUB, "Gate publik")
ok_int = _bygg(PID_INT, "Gate intern")
steg("bygget av den publika appen gick igenom", ok_pub)
steg("bygget av den interna appen gick igenom", ok_int)

# Publicera den forsta: agaren begar, admin godkanner. Utan admin kan vi inte gora appen
# publik — da hoppar vi over de publika kontrollerna i stallet for att pasta nagot.
ADMIN = __import__("os").environ.get("KEDJA_ADMIN_EPOST", "").strip()
publicerad = False
if ok_pub and ADMIN:
    h_admin = {**H_AGARE, "X-Auth-Request-Email": ADMIN,
               "Cf-Access-Authenticated-User-Email": ADMIN}
    with httpx.Client(timeout=30.0) as c:
        c.post(f"http://forma-ui:80/appar/{PID_PUB}/publish", headers=H_AGARE)
        r = c.post(f"http://forma-ui:80/appar/{PID_PUB}/publish/decide",
                   headers=h_admin, json={"approve": True})
        publicerad = r.status_code in (200, 201, 202)
steg("appen blev publik", publicerad or not ADMIN,
     "hoppas over: KEDJA_ADMIN_EPOST ej satt" if not ADMIN else "")

print("\n--- Fragar UTAN identitet, genom Traefik ---", flush=True)
with httpx.Client(timeout=30.0, follow_redirects=False) as c:
    if publicerad:
        r = c.get(f"{TRAEFIK}/app/{PID_PUB}/", headers=H_FRAMLING)
        steg("PUBLIK app serveras utan inloggning", r.status_code == 200
             and "GATE-TEST-INNEHALL" in r.text, f"status {r.status_code}")
    else:
        STEG.append("HOPP publik app — kunde inte publiceras (ingen admin-identitet)")

    if ok_int:
        r = c.get(f"{TRAEFIK}/app/{PID_INT}/", headers=H_FRAMLING)
        # Det HÄR är regressionstestet för hålet 2026-09-07.
        steg("INTERN app serveras INTE utan inloggning", r.status_code != 200,
             f"status {r.status_code}")
        steg("intern app skickas till inloggningen (30x, inte 401)",
             r.status_code in (301, 302, 303, 307, 308),
             f"status {r.status_code} — 401 hade bara visat 'Unauthorized'")
        steg("innehallet lackte inte", "GATE-TEST-INNEHALL" not in r.text)

    r = c.get(f"{TRAEFIK}/app/finns-inte-{int(time.time())}/", headers=H_FRAMLING)
    steg("okand app ger 404 (lacker inte att sokvagen finns)", r.status_code == 404,
         f"status {r.status_code}")

    r = c.get(f"{TRAEFIK}/app/_vendor/geogebra/deployggb.js", headers=H_FRAMLING)
    steg("delade bibliotek nas utan inloggning", r.status_code == 200,
         f"status {r.status_code} — publika appar har ingen identitet")

# ---- stada -------------------------------------------------------------------
with httpx.Client(timeout=30.0) as c:
    for p in (PID_PUB, PID_INT):
        c.delete(f"http://forma-ui:80/apps/{p}", headers=H_AGARE)

print("\n--- Resultat ---")
for s in STEG:
    print("  " + s)
print(f"\n  {len([s for s in STEG if s.startswith('OK')])} OK, {len(fel)} problem")
for f in fel:
    print("  ! " + f)
sys.exit(1 if fel else 0)
