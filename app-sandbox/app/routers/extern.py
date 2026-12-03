"""`./extern` — läsande proxy mot admin-godkända externa API:er (steg 4–5, 2026-11-20).

  GET /app/{id}/extern                          källorna appen kan använda (id, sökvägsmönster …)
  GET /app/{id}/extern/{källa}/{sökväg}?…        hämta (bara GET, bara JSON)
  GET /apps/_extern                             admin: källor, katalogfel, anrop/fel per dygn

Kedjan för en hämtning: flaggan → appen finns → besökaren har åtkomst → appen är klassad
öppen (beslut 2026-11-20: alla öppna appar, ingen godkännanderunda per app; appar
i säker miljö får 404) → källan finns och är aktiv → sökväg och parametrar matchar
katalogen → inga personuppgifter (snabbstopp + Presidio, fail-closed) → anropsgräns per
app och källa → cache → hämtning. Se `app/extern.py`.

Loggning: app, källa, sökväg utan frågedel, status och tid. Aldrig besökarens e-post,
aldrig frågeparametrar, aldrig nycklar.
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from .. import extern, obslog, pii, ratelimit
from .._common import _dataklass, _norm_email, _require_admin_user, reg
from ..config import settings
from .runtime import _caller_email, _require_access

router = APIRouter()


def _ar_oppen(project_id: str) -> bool:
    return _dataklass(project_id) in ("öppen", "oppen")


async def _grind(project_id: str, request: Request) -> None:
    if not extern.pa() or not reg.get(project_id):
        raise HTTPException(status_code=404, detail="Finns inte.")
    await _require_access(project_id, await _caller_email(request))
    if not _ar_oppen(project_id):
        # Samma princip som CSP:n: bara öppna appar når något utanför plattformen.
        raise HTTPException(status_code=404,
                            detail="Externa källor finns bara för appar klassade öppen.")


@router.get("/apps/_extern")
async def admin_lista(x_admin_key: str | None = Header(default=None),
                      x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Admin: katalogen, katalogfel och anrop per dygn. Står före `/apps/{project_id}`.
    Att ändra en källa görs i repot (config/externa_kallor.yaml), inte här: det är en
    säkerhetsgräns och ska granskas som kod."""
    if not _norm_email(x_auth_request_email):
        raise HTTPException(status_code=403, detail="Kräver inloggad admin.")
    await _require_admin_user(x_admin_key, x_auth_request_email)
    kallor, fel = extern.katalog()
    return {"pa": extern.pa(), "katalogfel": fel,
            "kallor": [{**k.publik(), "aktiv": k.aktiv, "agare": k.agare,
                        "per_app_per_min": k.per_app_per_min, "max_kb": k.max_kb,
                        "har_nyckel": bool(k.hemlighet)} for k in kallor.values()],
            "statistik": extern.statistik()}


@router.get("/app/{project_id}/extern")
async def lista(project_id: str, request: Request) -> dict:
    await _grind(project_id, request)
    return {"kallor": [k.publik() for k in extern.aktiva()]}


@router.get("/app/{project_id}/extern/{kalla}/{sokvag:path}")
async def hamta(project_id: str, kalla: str, sokvag: str, request: Request) -> Response:
    await _grind(project_id, request)
    k = next((x for x in extern.aktiva() if x.id == kalla), None)
    if not k:
        raise HTTPException(status_code=404, detail=f"Källan {kalla!r} finns inte.")
    params = dict(request.query_params)
    start = time.monotonic()
    try:
        vag = extern.kontrollera(k, sokvag, params)
        traff = extern.ur_cache(k, vag, params)
        if traff:
            extern.rakna(k.id, "cache")
            return Response(traff[1], media_type="application/json",
                            headers={"Cache-Control": "no-store", "X-Forma-Cache": "1"})
        if not ratelimit.check(f"extern:{k.id}", project_id, k.per_app_per_min):
            raise extern.Stopp(429, f"För många anrop till {k.id}. Vänta en minut.")
        fynd = await pii.upptack_entiteter(extern.granska_text(vag, params),
                                           settings.presidio_analyzer_url)
        if fynd is None:
            raise extern.Stopp(503, "Kontrollen av personuppgifter svarar inte. Försök igen om en stund.")
        if fynd:
            raise extern.Stopp(403, "Anropet innehåller personuppgifter och skickas inte ut.")
        status, data = await extern.hamta(k, vag, params)
    except extern.Stopp as s:
        extern.rakna(k.id, "stoppade" if s.status in (403, 429) else "fel")
        obslog.log_event("extern", level="warn" if s.status < 500 else "error", app_id=project_id,
                         message=f"{k.id} {sokvag.split('?')[0][:120]} -> {s.status}")
        return JSONResponse({"detail": s.meddelande}, status_code=s.status)
    extern.rakna(k.id, "anrop")
    obslog.log_event("extern", level="info", app_id=project_id,
                     message=f"{k.id} {vag[:120]} -> {status} {int((time.monotonic() - start) * 1000)} ms")
    return Response(data, status_code=status, media_type="application/json",
                    headers={"Cache-Control": "no-store"})
