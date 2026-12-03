"""E2E genom HELA kedjan: webbläsare → nginx → policy/app-sandbox.

Varför det här testet finns: publiceringskön var tom i drift 2026-09-09 fastän en
begäran låg och väntade. Orsaken var att `location /publiceringar` saknades i
forma-ui:s nginx — anropet föll till catch-allen och fick SPA:ns index.html tillbaka.
JSON-parsningen small, listan blev tom, och sektionen doldes.

**Ingen enhetstest kunde se det.** De körde TestClient direkt mot app-sandbox och
hoppade över precis det led som var trasigt. Ett saknat location-block ser ut som
"inget att visa" — aldrig som ett fel.

Regeln testet låser: **varje väg SPA:n anropar måste svara något annat än SPA:ns
egen index.html.** Får man HTML tillbaka där koden väntar JSON är routen borta,
oavsett vilken statuskod som råkar följa med.

Körs mot drift, inifrån nätverket:
    docker exec formai-app-sandbox-1 python /tmp/e2e_kedja.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

# Gå in genom nginx (forma-ui), inte direkt på tjänsterna — det är hela poängen.
BAS = os.environ.get("KEDJA_BAS", "http://forma-ui:80")
MIG = os.environ.get("KEDJA_EPOST", "e2e-kedja@exempelby.se")
H = {"X-Auth-Request-Email": MIG, "Cf-Access-Authenticated-User-Email": MIG,
     "Content-Type": "application/json"}

# Admin-stegen (kön, godkännandet) kräver en admin-identitet. Testkontot ovan är det
# inte, så de gav förut tre FEL vid VARJE körning — och ett test som alltid är rött
# slutar betyda något. Sätt KEDJA_ADMIN_EPOST till en riktig admin så körs stegen på
# riktigt; utan den HOPPAS de över och räknas inte som fel.
ADMIN = os.environ.get("KEDJA_ADMIN_EPOST", "").strip()
H_ADMIN = {**H, "X-Auth-Request-Email": ADMIN, "Cf-Access-Authenticated-User-Email": ADMIN}

fel: list[str] = []
ok: list[str] = []


def _hamta(vag: str, metod: str = "GET", kropp: dict | None = None,
           som_admin: bool = False) -> tuple[int, str, str]:
    data = json.dumps(kropp).encode() if kropp is not None else None
    req = urllib.request.Request(BAS + vag, data=data,
                                 headers=H_ADMIN if som_admin else H, method=metod)
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read(20000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read(20000).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return 0, "", f"{type(e).__name__}: {e}"


def _ar_spa(kropp: str) -> bool:
    """Svarade catch-allen med SPA-skalet i stället för API:et?"""
    lag = kropp[:2000].lower()
    return "<!doctype html" in lag and ('id="root"' in lag or "/assets/" in lag)


def kolla_json(vag: str, metod: str = "GET", kropp: dict | None = None,
               tillat: tuple[int, ...] = (200, 201, 202, 400, 401, 403, 404, 409, 422)) -> None:
    """Vägen ska nå en TJÄNST. Fel-statuskoder är ok — SPA-skalet är det inte."""
    kod, ctype, text = _hamta(vag, metod, kropp)
    if kod == 0:
        fel.append(f"{metod:<5} {vag:<44} nådde inte fram: {text[:90]}")
    elif _ar_spa(text):
        fel.append(f"{metod:<5} {vag:<44} ROUTE SAKNAS — fick SPA:ns index.html ({kod})")
    elif kod not in tillat:
        fel.append(f"{metod:<5} {vag:<44} oväntad status {kod} ({ctype[:30]})")
    else:
        ok.append(f"{metod:<5} {vag:<44} {kod} {ctype.split(';')[0]}")


def rubrik(t: str) -> None:
    print(f"\n--- {t} ---", flush=True)


# ---------------------------------------------------------------- 1. alla vägar
rubrik("1. Varje väg SPA:n anropar når en tjänst (inte catch-allen)")
for vag in [
    "/admin/status", "/funktioner", "/templates", "/apps?mine=1", "/shares?status=pending",
    "/publiceringar?status=pending", "/apps/_egress", "/klassning/finns-inte",
    "/appar/finns-inte/project.md",
]:
    kolla_json(vag)
kolla_json("/classification/forhandsvisning", "POST",
           {"text": "en app som visar oppettider", "oppet_lage": True, "lage": "bygg"})
kolla_json("/clientlog", "POST", {"stage": "e2e", "message": "kedjetest"})

# ---------------------------------------------------------------- 2. hela flödet
rubrik("2. Publiceringsflödet, hela vägen")
PID = f"e2e-kedja-{int(time.time())}"
STEG: list[str] = []


def steg(namn: str, villkor: bool, extra: str = "") -> None:
    STEG.append(f"{'OK  ' if villkor else 'FEL '} {namn}{(' — ' + extra) if extra else ''}")
    if not villkor:
        fel.append(f"flöde: {namn} {extra}")


HOPPADE: list[str] = []


def hoppa(namn: str, varfor: str) -> None:
    """Ett steg vi inte KAN köra — inte ett steg som misslyckades. Räknas inte som fel."""
    STEG.append(f"HOPP {namn} — {varfor}")
    HOPPADE.append(namn)


kod, _, txt = _hamta(f"/apps/{PID}/build", "POST", {
    "title": "E2E kedjetest", "description": "Ett verktyg som visar oppettider for simhallar.",
    "open_lane": True, "owner_email": MIG,
    "files": [
        {"path": "index.html", "content": "<!doctype html><title>E2E</title><h1>E2E</h1>"},
        {"path": "package.json", "content": json.dumps({
            "name": "e2e-kedja", "private": True, "version": "0.0.0", "type": "module",
            "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^7.1.5"}})},
    ]})
steg("bygget startar via kedjan", kod == 200, f"status {kod} {txt[:120]}")

if kod == 200:
    klar = False
    for _ in range(120):
        time.sleep(2.5)
        k, _c, t = _hamta(f"/apps/{PID}/build/status")
        s = json.loads(t).get("status") if k == 200 and not _ar_spa(t) else None
        if s == "done":
            klar = True
            break
        if s == "error":
            steg("bygget blir klart", False, t[:160])
            break
    steg("bygget blir klart", klar)

    if klar:
        k, _c, t = _hamta("/apps?mine=1")
        mina = json.loads(t).get("apps", []) if k == 200 else []
        min_app = next((a for a in mina if a["project_id"] == PID), None)
        steg("appen syns i Mina appar", min_app is not None)
        if min_app:
            # Fälten som saknades 2026-09-09 → allt föll tillbaka på "Intern".
            steg("svaret bär visibility + publish_status",
                 "visibility" in min_app and "publish_status" in min_app,
                 f"nycklar: {sorted(min_app)}")
            steg("appen fick en dataklass", bool(min_app.get("dataklass")),
                 str(min_app.get("dataklass")))

        k, _c, t = _hamta(f"/apps/{PID}/versions")
        steg("versionshistoriken finns efter bygget",
             k == 200 and not _ar_spa(t) and len(json.loads(t).get("versions", [])) >= 1)

        k, _c, t = _hamta(f"/appar/{PID}/publish", "POST")
        steg("begär publicering", k in (200, 201, 202), f"status {k} {t[:100]}")

        k, _c, t = _hamta("/apps?mine=1")
        a = next((x for x in json.loads(t).get("apps", []) if x["project_id"] == PID), {})
        steg("ägaren ser att begäran väntar", a.get("publish_status") == "pending",
             f"publish_status={a.get('publish_status')}")

        if not ADMIN:
            varfor = "KEDJA_ADMIN_EPOST ej satt — testkontot är inte admin"
            hoppa("begäran syns i ADMINS ko", varfor)
            hoppa("admin kan godkanna", varfor)
            hoppa("appen blir publik", varfor)
        else:
            k, _c, t = _hamta("/publiceringar?status=pending", som_admin=True)
            koen = json.loads(t).get("requests", []) if k == 200 and not _ar_spa(t) else []
            steg("begäran syns i ADMINS ko", any(r.get("project_id") == PID for r in koen),
                 f"status {k}, {len(koen)} i kon")

            k, _c, t = _hamta(f"/appar/{PID}/publish/decide", "POST", {"approve": True},
                              som_admin=True)
            steg("admin kan godkanna", k in (200, 201, 202), f"status {k} {t[:100]}")

            k, _c, t = _hamta("/apps?mine=1")
            a = next((x for x in json.loads(t).get("apps", []) if x["project_id"] == PID), {})
            steg("appen blir publik", a.get("visibility") == "publik",
                 f"visibility={a.get('visibility')}")

        k, _c, t = _hamta(f"/app/{PID}/")
        steg("appen serveras", k == 200 and "E2E" in t, f"status {k}")

    _hamta(f"/apps/{PID}", "DELETE")     # stada alltid

for s in STEG:
    print("  " + s)

# ---------------------------------------------------------------- resultat
rubrik("Resultat")
print(f"  {len(ok)} vagar OK, {len(fel)} problem"
      + (f", {len(HOPPADE)} hoppade" if HOPPADE else ""))
for f in fel:
    print("  ! " + f)
if HOPPADE:
    print("  i Hoppade steg (ej kord, ej fel): " + ", ".join(HOPPADE))
    print("  i Kor med KEDJA_ADMIN_EPOST=<en admin> for att testa admin-vagen pa riktigt.")
sys.exit(1 if fel else 0)
