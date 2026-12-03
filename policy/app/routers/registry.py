"""AI-register (Digital Ethics) + admin-sidorna AI-register och AI-kostnad."""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from .. import klassfarg, registry
from ..admins import is_admin
from .._common import _FORBIDDEN_HTML, _current_user
from ..llm_cost import KOSTNAD_HTML, fetch_cost
from ..registry import REGISTER_HTML

router = APIRouter()


async def _byggare() -> dict[str, str]:
    """project_id -> den som byggde appen. Registret ärver den som ägare när ingen
    pekats ut. Importeras lokalt för att hålla registret fritt från nätberoenden."""
    from .. import apps_overview
    return await apps_overview.byggare_map()


@router.get("/registry")
async def registry_list(
    klass: str | None = None, status: str | None = None, q: str | None = None,
    include: str = "kodkanda",
) -> dict:
    """Samlat AI-register över alla appar i FormA(I). Genereras ur project.md +
    granskningsflaggor + röda linjer. Filtrera med ?klass=, ?status=, ?q=.

    Registret visar BARA kodkända appar (godkänd automatisk kodgranskning och inget
    granskningsbeslut som väntar). ?include=alla tar fram de gömda också."""
    bmap = await _byggare()
    return {"entries": registry.list_entries(klass, status, q, include, bmap),
            "counts": registry.counts(include, bmap)}


@router.get("/registry.csv")
async def registry_csv(include: str = "kodkanda") -> Response:
    """Exportera registret som CSV (semikolonseparerat, för Excel). Samma filter som
    /registry: bara kodkända appar om inte ?include=alla anges."""
    csv = registry.to_csv(registry.list_entries(include=include, byggare_map=await _byggare()))
    return Response(content=csv, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=ai-register.csv"})


@router.get("/registry/{project_id}")
async def registry_one(project_id: str) -> dict:
    e = registry.get_entry(project_id, (await _byggare()).get(project_id))
    return e if e else {"found": False, "reason": "Projektet saknar project.md."}


class RegistryMeta(BaseModel):
    owner: str | None = None
    status: str | None = None


@router.post("/registry/{project_id}/meta")
async def registry_set_meta(
    project_id: str, body: RegistryMeta,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Sätt namngiven systemägare och/eller status (aktiv/pausad/avvecklad).

    Tidigare var endpointen helt ogrindad: vem som helst som var inloggad kunde
    skriva om ägaren på någon annans app — eller sätta den till avvecklad. Nu krävs
    admin, byggaren eller den som redan står som ägare. Tomt `owner` tar bort den
    utpekade ägaren; då ärvs byggaren igen."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user:
        raise HTTPException(status_code=403, detail="Inte inloggad.")
    bmap = await _byggare()
    byggare = bmap.get(project_id)
    if not is_admin(user):
        nuvarande = (registry.get_entry(project_id, byggare) or {}).get("agare") or ""
        tillatna = {(byggare or "").strip().lower(), nuvarande.strip().lower()} - {""}
        if user.strip().lower() not in tillatna:
            raise HTTPException(
                status_code=403,
                detail="Bara appens ägare eller en administratör kan ändra systemägare.")
    try:
        rec = registry.set_meta(project_id, body.owner, body.status)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "meta": rec, "entry": registry.get_entry(project_id, byggare)}


@router.get("/register", response_class=HTMLResponse)
async def register_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Admin-vy för AI-registret. Endast admins."""
    if not is_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(REGISTER_HTML, "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


# --- AI-kostnad (admin) — total LLM-kostnad + budgetläge --------------------
@router.get("/kostnad", response_class=HTMLResponse)
async def kostnad_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Admin-sida: samlad AI-kostnad + budgettak. Endast admins."""
    if not is_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(KOSTNAD_HTML, "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.get("/kostnad/data")
async def kostnad_data(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Kostnads-/budgetdata (hämtas internt från felfixarens /llm-status). Endast admins."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Endast administratörer.")
    return await fetch_cost(user)


# ---- Dataklassens trafikljus per app (beställarbeslut 2026-09-09) ------------

@router.get("/klassning/{project_id}")
async def klassning(
    project_id: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Vilken dataklass har appen — och VARFÖR? Grön/gul/röd + motivering.

    Används av "Mina appar" i forma-ui när användaren fäller ut "Varför?", och av
    registersidan. Reglerna för klassningen bor här i policy; app-sandbox läser bara
    vilken klass som står i project.md. Att lägga motiveringen här och inte där är
    poängen: annars hade nyckelordslistan funnits på två ställen och kunnat gå isär.

    Öppen för alla inloggade. Svaret säger vad appen hanterar för slags uppgifter —
    samma sak som redan står i appens project.md, som ägaren kan öppna.
    """
    post = registry.get_entry(project_id)
    if post is None:
        raise HTTPException(status_code=404, detail="Appen finns inte i registret.")
    return klassfarg.bedom(post.get("risknivå"), post.get("syfte"))
