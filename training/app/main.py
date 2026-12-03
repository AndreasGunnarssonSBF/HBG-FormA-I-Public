"""FormA(I) Utbildningstjänst — egen adress (utbildning.formai.example).

Två spår (byggare, granskare), indelade i kapitel och avslutade med ett
kunskapstest. Att klara det KRÄVDA spårets test (byggare) ger automatiskt
tillgång till FormA(I): grinden /gate (forward-auth från Traefik framför
FormA(I)) går då från 303-redirect till 204.

Viktig skillnad mot v2: det räcker INTE att kryssa "jag har läst". Avklarande
sker bara via POST /test med tillräckligt många rätta svar (se quiz.py). Den
gamla vägen POST /complete finns kvar men leder bara vidare till testet, så att
en bokmärkt eller cachead URL inte kan låsa upp något.

Identitet: Entra-SSO via oauth2-proxy → mejlet kommer i headern X-Auth-Request-Email,
som Traefik skriver (sso-headers) efter att strip-identity tömt klientens värde.
Cf-Access-Authenticated-User-Email läses INTE längre (kodgenomgången 2026-11-21,
F-SAK-03): Cloudflare Access används inte sedan 2026-09-04, så headern kunde bara
komma från klienten och gav en väg förbi spärren i en kollegas namn.
Fail-closed: saknas identitet eller avklaring → användaren skickas till utbildningen."""
from __future__ import annotations

from fastapi import FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from . import content, onboarding, quiz, store
from .config import settings

app = FastAPI(title="FormA(I) Utbildning", version="3.0.0")


def _user(cf_access_email: str | None, x_auth_email: str | None) -> str:
    """Inloggad användares mejl: BARA oauth2-proxy-headern (Entra-SSO). Tom = ej inloggad
    (fail-closed). `cf_access_email` ignoreras (F-SAK-03, se modulens docstring)."""
    del cf_access_email
    return (x_auth_email or "").strip()


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": store.TRAINING_VERSION}


@app.get("/", response_class=HTMLResponse)
async def home(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> str:
    user = _user(cf_access_authenticated_user_email, x_auth_request_email)
    return content.home_html(user, store.tracks_for(user))


def _till_nya_utbildningen(track_id: str, user: str) -> Response | None:
    """Byggarspåret finns i FormA(I) när nya onboardingen gäller (sedan 2026-11-11 för alla).
    Det gamla testet här får inte vara en väg runt förbindelsen: ett godkänt 3.0-test ger
    fortfarande tillgång, så sidorna skickar vidare och inlämningen tas inte emot."""
    if track_id == settings.required_track and settings.onboarding_v2_for(user):
        return RedirectResponse(url=settings.forma_url.rstrip("/") + "/", status_code=303)
    return None


@app.get("/utbildning/{track_id}", response_class=HTMLResponse)
async def track_page(
    track_id: str,
    k: int = 1,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Ett kapitel i taget (?k=N). Utanför intervallet klampas till närmaste kapitel."""
    if track_id not in content.track_ids():
        return RedirectResponse(url="/", status_code=303)
    k = max(1, min(k, content.chapter_count(track_id)))
    user = _user(cf_access_authenticated_user_email, x_auth_request_email)
    if (vidare := _till_nya_utbildningen(track_id, user)):
        return vidare
    return HTMLResponse(
        content.chapter_html(track_id, k, user, store.has_completed(user, track_id))
    )


@app.get("/utbildning/{track_id}/test", response_class=HTMLResponse)
async def test_page(
    track_id: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Kunskapstestet. Frågorna slumpas per visning; rätta svar skickas aldrig
    till webbläsaren (rättning sker i POST /test)."""
    if track_id not in content.track_ids():
        return RedirectResponse(url="/", status_code=303)
    user = _user(cf_access_authenticated_user_email, x_auth_request_email)
    if (vidare := _till_nya_utbildningen(track_id, user)):
        return vidare
    return HTMLResponse(content.quiz_html(
        track_id, user, quiz.shuffled(track_id), store.has_completed(user, track_id)
    ))


@app.post("/test", response_class=HTMLResponse)
async def submit_test(
    request: Request,
    track: str = Form(...),
    ack: str = Form(...),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Rätta testet. Godkänt → avklarandet registreras (och grinden öppnar).
    Icke godkänt → återkoppling per fråga, obegränsat antal nya försök."""
    if track not in content.track_ids():
        return RedirectResponse(url="/", status_code=303)
    user = _user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user:
        # Utan identitet kan vi inte koppla avklaringen till någon → fail-closed.
        return HTMLResponse(
            "<p>Kunde inte registrera: ingen inloggad användare.</p>", status_code=401
        )
    if (vidare := _till_nya_utbildningen(track, user)):
        return vidare

    form = await request.form()
    # Fältnamnen är q_<fråge-id>; plocka isär dem till {id: valt alternativ}.
    answers = {key[2:]: str(val) for key, val in form.items() if key.startswith("q_")}
    res = quiz.grade(track, answers)

    if res["godkand"]:
        store.record(user, track, score=res["ratt"], total=res["total"])
    grants_access = res["godkand"] and track == settings.required_track
    return HTMLResponse(content.result_html(track, res, grants_access))


@app.post("/complete")
async def complete_legacy(track: str = Form(default="")) -> Response:
    """Kvar bara för gamla bokmärken/formulär: en kryssruta låser inte upp något
    längre. Skicka användaren till kunskapstestet i stället."""
    t = track if track in content.track_ids() else settings.required_track
    return RedirectResponse(url=f"/utbildning/{t}/test", status_code=303)


@app.get("/status")
async def status(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    user = _user(cf_access_authenticated_user_email, x_auth_request_email)
    completed = store.tracks_for(user)
    req = settings.required_track
    rec = store.completion_for(user, req)
    return {
        "user": user,
        "version": store.TRAINING_VERSION,
        "completed_tracks": completed,
        "required_track": req,
        "has_access": req in completed or user.lower() in settings.exempt_users,
        "exempt": user.lower() in settings.exempt_users,
        "valid_days": store.TRAINING_VALID_DAYS,
        "result": {"score": rec.get("score"), "total": rec.get("total"),
                   "completed_at": rec.get("completed_at")} if rec else None,
    }


def _ar_admin(user: str) -> bool:
    """Är användaren admin i FormA(I)? Policy äger admin-listan. Svarar policy inte, eller
    svarar konstigt, räknas användaren inte som admin (fail-closed)."""
    import json
    import urllib.request

    if not user:
        return False
    req = urllib.request.Request(settings.policy_url.rstrip("/") + "/admin/status",
                                 headers={"X-Auth-Request-Email": user})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode("utf-8")).get("is_admin") is True
    except Exception:  # noqa: BLE001
        return False


@app.get("/api/onboarding/utbildade")
async def utbildade(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Admin-sidan "Utbildade och förbindelser" i FormA(I) (via /utbildning-api/utbildade).
    Samma uppgifter som /completions, med det sidan behöver för att visa läget per person."""
    from starlette.concurrency import run_in_threadpool

    user = _user(cf_access_authenticated_user_email, x_auth_request_email)
    if not await run_in_threadpool(_ar_admin, user):
        raise HTTPException(status_code=403, detail="Listan är bara för administratörer.")
    rader = []
    for r in store.list_completions():
        rader.append({
            "user": r.get("user"), "spar": r.get("track"), "version": r.get("version"),
            "klar": r.get("completed_at"), "ratt": r.get("score"), "antal": r.get("total"),
            "forbindelse_tid": r.get("pledge_at"), "forbindelse_version": r.get("pledge_version"),
            "giltig": store._is_valid(r),
        })
    return {"rader": rader, "giltig_dagar": store.TRAINING_VALID_DAYS,
            "forbindelse_version": onboarding.FORBINDELSE_VERSION}


@app.get("/completions")
async def completions(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Vilka som klarat utbildningen, med testresultat och förbindelse. Bara för admins sedan
    2026-11-11: listan låg öppen för alla inloggade på utbildning.formai.example, och sedan
    förbindelsen infördes säger den vem som lovat vad (konsekvensbedömningen v1.2)."""
    from starlette.concurrency import run_in_threadpool

    user = _user(cf_access_authenticated_user_email, x_auth_request_email)
    if not await run_in_threadpool(_ar_admin, user):
        raise HTTPException(status_code=403, detail="Listan är bara för administratörer.")
    """Lista alla avklaranden (för HR/plattformsteamet). Lägg bakom SSO + Traefik."""
    return {"version": store.TRAINING_VERSION, "completions": store.list_completions()}


# Sidor som den som inte är utbildad ändå når. /welcome och /consent är villkoren, som
# kommer före utbildningen i kedjan; /funktioner och /vem-ar-jag svarar bara om en själv.
ALLTID_OPPNA = ("/welcome", "/help", "/consent", "/oauth2/", "/funktioner", "/vem-ar-jag",
                "/admin/status")
# Det forma-ui behöver för att visa utbildningen (nya onboardingen). /profil = kommunens
# namn, logotyp och palett (paketeringen 2026-12-03). Allt annat i
# FormA(I) är stängt tills testet och förbindelsen är klara.
UTBILDNINGENS_SIDOR_EXAKT = ("/", "/index.html", "/profil")
UTBILDNINGENS_SIDOR = ("/assets/", "/utbildning/", "/utbildning-api/", "/favicon",
                       "/profil/", "/clientlog", "/obs")


def _sokvag(uri: str) -> str:
    return (uri or "/").split("?", 1)[0].split("#", 1)[0] or "/"


@app.api_route("/gate", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"])
async def gate(
    request: Request,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
    x_forwarded_uri: str | None = Header(default=None),
    x_forwarded_method: str | None = Header(default=None),
    accept: str | None = Header(default=None),
) -> Response:
    """Forward-auth-mål för åtkomstgrinden till FormA(I).

    Traefik anropar denna EFTER SSO (och efter samtyckesgrinden) på FormA(I):s
    routrar: forma-ui och sedan 2026-11-09 även policysidorna (chatt, bild med flera),
    så att spärren gäller hela FormA(I) (beslut). Klarat testet → 204.

    Annars, fail-closed (ingen identitet = ej avklarad):
      • nya onboardingen: utbildningens egna sidor släpps fram, sidor skickas till
        FormA(I):s startsida där utbildningen ligger, och anrop får 403 med förklaring;
      • gamla flödet: 303 till utbildning.formai.example."""
    user = _user(cf_access_authenticated_user_email, x_auth_request_email)
    if user and user.lower() in settings.exempt_users:
        return Response(status_code=204)
    if store.has_completed(user, settings.required_track):
        return Response(status_code=204)
    vag = _sokvag(x_forwarded_uri or "")
    if x_forwarded_uri and vag.startswith(ALLTID_OPPNA):
        return Response(status_code=204)
    if not settings.onboarding_v2_for(user):
        return RedirectResponse(url=settings.self_url or "/", status_code=303)
    if x_forwarded_uri and (vag in UTBILDNINGENS_SIDOR_EXAKT or vag.startswith(UTBILDNINGENS_SIDOR)):
        return Response(status_code=204)
    metod = (x_forwarded_method or request.method or "GET").upper()
    if metod in ("GET", "HEAD") and "text/html" in (accept or ""):
        return RedirectResponse(url=settings.forma_url.rstrip("/") + "/", status_code=303)
    return JSONResponse(status_code=403, content={
        "detail": "Gå igenom utbildningen och kunskapstestet först. Du hittar den på FormA(I):s startsida."})


# ---- Nya onboardingen: API för forma-ui (utvecklarpaketet 2026-11-09) ---------------
#
# forma-ui:s nginx skickar /utbildning-api/* hit. Rätta svar lämnar aldrig servern:
# testet hämtas utan dem, och rättningen sker här.

def _api_user(cf: str | None, x: str | None) -> str:
    user = _user(cf, x)
    if not user:
        raise HTTPException(status_code=401, detail="Ingen inloggad användare.")
    return user


@app.get("/api/onboarding/status")
async def onboarding_status(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    user = _user(cf_access_authenticated_user_email, x_auth_request_email)
    rec = store.completion_for(user, settings.required_track) if user else None
    return {
        "nya_onboardingen": settings.onboarding_v2_for(user),
        "utbildad": bool(rec) or (bool(user) and user.lower() in settings.exempt_users),
        "utbildad_tid": rec.get("completed_at") if rec else None,
        "version": rec.get("version") if rec else None,
        "test_godkant": bool(user and store.test_pass_for(user)),
    }


@app.get("/api/onboarding/test")
async def onboarding_test(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _api_user(cf_access_authenticated_user_email, x_auth_request_email)
    return onboarding.test_utan_svar()


class Inlamning(BaseModel):
    svar: dict[str, str]


@app.post("/api/onboarding/test")
async def onboarding_lamna_in(
    body: Inlamning,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    user = _api_user(cf_access_authenticated_user_email, x_auth_request_email)
    saknas = onboarding.obesvarade(body.svar)
    if saknas:
        raise HTTPException(status_code=422, detail={
            "obesvarade": saknas,
            "meddelande": f"Du har inte svarat på fråga {', '.join(map(str, saknas))}."})
    res = onboarding.ratta(body.svar)
    if res["godkand"]:
        store.record_test_pass(user, res["ratt"], res["antal"])
    return res


@app.get("/api/onboarding/forbindelse")
async def onboarding_forbindelse() -> dict:
    return {"text": onboarding.FORBINDELSE, "version": onboarding.FORBINDELSE_VERSION}


class Forbindelse(BaseModel):
    version: str


@app.post("/api/onboarding/forbindelse")
async def onboarding_godkann(
    body: Forbindelse,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Förbindelsen godkänd → användaren är utbildad och spärren öppnar. Kräver ett godkänt
    test, och att webbläsaren visade den text som gäller nu."""
    user = _api_user(cf_access_authenticated_user_email, x_auth_request_email)
    test = store.test_pass_for(user)
    if not test:
        raise HTTPException(status_code=409, detail="Klara kunskapstestet först.")
    if body.version != onboarding.FORBINDELSE_VERSION:
        raise HTTPException(status_code=409, detail="Förbindelsen har ändrats. Ladda om sidan och läs den igen.")
    rec = store.record_pledge(user, settings.required_track, test.get("score", 0),
                              test.get("total", 0), onboarding.FORBINDELSE_VERSION)
    return {"utbildad": True, "utbildad_tid": rec["completed_at"]}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000)
