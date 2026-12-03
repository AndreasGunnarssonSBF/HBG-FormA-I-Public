"""Behovsregister + matchning (omvärldsbevakning / n8n-flöden)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import match, needs

router = APIRouter()


class NeedReq(BaseModel):
    titel: str
    beskrivning: str = ""
    omrade: str = ""
    agare: str = ""
    nyckelord: list[str] | str | None = None
    status: str = "aktiv"


@router.get("/needs")
async def needs_list(status: str | None = None, q: str | None = None) -> dict:
    """Lista behov/utmaningar organisationen vill lösa (filtrera på status eller fritext)."""
    return {"needs": needs.list_needs(status, q)}


@router.post("/needs")
async def needs_add(body: NeedReq) -> dict:
    """Lägg till ett behov i behovsregistret."""
    try:
        rec = needs.add(body.titel, body.beskrivning, body.omrade, body.agare,
                        body.nyckelord, body.status)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {"ok": True, "need": rec}


@router.get("/needs/{need_id}")
async def needs_get(need_id: str) -> dict:
    n = needs.get(need_id)
    return n if n else {"found": False}


class MatchReq(BaseModel):
    text: str
    sources: list[str] | None = None
    top_k: int = 5
    min_score: float = 0.08


@router.post("/match")
async def match_signal(body: MatchReq) -> dict:
    """Matcha en signal (trend/nyhet/utlysning) mot behov + byggda appar (portfölj).
    Transparent: varje träff motiveras med matchade termer + poäng. Det här är
    endpointen ett n8n-flöde anropar i omvärldsbevaknings-/utlysningsspåret."""
    return match.match(body.text, body.sources, body.top_k, body.min_score)
