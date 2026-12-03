"""Serverfunktioner per app, fas 1 (2026-11-22). Se app/serverfn.py.

  GET|POST /app/{id}/fn/{namn}          appen kör sin funktion (server/<namn>.js)
  *        /_fn/{api}/{väg}             funktionens anrop tillbaka in i plattformen, via
                                        fn-gateway, med körningens nyckel
  GET      /apps/_fn/korningar          körningsloggen för Driftläget (admin-nyckel)

Registreras FÖRE manage (som har /apps/{id}) och före runtime-routerns catch-all.
Utkastets anrop (/app/<id>/_utkast/fn/…) skrivs om av UtkastOmskrivning i main.py, som
märker scope med `forma_utkast` så att utkastets kod körs – men bara för ägaren och admins.
"""
from __future__ import annotations

import json
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Header, Request, Response
from fastapi.responses import JSONResponse

from .. import policy_client, ratelimit, serverfn
from .._common import _dataklass, _norm_email, _require_admin_user, reg, settings
from .runtime import _caller_email, _require_access

router = APIRouter()

_METODER = ["GET", "POST"]


def _fel(status: int, detalj: str) -> JSONResponse:
    return JSONResponse({"detail": detalj}, status_code=status, headers={"Cache-Control": "no-store"})


async def _flaggan_pa_for_agaren(a: dict) -> bool:
    """Funktionen är påslagen för appens ägare (flaggan + funktionsgruppen i policy).

    Det är ägaren, inte besökaren, som avgör: serverkoden är en del av appen, precis som
    resten av koden. Den som får öppna appen får också köra dess funktioner. En app utan
    ägare får inga serverfunktioner."""
    agare = _norm_email(a.get("owner_email"))
    return bool(agare) and await policy_client.har_funktion(serverfn.FLAGGA, agare)


@router.api_route("/app/{project_id}/fn/{namn}", methods=_METODER)
async def kor_funktion(project_id: str, namn: str, request: Request) -> Response:
    a = reg.get(project_id)
    if not a or not serverfn.NAMN_RE.match(namn):
        return _fel(404, "Serverfunktionen finns inte.")
    email = _norm_email(await _caller_email(request))
    if not email:
        return _fel(401, "Logga in med ditt stadskonto för att använda appen.")
    if not await _flaggan_pa_for_agaren(a):
        return _fel(404, "Serverfunktioner är inte påslagna för den här appen.")
    await _require_access(project_id, email)
    if _dataklass(project_id) not in serverfn.TILLATNA_KLASSER:
        return _fel(403, "Serverfunktioner finns bara för appar i klass öppen eller intern.")
    utkast = bool(request.scope.get("forma_utkast"))
    if utkast and email != _norm_email(a.get("owner_email")) and not await policy_client.is_admin(email):
        return _fel(403, "Utkastet visas bara för appens ägare.")
    if not ratelimit.check("fn", f"{email}|{project_id}", settings.fn_rate_per_min):
        return _fel(429, "För många anrop till serverfunktionen. Vänta en stund och försök igen.")
    if not ratelimit.check("fn-app", project_id, settings.fn_app_rate_per_min):
        return _fel(429, "Appen gör för många serveranrop just nu. Vänta en stund och försök igen.")

    body = None
    if request.method == "POST":
        raw = await request.body()
        if len(raw) > settings.fn_max_body:
            return _fel(413, "För mycket data i anropet.")
        if raw.strip():
            try:
                body = json.loads(raw)
            except ValueError:
                return _fel(400, "Skicka JSON till serverfunktionen.")
    req = {
        "method": request.method,
        "query": dict(request.query_params),
        "body": body,
        "user": {"email": email},
    }
    reg.touch(project_id)
    try:
        status, ct, kropp = await serverfn.kor(project_id, namn, email, req, utkast)
    except serverfn.FnFel as e:
        return _fel(e.status, e.detalj)
    return Response(kropp, status_code=status, media_type=ct, headers={"Cache-Control": "no-store"})


# ---- Funktionens väg tillbaka in i plattformen -----------------------------------------
_DISPATCH: httpx.AsyncClient | None = None


def _klient() -> httpx.AsyncClient:
    """Anropen körs i samma process, genom hela appen (middleware och routrar), som om
    appen själv hade anropat. Identiteten sätts som headern från SSO-lagret."""
    global _DISPATCH
    if _DISPATCH is None:
        from ..main import app
        _DISPATCH = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                      base_url="http://app-sandbox", timeout=60)
    return _DISPATCH


@router.api_route("/_fn/{api}", methods=["GET", "POST", "PUT", "DELETE"])
@router.api_route("/_fn/{api}/{vag:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def fn_plattform(api: str, request: Request, vag: str = "",
                       authorization: str | None = Header(default=None)) -> Response:
    nyckel = (authorization or "")[7:] if (authorization or "").startswith("Bearer ") else ""
    k = serverfn.aktiv(nyckel)
    if not k:
        return _fel(401, "Körningen är slut eller okänd.")
    metoder = serverfn.API_METODER.get(api)
    if not metoder or request.method not in metoder:
        return _fel(403, "Den vägen finns inte för serverfunktioner.")
    delar = [d for d in vag.split("/") if d]
    if any(d in (".", "..") for d in delar) or "\\" in vag:
        return _fel(400, "Ogiltig sökväg.")
    if api == "ai" and (len(delar) != 1 or delar[0] not in serverfn.AI_VAGAR):
        return _fel(403, "Serverfunktioner kan använda ai/chat och ai/embed.")
    if api == "me" and delar:
        return _fel(404, "Okänd sökväg under me.")
    k.anrop += 1
    if k.anrop > settings.fn_max_anrop:
        return _fel(429, f"En körning får göra högst {settings.fn_max_anrop} anrop till plattformen.")

    raw = await request.body() if request.method in ("POST", "PUT") else b""
    if len(raw) > settings.fn_max_plattform_body:
        return _fel(413, "För mycket data i anropet.")
    path = f"/app/{quote(k.app, safe='')}/{api}" + ("/" + "/".join(quote(d, safe='') for d in delar) if delar else "")
    headers = {"x-auth-request-email": k.email}
    if raw:
        headers["content-type"] = request.headers.get("content-type") or "application/json"
    r = await _klient().request(request.method, path, params=list(request.query_params.multi_items()),
                                content=raw or None, headers=headers)
    return Response(r.content, status_code=r.status_code,
                    media_type=r.headers.get("content-type") or "application/json")


# ---- Driftläget ----------------------------------------------------------------------
@router.get("/apps/_fn/korningar")
async def fn_korningar(x_admin_key: str | None = Header(default=None),
                       x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Körningarna senaste timmen: app, funktion, tid och status. Aldrig innehåll."""
    await _require_admin_user(x_admin_key, x_auth_request_email)
    return serverfn.statistik()
