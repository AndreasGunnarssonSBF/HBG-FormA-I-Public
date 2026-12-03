"""Serverfunktioner per app, fas 1 (2026-11-22, FORSLAG_serverfunktioner_per_app).

En app lägger egen serverkod i `server/<namn>.js`:

    export default async (req, plattform) => { … return { ok: true } }

och anropar den på `./fn/<namn>`. Varje anrop körs i en egen, kortlivad container
(forma-fn-<hex>) som startas på samma sätt som byggena: app-sandbox → build-runner →
docker-vakten, som bygger HELA containerkonfigurationen ur en fast mall. Containern kör
Deno på nätet fn-net (internal: true, inget internet, värden spärrad i brandväggen),
read-only, utan capabilities, med tak för tid, minne och processer.

Funktionen når bara EN adress: fn-gateway. Gatewayen skickar `/_fn/<api>/…` vidare hit, och
här översätts den kortlivade körningsnyckeln till appen och användaren som startade
körningen. Anropet går sedan in i appens vanliga vägar (`/app/<id>/data/…`, `…/ai/chat` osv.)
med användarens identitet. Behörighet per post, dataklassens modellval, maskning och
`./extern`-katalogen gäller därför exakt som när appen själv anropar. Det finns inga nycklar
i funktionen, och nyckeln för körningen slutar gälla när körningen är slut.

Varför en gateway och inte app-sandbox direkt på fn-net: app-sandbox litar på
X-Auth-Request-Email från interna nät (Traefik tömmer headern utifrån). En funktion som når
app-sandbox direkt hade kunnat utge sig för vem som helst.

Koden som körs är den BYGGDA: `server/` kopieras vid bygget till `_server/` i utkastet, och
följer med till `dist/` när ägaren publicerar. Anrop från förhandsvisningen kör utkastets kod,
anrop från appens vanliga adress kör den publicerade. `_server/` serveras aldrig som fil.

Loggning per körning: app, funktion, tid och status – aldrig innehåll.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import statistics
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

import httpx

from . import obslog
from .config import settings

FLAGGA = "serverfunktioner"            # id i policy/app/funktioner.py
SERVER_KATALOG = "_server"             # i _utkast/ och dist/ (byggets kopia av server/)
KALL_KATALOG = "server"                # i appens källkod
NAMN_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
TILLATNA_KLASSER = frozenset({"öppen", "oppen", "intern"})

MAX_FILER = 20
MAX_FIL_BYTE = 100_000
MAX_KOD_BYTE = 300_000
MAX_SVAR_BYTE = 1_000_000
MARKE = "\x1eFORMA_FN_SVAR "

# Vägar funktionen får använda via plattform-objektet, och vilka metoder. Samma vägar som
# appen själv har – inget mer. ./fn finns inte här: en funktion kan inte starta en funktion.
API_METODER: dict[str, frozenset[str]] = {
    "data": frozenset({"GET", "POST", "PUT", "DELETE"}),
    "ai": frozenset({"POST"}),
    "extern": frozenset({"GET"}),
    "paminnelser": frozenset({"GET", "POST", "DELETE"}),
    "me": frozenset({"GET"}),
}
AI_VAGAR = frozenset({"chat", "embed"})

HARNESS_DIR = os.path.join(os.path.dirname(__file__), "fn_harness")


class FnFel(Exception):
    def __init__(self, status: int, detalj: str):
        super().__init__(detalj)
        self.status = status
        self.detalj = detalj


# ---- Pågående körningar (nyckel → vem och vilken app) ------------------------------------
@dataclass
class Korning:
    app: str
    email: str
    funktion: str
    frist: float
    anrop: int = 0


_aktiva: dict[str, Korning] = {}
_aktiva_lock = threading.Lock()


def aktiv(nyckel: str | None) -> Korning | None:
    """Körningen bakom nyckeln, eller None när den är okänd eller slut."""
    if not nyckel:
        return None
    with _aktiva_lock:
        k = _aktiva.get(nyckel)
        if k and time.monotonic() > k.frist:
            _aktiva.pop(nyckel, None)
            return None
        return k


def _registrera(nyckel: str, k: Korning) -> None:
    with _aktiva_lock:
        _aktiva[nyckel] = k


def _avregistrera(nyckel: str) -> None:
    with _aktiva_lock:
        _aktiva.pop(nyckel, None)


# ---- Körningsloggen (Driftläget) -------------------------------------------------------
_logg: deque[dict] = deque(maxlen=500)
_logg_lock = threading.Lock()


def _logga(app: str, funktion: str, ms: int, status: int, utfall: str) -> None:
    rad = {"tid": round(time.time(), 1), "app": app, "funktion": funktion,
           "ms": ms, "status": status, "utfall": utfall}
    with _logg_lock:
        _logg.append(rad)
    obslog.log_event("fn", level="warn" if status >= 500 else "info", app_id=app,
                     stage=funktion, message=f"{status} {utfall} {ms} ms")


def statistik(sekunder: int = 3600, senaste: int = 20) -> dict:
    """Sammanställningen för Driftläget. Bara app, funktion, tid och status."""
    nu = time.time()
    with _logg_lock:
        rader = [r for r in _logg if nu - r["tid"] <= sekunder]
        sist = list(_logg)[-senaste:]
    tider = [r["ms"] for r in rader]
    return {
        "fonster_s": sekunder,
        "antal": len(rader),
        "fel": sum(1 for r in rader if r["status"] >= 500),
        "avbrutna": sum(1 for r in rader if r["utfall"] == "tidsgrans"),
        "nekade": sum(1 for r in rader if 400 <= r["status"] < 500),
        "median_ms": int(statistics.median(tider)) if tider else None,
        "max_ms": max(tider) if tider else None,
        "pagar": len(_aktiva),
        "senaste": list(reversed(sist)),
    }


def nollstall() -> None:
    """För tester."""
    with _logg_lock:
        _logg.clear()
    with _aktiva_lock:
        _aktiva.clear()
    global _sem
    _sem = None


# ---- Koden ----------------------------------------------------------------------------
def kod_katalog(apps_dir: str, project_id: str, utkast: bool) -> str | None:
    """Var den byggda serverkoden ligger: utkastets (förhandsvisningen) eller den
    publicerade. En äldre app utan utkast kör det publicerade, som förhandsvisningen."""
    from . import utkast as utk
    if utkast and utk.har_utkast(apps_dir, project_id):
        rot = utk.utkast_dir(apps_dir, project_id)
    else:
        rot = utk.live_dir(apps_dir, project_id)
    d = os.path.join(rot, SERVER_KATALOG)
    return d if os.path.isdir(d) else None


def las_filer(katalog: str) -> dict[str, str]:
    """Alla funktionsfiler (namn.js → källkod). Bara platta .js-filer med giltigt namn."""
    filer: dict[str, str] = {}
    totalt = 0
    for f in sorted(os.listdir(katalog)):
        stam, ext = os.path.splitext(f)
        p = os.path.join(katalog, f)
        if ext != ".js" or not NAMN_RE.match(stam) or not os.path.isfile(p) or os.path.islink(p):
            continue
        storlek = os.path.getsize(p)
        if storlek > MAX_FIL_BYTE:
            raise FnFel(500, f"Serverfilen {f} är för stor (över {MAX_FIL_BYTE // 1000} kB).")
        totalt += storlek
        if len(filer) >= MAX_FILER or totalt > MAX_KOD_BYTE:
            raise FnFel(500, "Appen har för mycket serverkod.")
        with open(p, encoding="utf-8") as fh:
            filer[f] = fh.read()
    return filer


def kopiera_vid_bygge(work: str, ut: str) -> int:
    """Byggsteget: appens `server/*.js` följer med bygget som `<dist>/_server/`.
    Returnerar antal filer. Ingen server/ = inget kopieras (som förut)."""
    kalla = os.path.join(work, KALL_KATALOG)
    mal = os.path.join(ut, SERVER_KATALOG)
    shutil.rmtree(mal, ignore_errors=True)
    if not os.path.isdir(kalla):
        return 0
    filer = [f for f in os.listdir(kalla)
             if f.endswith(".js") and NAMN_RE.match(f[:-3]) and os.path.isfile(os.path.join(kalla, f))
             and not os.path.islink(os.path.join(kalla, f))]
    if not filer:
        return 0
    os.makedirs(mal, exist_ok=True)
    for f in filer:
        shutil.copyfile(os.path.join(kalla, f), os.path.join(mal, f))
    return len(filer)


def skriv_jobb(work: str, filer: dict[str, str], namn: str, uppdrag: dict) -> None:
    """Jobbkatalogen som containern får (read-only): plattformsdelen, uppdraget och
    funktionsfilerna. main.js importerar i ordning: förberedelsen (tystar console) före
    appens kod, så att inte ens kod på modulnivå skriver ut något."""
    os.makedirs(os.path.join(work, "fn"))
    for f in ("forbered.js", "plattform.js"):
        shutil.copyfile(os.path.join(HARNESS_DIR, f), os.path.join(work, f))
    for f, kod in filer.items():
        with open(os.path.join(work, "fn", f), "w", encoding="utf-8") as fh:
            fh.write(kod)
    with open(os.path.join(work, "uppdrag.js"), "w", encoding="utf-8") as fh:
        fh.write("export default " + json.dumps(uppdrag, ensure_ascii=False) + ";\n")
    with open(os.path.join(work, "main.js"), "w", encoding="utf-8") as fh:
        fh.write(
            "// Skrivs av app-sandbox för varje körning (app/serverfn.py).\n"
            'import "./forbered.js";\n'
            'import uppdrag from "./uppdrag.js";\n'
            'import { kor } from "./plattform.js";\n'
            f'import fn from "./fn/{namn}.js";\n'
            "await kor(fn, uppdrag);\n"
        )


# ---- Körningen -------------------------------------------------------------------------
_sem: asyncio.Semaphore | None = None


def _semafor() -> asyncio.Semaphore:
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(max(1, settings.fn_max_samtidiga))
    return _sem


async def _anropa_runner(jobb: str) -> dict:
    async with httpx.AsyncClient(timeout=settings.fn_timeout_sec + 30) as c:
        r = await c.post(settings.build_runner_url + "/fn",
                         headers={"Authorization": f"Bearer {settings.build_runner_token}"},
                         json={"job_id": jobb})
        r.raise_for_status()
        return r.json()


def _json(status: int, detalj: str) -> tuple[int, str, bytes]:
    return status, "application/json", json.dumps({"detail": detalj}, ensure_ascii=False).encode()


def tolka(res: dict, namn: str) -> tuple[int, str, bytes, str]:
    """Runnerns svar → (status, content-type, kropp, utfall). Utfallet loggas, kroppen inte."""
    if res.get("stage") == "timeout":
        return (*_json(504, f"Serverfunktionen {namn} tog för lång tid (över "
                            f"{settings.fn_timeout_sec} s) och avbröts."), "tidsgrans")
    if res.get("stage") == "start-error":
        return (*_json(503, "Serverfunktionen kunde inte startas just nu. Försök igen."), "startfel")
    ut = res.get("stdout") or ""
    rad = None
    # split("\n"), inte splitlines(): splitlines delar också på \x1e, som är märkets första tecken.
    for r in ut.split("\n"):
        r = r.rstrip("\r")
        if r.startswith(MARKE):
            rad = r[len(MARKE):]
    fel_ut = res.get("stderr") or ""
    if rad is None and (res.get("rc") in (133, 137) or "out of memory" in fel_ut
                        or "Last few GCs" in fel_ut):
        return (*_json(500, f"Serverfunktionen {namn} använde för mycket minne och avbröts."), "minne")
    if rad is None:
        # Deno skriver laddningsfel (t.ex. SyntaxError) på stderr. Första raden räcker för att
        # ägaren ska hitta felet; den innehåller kod, inte data (inget anrop har gjorts än).
        fel = next((x.strip() for x in (res.get("stderr") or "").splitlines() if x.strip()), "")
        return (*_json(500, f"Serverfunktionen {namn} avslutades utan svar."
                            + (f" {fel[:300]}" if fel else "")), "utan-svar")
    try:
        svar = json.loads(rad)
        status = int(svar.get("status", 200))
        typ = svar.get("typ")
        kropp = str(svar.get("kropp", ""))
    except (ValueError, TypeError, AttributeError):
        return (*_json(500, f"Serverfunktionen {namn} gav ett svar som inte gick att läsa."), "trasigt-svar")
    if not 200 <= status <= 599:
        status = 500
    data = kropp.encode("utf-8")
    if len(data) > MAX_SVAR_BYTE:
        return (*_json(500, f"Svaret från serverfunktionen {namn} är för stort (över 1 MB)."), "for-stort")
    ct = "application/json" if typ == "json" else "text/plain; charset=utf-8"
    return status, ct, data, ("ok" if status < 400 else ("fel" if status >= 500 else "nej"))


async def kor(project_id: str, namn: str, email: str, req: dict, utkast: bool) -> tuple[int, str, bytes]:
    """Kör en funktion och svara (status, content-type, kropp). Fel som beror på anropet
    (saknad funktion, upptaget) blir FnFel; fel i funktionen blir ett vanligt svar."""
    from ._common import safe_name
    katalog = kod_katalog(settings.apps_dir, safe_name(project_id), utkast)
    if not katalog:
        raise FnFel(404, "Appen har inga serverfunktioner.")
    filer = las_filer(katalog)
    if f"{namn}.js" not in filer:
        raise FnFel(404, f"Serverfunktionen {namn} finns inte.")

    sem = _semafor()
    try:
        await asyncio.wait_for(sem.acquire(), timeout=settings.fn_ko_sek)
    except asyncio.TimeoutError as e:
        _logga(project_id, namn, 0, 503, "upptaget")
        raise FnFel(503, "Servern kör många funktioner just nu. Försök igen om en stund.") from e

    nyckel = secrets.token_urlsafe(32)
    jobb = uuid.uuid4().hex
    work = os.path.join(settings.buildwork_dir, jobb)
    start = time.monotonic()
    try:
        skriv_jobb(work, filer, namn, {
            "funktion": namn,
            "nyckel": nyckel,
            "gateway": settings.fn_gateway_url,
            "tidsgrans_ms": int(settings.fn_timeout_sec * 1000) - 800,
            "req": req,
        })
        _registrera(nyckel, Korning(app=project_id, email=email, funktion=namn,
                                    frist=start + settings.fn_timeout_sec + 5))
        try:
            res = await _anropa_runner(jobb)
        except Exception as e:  # noqa: BLE001 — runnern nere: säg det, fäll inte servern
            ms = int((time.monotonic() - start) * 1000)
            _logga(project_id, namn, ms, 503, "runner-fel")
            raise FnFel(503, "Serverfunktionen kunde inte köras just nu. Försök igen.") from e
        status, ct, kropp, utfall = tolka(res, namn)
        ms = int((time.monotonic() - start) * 1000)
        _logga(project_id, namn, ms, status, utfall)
        return status, ct, kropp
    finally:
        _avregistrera(nyckel)
        sem.release()
        shutil.rmtree(work, ignore_errors=True)
