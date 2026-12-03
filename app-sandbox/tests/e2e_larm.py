"""E2E för motsägelselarmet: en öppen app som skickar personuppgifter.

`test_larm.py` låser logiken, men larmet hade **aldrig utlösts i drift** — och en larmväg
som ingen provat är ett löfte, inte ett skydd. Testet kör hela kedjan på riktigt:

  app klassad öppen  →  ./ai/chat med ett personnummer i texten
      →  Presidio hittar det  →  larm registreras  →  syns i /apps/_pii_larm
      →  kvitteras med DELETE  →  försvinner ur listan

Och den andra riktningen, som är lika viktig: en app **utan** personuppgifter i sitt
anrop ska inte larma. Ett larm som tjuter på allt är samma sak som inget larm.

⚠️ Anropar molnmodellen (billigt, max_tokens litet) — larmet sitter i `./ai/chat`, och
att stubba det hade inte provat kedjan.

    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 \
        python -B tests/e2e_larm.py
"""
from __future__ import annotations

import sys
import time

import httpx

from app.config import settings

SANDBOX = "http://localhost:8090"
MIG = "e2e-larm@exempelby.se"
H = {"X-Auth-Request-Email": MIG, "Cf-Access-Authenticated-User-Email": MIG}
H_ADMIN = {**H, "X-Admin-Key": settings.master_key}

fel: list[str] = []
STEG: list[str] = []


def steg(namn: str, villkor: bool, extra: str = "") -> None:
    STEG.append(f"{'OK  ' if villkor else 'FEL '} {namn}{(' — ' + extra) if extra else ''}")
    if not villkor:
        fel.append(f"{namn} {extra}")


PID = f"e2e-larm-{int(time.time())}"

with httpx.Client(timeout=120.0) as c:
    # 1) Registrera en app och sätt den till öppen (= "inga personuppgifter").
    r = c.post(f"{SANDBOX}/apps/{PID}", headers=H_ADMIN,
               json={"title": "Larmtest", "owner_email": MIG})
    steg("appen registrerades", r.status_code == 200, f"status {r.status_code}")

    # Dataklassen bor i appens project.md, INTE i registret (det var buggen e2e:t hittade).
    # Skriv en klassad project.md sa att testet mater det avsedda fallet: en app som SAGT
    # att den inte hanterar personuppgifter.
    import os

    from app._common import safe_name

    appkatalog = os.path.join(settings.apps_dir, safe_name(PID))
    os.makedirs(appkatalog, exist_ok=True)
    with open(os.path.join(appkatalog, "project.md"), "w", encoding="utf-8") as fh:
        fh.write("# Larmtest\n\n## Datahantering\n\nDataklass: öppen\n")

    from app._common import _dataklass
    steg("appen ar klassad oppen i project.md", _dataklass(PID) == "öppen",
         f"las: {_dataklass(PID)!r}")

    # 2) Ett anrop UTAN personuppgifter — ska inte larma.
    r = c.post(f"{SANDBOX}/app/{PID}/ai/chat", headers=H,
               json={"messages": [{"role": "user", "content":
                                   "Vad är huvudstaden i Sverige? Svara med ett ord."}],
                     "max_tokens": 8})
    steg("ofarligt anrop gick igenom", r.status_code in (200, 400, 403),
         f"status {r.status_code}")

    r = c.get(f"{SANDBOX}/apps/_pii_larm", headers=H_ADMIN)
    larm_fore = [p for p in (r.json().get("larm") or []) if p.get("project_id") == PID]
    steg("ofarligt anrop larmade INTE", not larm_fore,
         "ett larm som tjuter pa allt ar samma sak som inget larm")

    # 3) Ett anrop MED personnummer — ska larma.
    r = c.post(f"{SANDBOX}/app/{PID}/ai/chat", headers=H,
               json={"messages": [{"role": "user", "content":
                                   "Sammanfatta: Anna har personnummer 19850101-1234 "
                                   "och telefon 070-123 45 67."}],
                     "max_tokens": 8})
    steg("anropet med persondata gick igenom (maskat)", r.status_code in (200, 400, 403),
         f"status {r.status_code}")

    time.sleep(1.0)
    r = c.get(f"{SANDBOX}/apps/_pii_larm", headers=H_ADMIN)
    d = r.json()
    post = next((p for p in (d.get("larm") or []) if p.get("project_id") == PID), None)
    steg("LARMET utlostes", bool(post), f"larm i listan: {len(d.get('larm') or [])}")
    if post:
        typer = sorted((post.get("typer") or {}).keys())
        steg("larmet namner vilka TYPER som hittades", bool(typer), ",".join(typer))
        steg("larmet lagrar inga varden", "1234" not in str(post) and "070" not in str(post),
             "ett larm om personuppgifter far inte sjalvt bli ett register")
        steg("under troskeln ger ingen atgard", post.get("bor_arkiveras") is False,
             f"traffar={post.get('traffar')}, troskel={d.get('troskel')}")

    # 4) Kvittera.
    r = c.request("DELETE", f"{SANDBOX}/apps/{PID}/pii_larm", headers=H_ADMIN)
    steg("larmet gar att kvittera", r.status_code == 200 and r.json().get("rensad") is True,
         f"status {r.status_code} {r.text[:60]}")
    r = c.get(f"{SANDBOX}/apps/_pii_larm", headers=H_ADMIN)
    kvar = [p for p in (r.json().get("larm") or []) if p.get("project_id") == PID]
    steg("larmet ar borta ur listan efter kvittens", not kvar)

    c.delete(f"{SANDBOX}/apps/{PID}", headers=H_ADMIN)

print("\n--- Resultat ---")
for s in STEG:
    print("  " + s)
print(f"\n  {len([s for s in STEG if s.startswith('OK')])} OK, {len(fel)} problem")
for f in fel:
    print("  ! " + f)
sys.exit(1 if fel else 0)
