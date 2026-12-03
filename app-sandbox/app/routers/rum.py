"""`./rum` för byggda appar: rum där bara inbjudna läser och skriver. Se app/rum.py.

Två lås i rad: först appens vanliga åtkomst (samma som ./data), sedan medlemskapet i
rummet. Den som inte är medlem får 404 — ett rum man inte bjudits in till finns inte —
om man inte går med via `POST …/ga-med` med rätt länkkod (länkläget, 2026-11-17).
Registreras FÖRE runtime-routerns statiska catch-all (main.py)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .. import rum
from .._common import reg
from .runtime import _caller_email, _require_access

router = APIRouter()

_FINNS_INTE = "Rummet finns inte, har gått ut eller så är du inte inbjuden."


async def _vem(project_id: str, request: Request) -> str:
    if not reg.get(project_id):
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    email = await _caller_email(request)
    await _require_access(project_id, email)
    if not email:
        raise HTTPException(status_code=401, detail="Logga in för att använda rum.")
    reg.touch(project_id)
    return email


async def _kropp(request: Request) -> dict:
    try:
        b = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return b if isinstance(b, dict) else {}


def _kor(fn, *a, **k):
    try:
        ut = fn(*a, **k)
    except rum.RumFel as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    if ut is None:
        raise HTTPException(status_code=404, detail=_FINNS_INTE)
    return ut


@router.get("/app/{project_id}/rum")
async def lista_rum(project_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    return {"rum": rum.lista(project_id, email), "jag": email}


@router.post("/app/{project_id}/rum")
async def skapa_rum(project_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    b = await _kropp(request)
    r = _kor(rum.skapa, project_id, email, b.get("namn") or "", b.get("inbjudna"),
             bool(b.get("dolt", True)), lank=b.get("lank") is True)
    return {"rum": r}


@router.post("/app/{project_id}/rum/{rum_id}/ga-med")
async def ga_med(project_id: str, rum_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    b = await _kropp(request)
    return {"rum": _kor(rum.ga_med, project_id, rum_id, email, b.get("kod"))}


@router.get("/app/{project_id}/rum/{rum_id}")
async def hamta_rum(project_id: str, rum_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    return {"rum": _kor(rum.hamta, project_id, rum_id, email)}


@router.put("/app/{project_id}/rum/{rum_id}")
async def andra_rum(project_id: str, rum_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    b = await _kropp(request)
    r = _kor(rum.uppdatera, project_id, rum_id, email,
             namn=b.get("namn"), inbjudna=b.get("inbjudna"), lage=b.get("lage"),
             tillstand=b.get("tillstand"), satt_tillstand="tillstand" in b,
             lank=b["lank"] if isinstance(b.get("lank"), bool) else None,
             ny_lank=b.get("ny_lank") is True)
    return {"rum": r}


@router.delete("/app/{project_id}/rum/{rum_id}")
async def radera_rum(project_id: str, rum_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    return {"raderat": _kor(rum.radera, project_id, rum_id, email)}


@router.get("/app/{project_id}/rum/{rum_id}/poster")
async def lista_poster(project_id: str, rum_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    return _kor(rum.poster, project_id, rum_id, email)


@router.post("/app/{project_id}/rum/{rum_id}/poster")
async def lagg_post(project_id: str, rum_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    b = await _kropp(request)
    return {"post": _kor(rum.lagg_post, project_id, rum_id, email, b.get("data"))}


@router.put("/app/{project_id}/rum/{rum_id}/poster/{post_id}")
async def andra_post(project_id: str, rum_id: str, post_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    b = await _kropp(request)
    return {"post": _kor(rum.andra_post, project_id, rum_id, post_id, email, b.get("data"))}


@router.delete("/app/{project_id}/rum/{rum_id}/poster/{post_id}")
async def radera_post(project_id: str, rum_id: str, post_id: str, request: Request) -> dict:
    email = await _vem(project_id, request)
    return {"raderat": _kor(rum.radera_post, project_id, rum_id, post_id, email)}
