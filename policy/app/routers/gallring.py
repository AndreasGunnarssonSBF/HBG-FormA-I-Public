"""Gallrings-endpoints: DS-Admin-sidan (/gallring) och besluten bakom den.

Sidan sätter frister och slår på gallringen. Den RADERAR inte — torrkörningen
här visar bara vad som skulle gallras. Verkställigheten ligger i nattkörningen
på värden (scripts/gallring.sh), så att ingen radering kan utlösas av en
webbförfrågan. Alla endpoints kräver DS-Admin."""
from __future__ import annotations

from fastapi import APIRouter, Header
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from .. import gallring
from .._common import _FORBIDDEN_HTML, _current_user, _require_data_admin
from ..dataadmins import is_data_admin
from ..gallring_admin import GALLRING_HTML

router = APIRouter()


class GallringConfigBody(BaseModel):
    aktiverad: bool | None = None
    frister: dict[str, int | None] | None = None
    arkivbeslut: dict[str, str] | None = None


@router.get("/gallring", response_class=HTMLResponse)
async def gallring_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    if not is_data_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(GALLRING_HTML, "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.get("/gallring/status")
async def gallring_status(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return gallring.status()


@router.put("/gallring/config")
async def gallring_config_put(
    body: GallringConfigBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    data: dict = {}
    for k in ("aktiverad", "frister", "arkivbeslut"):
        v = getattr(body, k)
        if v is not None:
            data[k] = v
    return gallring.save_override(
        data, _current_user(cf_access_authenticated_user_email, x_auth_request_email))


@router.delete("/gallring/config")
async def gallring_config_reset(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return gallring.clear_override()


@router.post("/gallring/torrkor")
async def gallring_torrkor(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Visa vad som SKULLE gallras med nuvarande frister. Raderar aldrig något."""
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return gallring.inventera()
