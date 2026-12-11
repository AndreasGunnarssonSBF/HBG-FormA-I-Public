"""Supportportalens API på support.formai.example (2026-11-20).

  GET  /support-api/gate     Traefik forwardauth framför hela portalen: 204 för admins, annars 403
  GET  /support-api/status   finns chattboten? (portalen döljer panelen om det här inte svarar)
  POST /support-api/fraga    { fraga, historik } → SSE: kallor, delta …, klar
  POST /support-api/klassning { text, oppet_lage, lage } → samma svar som /classification/forhandsvisning
  POST /support-api/laga     { beskrivning, typ, for_email } → lämnar ärendet till felfixaren, ger id
  GET  /support-api/laga/{id} → felfixarens status för ärendet (steg, utfall, sammanfattning, PR)

Bara admins i FormA(I) — supportteknikerna får admin-rollen första dagen. Portalen visar
driftdetaljer (adresser, kommandon, arkitektur) som inte ska vara öppna för alla anställda.
"""
from __future__ import annotations

import os
import re

import httpx
from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel

from .. import supportassistent
from .._common import _user_email
from ..admins import is_admin
from .pages import _SSE_HEADERS, _sse

router = APIRouter()

_NEJ_HTML = """<!doctype html><html lang="sv"><meta charset="utf-8"><title>Supportportalen</title>
<body style="font-family:system-ui;max-width:640px;margin:4rem auto;padding:0 1rem">
<h1>Supportportalen är bara för FormA(I):s support</h1>
<p>Du är inloggad, men har inte admin-rollen i FormA(I). Supportteknikerna får den av
plattformsansvarig första dagen.</p><p><a href="https://forma.formai.example/">Till FormA(I)</a></p></body></html>"""


def _vem(cf: str | None, xa: str | None) -> str:
    return (_user_email(cf, xa) or "").strip().lower()


@router.get("/support-api/gate")
def gate(cf_access_authenticated_user_email: str | None = Header(default=None),
         x_auth_request_email: str | None = Header(default=None)) -> Response:
    if is_admin(_vem(cf_access_authenticated_user_email, x_auth_request_email)):
        return Response(status_code=204)
    return HTMLResponse(_NEJ_HTML, status_code=403)


@router.get("/support-api/status")
def status(cf_access_authenticated_user_email: str | None = Header(default=None),
           x_auth_request_email: str | None = Header(default=None)) -> dict:
    if not is_admin(_vem(cf_access_authenticated_user_email, x_auth_request_email)):
        raise HTTPException(status_code=403, detail="Bara för FormA(I):s support (admin).")
    return {"ok": True, "modell": "Claude (formai-frontier), personuppgifter maskas", "avsnitt": len(supportassistent.index())}


class Fraga(BaseModel):
    fraga: str = ""
    historik: list = []


@router.post("/support-api/fraga")
def fraga(body: Fraga, cf_access_authenticated_user_email: str | None = Header(default=None),
          x_auth_request_email: str | None = Header(default=None)) -> StreamingResponse:
    if not is_admin(_vem(cf_access_authenticated_user_email, x_auth_request_email)):
        raise HTTPException(status_code=403, detail="Bara för FormA(I):s support (admin).")

    def events():
        try:
            yield from supportassistent.stream(body.fraga, body.historik)
        except Exception as e:  # noqa: BLE001
            yield {"type": "fel", "text": f"Assistenten kunde inte svara just nu ({type(e).__name__}). "
                                          "Sökningen under Felsök fungerar alltid."}

    return StreamingResponse(_sse(events()), media_type="text/event-stream", headers=_SSE_HEADERS)


# --- Säkerhetsmodellen, interaktiv (2026-11-21) -----------------------------
# Portalens förklaring "Säkerhetsmodellen" låter supporten skriva en appbeskrivning och se
# vilken klass, vilket skäl och vilken modell den får. Den anropar den RIKTIGA förhands-
# visningen (samma funktion som promptrutan i FormA(I) använder), aldrig en egen kopia av
# reglerna — en förklaring som kan gå isär med verkligheten vore värre än ingen.
# Biverkningsfri (ingen röd linje-loggrad, ingen granskningspost), bara för admins, och
# texten kapas så att någon inte kan skicka in ett helt dokument.

MAX_KLASSNINGSTEXT = 4000


class Klassning(BaseModel):
    text: str = ""
    oppet_lage: bool = False
    lage: str = "bygg"


@router.get("/support-api/halsa")
def halsa_lage(cf_access_authenticated_user_email: str | None = Header(default=None),
               x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Driftläget: vaktens senaste ögonblicksbild. Kör inga kontroller själv — hur många
    som än tittar (portalen, väggskärmen) blir belastningen densamma."""
    if not is_admin(_vem(cf_access_authenticated_user_email, x_auth_request_email)):
        raise HTTPException(status_code=403, detail="Bara för FormA(I):s support (admin).")
    from .. import halsa
    return halsa.ogonblick()


@router.post("/support-api/klassning")
async def klassning(body: Klassning, cf_access_authenticated_user_email: str | None = Header(default=None),
                    x_auth_request_email: str | None = Header(default=None)) -> dict:
    if not is_admin(_vem(cf_access_authenticated_user_email, x_auth_request_email)):
        raise HTTPException(status_code=403, detail="Bara för FormA(I):s support (admin).")
    from .classification import ForhandsReq, classification_forhandsvisning
    lage = body.lage if body.lage in ("bygg", "chatt", "bild") else "bygg"
    svar = await classification_forhandsvisning(ForhandsReq(
        text=(body.text or "")[:MAX_KLASSNINGSTEXT], oppet_lage=bool(body.oppet_lage), lage=lage))
    return {**svar, "lage": lage, "oppet_lage": bool(body.oppet_lage),
            "kapad": len(body.text or "") > MAX_KLASSNINGSTEXT}


# --- Laga direkt från chatten (2026-11-30) ----------------------------------
# Beslut: "chatboten ska kunna göra förändringar direkt så att man inte behöver gå via
# fix.formai.example". Chatten lämnar ärendet till SAMMA motor som fix.formai.example (agent-fixer):
# kodagenten i en egen worktree, test-grinden, spärrarna och auto-deployen bara vid
# BUGG_FIXAD med gröna grindar. Ingen ny väg in i drift — bara en ny ingång för admins.
# Teknikern trycker själv på knappen; modellen skickar aldrig något på eget initiativ.
# Ärendet står på teknikerns namn (admins identitet går vidare i X-Auth-Request-Email,
# internt på formai-net) och syns därför också på fix.formai.example.

FIXER_URL = os.environ.get("FIXER_URL", "http://agent-fixer:8080").rstrip("/")
MAX_LAGA = 20000
_EPOST = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_RID = re.compile(r"^[0-9a-f]{12}$")
_FALT = ("id", "status", "stage", "result", "verdict", "summary", "pr_url", "typ", "created_at",
         "updated_at", "stages")


class Laga(BaseModel):
    beskrivning: str = ""
    typ: str = "fel"
    for_email: str = ""


def _admin(cf: str | None, xa: str | None) -> str:
    vem = _vem(cf, xa)
    if not is_admin(vem):
        raise HTTPException(status_code=403, detail="Bara för FormA(I):s support (admin).")
    return vem


@router.post("/support-api/laga")
def laga(body: Laga, cf_access_authenticated_user_email: str | None = Header(default=None),
         x_auth_request_email: str | None = Header(default=None)) -> dict:
    vem = _admin(cf_access_authenticated_user_email, x_auth_request_email)
    text = (body.beskrivning or "").strip()
    if len(text) < 10:
        raise HTTPException(status_code=422, detail="Beskriv vad som ska lagas (minst en mening).")
    typ = body.typ if body.typ in ("fel", "saknas") else "fel"
    for_email = (body.for_email or "").strip().lower()
    if for_email and not _EPOST.match(for_email):
        raise HTTPException(status_code=422, detail="\"Gäller användare\" ska vara en e-postadress.")
    text = "[Från supportassistenten på support.formai.example]\n\n" + text[:MAX_LAGA]
    try:
        r = httpx.post(f"{FIXER_URL}/report", data={"description": text, "typ": typ, "for_email": for_email},
                       headers={"X-Auth-Request-Email": vem}, timeout=20)
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Felfixaren svarar inte ({type(e).__name__}).") from e
    if r.status_code != 200:
        raise HTTPException(status_code=502, detail=f"Felfixaren tog inte emot ärendet ({r.status_code}).")
    d = r.json()
    return {"id": d.get("id"), "status": d.get("status"), "stage": d.get("stage")}


@router.get("/support-api/laga/{rid}")
def laga_status(rid: str, cf_access_authenticated_user_email: str | None = Header(default=None),
                x_auth_request_email: str | None = Header(default=None)) -> dict:
    vem = _admin(cf_access_authenticated_user_email, x_auth_request_email)
    if not _RID.match(rid):
        raise HTTPException(status_code=404, detail="Ärendet finns inte.")
    try:
        # Felfixaren visar ett ärende bara för anmälaren, "Gäller användare" och admins
        # (2026-12-11) — teknikerns identitet följer med, som vid POST.
        r = httpx.get(f"{FIXER_URL}/report/{rid}", headers={"X-Auth-Request-Email": vem}, timeout=10)
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Felfixaren svarar inte ({type(e).__name__}).") from e
    if r.status_code != 200:
        raise HTTPException(status_code=404 if r.status_code == 404 else 502, detail="Ärendet finns inte.")
    d = r.json()
    svar = {k: d.get(k) for k in _FALT}
    svar["logg"] = [rad for rad in (d.get("log") or "").splitlines() if rad.strip()][-8:]
    return svar
