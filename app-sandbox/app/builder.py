"""Server-side build av byggda appar ("Kör på server").

Varför server-side: WebContainer-bygget i webbläsaren (esbuild-WASM) kraschar på
tunga appar (t.ex. pdfjs) med "too many writes on closed pipe" / OOM. Servern har
gott om RAM, så vi tar emot KÄLLKODEN och kör `npm install` + `vite build --base=./`
här istället.

Bygget körs ASYNKRONT (bakgrundstask) och klienten pollar status — annars slår en
lång förstabuild i Cloudflares 100s-timeout. node_modules cachas per app (i _build/)
så ombyggen går snabbt.

SÄKERHET (F-40): bygget kör INTE längre npm/vite i app-sandbox-processen. Källkoden
stegas till en egen buildwork-volym och byggs i en slängbar `buildbox`-container via
`build-runner`: tom env (inga plattformshemligheter), eget nät utan route till de
interna tjänsterna, non-root, read-only rootfs, cap-drop, resurstak, `--rm`. Ett
rök-test laddar den byggda appen huvudlöst och matar runtime-fel in i reparationsloopen.

KÖ OCH TAK (2026-09-10): tidigare startade VARJE bygge direkt
(`asyncio.create_task`), och build-runner spawnade en container per jobb utan tak.
Servern har 6 vCPU och varje byggcontainer tar 2 — vid fyra samtidiga byggen blev
allting långsammare samtidigt tills byggets 600 s-timeout slog till. Användaren fick
alltså ett FEL i stället för att få vänta, och en pilotanvändare fick "gateway
time-out 504". Se ANALYS_Samtidiga_anvandare.md.

Nu finns ett tak (BUILD_CONCURRENCY, default 2) och en kö med SYNLIG plats:
`/apps/{id}/build/status` svarar med `queue_position`, `queue_total` och en
uppskattad väntetid, så gränssnittet kan säga "du är nummer 3, ca 4 minuter" i
stället för att se ut som att det hängt sig.

⚠️ Förkontrollen körs FÖRE kön med flit. En app med trasig kod ska falla direkt och
inte belägga en köplats i fyra minuter för att sedan underkännas ändå.
"""
from __future__ import annotations

import asyncio
import collections
import json
import math
import os
import re
import shutil
import time
import uuid
from typing import Awaitable, Callable

import httpx

from . import accessreview
from . import appcheck
from . import codereview
from . import depscan
from . import obslog
from . import versions
from .config import settings


# ---- Kö och tak på samtidiga byggen ----------------------------------------
# 2 är valt mot hårdvaran: 6 vCPU, varje byggcontainer får `--cpus 2`, och ollama tar
# ~3 kärnor medan den genererar. Höj den när servern växer — den finns som variabel
# just för att det ska gå utan kodändring.
BUILD_CONCURRENCY = max(1, int(os.environ.get("BUILD_CONCURRENCY", "2")))
# Uppskattad byggtid när vi inte mätt något ännu (sekunder). Ersätts av verkliga
# mätningar så fort första bygget är klart — en gissning som aldrig uppdateras blir
# fel på ett sätt som ingen upptäcker.
_FALLBACK_BYGGTID = 90.0

_kolapp: list[str] = []                                   # väntar, i ankomstordning
_byggtider: collections.deque = collections.deque(maxlen=10)   # sekunder, klara byggen
_slots: asyncio.Semaphore | None = None


def _semafor() -> asyncio.Semaphore:
    """Skapas vid första bygget: en Semaphore vill ha en event loop att binda mot,
    och modulen importeras innan loopen finns."""
    global _slots
    if _slots is None:
        _slots = asyncio.Semaphore(BUILD_CONCURRENCY)
    return _slots


def _snitt_byggtid() -> float:
    return sum(_byggtider) / len(_byggtider) if _byggtider else _FALLBACK_BYGGTID


def _koplats(project_id: str) -> tuple[int | None, int]:
    """(plats från 1, antal som väntar). Plats None = står inte i kö (bygger redan)."""
    try:
        return _kolapp.index(project_id) + 1, len(_kolapp)
    except ValueError:
        return None, len(_kolapp)


def ko_lage() -> dict:
    """För /health och admin: hur ser kön ut just nu?"""
    return {
        "tak": BUILD_CONCURRENCY,
        "vantar": len(_kolapp),
        "snitt_byggtid_sek": round(_snitt_byggtid()),
        "matta_byggen": len(_byggtider),
    }


def _fail(job: dict, project_id: str, stage: str, error: str, errors: list[str] | None = None) -> None:
    """Markera jobbet som fel OCH logga durabelt (B8 observability). Sätter ett
    korrelations-id (error_id) som surfas till klienten via /build/status."""
    job["status"] = "error"
    job["stage"] = stage
    job["error"] = error
    if errors is not None:
        job["errors"] = errors
    job["error_id"] = obslog.log_event(
        "build", app_id=project_id, stage=stage, message=error,
        detail=" | ".join((errors or [])[:3]),
    )

# project_id -> jobbtillstånd. In-memory (en uvicorn-process) räcker för piloten.
_jobs: dict[str, dict] = {}

# ---- Det som granskas är det som byggs (skanning 2026-12-11) ----------------
# POST /apps/{id}/build skriver källkoden INNAN start_build ser att ett bygge redan pågår,
# och jobbkopian tas först efter kön (_bygg). Ett andra POST medan förkontrollen körde eller
# bygget köade bytte alltså package.json efter förkontrollen. Det senaste POST:et ska fortsatt
# byggas (källa och utkast ska inte glida isär), så kopian tas kvar efter kön. Men räknaren
# nedan (manage._write_source räknar upp) läses före förkontrollen; har den ändrats när kopian
# tagits granskas kopian – det som faktiskt byggs – innan bygget fortsätter.
# Vanliga byggen märker inget: förkontrollen körs en gång, som förut, på källkatalogen, så
# dess lagningar hamnar kvar i källkoden och versionshistoriken.
_kallskrivningar: dict[str, int] = {}

_STEGA_INTE = shutil.ignore_patterns(
    "node_modules", "dist", "build", "out", ".git", ".npm-cache",
    depscan.AUDIT_FIL)   # T-2: bara byggboxen får skriva audit-rapporten


def kalla_skriven(project_id: str) -> None:
    """Anropas varje gång appens källkatalog skrivs om (manage._write_source)."""
    _kallskrivningar[project_id] = _kallskrivningar.get(project_id, 0) + 1


def _stega(src_dir: str) -> tuple[str, str]:
    """Stega ENBART den här appens källkod till en färsk buildwork-katalog (egen volym).
    Byggcontainern ser därmed aldrig projekt-volymen / andra appar. node_modules/dist
    utesluts — buildboxen gör en ren install. Returnerar (job_id, katalog)."""
    job_id = uuid.uuid4().hex
    work = os.path.join(settings.buildwork_dir, job_id)
    versions.kopiera_utan_lankar(src_dir, work, ignore=_STEGA_INTE)   # följ aldrig en länk
    return job_id, work


def job_status(project_id: str) -> dict | None:
    j = _jobs.get(project_id)
    if not j:
        return None
    plats, vantar = _koplats(project_id)
    return {
        "status": j.get("status"),
        "error": j.get("error"),
        # Strukturerad fellista för reparationsloopen (klienten matar tillbaka
        # dessa exakta rader till modellen: "fixa endast detta").
        "errors": j.get("errors") or [],
        "stage": j.get("stage"),
        "url": j.get("url"),
        "started": j.get("started"),
        "log_tail": (j.get("log") or "")[-6000:],
        # Externa backends som appen försökte nå i rök-testet (import från andra plattformar,
        # t.ex. Supabase). Tom lista = ingen. Gränssnittet erbjuder "Flytta in backend".
        "backend_utanfor": j.get("backend_utanfor") or [],
        # Kö: `status` är fortfarande "building" (kontraktet mot klienter och e2e är
        # orört), men de här fälten låter gränssnittet säga VARFÖR det står stilla.
        # plats=None betyder "bygger nu", inte "ingen kö".
        "queue_position": plats,
        "queue_total": vantar,
        "queue_concurrency": BUILD_CONCURRENCY,
        "queue_eta_sec": (
            round(math.ceil(plats / BUILD_CONCURRENCY) * _snitt_byggtid()) if plats else None
        ),
    }


def _find_output(src_dir: str) -> str | None:
    for cand in ("dist", "build", "out", "output", "public"):
        p = os.path.join(src_dir, cand)
        if os.path.isfile(os.path.join(p, "index.html")):
            return p
    return None


def _parse_npm_dep_errors(log: str) -> list[str]:
    """Plocka ut de rader npm anser är felorsaken, så reparationsloopen kan mata
    tillbaka EXAKT vad som är fel (olösbara versioner, saknade paket, peer-krockar)."""
    errs: list[str] = []
    for raw in (log or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if any(tok in line for tok in (
            "ETARGET", "ERESOLVE", "E404", "ENOVERSIONS", "No matching version",
            "404 Not Found", "could not resolve", "peer dep", "Conflicting peer",
        )):
            # Skala bort npm:s 'npm error '/'npm ERR! '-prefix för renare återkoppling.
            cleaned = re.sub(r"^npm (error|warn|ERR!)\s+", "", line, flags=re.I)
            if cleaned and cleaned not in errs:
                errs.append(cleaned)
    if not errs:
        errs.append("npm kunde inte losa/installera beroendena. Kontrollera att alla "
                    "paket och versioner i package.json finns i npm-registret.")
    return errs[:20]


_LOC_RE = re.compile(
    r"(?:/work/[0-9a-f]+/)?([\w./@-]+\.(?:jsx?|tsx?|css|html|mjs|cjs|vue|svelte)):(\d+)(?::(\d+))?"
)


def _source_snippets(errs: list[str], src_dir: str | None) -> list[str]:
    """För varje 'fil:rad[:kol]' i felraderna: läs filen ur buildwork och returnera
    kodraderna runt felet (markör >>). Utan detta får modellen bara esbuild-felet utan
    att se VAD som är trasigt (ofta inläckt prosa/markdown i en .jsx-fil) → den
    regenererar blint och fastnar i samma fel om och om igen (reparationsloop)."""
    if not src_dir:
        return []
    out: list[str] = []
    seen: set[tuple[str, int]] = set()
    for line in errs:
        m = _LOC_RE.search(line)
        if not m:
            continue
        rel = m.group(1).lstrip("/")
        lineno = int(m.group(2))
        key = (rel, lineno)
        if key in seen:
            continue
        path = os.path.normpath(os.path.join(src_dir, rel))
        # Säkerhet: håll oss inom buildwork-katalogen.
        if not path.startswith(os.path.normpath(src_dir) + os.sep) or not os.path.isfile(path):
            continue
        try:
            text = open(path, encoding="utf-8", errors="replace").read().splitlines()
        except Exception:  # noqa: BLE001
            continue
        seen.add(key)
        lo, hi = max(1, lineno - 3), min(len(text), lineno + 3)
        out.append(f"--- {rel} (rad {lineno}, kontext) ---")
        out.extend(f"{'>>' if i == lineno else '  '} {i}: {text[i - 1]}" for i in range(lo, hi + 1))
        if len(seen) >= 2:
            break
    if out:
        out.append("OBS: källfilen ska innehålla ENBART giltig kod — ingen prosa, "
                    "markdown eller förklarande text får ligga i filen. Rätta den "
                    "utpekade raden (>>) och returnera hela filen som giltig kod.")
    return out


def _parse_vite_errors(log: str, src_dir: str | None = None) -> list[str]:
    """Plocka ut byggfel (saknade imports, syntaxfel, config-/ESM-krockar) ur vite-loggen.
    Om src_dir ges bifogas även kodraderna runt det utpekade felet (se _source_snippets)."""
    errs: list[str] = []
    for raw in (log or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if any(tok in line for tok in (
            "[vite]", "error during build", "Could not resolve", "Rollup failed",
            "Transform failed", "is not exported", "ERROR:", "SyntaxError",
            "Cannot find module", "failed to resolve",
            # config-/ESM-krockar (t.ex. postcss.config.js / tailwind.config.js under
            # "type": "module" → CommonJS läses som ESM). Matchade tidigare inget av
            # ovan → modellen fick bara standardfelet och fastnade i reparationsloopen.
            "PostCSS config", "Failed to load PostCSS", "Failed to load config",
            "module is not defined in ES module scope", "require is not defined",
            "ReferenceError", "ERR_MODULE_NOT_FOUND", "ERR_REQUIRE_ESM",
            "Unexpected token", "Unexpected identifier", "ENOENT",
        )):
            if line not in errs:
                errs.append(line)
    if not errs:
        # Inga kända mönster: ge modellen de sista meningsfulla loggraderna i stället för
        # ett intetsägande standardfel (annars gissar self-fix-loopen i blindo).
        tail = [ln.strip() for ln in (log or "").splitlines() if ln.strip()][-8:]
        if tail:
            errs.append("vite build misslyckades. Sista byggloggsrader:")
            errs.extend(tail)
        else:
            errs.append("vite build misslyckades. Kontrollera imports, syntax och att alla "
                        "anvanda moduler finns installerade.")
    return errs[:20] + _source_snippets(errs, src_dir)


def _parse_smoke_errors(log: str) -> list[str]:
    """Plocka ut runtime-felen rök-testet rapporterar (rader 'SMOKE-ERROR: ...').
    Matas tillbaka till modellen av reparationsloopen precis som bygg-/dep-fel."""
    out: list[str] = []
    seen: set[str] = set()
    for ln in (log or "").splitlines():
        if "SMOKE-ERROR:" in ln:
            e = ln.split("SMOKE-ERROR:", 1)[1].strip()
            if e and e not in seen:
                seen.add(e)
                out.append(e)
    return out[:20] or ["Appen kraschade vid laddning (runtime-fel). Se bygglogg."]


def _parse_smoke_backend(log: str) -> list[dict]:
    """Externa backends appen försökte nå i rök-testet (rader 'SMOKE-BACKEND: <namn>|<antal>').
    Gäller appar som importerats från andra plattformar (Supabase, Firebase, Base44, Gemini …).
    Anropen når aldrig ut (connect-src 'self'), så de fäller inte bygget. Statusen visar vilken
    backend som behöver flyttas in till FormA(I)."""
    ut: dict[str, int] = {}
    for ln in (log or "").splitlines():
        if "SMOKE-BACKEND:" in ln:
            namn, _, antal = ln.split("SMOKE-BACKEND:", 1)[1].strip().partition("|")
            if namn:
                ut[namn] = ut.get(namn, 0) + (int(antal) if antal.isdigit() else 1)
    return [{"backend": n, "anrop": a} for n, a in sorted(ut.items())]


def _parse_smoke_a11y(log: str) -> dict:
    """Tolka WCAG-fynden rök-testet rapporterar (rader 'SMOKE-A11Y: <impact>|<id>|<help>').
    ICKE-blockerande — matas EJ till reparationsloopen, utan lagras som granskningsunderlag."""
    return accessreview.parse_lines(
        [ln.split("SMOKE-A11Y:", 1)[1].strip() for ln in (log or "").splitlines()
         if "SMOKE-A11Y:" in ln])


async def _call_build_runner(job_id: str) -> dict:
    """Anropa build-runner som kör bygget + rök-testet i en isolerad buildbox-container.
    Returnerar {rc, stage, log}. Timeout med marginal över byggcontainerns egen gräns."""
    timeout = settings.build_timeout_sec + 90
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(
            settings.build_runner_url + "/build",
            headers={"Authorization": f"Bearer {settings.build_runner_token}"},
            json={"job_id": job_id},
        )
        r.raise_for_status()
        return r.json()


DATAMODELLFIL = "formai-datamodell.json"


async def _datamodell(project_id: str, work: str, job: dict) -> None:
    """Del C5 (2026-11-20): bygg-AI:ns datamodell (`formai-datamodell.json`) blir appens
    scheman i formai-data. Ett schema SKÄRPER bara (obligatoriska fält, typer, unikhet) och
    lättar aldrig på behörigheten, så det får gälla direkt utan ägarens bekräftelse — till
    skillnad från behörighetsförslagen. Saknas filen rörs inget. Fel stoppar inte bygget."""
    p = os.path.join(work, DATAMODELLFIL)
    if not os.path.isfile(p):
        return
    from . import formaidata_client as hd   # sen import, som registret ovan
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        scheman = d.get("samlingar") if isinstance(d, dict) else None
        if not isinstance(scheman, dict):
            raise ValueError("formai-datamodell.json saknar `samlingar`")
        status, svar = await hd.satt_scheman(project_id, scheman)
        job["datamodell"] = "ok" if status == 200 else f"fel: {svar}"
        if status != 200:
            obslog.log_event("build", level="warn", app_id=project_id, stage="datamodell",
                             message=f"datamodellen avvisades ({status}): {str(svar)[:300]}")
    except Exception as e:  # noqa: BLE001 — datamodellen är ett tillägg, inte en byggspärr
        job["datamodell"] = f"fel: {e}"
        obslog.log_event("build", level="warn", app_id=project_id, stage="datamodell",
                         message=f"datamodellen kunde inte läsas: {e}")


async def _do_build(
    project_id: str,
    src_dir: str,
    on_done: Callable[[str], Awaitable[str]],
    open_lane: bool = False,
    serverfunktioner: bool = False,
) -> None:
    job = _jobs[project_id]

    # 0) Förkontroll (grind A+B): auto-fixar trivialiteter och underkänner
    #    backend/påhittade beroenden + #16-mönster FÖRE vi rör buildboxen. Fel matas
    #    tillbaka till modellen av klienten (reparationsloop), inte till slutanvändaren.
    #    open_lane (Skapa) → embeds mot allowlistade domäner släpps igenom i förkontrollen.
    job["stage"] = "preflight"
    skrivning = _kallskrivningar.get(project_id, 0)
    rep = await appcheck.preflight(src_dir, open_lane=open_lane, serverfunktioner=serverfunktioner)
    job["log"] = rep.text()
    if not rep.ok():
        _fail(job, project_id, "preflight", "Forkontrollen underkande appen — se fellistan.",
              list(rep.errors))
        return

    # 0b) KÖ. Härifrån och ned kostar bygget riktiga resurser (en container med 2 vCPU).
    #     Förkontrollen ovan är med flit UTANFÖR kön: en app med trasig kod ska falla
    #     direkt, inte belägga en köplats i fyra minuter för att sedan underkännas ändå.
    job["stage"] = "ko"
    _kolapp.append(project_id)
    _kotid = time.time()
    try:
        await _semafor().acquire()
    finally:
        # Alltid ur kön — även om tasket avbryts medan vi väntar, annars räknas en
        # spökplats som gör allas ETA fel för resten av processens livstid.
        if project_id in _kolapp:
            _kolapp.remove(project_id)
    job["kotid_sek"] = round(time.time() - _kotid, 1)
    if job["kotid_sek"] >= 5:
        obslog.log_event("build", level="info", app_id=project_id, stage="ko",
                         message=f"vantade {job['kotid_sek']} s pa en byggplats "
                                 f"(tak {BUILD_CONCURRENCY})")
    _byggstart = time.time()
    try:
        await _bygg(job, project_id, src_dir, on_done, open_lane, serverfunktioner,
                    skrivning=skrivning)
    finally:
        _byggtider.append(time.time() - _byggstart)
        _semafor().release()


async def _bygg(
    job: dict,
    project_id: str,
    src_dir: str,
    on_done: Callable[[str], Awaitable[str]],
    open_lane: bool = False,
    serverfunktioner: bool = False,
    skrivning: int | None = None,
) -> None:
    """Själva bygget — körs med en köplats i handen. `serverfunktioner` = ägaren har
    funktionen påslagen: server/ syntaxkontrolleras i buildbox, granskas och följer med.
    `skrivning` = källkodsräknaren när förkontrollen startade (_do_build); har källkoden
    skrivits om sedan dess granskas jobbkopian innan den byggs."""
    # 1) Jobbkopian: ENBART den här appens källkod i en färsk buildwork-katalog (_stega).
    try:
        job_id, work = _stega(src_dir)
    except Exception as e:  # noqa: BLE001
        _fail(job, project_id, "stage-source", "Kunde inte forbereda bygget (steg kallkod): " + str(e))
        return
    # Direkt efter kopieringen, utan await emellan: skrevs källkoden om under förkontrollen
    # eller kön är kopian inte granskad. Granska den – det är den som byggs.
    if skrivning is not None and _kallskrivningar.get(project_id, 0) != skrivning:
        obslog.log_event("build", level="warn", app_id=project_id, stage="preflight",
                         message="källkoden skrevs om efter förkontrollen; jobbkopian granskas")
        job["stage"] = "preflight"
        try:
            rep = await appcheck.preflight(work, open_lane=open_lane, serverfunktioner=serverfunktioner)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        job["log"] = rep.text()
        if not rep.ok():
            shutil.rmtree(work, ignore_errors=True)
            _fail(job, project_id, "preflight", "Forkontrollen underkande appen — se fellistan.",
                  list(rep.errors))
            return
    if serverfunktioner:
        # Märket säger åt build.sh att syntaxkontrollera server/*.js (se buildbox/build.sh).
        # Utan märket rörs en app med en egen server/-katalog (t.ex. en AI Studio-export) inte.
        try:
            with open(os.path.join(work, ".formai-serverfunktioner"), "w", encoding="utf-8") as fh:
                fh.write("1\n")
        except OSError:
            pass

    try:
        # 2) Bygge + rök-test i den isolerade buildbox-containern (tom env, eget nät,
        #    hårdad). Runnern returnerar {rc, stage, log}; stage = sista "STAGE=<x>".
        job["stage"] = "build-runner"
        try:
            res = await _call_build_runner(job_id)
        except Exception as e:  # noqa: BLE001 — runner onåbar/svarar fel: fall inte i "building"
            _fail(job, project_id, "build-runner",
                  "Byggtjansten (build-runner) kunde inte koras: " + str(e),
                  ["Internt fel i byggtjansten — bygget kunde inte startas. "
                   "Kontakta administrator om det aterkommer."])
            return
        # Allt i jobbkatalogen har byggboxen skrivit, där appens egen kod kört. Symboliska
        # länkar därifrån skulle lösas upp HÄR (andra appars data, tjänstens miljö) när
        # katalogen läses för felmeddelanden, granskning, depscan eller kopieras till utkastet.
        # Ta bort dem innan något annat läser jobbkatalogen.
        try:
            if (n_lankar := versions.ta_bort_lankar(work)):
                obslog.log_event("build", level="warn", app_id=project_id, stage="symlankar",
                                 message=f"{n_lankar} symboliska länkar togs bort ur bygget")
        except OSError as e:
            _fail(job, project_id, "symlankar", "Kunde inte rensa bygget: " + str(e))
            return
        job["log"] += "\n\n--- build-runner ---\n" + (res.get("log") or "")
        stage = res.get("stage") or "build-runner"
        job["stage"] = stage
        backend = _parse_smoke_backend(res.get("log") or "")
        try:   # även anrop som inte görs vid sidladdning (t.ex. först när man trycker Spara)
            from .plattformar import extern_backend_i_katalog
            sedda = {b["backend"] for b in backend}
            backend += [{"backend": n, "anrop": 0} for n in extern_backend_i_katalog(work) if n not in sedda]
        except Exception:  # noqa: BLE001
            pass
        if backend:
            job["backend_utanfor"] = sorted(backend, key=lambda b: b["backend"])
        if res.get("rc") != 0:
            lg = res.get("log") or ""
            if stage in ("deps-dry-run", "npm-install"):
                err, errs = "Beroendena kunde inte losas/installeras — se fellistan.", _parse_npm_dep_errors(lg)
            elif stage == "smoke-test":
                err, errs = "Appen byggdes men kraschade vid laddning — se fellistan.", _parse_smoke_errors(lg)
            elif stage == "timeout":
                err, errs = ("Bygget tog for lang tid och avbrots.",
                             ["Bygget overskred tidsgransen. Forenkla appen eller minska antalet beroenden."])
            else:   # vite-build m.fl.
                err, errs = "Bygget (vite build) misslyckades — se loggen.", _parse_vite_errors(lg, work)
            _fail(job, project_id, stage, err, errs)
            return

        # 3) Läs dist FRÅN buildwork (inte src_dir) och publicera som förut.
        out = _find_output(work)
        if not out:
            _fail(job, project_id, "no-output", "Hittade ingen byggkatalog med index.html (dist/build/out).")
            return

        # Serverfunktioner (2026-11-22): server/*.js följer med bygget som _server/ i utkastet
        # och sedan i den publicerade versionen. Körs på servern, serveras aldrig som fil.
        try:
            from . import serverfn
            n = serverfn.kopiera_vid_bygge(work, out) if serverfunktioner else 0
            if n:
                job["serverfunktioner"] = n
        except Exception as e:  # noqa: BLE001
            _fail(job, project_id, "serverfunktioner", "Kunde inte ta med serverfunktionerna: " + str(e))
            return

        try:
            url = await on_done(out)
        except Exception as e:  # noqa: BLE001
            _fail(job, project_id, "publish", "Kunde inte publicera bygget: " + str(e))
            return

        # Automatisk kodgranskning (juridik/säkerhet): statisk scan av KÄLLKODEN (work),
        # auditbar verdikt lagras per app + surfas i /apps + /appar (röd/gul/grön). Best-effort.
        try:
            try:  # behörighetsregler (steg 3); sen import — _common importerar byggkedjan
                from ._common import reg as _reg
                regler = _reg.regler(project_id)
            except Exception:  # noqa: BLE001 — utan regler varnar granskningen bara bredare
                regler = {}
            cr = codereview.review(work, regler=regler, serverfunktioner=serverfunktioner)
            await _datamodell(project_id, work, job)
            codereview.save(settings.apps_dir, project_id, cr)
            job["codereview"] = cr.get("verdict")
        except Exception as e:  # noqa: BLE001
            obslog.log_event("build", level="warn", app_id=project_id, stage="codereview",
                             message=f"kodgranskning misslyckades: {e}")

        # Sårbarhetsskanning av beroenden (risk 5): npm audit i byggboxen (T-2). Best-effort +
        # ICKE-blockerande — flaggar kända sårbara bibliotek för mänsklig granskning, surfas
        # i admin. En sårbarhet stoppar inte bygget (CSP + isolerat bygge dämpar exploatering).
        try:
            ds = await depscan.scan(work)
            depscan.save(settings.apps_dir, project_id, ds)
            job["depscan"] = ds.get("verdict")
        except Exception as e:  # noqa: BLE001
            obslog.log_event("build", level="warn", app_id=project_id, stage="depscan",
                             message=f"sårbarhetsskanning misslyckades: {e}")

        # Tillgänglighetsgranskning (WCAG, risk 13): rök-testet i byggboxen kör axe-core och
        # skriver "SMOKE-A11Y:"-rader. Icke-blockerande — lagras + surfas i admin som checklista.
        try:
            a11y = _parse_smoke_a11y(res.get("log") or "")
            accessreview.save(settings.apps_dir, project_id, a11y)
            job["a11y"] = a11y.get("verdict")
        except Exception as e:  # noqa: BLE001
            obslog.log_event("build", level="warn", app_id=project_id, stage="a11y",
                             message=f"tillgänglighetsgranskning misslyckades: {e}")

        job["status"] = "done"
        job["url"] = url
    finally:
        shutil.rmtree(work, ignore_errors=True)     # städa transient byggdata


def start_build(
    project_id: str,
    src_dir: str,
    on_done: Callable[[str], Awaitable[str]],
    open_lane: bool = False,
    serverfunktioner: bool = False,
) -> dict:
    """Starta ett bygge i bakgrunden. Returnerar jobbtillståndet direkt."""
    existing = _jobs.get(project_id)
    if existing and existing.get("status") == "building":
        return existing
    job = {"status": "building", "started": time.time(), "log": "", "url": None, "error": None}
    _jobs[project_id] = job
    # Behåll task-referens i jobbet så den inte GC:as innan den är klar.
    job["task"] = asyncio.create_task(_do_build(project_id, src_dir, on_done, open_lane, serverfunktioner))
    return job
