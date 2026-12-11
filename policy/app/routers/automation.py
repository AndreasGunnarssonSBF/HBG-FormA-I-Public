"""Upptäck flödes-prompter och ta emot beställningar av n8n-flöden.

`/automation/kolla` anropas av gränssnittet MEDAN användaren skriver — den är därför
avsiktligt billig (ren strängmatchning, inget modellanrop) och kräver ingen behörighet
utöver SSO. Den svarar bara på frågan "beskriver den här texten ett flöde?".
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Header, HTTPException
from pydantic import BaseModel

from .. import automation, flodesbygge, n8nnycklar
from .._common import _current_user
from ..admins import is_admin

# Identiteten: BARA SSO-headern, via _current_user (F-SAK-02). Fram till 2026-12-11 läste
# routrarna här `x_auth_request_email or cf_access_authenticated_user_email` – Cf-Access-
# headern kan bara komma från klienten sedan Cloudflare Access kopplades bort, och den
# avgjorde både admin-grinden och vems n8n-nyckel som sparas.

router = APIRouter()


class KollaReq(BaseModel):
    text: str = ""


@router.post("/automation/kolla")
async def kolla(body: KollaReq) -> dict:
    """Beskriver texten något som n8n gör bättre än en app? Blockerar aldrig."""
    return automation.upptack(body.text)


class BegaranReq(BaseModel):
    prompt: str
    app_id: str | None = None


@router.post("/automation/begar")
async def begar(
    body: BegaranReq,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> dict:
    """Användaren ber om ett n8n-flöde i stället för en app."""
    av = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not (body.prompt or "").strip():
        raise HTTPException(status_code=422, detail="Tom beskrivning.")
    return {"begaran": automation.registrera(body.prompt, av, body.app_id)}


@router.get("/automation/begaranden")
async def lista(
    status: str | None = None,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> dict:
    """Kön av önskade flöden — för den som bygger dem."""
    av = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(av):
        raise HTTPException(status_code=403, detail="Kräver admin-behörighet.")
    return {"begaranden": automation.begaranden(status)}


@router.post("/automation/begaranden/{begaran_id}/status")
async def status(
    begaran_id: str,
    ny_status: str = Body(embed=True, default="pabörjad"),
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> dict:
    av = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(av):
        raise HTTPException(status_code=403, detail="Kräver admin-behörighet.")
    rad = automation.satt_status(begaran_id, ny_status)
    if not rad:
        raise HTTPException(status_code=404, detail="Begäran finns inte.")
    return {"begaran": rad}


class NyckelReq(BaseModel):
    nyckel: str


@router.get("/automation/n8n-nyckel")
async def nyckel_status(
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> dict:
    """Har JAG lagt in en egen n8n-nyckel? Svarar aldrig med själva nyckeln."""
    av = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(av):
        raise HTTPException(status_code=403, detail="Kräver admin-behörighet.")
    return n8nnycklar.status(av)


@router.post("/automation/n8n-nyckel")
async def nyckel_satt(
    body: NyckelReq,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> dict:
    """Spara MIN egen n8n-nyckel.

    Identiteten kommer från SSO, aldrig från anropets kropp — ingen kan lägga in en
    nyckel åt någon annan, och ingen kan läsa någon annans.
    """
    av = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(av):
        raise HTTPException(status_code=403, detail="Kräver admin-behörighet.")
    try:
        return n8nnycklar.satt(av, body.nyckel)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.delete("/automation/n8n-nyckel")
async def nyckel_ta_bort(
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> dict:
    """Ta bort min nyckel. Därefter används plattformens som förut."""
    av = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(av):
        raise HTTPException(status_code=403, detail="Kräver admin-behörighet.")
    return {"borttagen": n8nnycklar.ta_bort(av), "finns": False}


class ByggReq(BaseModel):
    prompt: str
    begaran_id: str | None = None      # bygger vi ur kön? märk den då som påbörjad


@router.post("/automation/bygg")
async def bygg(
    body: ByggReq,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> dict:
    """Beskrivning → n8n-flöde. Flödet landar ALLTID avaktiverat i n8n.

    Admin-krav, inte av behörighetsskäl utan av ansvarsskäl: den som bygger ett flöde
    ska vara den som kan läsa igenom det och slå på det. n8n når internet och kan
    skicka e-post — se flodesbygge-modulens topp.
    """
    av = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(av):
        raise HTTPException(status_code=403, detail="Kräver admin-behörighet.")
    if not (body.prompt or "").strip():
        raise HTTPException(status_code=422, detail="Tom beskrivning.")
    try:
        resultat = flodesbygge.bygg(body.prompt, av)
    except flodesbygge.Flodesfel as e:
        # Förväntat fel (tomt modellsvar, saknad nyckel, n8n sa nej) → tala om VAD
        # som hände. En 500 med stacktrace hjälper ingen som står och väntar.
        raise HTTPException(status_code=502, detail=str(e)) from e
    if resultat.get("importerat") and body.begaran_id:
        automation.satt_status(body.begaran_id, "pabörjad")
    return resultat
