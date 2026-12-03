"""Appöversikt + delning (F-40/F-43): mina appar, project.md-nedladdning, delning."""
from __future__ import annotations

import re

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from .. import apps_overview, project_md, registry
from ..apps_overview import APPAR_HTML
from ..admins import is_admin
from .._common import _FORBIDDEN_HTML, _current_user

router = APIRouter()


class ShareReq(BaseModel):
    email: str


@router.get("/appar", response_class=HTMLResponse)
async def appar_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Sida: alla mina appar med Grön/Gul/Röd-status, project.md-länk och delning.
    Öppen för alla inloggade (innehållet filtreras per användare i /appar/data)."""
    if not _current_user(cf_access_authenticated_user_email, x_auth_request_email):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(APPAR_HTML, "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.get("/appar/data")
async def appar_data(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user:
        raise HTTPException(status_code=403, detail="Inte inloggad.")
    admin = is_admin(user)
    apps = await apps_overview.list_overview(user, admin)
    return {"apps": apps, "is_admin": admin, "user": user}


@router.get("/appar/{project_id}/project.md")
async def appar_project_md(
    project_id: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Hämta appens project.md. Filnamnet sätts till <appnamn>-project.md så att
    man ser vilken app filen tillhör (#3)."""
    if not _current_user(cf_access_authenticated_user_email, x_auth_request_email):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    content = project_md.read_project_md(project_id)
    if content is None:
        project_md.ensure_project_md(project_id)
        content = project_md.read_project_md(project_id) or "# (tom)\n"
    entry = registry.get_entry(project_id) or {}
    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "-", (entry.get("titel") or project_id)).strip("-") or project_id
    fname = f"{safe_title}-project.md"
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{fname}"'},
    )


# ---- F-45: publicera öppet (ägaren begär, admin godkänner) ------------------


class PublishBeslut(BaseModel):
    approve: bool
    bekrafta_oppen: bool = False   # admin intygar att appen bara har öppna uppgifter


async def _agare_eller_admin(project_id: str, user: str) -> bool:
    """Ägare eller admin? Se `apps_overview.is_owner_or_admin` för varför kollen
    måste ligga här i policy och inte får förlitas på app-sandbox."""
    return await apps_overview.is_owner_or_admin(project_id, user, is_admin(user))


class AtkomstBegaran(BaseModel):
    niva: str = "publik"     # 'organisationen' | 'publik'
    manader: int = 12        # 3 | 6 | 12


class AtkomstSankning(BaseModel):
    niva: str                # 'organisationen' | 'intern'


@router.post("/appar/{project_id}/publish")
async def appar_publish_request(
    project_id: str,
    body: AtkomstBegaran | None = None,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Ägaren begär en högre åtkomstnivå (hela organisationen / publik) för en period.
    Ändrar inget i sig — en admin godkänner."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user:
        raise HTTPException(status_code=403, detail="Inte inloggad.")
    if not await _agare_eller_admin(project_id, user):
        raise HTTPException(status_code=403, detail="Endast appens ägare kan begära publicering.")
    body = body or AtkomstBegaran()
    return await apps_overview.request_publish(project_id, user, is_admin(user), body.niva, body.manader)


@router.post("/appar/{project_id}/atkomst/sank")
async def appar_sank_atkomst(
    project_id: str,
    body: AtkomstSankning,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Sänk åtkomsten direkt — ägaren eller admin. Att stänga ska aldrig behöva vänta."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user:
        raise HTTPException(status_code=403, detail="Inte inloggad.")
    if not await _agare_eller_admin(project_id, user):
        raise HTTPException(status_code=403, detail="Endast appens ägare eller admin kan ändra åtkomsten.")
    return await apps_overview.sank_atkomst(project_id, body.niva, user)


@router.post("/appar/{project_id}/publish/decide")
async def appar_publish_decide(
    project_id: str,
    body: PublishBeslut,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Admin godkänner eller avslår. Avslag återkallar även en redan publik app."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user or not is_admin(user):
        raise HTTPException(status_code=403, detail="Kräver admin-behörighet.")
    return await apps_overview.decide_publish(project_id, body.approve, user, body.bekrafta_oppen)


@router.get("/publiceringar")
async def publiceringar(
    status: str | None = "pending",
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Admin: väntande publiceringsbegäranden."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user or not is_admin(user):
        raise HTTPException(status_code=403, detail="Kräver admin-behörighet.")
    return {"requests": await apps_overview.list_publish_requests(status)}


@router.get("/appar/{project_id}/shares")
async def appar_shares(
    project_id: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lista en apps delningar. Ägare eller admin — listan avslöjar vilka personer
    en app är delad med, och det är inte allas ensak."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user:
        raise HTTPException(status_code=403, detail="Inte inloggad.")
    if not await _agare_eller_admin(project_id, user):
        raise HTTPException(status_code=403, detail="Endast appens ägare eller admin.")
    return {"shares": await apps_overview.list_shares(project_id)}


@router.post("/appar/{project_id}/share")
async def appar_share_add(
    project_id: str,
    body: ShareReq,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user:
        raise HTTPException(status_code=403, detail="Inte inloggad.")
    if not await _agare_eller_admin(project_id, user):
        raise HTTPException(status_code=403, detail="Endast appens ägare kan dela appen.")
    return await apps_overview.add_share(project_id, body.email, user, is_admin(user))


@router.delete("/appar/{project_id}/share")
async def appar_share_remove(
    project_id: str,
    email: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user:
        raise HTTPException(status_code=403, detail="Inte inloggad.")
    if not await _agare_eller_admin(project_id, user):
        raise HTTPException(status_code=403, detail="Endast appens ägare kan återkalla en delning.")
    return await apps_overview.revoke_share(project_id, email, user)


@router.delete("/appar/{project_id}")
async def appar_delete(
    project_id: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Radera en app helt (register + filer på servern). Endast admin eller ägare."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not user:
        raise HTTPException(status_code=403, detail="Inte inloggad.")
    return await apps_overview.delete_app(project_id, user, is_admin(user))
