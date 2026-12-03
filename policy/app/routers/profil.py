"""/profil — kommunprofilen för gränssnittet (paketeringen fas 1b, 2026-12-03).

Öppen läsning: namn, ort och logotyp är inget hemligt, och utbildningssidorna (före
grinden) behöver dem också. Logiken och formatet beskrivs i `app/profil.py`.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from .. import profil

router = APIRouter()

# Logotypen är kommunens egen fil från driftens config/. En SVG som öppnas direkt får
# ändå inte köra skript i vårt ursprung – därav den egna, stängda CSP:n.
_LOGO_HUVUDEN = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "public, max-age=300",
}


@router.get("/profil")
def hamta_profil() -> dict:
    return profil.som_json()


@router.get("/profil/palett.css")
def palett_css() -> Response:
    # Tom fil (inte 404) när profilen saknar palett: index.html länkar alltid till den.
    return Response(profil.palett_css_gui(), media_type="text/css",
                    headers={"Cache-Control": "public, max-age=300",
                             "X-Content-Type-Options": "nosniff"})


@router.get("/profil/{fil}")
def logotyp(fil: str) -> FileResponse:
    logo = profil.logotyp()
    if not logo or fil != logo[0].replace("\\", "/").rsplit("/", 1)[-1]:
        raise HTTPException(status_code=404)
    return FileResponse(logo[0], media_type=logo[1], headers=_LOGO_HUVUDEN)
