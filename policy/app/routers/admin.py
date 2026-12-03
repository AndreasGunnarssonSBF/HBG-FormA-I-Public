"""Admin: identitet/flagga, granskningsgränssnitt, hantera admins, funktionsväxlar."""
from __future__ import annotations

from fastapi import APIRouter, Header
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from .. import funktioner, funktionsgrupper
from ..admin import ADMIN_HTML
from ..admins import ADMINS_HTML, add_admin, is_admin, list_admins, remove_admin
from ..lyssnagrupp import (
    LYSSNAGRUPP_HTML,
    lagg_till,
    lista,
    ta_bort,
)
from .._common import _FORBIDDEN_HTML, _current_user, _require_admin, _user_email

router = APIRouter()


class AdminBody(BaseModel):
    email: str


class FunktionBody(BaseModel):
    id: str
    pa: bool


class GruppOppenBody(BaseModel):
    oppen: bool


@router.get("/admin/status")
async def admin_status(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Identitet + admin-flagga. Öppen för alla inloggade (bolt använder den för att
    avgöra om Admin-länken ska visas)."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    return {"user": user, "is_admin": is_admin(user)}


@router.get("/admin", response_class=HTMLResponse)
async def admin_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Internt admin-gränssnitt: granska/godkänn/rata auto-klassningsflaggor. Endast admins."""
    if not is_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(ADMIN_HTML, "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.get("/admin/users", response_class=HTMLResponse)
async def admin_users_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Hantera admins (lägg till/ta bort). Endast admins."""
    if not is_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(ADMINS_HTML, "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.get("/admin/funktioner", response_class=HTMLResponse)
async def admin_funktioner_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Slå av/på enskilda funktioner i bannern. Endast admins."""
    if not is_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(funktioner.FUNKTIONER_HTML, "",
                                     _current_user(cf_access_authenticated_user_email,
                                                   x_auth_request_email)))


@router.get("/funktioner")
async def funktioner_list(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Vad DEN HÄR användaren ska se i menyn. ÖPPEN för alla inloggade — både
    forma-ui:s banner och de server-renderade sidorna filtrerar på svaret, och
    listan innehåller inget känsligare än det man ändå ser i menyn.

    Två saker slås ihop här:
      * de globala av/på-flaggorna (POST /admin/funktioner, endast admins), och
      * funktionsgrupperna: verktygen utöver grunden visas bara för gruppens
        medlemmar och admins (beställarbeslut 2026-11-02).

    Att filtrera här och inte i varje meny gör att BÅDA menyerna — forma-ui:s
    banner och policyns `_nav_html()` — följer med utan att någon behöver komma
    ihåg det. Grinden sitter ändå i endpointen: det här är kosmetik."""
    epost = _user_email(cf_access_authenticated_user_email, x_auth_request_email)
    # Samma form som annars (katalogen i visningsordning) — bara `pa` skruvas ner,
    # så både forma-ui:s klient och admin-sidan kan läsa svaret oförändrat.
    return {"funktioner": [
        {**f, "pa": False} if f["pa"] and not funktionsgrupper.har_tillgang(f["id"], epost) else f
        for f in funktioner.alla()
    ]}


@router.post("/admin/funktioner")
async def funktioner_satt(
    body: FunktionBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Slå av eller på en funktion. Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return funktioner.satt(body.id, body.pa)


@router.get("/admin/grupper", response_class=HTMLResponse)
async def admin_grupper_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Hantera vilka som ser verktygen utöver grunden. Endast admins."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(user):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(funktionsgrupper.GRUPPER_HTML, "", user))


@router.get("/admin/grupper/data")
async def admin_grupper_data(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Grupperna med medlemmar. Endast admins — det är en lista över namngivna personer."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"grupper": funktionsgrupper.alla_grupper()}


@router.post("/admin/grupper/{gid}/medlemmar")
async def admin_grupper_lagg_till(
    gid: str,
    body: AdminBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lägg till någon i en funktionsgrupp. Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    added_by = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    return funktionsgrupper.lagg_till(gid, body.email, added_by=added_by)


@router.delete("/admin/grupper/{gid}/medlemmar/{email}")
async def admin_grupper_ta_bort(
    gid: str,
    email: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Ta bort någon ur en funktionsgrupp. Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return funktionsgrupper.ta_bort(gid, email)


@router.post("/admin/grupper/{gid}/oppen")
async def admin_grupper_oppen(
    gid: str,
    body: GruppOppenBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Öppna en grupp för alla inloggade, eller stäng den igen. Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return funktionsgrupper.satt_oppen(gid, body.oppen)


@router.get("/admins")
async def admins_list(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lista admins (permanenta + tillagda). Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"admins": list_admins()}


@router.post("/admins")
async def admins_add(
    body: AdminBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lägg till en admin. Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    added_by = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    return add_admin(body.email, added_by=added_by)


@router.delete("/admins/{email}")
async def admins_remove(
    email: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Ta bort en admin (ej permanenta). Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return remove_admin(email)


@router.get("/admin/lyssnagrupp", response_class=HTMLResponse)
async def admin_lyssnagrupp_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Hantera vilka som får skicka in mötesboten. Endast admins."""
    if not is_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(LYSSNAGRUPP_HTML, "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.get("/lyssnagrupp")
async def lyssnagrupp_list(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lista Lyssna-gruppen. Endast admins — till skillnad från /funktioner är det
    här en lista över namngivna personer, inte över vilka menyval som finns."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"medlemmar": lista()}


@router.post("/lyssnagrupp")
async def lyssnagrupp_add(
    body: AdminBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lägg till någon i Lyssna-gruppen. Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    added_by = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    return lagg_till(body.email, added_by=added_by)


@router.delete("/lyssnagrupp/{email}")
async def lyssnagrupp_remove(
    email: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Ta bort någon ur Lyssna-gruppen. Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return ta_bort(email)
