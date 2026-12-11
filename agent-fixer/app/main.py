"""AI-felfixare — självstående felanmälan bakom Cloudflare Access.

Användaren beskriver ett problem + laddar upp en bild. En bakgrunds-worker låter en
Claude-agent (via litellm-gatewayen, Opus) försöka fixa på en ISOLERAD git worktree,
kör en statisk test-grind, och — ENDAST om den är grön OCH auto-deploy är påslaget —
öppnar PR + auto-deployar. Sidan visar tydlig status och svarar "fixat / ej fixat".

Agent-motorn (worktree + agent-loop + test-grind + gated deploy + PR) ligger i
`runner.run_fix_job` (fas 3–4, se PLAN_AI_felfixare.md).
"""
from __future__ import annotations

import functools
import hmac
import json
import os
import queue
import re
import sqlite3
import threading
import time
import uuid

from fastapi import Body, FastAPI, Header, HTTPException, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse

from . import env_scrub, intake, llm_status, notify, runner
from . import adresser

# Delad nyckel för intaget av drift-fel (app-sandbox → /intake/obs). Läses FÖRE scrub().
# Tom nyckel = intaget är stängt (fail-closed) — fix.formai.example är nåbar via Traefik,
# och utan nyckel skulle vem som helst bakom Access kunna mata agenten.
_INTAKE_KEY = os.environ.get("FIXER_INTAKE_KEY", "").strip()
AUTO_USER = "auto@felfixare"

# Hemligheterna är nu inlästa i sina moduler (allt ovan läser vid import). Ta bort
# dem ur `os.environ` så att INGEN process vi startar senare kan ärva dem — särskilt
# `gate.py`, som kör `npm run build` och `scripts/e2e_gate.py` ur worktree:t, alltså
# filer agenten själv nyss kan ha redigerat. Se env_scrub.py för hela resonemanget.
_BORTSTADADE = env_scrub.scrub()

# Klarspråks-etiketter för notismejlet (matchar sidan).
_VERDICT_LABEL = {
    "BUGG_FIXAD": "Det var en bugg – nu fixad",
    "BUGG_EJ_FIXAD": "Det var en bugg – kunde inte fixas automatiskt",
    "FUNKTION_TILLAGD": "Något saknades – nu byggt, väntar på granskning",
    "INTE_ETT_FEL": "Inte ett fel",
    "PLATTFORMSBEGRÄNSNING": "Kräver ett beslut eller en extern tjänst",
}
_RESULT_LABEL = {
    "fixat": "Fixat och driftsatt",
    "forslag": "Förslag klart – ligger i en PR för din granskning",
    "ej_fixat": "Ingen automatisk fix",
}

DATA = os.environ.get("FIXER_DATA", "/data")
UPLOADS = os.path.join(DATA, "uploads")
DB = os.path.join(DATA, "reports.db")
os.makedirs(UPLOADS, exist_ok=True)

# Stegen som visas för användaren (i ordning).
# result: 'fixat' (fixad+driftsatt) | 'forslag' (fix klar i PR, väntar granskning) | 'ej_fixat' | None.
STAGES = ["mottaget", "analyserar", "fixar", "testar", "granskar", "deployar", "klart"]

app = FastAPI(title="AI-felfixare")
_jobs: "queue.Queue[str]" = queue.Queue()


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS reports(
            id TEXT PRIMARY KEY, user_email TEXT, description TEXT, image_path TEXT,
            status TEXT, stage TEXT, result TEXT, pr_url TEXT, log TEXT,
            created_at TEXT, updated_at TEXT)"""
    )
    # Migreringar (idempotenta) — nya kolumner för agentens klarspråks-verdikt/förklaring.
    # source: 'manual' (anmälan på sidan) | 'auto' (fel från drift via /intake/obs).
    # gates: spärrarnas utfall (markdown) — varför ändringen fick/inte fick gå ut själv.
    # Supportens ärendeväg (2026-11-20): flera bilagor (JSON-lista), ärendetyp och vilken
    # användare ärendet gäller när en supporttekniker lägger in det åt någon.
    for col in ("summary TEXT", "verdict TEXT", "source TEXT", "signature TEXT", "gates TEXT",
                "bilagor TEXT", "typ TEXT", "for_email TEXT"):
        try:
            con.execute(f"ALTER TABLE reports ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass  # kolumnen finns redan
    return con


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def set_status(rid: str, *, stage: str | None = None, result: str | None = None,
               pr_url: str | None = None, log_line: str | None = None,
               summary: str | None = None, verdict: str | None = None,
               gates: str | None = None) -> None:
    """Uppdatera ett jobbs status/logg — läses av sidan via /report/{id}."""
    con = _db()
    try:
        row = con.execute("SELECT log FROM reports WHERE id=?", (rid,)).fetchone()
        log = (row["log"] if row and row["log"] else "")
        if log_line:
            log += f"[{_now()}] {log_line}\n"
        fields, vals = ["updated_at=?"], [_now()]
        if stage is not None:
            fields.append("stage=?"); vals.append(stage)
            fields.append("status=?"); vals.append("klart" if stage == "klart" else "pågår")
        if result is not None:
            fields.append("result=?"); vals.append(result)
        if pr_url is not None:
            fields.append("pr_url=?"); vals.append(pr_url)
        if summary is not None:
            fields.append("summary=?"); vals.append(summary)
        if verdict is not None:
            fields.append("verdict=?"); vals.append(verdict)
        if gates is not None:
            fields.append("gates=?"); vals.append(gates)
        fields.append("log=?"); vals.append(log)
        vals.append(rid)
        con.execute(f"UPDATE reports SET {', '.join(fields)} WHERE id=?", vals)
        con.commit()
    finally:
        con.close()


def _identity(x_auth: str | None, cf: str | None) -> str:
    """Den inloggade: BARA X-Auth-Request-Email (oauth2-proxy via sso-headers, efter att
    strip-identity tömt klientens värde). `cf` ignoreras (2026-12-11, samma skäl som
    F-SAK-01/02/03 i app-sandbox, policy och training): Cloudflare Access används inte
    sedan 2026-09-04, så Cf-Access-headern kan bara komma från klienten själv. Parametern
    står kvar för att anroparna inte ska behöva ändras."""
    del cf
    return (x_auth or "").strip().lower()


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/llm-status")
async def llm_status_endpoint(
    force: int = 0,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> JSONResponse:
    """Modell-/budgetstatus: har någon LLM slagit i taket? (Access gatar redan till admins.)"""
    if not _identity(x_auth_request_email, cf_access_authenticated_user_email):
        raise HTTPException(status_code=401, detail="Ingen inloggad användare.")
    return JSONResponse(llm_status.get_status(force=bool(force)))


MAX_BESKRIVNING = 60_000  # tecken. Klistrade loggar kan vara långa; agenten behöver början och slutet.


def _korta_ner(text: str) -> str:
    """En inklistrad jättelogg avvisas inte — mitten tas bort och det står att den tagits bort."""
    if len(text) <= MAX_BESKRIVNING:
        return text
    halv = MAX_BESKRIVNING // 2
    return (text[:halv] + f"\n\n[… {len(text) - MAX_BESKRIVNING} tecken i mitten borttagna …]\n\n"
            + text[-halv:])


MAX_BILAGOR = 5
MAX_BILAGA_BYTES = 15 * 1024 * 1024
# Ärendetyp enligt anmälaren. Följer med till agenten som en ledtråd — agenten bedömer själv.
TYPER = {
    "fel": "Något fungerar inte (fel)",
    "saknas": "Något saknas eller en ny idé/funktion",
    "fraga": "En fråga: hur gör jag, eller kan FormA(I) göra det här?",
}
_EPOST = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@app.post("/report")
async def create_report(
    description: str = Form(""),
    typ: str = Form(""),
    for_email: str = Form(""),
    image: UploadFile | None = File(default=None),
    bilagor: list[UploadFile] | None = File(default=None),
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> JSONResponse:
    user = _identity(x_auth_request_email, cf_access_authenticated_user_email)
    if not user:
        raise HTTPException(status_code=401, detail="Ingen inloggad användare.")
    filer = [f for f in ([image] if image is not None else []) + list(bilagor or []) if f is not None]
    if len(filer) > MAX_BILAGOR:
        raise HTTPException(status_code=422, detail=f"Högst {MAX_BILAGOR} bilagor per ärende.")
    desc = _korta_ner((description or "").strip())
    if not desc and not filer:
        raise HTTPException(status_code=422, detail="Beskriv problemet eller ladda upp en bild.")
    typ = typ if typ in TYPER else ""
    for_email = (for_email or "").strip().lower()
    if for_email and not _EPOST.match(for_email):
        raise HTTPException(status_code=422, detail="\"Gäller användare\" ska vara en e-postadress.")
    rid = uuid.uuid4().hex[:12]
    sokvagar: list[str] = []
    for i, fil in enumerate(filer):
        raw = await fil.read()
        if len(raw) > MAX_BILAGA_BYTES:
            raise HTTPException(status_code=422, detail=f"{fil.filename or 'Filen'} är för stor (max 15 MB).")
        # Filtypen avgörs av innehållet i bilaga.py; ändelsen är bara för den som letar i katalogen.
        ext = os.path.splitext(fil.filename or "")[1][:8] or ".bin"
        p = os.path.join(UPLOADS, f"{rid}{'' if i == 0 else '-' + str(i + 1)}{ext}")
        with open(p, "wb") as f:
            f.write(raw)
        sokvagar.append(p)
    _nytt_arende(rid, user, desc, sokvagar[0] if sokvagar else "", source="manual",
                 bilagor=sokvagar, typ=typ, for_email=for_email or None)
    return JSONResponse({"id": rid, "status": "pågår", "stage": "mottaget", "bilagor": len(sokvagar)})


def _nytt_arende(rid: str, user: str, desc: str, img_path: str, *, source: str,
                 signature: str | None = None, bilagor: list[str] | None = None,
                 typ: str = "", for_email: str | None = None) -> None:
    con = _db()
    con.execute(
        "INSERT INTO reports(id,user_email,description,image_path,status,stage,result,log,created_at,"
        "updated_at,source,signature,bilagor,typ,for_email) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, user, desc, img_path, "pågår", "mottaget", None, "", _now(), _now(), source, signature,
         json.dumps(bilagor or ([img_path] if img_path else [])), typ or None, for_email),
    )
    con.commit(); con.close()
    set_status(rid, log_line=("Fel från drift mottaget (automatiskt intag). Lägger i kö."
                              if source == "auto" else "Anmälan mottagen. Lägger i kö."))
    _jobs.put(rid)


def _skapa_auto_arende(beskrivning: str, sanerad: dict) -> str:
    rid = uuid.uuid4().hex[:12]
    _nytt_arende(rid, AUTO_USER, beskrivning, "", source="auto", signature=sanerad.get("sig"))
    return rid


@app.post("/intake/obs")
async def intake_obs(
    payload: dict = Body(default={}),
    x_fixer_intake_key: str | None = Header(default=None),
) -> JSONResponse:
    """Riktiga fel från drift. Anropas internt av app-sandbox (obslog), aldrig av en människa.

    Nyckeln krävs ALLTID — vägen är nåbar via Traefik (bakom Access), och den som kan
    skriva hit kan ge en kodagent en uppgift. Saknas nyckeln i miljön är intaget stängt."""
    if not _INTAKE_KEY or not x_fixer_intake_key or not hmac.compare_digest(
            _INTAKE_KEY.encode(), x_fixer_intake_key.encode()):
        raise HTTPException(status_code=403, detail="Fel eller saknad intagsnyckel.")
    if not isinstance(payload, dict) or len(json.dumps(payload, default=str)) > 20000:
        raise HTTPException(status_code=413, detail="För stor händelse.")
    return JSONResponse(intake.ta_emot(payload, _db, _skapa_auto_arende))


@app.get("/signals")
async def list_signals(
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> JSONResponse:
    """Vad som kommit in automatiskt, och vad felfixaren beslutade om varje fel."""
    if not _identity(x_auth_request_email, cf_access_authenticated_user_email):
        raise HTTPException(status_code=401, detail="Ingen inloggad användare.")
    con = _db()
    try:
        return JSONResponse({"signals": intake.lista(con)})
    finally:
        con.close()


def _far_se_arende(row, user: str) -> bool:
    """Samma regel som listningen (/reports): anmälaren, den i "Gäller användare",
    automatiska ärenden (ingen anmälare, sanerade), och admins (supportkön)."""
    if not user:
        return False
    if user in ((row["user_email"] or "").lower(), (row["for_email"] or "").lower()):
        return True
    if row["source"] == "auto":
        return True
    return _ar_admin(user)


@app.get("/report/{rid}")
async def get_report(
    rid: str,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> JSONResponse:
    user = _identity(x_auth_request_email, cf_access_authenticated_user_email)
    con = _db()
    row = con.execute("SELECT * FROM reports WHERE id=?", (rid,)).fetchone(); con.close()
    # 404 (inte 401/403) även när man inte får se ärendet: svaret ska inte avslöja att id:t finns.
    if not row or not _far_se_arende(row, user):
        raise HTTPException(status_code=404, detail="Anmälan finns inte.")
    # Bilagornas sökvägar på servern lämnas inte ut (samma som listningen): bara antalet.
    # Analysen och worktree läser sökvägarna ur databasen, inte ur det här svaret.
    d = dict(row); d.pop("image_path", None)
    try:
        d["antal_bilagor"] = len(json.loads(d.pop("bilagor", None) or "[]"))
    except ValueError:
        d["antal_bilagor"] = 0
    d["stages"] = STAGES
    return JSONResponse(d)


_admin_cache: dict[str, tuple[float, bool]] = {}


def _ar_admin(email: str) -> bool:
    """Admin i FormA(I) (policy avgör, samma roll som i Admin-menyn). Supportteknikerna får
    admin-rollen första dagen. Fail-closed: policy nere = inte admin. Cache 60 s."""
    if not email:
        return False
    nu = time.monotonic()
    hit = _admin_cache.get(email)
    if hit and hit[0] > nu:
        return hit[1]
    svar = False
    try:
        import httpx
        r = httpx.get(os.environ.get("POLICY_URL", "http://policy:8000").rstrip("/") + "/admin/status",
                      headers={"X-Auth-Request-Email": email}, timeout=5)
        svar = r.status_code == 200 and bool(r.json().get("is_admin"))
    except Exception:  # noqa: BLE001 — policy nere/timeout → fail-closed
        svar = False
    _admin_cache[email] = (nu + 60, svar)
    return svar


@app.get("/reports")
async def list_reports(
    alla: int = 0,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> JSONResponse:
    user = _identity(x_auth_request_email, cf_access_authenticated_user_email)
    if not user:
        raise HTTPException(status_code=401, detail="Ingen inloggad användare.")
    admin = _ar_admin(user)
    con = _db()
    kol = ("id,description,status,stage,result,pr_url,verdict,summary,created_at,source,gates,"
           "typ,for_email,bilagor")
    if alla and admin:
        # Supportkön: alla ärenden, med vem som anmälde och vem det gäller.
        rows = con.execute(f"SELECT {kol},user_email FROM reports ORDER BY created_at DESC LIMIT 200").fetchall()
    else:
        # Egna anmälningar, ärenden som supporten lagt in åt mig, och alla automatiska (de
        # har ingen anmälare och innehåller inga personuppgifter efter saneringen).
        rows = con.execute(
            f"SELECT {kol} FROM reports WHERE user_email=? OR for_email=? OR source='auto' "
            "ORDER BY created_at DESC LIMIT 50", (user, user)).fetchall()
    con.close()
    ut = []
    for r in rows:
        d = dict(r)
        try:
            d["antal_bilagor"] = len(json.loads(d.pop("bilagor") or "[]"))
        except ValueError:
            d["antal_bilagor"] = 0
        ut.append(d)
    return JSONResponse({"reports": ut, "user": user, "kan_se_alla": admin, "alla": bool(alla and admin)})


@app.get("/", response_class=HTMLResponse)
async def page() -> str:
    return PAGE


# ---------------------------------------------------------------------------
# Bakgrunds-worker (EN i taget). Anropar agent-motorn (runner.run_fix_job).
# ---------------------------------------------------------------------------
def _worker() -> None:
    while True:
        rid = _jobs.get()
        try:
            con = _db()
            row = con.execute(
                "SELECT description, image_path, user_email, source, bilagor, typ FROM reports WHERE id=?",
                (rid,)).fetchone()
            con.close()
            desc = (row["description"] if row else "") or ""
            typ = (row["typ"] if row else "") or ""
            if typ in TYPER:
                # Ledtråd till agenten, inte en order: den bedömer själv vad det är.
                desc = f"Typ av ärende enligt anmälaren: {TYPER[typ]}\n\n{desc}"
            try:
                img_path = json.loads(row["bilagor"]) if row and row["bilagor"] else None
            except ValueError:
                img_path = None
            img_path = img_path or (row["image_path"] if row else "") or None
            source = (row["source"] if row else "") or "manual"
            # Kostnadsuppföljning: anmälarens identitet följer med agent-loopen som pseudonym
            # (llm_user.py) → felfixarens spend går att bryta ner per anmälare.
            who = (row["user_email"] if row else "") or None
            runner.run_fix_job(rid, desc, img_path, functools.partial(set_status, rid),
                               user_email=who, source=source)
        except Exception as e:  # noqa: BLE001
            set_status(rid, stage="klart", result="ej_fixat", log_line=f"Internt fel: {e}")
            # Felfixaren själv kunde inte köra (git/GitHub/gateway nere) — det säger inget om
            # felet. Släpp signaturen så att nästa förekomst blir ett nytt försök, i stället
            # för att karensen låser felet i två veckor.
            try:
                con = _db()
                intake.skapa_tabell(con)
                con.execute("UPDATE signals SET report_id=NULL, decision='vantar_infra', reason=? "
                            "WHERE report_id=?",
                            (f"felfixaren kunde inte köra ({type(e).__name__}) — tas vid nästa förekomst", rid))
                con.commit(); con.close()
            except Exception:  # noqa: BLE001
                pass
        finally:
            _notify_done(rid)
            _jobs.task_done()


def _notify_done(rid: str) -> None:
    """Skicka EN e-postnotis när jobbet nått sitt slut (best-effort — kastar aldrig)."""
    try:
        con = _db()
        row = con.execute(
            "SELECT description,result,verdict,summary,pr_url,source,typ,for_email,user_email "
            "FROM reports WHERE id=?", (rid,)).fetchone()
        con.close()
        if not row:
            return
        auto = row["source"] == "auto"
        desc = (row["description"] or "(bild)").strip()
        if auto:
            # Bara själva felraden i mejlet — inte hela agent-instruktionen.
            rad = next((r for r in desc.splitlines() if r.startswith("Felmeddelande:")), desc[:200])
            desc = rad
        result_label = _RESULT_LABEL.get(row["result"], "Klar")
        verdict_label = _VERDICT_LABEL.get(row["verdict"], "")
        subject = (f"AI-felfixare{' (fel från drift)' if auto else ''}: {result_label}"
                   + (f" — {verdict_label}" if verdict_label else ""))
        parts = [
            ("Felfixaren har tagit hand om ett fel som kom in automatiskt från drift."
             if auto else "Din felanmälan till AI-felfixaren är klar."),
            "",
            f"Ärende: {desc[:300]}",
            f"Utfall: {result_label}",
        ]
        if row["typ"] in TYPER:
            parts.insert(3, f"Typ: {TYPER[row['typ']]}")
        if row["for_email"]:
            parts.insert(3, f"Gäller användare: {row['for_email']} (inlagt av {row['user_email']})")
        if verdict_label:
            parts.append(f"Bedömning: {verdict_label}")
        if row["summary"]:
            parts += ["", "Förklaring:", row["summary"]]
        if row["pr_url"]:
            parts += ["", f"Granska/godkänn förslaget (PR): {row['pr_url']}"]
        parts += ["", f"Öppna felfixaren: {adresser.FIX}/"]
        ok, log = notify.send(subject, "\n".join(parts))
        set_status(rid, log_line=f"Notis: {log}")
    except Exception as e:  # noqa: BLE001
        try:
            set_status(rid, log_line=f"Notis-fel (ignoreras): {e}")
        except Exception:  # noqa: BLE001
            pass


@app.on_event("startup")
async def _startup() -> None:
    _db().close()
    threading.Thread(target=_worker, daemon=True).start()


PAGE = adresser.fyll("""<!doctype html><html lang="sv"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI-felfixare</title><style>
 body{font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:720px;margin:2rem auto;padding:0 1rem;color:#1c1c1c}
 h1{color:#7a1f3d} .card{border:1px solid #e7d5db;border-radius:12px;padding:1rem;margin:.8rem 0;background:#fff}
 textarea,input,button{font:inherit} textarea{width:100%;min-height:90px;border:1px solid #d9c3cb;border-radius:8px;padding:.6rem}
 button{background:#7a1f3d;color:#fff;border:0;border-radius:8px;padding:.6rem 1.1rem;cursor:pointer}
 button:disabled{opacity:.5} .muted{color:#775} .steps{display:flex;flex-wrap:wrap;gap:.4rem;margin:.4rem 0}
 .step{font-size:.8rem;padding:.15rem .5rem;border-radius:999px;border:1px solid #e7d5db;color:#886}
 .step.on{background:#7a1f3d;color:#fff;border-color:#7a1f3d} .step.done{background:#f0e2e7;color:#7a1f3d}
 .res-fixat{color:#137a3d;font-weight:600} .res-ej{color:#7a1f3d;font-weight:600} .res-forslag{color:#5a3b8a;font-weight:600}
 pre{white-space:pre-wrap;background:#faf6f7;border-radius:8px;padding:.6rem;font-size:.8rem;color:#544}
 .verdict{display:inline-block;font-size:.78rem;font-weight:600;padding:.2rem .6rem;border-radius:999px;margin:.5rem 0}
 .v-bugfix{background:#e2f2e8;color:#137a3d} .v-bugno{background:#fdeaea;color:#b3261e}
 .v-notbug{background:#eef1f5;color:#3a4a5a} .v-plat{background:#fcefe0;color:#9a5b18}
 .explain{background:#faf6f7;border-left:3px solid #7a1f3d;border-radius:6px;padding:.6rem .8rem;margin:.4rem 0;font-size:.92rem;line-height:1.45}
 .tips{background:#f7f3f9;border:1px solid #e5d9ec;border-radius:12px;padding:.9rem 1rem;margin:.8rem 0}
 .tips h3{margin:.1rem 0 .5rem} .tips ul{margin:.3rem 0 .3rem 1.1rem;padding:0} .tips li{margin:.2rem 0}
 .tips .ex{background:#fff;border:1px dashed #d9c3cb;border-radius:8px;padding:.5rem .7rem;margin-top:.5rem;font-size:.9rem;color:#544}
 details.tips>summary{cursor:pointer;font-weight:600;color:#5a3b8a}
 .statusrow{display:flex;align-items:center;gap:.6rem;margin:.35rem 0;font-size:.9rem}
 .bar{flex:1;height:9px;background:#eee;border-radius:999px;overflow:hidden}
 .bar>span{display:block;height:100%;border-radius:999px}
 .b-ok>span{background:#2e9e5b} .b-warn>span{background:#d9a318} .b-capped>span{background:#c0392b} .b-unknown>span{background:#9aa}
 .dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:.4rem;vertical-align:middle}
 .d-ok{background:#2e9e5b} .d-down{background:#c0392b} .d-unknown{background:#b7a94a}
 .pill{font-size:.72rem;font-weight:700;padding:.05rem .45rem;border-radius:999px;margin-left:.3rem}
 .p-ok{background:#e2f2e8;color:#137a3d} .p-warn{background:#fbf1d8;color:#8a5b12} .p-capped{background:#fdeaea;color:#b3261e} .p-unknown{background:#eef1f5;color:#556}
 .linkbtn{background:none;border:0;color:#5a3b8a;cursor:pointer;font:inherit;text-decoration:underline;padding:0}
 #desc{min-height:170px} .card.drag{outline:3px dashed #7a1f3d;outline-offset:4px}
 .paste-hint{font-size:.85rem;margin:.35rem 0 .2rem}
 #preview{display:none;flex-wrap:wrap;gap:.6rem;margin:.6rem 0}
 .bilaga{display:flex;align-items:center;gap:.5rem;padding:.4rem .5rem;border:1px solid #e7d5db;border-radius:8px;background:#faf6f7;font-size:.85rem}
 .bilaga img{max-height:70px;max-width:120px;border-radius:6px;border:1px solid #e7d5db}
 fieldset.typer{border:0;padding:0;margin:0 0 .7rem;display:flex;flex-wrap:wrap;gap:.3rem 1rem}
 fieldset.typer legend{margin-bottom:.3rem} details.forvem{margin:.4rem 0 .8rem}
 .meta{font-size:.78rem;color:#775;margin:.2rem 0}
 .msg-fel{color:#b3261e;font-weight:600}
</style></head><body>
<h1>AI-felfixare</h1>
<p class="muted">Beskriv problemet, eller det du saknar, och ladda gärna upp en skärmbild. En AI-agent
tittar på koden och rättar felet eller bygger det som saknas. Du ser hela tiden vad den gör och får ett svar.</p>

<div class="tips">
 <h3>💡 Så får du bäst hjälp</h3>
 <ul>
  <li><b>Var?</b> Skriv vilken sida, app eller knapp det gäller (t.ex. "Skapa-sidan", "min enkät-app").</li>
  <li><b>Vad hände?</b> Beskriv vad du gjorde och vad som blev fel.</li>
  <li><b>Vad förväntade du dig?</b> Vad skulle ha hänt i stället?</li>
  <li><b>Klistra in felet:</b> markera felmeddelandet, kopiera (Ctrl+C) och klistra in här (Ctrl+V).
   En skärmbild går lika bra: ta den med <b>Windows+Shift+S</b> och tryck <b>Ctrl+V</b> på den här sidan.</li>
  <li><b>En sak i taget:</b> har du flera problem – skicka en anmälan per problem.</li>
 </ul>
 <div class="ex"><b>Exempel:</b> "På Skapa-sidan, när jag klickar på <i>Bygg</i>, händer inget och det står
  'error' längst ner. Jag förväntade mig att appen skulle byggas. Skärmbild bifogad."</div>
 <p class="muted" style="margin:.5rem 0 0;font-size:.85rem">AI:n svarar tydligt om det var en <b>bugg</b>
  (som den fixar), om något <b>saknas</b> (som den bygger och lägger i en granskning), eller om det
  kräver ett <b>beslut</b> – och vad som går att göra redan nu.</p>
</div>

<div class="card" id="kort">
 <fieldset class="typer"><legend><b>Vad gäller det?</b></legend>
  <label><input type="radio" name="typ" value="fel" checked> Något fungerar inte</label>
  <label><input type="radio" name="typ" value="saknas"> Något saknas / ny idé</label>
  <label><input type="radio" name="typ" value="fraga"> En fråga: hur gör jag, eller kan FormA(I) det här?</label>
 </fieldset>
 <label for="desc"><b>Klistra in felmeddelandet eller beskriv problemet</b></label>
 <p class="muted paste-hint">📋 Ctrl+V klistrar in text <i>och</i> skärmbilder. Du kan också dra in bilder, PDF:er eller textfiler hit (högst 5).</p>
 <textarea id="desc" placeholder="Klistra in felmeddelandet här (Ctrl+V), och skriv gärna var det hände och vad du väntade dig."></textarea>
 <div id="preview"></div>
 <div style="margin:.6rem 0"><label class="muted" for="img" style="font-size:.85rem">…eller välj filer (bild, PDF eller text): </label>
  <input type="file" id="img" multiple accept="image/*,.pdf,application/pdf,.txt,.log,.eml,text/plain"></div>
 <details class="forvem"><summary class="muted">Lägger du in ärendet åt någon annan? (support)</summary>
  <label class="muted" for="foremail" style="font-size:.85rem">Gäller användare (e-post) — personen ser då också ärendet och svaret här:</label>
  <input type="email" id="foremail" placeholder="fornamn.efternamn@[[MEJLDOMAN]]" style="width:100%;padding:.4rem;border:1px solid #d9c3cb;border-radius:8px">
 </details>
 <button id="send">Skicka felanmälan</button> <span class="muted" style="font-size:.8rem">(Ctrl+Enter)</span>
 <span id="msg" class="muted"></span>
</div>

<details class="tips" id="statusbox">
 <summary>🩺 Modell-status — har någon LLM slagit i taket?</summary>
 <div id="llmstatus" style="margin-top:.6rem"><span class="muted">Laddar…</span></div>
 <div style="margin-top:.5rem"><button class="linkbtn" id="statusrefresh">Uppdatera nu</button>
  <span class="muted" id="statusmeta" style="font-size:.82rem"></span></div>
</details>

<h3>Anmälningar</h3>
<p class="muted" style="font-size:.85rem;margin-top:-.4rem" id="listinfo">Dina egna anmälningar, ärenden som supporten
 lagt in åt dig, och alla fel som kommit in automatiskt från drift (🤖).</p>
<label id="koval" style="display:none;font-size:.9rem;margin:.2rem 0 .6rem"><input type="checkbox" id="allakon">
 Visa supportkön — alla ärenden (bara admins)</label>
<div id="list"></div>

<details class="tips" id="signalbox">
 <summary>📡 Fel från drift — vad har kommit in, och vad gjorde felfixaren?</summary>
 <p class="muted" style="font-size:.85rem">Fel från forma-ui (webbläsaren) och app-sandbox (servern) kommer in
  automatiskt. Brus som nätverksfel och utloggning sorteras bort. Ett klientfel blir ett ärende först när
  flera personer drabbats, ett serverfel direkt. Personuppgifter och användartext maskas bort innan något
  skickas till AI:n.</p>
 <div id="signals"><span class="muted">Laddar…</span></div>
</details>
<script>
const STAGES=["mottaget","analyserar","fixar","testar","granskar","deployar","klart"];
const VERDICTS={
 BUGG_FIXAD:{t:"🐞 Det var en bugg – nu fixad",c:"v-bugfix"},
 BUGG_EJ_FIXAD:{t:"🐞 Det var en bugg – kunde inte fixas automatiskt",c:"v-bugno"},
 FUNKTION_TILLAGD:{t:"🛠️ Något saknades – nu byggt, väntar på granskning",c:"v-bugfix"},
 INTE_ETT_FEL:{t:"ℹ️ Inte ett fel",c:"v-notbug"},
 "PLATTFORMSBEGRÄNSNING":{t:"🧭 Kräver ett beslut eller en extern tjänst",c:"v-plat"}};
function esc(s){return (s||'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
const RESULTS={
 fixat:'<span class="res-fixat">✅ Fixat och driftsatt</span>',
 forslag:'<span class="res-forslag">📝 Förslag klart – granska PR</span>',
 ej_fixat:'<span class="res-ej">❌ Ingen automatisk fix</span>'};
function steps(stage,result){const i=STAGES.indexOf(stage);return '<div class="steps">'+STAGES.map((s,j)=>{
 let c='step';if(j<i)c+=' done';if(j===i)c+=' on';let lbl=s;
 if(s==="klart"&&result)lbl=result==="fixat"?"✅ fixat":result==="forslag"?"📝 förslag":"❌ ej fixat";
 return '<span class="'+c+'">'+lbl+'</span>';}).join('')+'</div>';}
const TYPNAMN={fel:'Fel',saknas:'Saknas / ny idé',fraga:'Fråga'};
async function refresh(){const alla=document.getElementById('allakon').checked;
 const r=await fetch(alla?'reports?alla=1':'reports');const d=await r.json();
 document.getElementById('koval').style.display=d.kan_se_alla?'block':'none';
 document.getElementById('list').innerHTML=(d.reports||[]).map(x=>{
  const meta=[x.typ?TYPNAMN[x.typ]||x.typ:'',x.for_email?'gäller '+esc(x.for_email):'',
   (d.alla&&x.user_email)?'inlagt av '+esc(x.user_email):'',x.antal_bilagor?x.antal_bilagor+' bilaga(or)':''].filter(Boolean).join(' · ');
  const metarad=meta?'<div class="meta">'+meta+'</div>':'';
  const res=RESULTS[x.result]||'';
  const pr=x.pr_url?' · <a href="'+x.pr_url+'" target="_blank">Öppna PR (granska/godkänn)</a>':'';
  const v=VERDICTS[x.verdict];
  const verdict=(x.stage==="klart"&&v)?'<div><span class="verdict '+v.c+'">'+v.t+'</span></div>':'';
  const explain=(x.stage==="klart"&&x.summary)?'<div class="explain">'+esc(x.summary)+'</div>':'';
  const auto=x.source==='auto';
  let rubrik=(x.description||'(bild)');
  if(auto){const m=rubrik.match(/Felmeddelande: (.*)/);rubrik='🤖 Fel från drift: '+(m?m[1]:'');}
  const gates=x.gates?'<details style="margin:.3rem 0"><summary class="muted" style="cursor:pointer;font-size:.85rem">Spärrar för automatisk driftsättning</summary><pre>'+esc(x.gates)+'</pre></details>':'';
  return '<div class="card"><div>'+esc(rubrik.slice(0,160))+'</div>'+metarad+steps(x.stage,x.result)+
   verdict+explain+gates+
   '<div class="muted" style="font-size:.8rem">'+x.created_at+' '+res+pr+'</div></div>';}).join('')||'<p class="muted">Inga anmälningar än.</p>';}
// ---- Inklistring: text OCH skärmbilder (Ctrl+V), dra-och-släpp, utkast som överlever utloggning ----
// OBS: PAGE är en vanlig Python-sträng — inga bakåtsnedstreck i JS:en här.
const NL=String.fromCharCode(10);
const desc=document.getElementById('desc'),msg=document.getElementById('msg'),fil=document.getElementById('img');
const MAXB=5;let bilder=[];      // flera bilagor: skärmbilder, felmejl som PDF, loggar
function visaMsg(t,fel){msg.textContent=t;msg.className=fel?'msg-fel':'muted';}
function sparaUtkast(){try{sessionStorage.setItem('fixa-utkast',desc.value);}catch(e){}}
function ritaBilagor(){const p=document.getElementById('preview');p.innerHTML='';
 p.style.display=bilder.length?'flex':'none';
 bilder.forEach((f,i)=>{const d=document.createElement('div');d.className='bilaga';
  if((f.type||'').startsWith('image/')){const im=document.createElement('img');im.alt='Bifogad bild';im.src=URL.createObjectURL(f);d.appendChild(im);}
  const t=document.createElement('span');t.textContent=f.name+' ('+Math.round(f.size/1024)+' kB)';d.appendChild(t);
  const b=document.createElement('button');b.type='button';b.className='linkbtn';b.textContent='Ta bort';
  b.onclick=()=>{bilder.splice(i,1);ritaBilagor();};d.appendChild(b);p.appendChild(d);});}
function satBild(f){if(!f)return;
 if(bilder.length>=MAXB){visaMsg('Högst '+MAXB+' bilagor per ärende.',true);return;}
 bilder.push(f);ritaBilagor();}
function bildUr(dt){if(!dt)return null;for(const it of (dt.items||[])){
 if(it.kind==='file'&&it.type.startsWith('image/')){const f=it.getAsFile();if(f)return f;}}
 for(const f of (dt.files||[])){if(f.type.startsWith('image/'))return f;}return null;}
document.addEventListener('paste',e=>{const dt=e.clipboardData;const f=bildUr(dt);
 const txt=dt?dt.getData('text/plain'):'';
 if(f&&!txt){e.preventDefault();satBild(new File([f],'skarmbild-'+(bilder.length+1)+'.png',{type:f.type||'image/png'}));
  visaMsg('Skärmbilden är bifogad. Skriv gärna en rad om var det hände.');return;}
 if(txt&&e.target!==desc){e.preventDefault();             // klistrat utanför rutan: lägg det i rutan
  desc.value=(desc.value?desc.value+NL:'')+txt;desc.focus();sparaUtkast();}});
const kort=document.getElementById('kort');
['dragenter','dragover'].forEach(t=>kort.addEventListener(t,e=>{e.preventDefault();kort.classList.add('drag');}));
['dragleave','drop'].forEach(t=>kort.addEventListener(t,()=>kort.classList.remove('drag')));
kort.addEventListener('drop',e=>{const dt=e.dataTransfer;const fs=[...((dt&&dt.files)||[])];
 if(fs.length){e.preventDefault();fs.forEach(satBild);}});
fil.addEventListener('change',()=>{[...(fil.files||[])].forEach(satBild);fil.value='';});
document.getElementById('allakon').addEventListener('change',()=>refresh().catch(()=>{}));
desc.addEventListener('input',sparaUtkast);
desc.addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();document.getElementById('send').click();}});
(function(){                                                // utkast efter omladdning/inloggning, eller #text=… från Forma
 const h=location.hash.match(/^#text=(.*)$/);
 if(h){try{desc.value=decodeURIComponent(h[1]);}catch(e){}history.replaceState(null,'',location.pathname);sparaUtkast();return;}
 try{const u=sessionStorage.getItem('fixa-utkast');if(u&&!desc.value)desc.value=u;}catch(e){}})();
function kortaNer(t){const MAX=60000;if(t.length<=MAX)return t;   // jättelånga loggar: behåll början och slutet
 return t.slice(0,MAX/2)+NL+NL+'[… '+(t.length-MAX)+' tecken i mitten borttagna …]'+NL+NL+t.slice(-MAX/2);}
document.getElementById('send').onclick=async()=>{const b=document.getElementById('send');
 if(!desc.value.trim()&&!bilder.length){visaMsg('Klistra in felmeddelandet eller en skärmbild först.',true);desc.focus();return;}
 b.disabled=true;visaMsg('Skickar…');sparaUtkast();const fd=new FormData();
 fd.append('description',kortaNer(desc.value));
 const typ=document.querySelector('input[name=typ]:checked');if(typ)fd.append('typ',typ.value);
 const fe=document.getElementById('foremail').value.trim();if(fe)fd.append('for_email',fe);
 bilder.forEach(f=>fd.append('bilagor',f,f.name||'skarmbild.png'));
 try{const r=await fetch('report',{method:'POST',body:fd,redirect:'manual'});
  if(r.type==='opaqueredirect'||r.status===401||r.status===0){
   visaMsg('Du har blivit utloggad. Ladda om sidan (F5) och logga in. Texten du skrev finns kvar.',true);}
  else if(r.ok){desc.value='';fil.value='';bilder=[];ritaBilagor();document.getElementById('foremail').value='';try{sessionStorage.removeItem('fixa-utkast');}catch(e){}
   visaMsg('Mottagen! Du ser hur det går här nedanför.');}
  else{const e=await r.json().catch(()=>({}));visaMsg('Det gick inte att skicka: '+(e.detail||('fel '+r.status))+'. Texten finns kvar.',true);}
 }catch(e){visaMsg('Det gick inte att nå felfixaren. Ladda om sidan (F5) och försök igen. Texten finns kvar.',true);}
 b.disabled=false;refresh().catch(()=>{});};
// ---- Modell-status (har någon LLM slagit i taket?) ----
const BSTAT={ok:{p:'p-ok',t:'OK'},warn:{p:'p-warn',t:'Nära taket'},capped:{p:'p-capped',t:'I taket!'},unknown:{p:'p-unknown',t:'Okänt'}};
const MSTAT={ok:{d:'d-ok',t:'svarar'},down:{d:'d-down',t:'svarar inte'},unknown:{d:'d-unknown',t:'kunde ej kontrolleras'}};
function fmtDate(iso){if(!iso)return '';try{return new Date(iso).toLocaleDateString('sv-SE');}catch(e){return '';}}
function fmtDateTime(iso){if(!iso)return '';try{return new Date(iso).toLocaleString('sv-SE',{dateStyle:'short',timeStyle:'short'});}catch(e){return '';}}
async function fetchStatus(force){const box=document.getElementById('llmstatus');
 try{const r=await fetch('llm-status'+(force?'?force=1':''));if(!r.ok)throw 0;const d=await r.json();
  const budgets=(d.budgets||[]).map(b=>{const s=BSTAT[b.status]||BSTAT.unknown;
   const spend=(b.spend==null?'?':b.spend), budget=(b.budget==null?'?':b.budget);
   const pct=Math.min(100,b.percent||0);
   const meta=[]; if(b.reset)meta.push('nollställs '+fmtDate(b.reset)); if(b.last_active)meta.push('senast använd '+fmtDateTime(b.last_active));
   const tot=(b.total!=null)?'<b>totalt $'+b.total+'</b> <span class="muted">·</span> ':'';
   return '<div class="statusrow"><span style="min-width:11rem">'+b.label+'</span>'+
    '<span class="bar b-'+b.status+'"><span style="width:'+pct+'%"></span></span>'+
    '<span style="min-width:11rem;text-align:right">'+tot+'$'+spend+'/$'+budget+' <span class="muted">denna period</span></span>'+
    '<span class="pill '+s.p+'">'+s.t+'</span></div>'+
    (meta.length?'<div class="muted" style="font-size:.78rem;margin:-.1rem 0 .4rem 11.6rem">'+meta.join(' · ')+'</div>':'');}).join('');
  const models=(d.models||[]).map(m=>{const s=MSTAT[m.status]||MSTAT.unknown;
   return '<span style="display:inline-block;margin:.15rem .8rem .15rem 0"><span class="dot '+s.d+'"></span>'+m.name+' <span class="muted" style="font-size:.8rem">('+s.t+')</span></span>';}).join('');
  const note=d.note?'<div class="muted" style="font-size:.8rem;margin-top:.5rem">ⓘ '+esc(d.note)+'</div>':'';
  let total='';
  if(d.total_spend!=null){
   const pm=(d.per_model||[]).map(m=>esc(m.model)+' $'+m.spend).join(' · ');
   total='<div style="margin-top:.6rem;border-top:1px solid #eadfec;padding-top:.5rem">'+
    '<b>Totalt hittills: $'+d.total_spend+'</b> <span class="muted" style="font-size:.82rem">(all AI-kostnad sedan start)</span>'+
    (pm?'<div class="muted" style="font-size:.8rem;margin-top:.2rem">'+pm+'</div>':'')+'</div>';}
  box.innerHTML=(budgets||'<span class="muted">Ingen budgetdata.</span>')+note+total+
   (models?'<div style="margin-top:.6rem;border-top:1px solid #eadfec;padding-top:.5rem">'+models+'</div>':'');
  const dt=d.checked_at?new Date(d.checked_at*1000).toLocaleTimeString('sv-SE',{hour:'2-digit',minute:'2-digit'}):'';
  document.getElementById('statusmeta').textContent=dt?(' · kontrollerad '+dt):'';
 }catch(e){box.innerHTML='<span class="res-ej">Kunde inte hämta status just nu.</span>';}}
document.getElementById('statusrefresh').onclick=()=>fetchStatus(true);
document.getElementById('statusbox').addEventListener('toggle',function(){if(this.open)fetchStatus(false);});
fetchStatus(false);
// ---- Fel från drift ----
const BESLUT={arende:'🛠️ ärende skapat',arende_finns:'🛠️ ärende finns',bevakas:'👀 bevakas',
 ignoreras:'🔇 ignoreras',vantar_kvot:'⏳ väntar (dygnskvot)',vantar_infra:'⚠️ felfixaren kunde inte köra'};
async function fetchSignals(){const box=document.getElementById('signals');
 try{const r=await fetch('signals');if(!r.ok)throw 0;const d=await r.json();
  box.innerHTML=(d.signals||[]).map(s=>'<div class="card" style="font-size:.88rem"><div><b>'+
   (s.kind==='server'?'Server':'Webbläsare')+'</b> · '+esc(s.stage||'')+' · '+(BESLUT[s.decision]||esc(s.decision||''))+
   '</div><div style="margin:.2rem 0">'+esc(s.message||'')+'</div><div class="muted" style="font-size:.78rem">'+
   s.count+' gång(er), '+s.personer+' person(er) · senast '+fmtDateTime(s.last_seen)+' · '+esc(s.reason||'')+
   '</div></div>').join('')||'<p class="muted">Inga fel har kommit in ännu.</p>';
 }catch(e){box.innerHTML='<span class="res-ej">Kunde inte hämta listan.</span>';}}
document.getElementById('signalbox').addEventListener('toggle',function(){if(this.open)fetchSignals();});
refresh();setInterval(refresh,3000);
</script></body></html>""")
