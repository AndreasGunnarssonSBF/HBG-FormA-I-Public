"""Ansökan om API-nyckel, admin-godkännande och nyckelförvaltning (S2).

Två målgrupper, två grindar:

- **Utvecklaren** (alla inloggade): `/api/ansok` (sida + POST), `/api/mina`,
  `/api/dokumentation`. Identiteten hämtas ur `Cf-Access-Authenticated-User-Email` —
  aldrig ur request-body. Ingen kan alltså ansöka i någon annans namn.
- **Admin** (`_require_admin`, samma `ADMIN_EMAILS` som resten av plattformen):
  `/admin/api-nycklar`, besluten, spärr, rotation, svep och händelseloggen.

## Utfärdandet — ordningen är säkerhetslogik, inte slump

1. Validera admins beslut (scopes får beviljas, klass giltig, tak > 0).
2. Skapa den **virtuella gateway-nyckeln** (nätverksanropet som kan misslyckas) —
   men bara om beslutet innehåller `ai:`-scopes. Register- och klassningsscopes rör
   aldrig gatewayen och ska inte blockeras av att den är otillgänglig.
3. Skapa **vår** nyckel med gateway-nyckeln kopplad.
4. Markera ansökan som godkänd — sist, så att den aldrig står som godkänd utan en nyckel
   bakom sig.

Misslyckas steg 3 städas gateway-nyckeln bort (steg 2 rullas tillbaka), och ansökan
förblir `pending` så admin kan försöka igen. Misslyckas steg 4 finns nyckeln men ansökan
står kvar som väntande — det syns direkt i listan och kan inte ge en tyst felaktighet.

Klartextnyckeln returneras EN gång, i svaret på godkännandet, och loggas aldrig.
"""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from .. import (api_applications, api_audit, api_docs, api_keys, api_openapi,
                litellm_admin)
from .._common import _FORBIDDEN_HTML, _current_user, _require_admin
from ..admins import is_admin
from ..api_keys_page import render_admin_page, render_ansok_page
from ..api_portal_page import render_portal
from ..config import settings

router = APIRouter()


def _me(cf: str | None, sso: str | None) -> str:
    """Inloggad identitet, eller 401. Fail-closed: ingen identitet = ingen ansökan."""
    user = _current_user(cf, sso)
    if not user:
        raise HTTPException(status_code=401, detail="Ingen inloggad användare.")
    return user


# ---------------------------------------------------------------------------
# Dokumentation (används av BÅDA sidorna — samma text för admin och utvecklare)
# ---------------------------------------------------------------------------

@router.get("/api/dokumentation")
async def api_dokumentation() -> dict:
    """Vad varje behörighet ger, vad klasserna innebär, vilka tak som gäller.

    Öppen för alla inloggade: en utvecklare ska kunna läsa villkoren innan hen ansöker.
    Innehåller ingen information om utfärdade nycklar.
    """
    return api_docs.docs_payload()


# ---------------------------------------------------------------------------
# Utvecklarens vy
# ---------------------------------------------------------------------------

@router.get("/api/ansok", response_class=HTMLResponse)
async def ansok_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Ansökningsformuläret. Kräver inloggning (SSO framför tjänsten)."""
    _me(cf_access_authenticated_user_email, x_auth_request_email)
    # Dokumentationen bakas in server-side — den ska inte kunna bli tom om ett
    # efterföljande fetch fallerar (se api_keys_page-docstringen).
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(render_ansok_page(api_docs.docs_payload()), "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.get("/api/portal", response_class=HTMLResponse)
async def portal_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Utvecklarportalen: kom igång på fem minuter, kodexempel, behörigheter, gränser.

    Bakom SSO med flit (se `api_portal_page`-docstringen): läsaren är alltid en medarbetare
    eller upphandlad utvecklare med organisationens konto, och den publika hosten ska bara ha `/v1`.
    Maskinen får sitt schema på `/v1/openapi.json` med nyckel i stället.
    """
    _me(cf_access_authenticated_user_email, x_auth_request_email)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(render_portal(api_docs.docs_payload()), "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.get("/api/openapi.json")
async def openapi_for_developers(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Samma schema som `/v1/openapi.json`, men för en inloggad medarbetare utan nyckel.

    Gör att man kan läsa och generera en klient INNAN ansökan är godkänd.
    """
    _me(cf_access_authenticated_user_email, x_auth_request_email)
    return api_openapi.spec()


class AnsokanBody(BaseModel):
    consumer: str
    syfte: str
    klass_uppgiven: str
    scopes_onskade: list[str]
    volym: str = ""
    owner_email: str = ""
    project_id: str = ""
    app_beskrivning: str = ""
    giltighet_dagar_onskad: int | None = None


@router.post("/api/ansok")
async def ansok_skicka(
    body: AnsokanBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Skicka in en ansökan. Sökanden är den inloggade — inte ett fält i anropet."""
    me = _me(cf_access_authenticated_user_email, x_auth_request_email)
    try:
        rec = api_applications.create_application(
            applicant_email=me,
            consumer=body.consumer,
            syfte=body.syfte,
            scopes_onskade=body.scopes_onskade,
            klass_uppgiven=body.klass_uppgiven,
            owner_email=body.owner_email,
            volym=body.volym,
            app_beskrivning=body.app_beskrivning,
            project_id=body.project_id,
            giltighet_dagar_onskad=body.giltighet_dagar_onskad,
        )
    except (api_applications.ApplicationError, api_keys.ApiKeyError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {"ok": True, "ansokan": rec}


class KompletteringBody(BaseModel):
    text: str


@router.post("/api/ansok/{app_id}/komplettera")
async def ansok_komplettera(
    app_id: str,
    body: KompletteringBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Komplettera en egen ansökan som admin skickat tillbaka. Öppnar kön igen."""
    me = _me(cf_access_authenticated_user_email, x_auth_request_email)
    a = api_applications.get_application(app_id)
    if a is None:
        raise HTTPException(status_code=404, detail="Okänd ansökan.")
    # Bara den sökande (eller en admin) får komplettera — annars kan vem som helst
    # ändra i någon annans underlag och därmed i beslutsunderlaget.
    if a["applicant_email"] != me.lower() and not is_admin(me):
        raise HTTPException(status_code=403, detail="Det här är inte din ansökan.")
    try:
        rec = api_applications.supplement(app_id, by=me, text=body.text)
    except api_applications.ApplicationError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {"ok": True, "ansokan": rec}


@router.get("/api/mina")
async def mina_poster(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Mina ansökningar + de nycklar jag är förvaltare för (ingen hemlighet ingår)."""
    me = _me(cf_access_authenticated_user_email, x_auth_request_email)
    return {
        "ansokningar": api_applications.list_applications(applicant_email=me),
        "nycklar": api_keys.list_keys(owner_email=me),
    }


# ---------------------------------------------------------------------------
# Admin: sidan
# ---------------------------------------------------------------------------

@router.get("/admin/api-nycklar", response_class=HTMLResponse)
async def admin_api_keys_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Admin-sidan: ansökningar, godkännande och utfärdade nycklar. Endast admins."""
    if not is_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(render_admin_page(api_docs.docs_payload()), "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


# ---------------------------------------------------------------------------
# Admin: ansökningar och beslut
# ---------------------------------------------------------------------------

@router.get("/api/ansokningar/_counts")
async def ansokningar_counts(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"ansokningar": api_applications.counts(), "nycklar": api_keys.counts()}


@router.get("/api/ansokningar")
async def ansokningar_list(
    status: str | None = None,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"ansokningar": api_applications.list_applications(status)}


class BeslutBody(BaseModel):
    """Admins beslut. Vid `godkann` är det DESSA värden som gäller — inte ansökans."""
    beslut: str                                  # godkann | rata | komplettera
    comment: str = ""
    scopes: list[str] | None = None
    klass: str | None = None
    rate_limit_per_min: int | None = None
    monthly_budget_usd: float | None = None
    valid_days: int | None = None


@router.post("/api/ansokningar/{app_id}/beslut")
async def ansokan_beslut(
    app_id: str,
    body: BeslutBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Godkänn (och skapa nyckel), rata, eller begär komplettering. **Endast admins.**

    Vid `godkann` returneras klartextnyckeln i `key` — enda gången den finns tillgänglig.
    """
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    me = _current_user(cf_access_authenticated_user_email, x_auth_request_email)

    ansokan = api_applications.get_application(app_id)
    if ansokan is None:
        raise HTTPException(status_code=404, detail="Okänd ansökan.")

    if body.beslut == "rata":
        try:
            return {"ok": True, "ansokan": api_applications.reject(
                app_id, by=me, comment=body.comment)}
        except api_applications.ApplicationError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e

    if body.beslut == "komplettera":
        try:
            return {"ok": True, "ansokan": api_applications.request_info(
                app_id, by=me, comment=body.comment)}
        except api_applications.ApplicationError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e

    if body.beslut != "godkann":
        raise HTTPException(status_code=422,
                            detail="beslut måste vara 'godkann', 'rata' eller 'komplettera'.")

    if ansokan["status"] == api_applications.STATUS_APPROVED:
        # Skydd mot dubbelklick och mot att en ansökan ger två nycklar.
        raise HTTPException(status_code=409,
                            detail=f"Ansökan är redan godkänd (nyckel {ansokan.get('key_id')}).")

    # --- 1. Validera beslutet ------------------------------------------------
    try:
        scopes = api_applications.validate_scopes_for_grant(
            body.scopes if body.scopes is not None else ansokan["scopes_onskade"])
        klass = api_keys.normalize_klass(body.klass or ansokan["klass_uppgiven"])
    except (api_applications.ApplicationError, api_keys.ApiKeyError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    modeller = api_keys.allowed_models(klass)
    behover_gateway = any(s.startswith("ai:") for s in scopes)

    # --- 2. Virtuell gateway-nyckel (bara om AI-scopes ingår) ---------------
    gw_alias = gw_secret = None
    gw_varning = ""
    if behover_gateway:
        if not litellm_admin.available():
            raise HTTPException(
                status_code=503,
                detail="LITELLM_MASTER_KEY saknas i policy-tjänsten — AI-behörigheter "
                       "kan inte beviljas utan en virtuell gateway-nyckel med budgettak. "
                       "Bevilja register-/klassningsscopes, eller sätt variabeln först.")
        alias = f"formai-api-{ansokan['id']}"
        try:
            gw = await litellm_admin.create_virtual_key(
                alias=alias,
                models=modeller,
                max_budget=float(body.monthly_budget_usd
                                 or settings.api_default_monthly_budget_usd),
                metadata={"konsument": ansokan["consumer"], "ansokan": ansokan["id"],
                          "klass": klass, "godkand_av": me},
            )
        except litellm_admin.LiteLLMError as e:
            raise HTTPException(status_code=502, detail=f"Gatewayen: {e}") from e
        gw_alias, gw_secret = gw["key_alias"], gw["key"]
    else:
        gw_varning = ("Nyckeln har inga ai:-behörigheter, så ingen gateway-nyckel "
                      "behövdes.")

    # --- 3. Vår nyckel ------------------------------------------------------
    try:
        issued = api_keys.issue_key(
            consumer=ansokan["consumer"],
            owner_email=ansokan["owner_email"] or ansokan["applicant_email"],
            klass=klass,
            scopes=scopes,
            created_by=me,
            rate_limit_per_min=body.rate_limit_per_min,
            monthly_budget_usd=body.monthly_budget_usd,
            valid_days=body.valid_days or ansokan.get("giltighet_dagar_onskad"),
            application_id=ansokan["id"],
            litellm_key_alias=gw_alias,
            litellm_key_secret=gw_secret,
            notes=f"Godkänd ur ansökan {ansokan['id']}.",
        )
    except api_keys.ApiKeyError as e:
        # Rulla tillbaka gateway-nyckeln: annars ligger en nyckel kvar i LiteLLM som
        # ingen känner igen och ingen städar.
        if gw_secret:
            await litellm_admin.delete_virtual_key(key=gw_secret)
        raise HTTPException(status_code=422, detail=str(e)) from e

    # --- 4. Markera ansökan godkänd ----------------------------------------
    api_applications.mark_approved(app_id, by=me, key_id=issued.record["id"],
                                  scopes=scopes, klass=klass, comment=body.comment)

    return {
        "ok": True,
        "key": issued.raw_key,               # visas EN gång, loggas aldrig
        "key_id": issued.record["id"],
        "prefix": issued.record["prefix"],
        "owner_email": issued.record["owner_email"],
        "scopes": scopes,
        "klass": klass,
        "allowed_models": modeller,
        "expires_at": issued.record["expires_at"],
        "gateway_alias": gw_alias,
        "gateway_varning": gw_varning,
    }


# ---------------------------------------------------------------------------
# Admin: nycklar
# ---------------------------------------------------------------------------

@router.get("/api/nycklar")
async def nycklar_list(
    status: str | None = None,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Utfärdade nycklar med 30-dagars användning per nyckel. Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    nycklar = []
    for k in api_keys.list_keys(status):
        k["anvandning"] = api_audit.summary_for_key(k["id"], days=30)
        nycklar.append(k)
    return {"nycklar": nycklar, "counts": api_keys.counts()}


class SparrBody(BaseModel):
    reason: str = ""


@router.post("/api/nycklar/{key_id}/sparra")
async def nyckel_sparra(
    key_id: str,
    body: SparrBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Spärra en nyckel omedelbart och ta bort dess gateway-nyckel. Endast admins.

    Vår spärr biter på nästa anrop oavsett vad gatewayen svarar — därför spärras alltid
    först, och gateway-städningen är ett bäst-möjligt-försök som bara loggas om den
    misslyckas.
    """
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    me = _current_user(cf_access_authenticated_user_email, x_auth_request_email)

    gw_secret = api_keys.gateway_key_for(key_id)
    rec = api_keys.revoke_key(key_id, by=me, reason=body.reason)
    if rec is None:
        raise HTTPException(status_code=404, detail="Okänd nyckel.")

    gateway_bortagen = False
    if gw_secret:
        gateway_bortagen = await litellm_admin.delete_virtual_key(key=gw_secret)
        if gateway_bortagen:
            api_keys.set_gateway_key(key_id, alias=None, secret=None)
    return {"ok": True, "nyckel": rec, "gateway_borttagen": gateway_bortagen}


@router.post("/api/nycklar/{key_id}/rotera")
async def nyckel_rotera(
    key_id: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Rotera en nyckel: ny klartext nu, gammal fungerar under övergångsfönstret.

    Gateway-nyckeln följer med till efterföljaren — det är vår nyckel som byts, inte
    budgeten. Klartexten returneras EN gång.
    """
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    me = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    try:
        issued = api_keys.rotate_key(key_id, by=me)
    except api_keys.ApiKeyError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    rec = issued.record
    return {
        "ok": True,
        "key": issued.raw_key,
        "key_id": rec["id"],
        "prefix": rec["prefix"],
        "owner_email": rec["owner_email"],
        "scopes": rec["scopes"],
        "klass": rec["klass"],
        "allowed_models": api_keys.allowed_models(rec["klass"]),
        "expires_at": rec["expires_at"],
        "gateway_alias": rec["litellm_key_alias"],
        "gateway_varning": "Den gamla nyckeln slutar fungera efter övergångsfönstret.",
    }


@router.get("/api/nycklar/{key_id}/handelser")
async def nyckel_handelser(
    key_id: str,
    limit: int = 50,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Revisionsloggen för en nyckel (metadata om anropen, aldrig innehåll)."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"handelser": api_audit.list_events(key_id=key_id, limit=limit),
            "sammanfattning": api_audit.summary_for_key(key_id, days=30)}


@router.post("/api/nycklar/svep")
async def nycklar_svep(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Kör städningen manuellt: markera utgångna, auto-spärra oanvända, gallra loggen.

    Idempotent och säker att köra hur ofta som helst. Schemaläggs i Fas 2; knappen finns
    för att städningen ska gå att köra (och verifiera) innan det finns ett jobb.
    """
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    res = api_keys.sweep()
    res["gallrade_loggrader"] = api_audit.purge_older_than()
    res["gar_ut_snart"] = [
        {"id": k["id"], "consumer": k["consumer"], "expires_at": k["expires_at"],
         "dagar_kvar": k["dagar_kvar"], "owner_email": k["owner_email"]}
        for k in api_keys.expiring_soon(days=30)
    ]
    return res
