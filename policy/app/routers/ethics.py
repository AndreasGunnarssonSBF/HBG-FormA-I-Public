"""Digital Ethics-endpoints: röda linjer (AI Act art. 5), transparensmärkning
(art. 50), bias/rättvisa och hållbarhet."""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from .. import bias, project_md, redlines, sustainability, transparency
from .._common import _ensure_bias_flag, _ensure_transparency_flag, _user_email

router = APIRouter()


# --- Röda linjer (Digital Ethics: AI Act art. 5 + organisationens röda linjer) -------


class RedlineReq(BaseModel):
    description: str
    project_id: str | None = None


@router.post("/redlines/check")
async def redlines_check(body: RedlineReq) -> dict:
    """Kontrollera en app-beskrivning mot röda linjer (förbjudna användningar).
    Anropa tidigt i designfasen. Träffar loggas för audit/monitorering."""
    rl = redlines.check(body.description)
    if rl.hits:
        redlines.log_hit(body.project_id, rl, context="check")
    return rl.as_dict()


@router.get("/redlines/policy")
async def redlines_policy() -> dict:
    """Gällande röda linjer-regler (för insyn/granskning)."""
    return redlines.load_policy()


@router.get("/redlines/log")
async def redlines_log(project_id: str | None = None) -> dict:
    """Audit-logg över röda linjer-träffar (filtrera med ?project_id=)."""
    return {"hits": redlines.list_hits(project_id)}


# --- Transparensmärkning (Digital Ethics: transparens, AI Act art. 50) -------


@router.get("/transparency/policy")
async def transparency_policy() -> dict:
    """Gällande transparensstandard (upplysningstext, bild-etikett, metadata)."""
    return transparency.standard()


@router.get("/transparency/guidance")
async def transparency_guidance() -> dict:
    """Vägledning + kodsnutt som byggda appar ska inkludera för märkning."""
    return transparency.guidance()


class TransparencyReq(BaseModel):
    project_id: str | None = None
    content: str | None = None


@router.post("/transparency/check")
async def transparency_check(body: TransparencyReq) -> dict:
    """Kontrollera om en app genererar AI-innehåll utan beskriven märkning.
    Flaggar i granskningsflödet (samma som röda linjer/klassning) vid behov."""
    content = body.content
    if content is None and body.project_id:
        content = project_md.read_project_md(body.project_id)
    if content is None:
        return {"found": False, "reason": "Ingen project.md/innehåll angivet."}
    tr = transparency.check_project(content)
    review_id = None
    if not tr.ok:
        review_id = _ensure_transparency_flag(body.project_id, content, tr)
    return {**tr.as_dict(), "review_id": review_id}


# --- Bias / rättvisa (Digital Ethics: testa för och åtgärda bias) ------------


@router.get("/bias/checklist")
async def bias_checklist() -> dict:
    """Checklistan en bias-bedömning ska besvara."""
    return {"checklist": bias.checklist()}


class BiasReq(BaseModel):
    project_id: str | None = None
    content: str | None = None


@router.post("/bias/check")
async def bias_check(body: BiasReq) -> dict:
    """Avgör om en beslutsstödjande app saknar bias-bedömning och flagga vid behov."""
    content = body.content
    if content is None and body.project_id:
        content = project_md.read_project_md(body.project_id)
    if content is None:
        return {"found": False, "reason": "Ingen project.md/innehåll angivet."}
    br = bias.check_project(content, body.project_id)
    review_id = None
    if not br.ok:
        review_id = _ensure_bias_flag(body.project_id, content, br)
    return {**br.as_dict(), "review_id": review_id}


class BiasAssessment(BaseModel):
    answers: dict = {}
    verdict: str = "ok"
    by: str = ""


@router.post("/bias/{project_id}/assessment")
async def bias_record(
    project_id: str,
    body: BiasAssessment,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Spara en bias-bedömning för ett projekt (besvarar checklistan).

    `by` tas från den inloggade identiteten, inte från klientens kropp (kodgenomgången
    2026-11-21, F-SAK-10) – annars kunde vem som helst lämna en bedömning i någon annans
    namn. Kräver inloggning."""
    vem = _user_email(cf_access_authenticated_user_email, x_auth_request_email)
    if not vem:
        raise HTTPException(status_code=401, detail="Ingen inloggad användare.")
    rec = bias.record_assessment(project_id, body.answers, body.verdict, vem)
    return {"ok": True, "assessment": rec}


@router.get("/bias/{project_id}/assessment")
async def bias_get(project_id: str) -> dict:
    a = bias.get_assessment(project_id)
    return a if a else {"found": False}


# --- Hållbarhet (Digital Ethics: mät och minska miljöpåverkan) ---------------


class UsageReq(BaseModel):
    project_id: str | None = None
    model: str
    tokens: int = 0
    images: int = 0
    calls: int = 1


@router.post("/sustainability/record")
async def sustainability_record(body: UsageReq) -> dict:
    """Registrera en körnings resurs-/energiåtgång (proxy). I drift kan
    litellm-gatewayens callback anropa denna centralt."""
    return {"ok": True, "event": sustainability.record(
        body.project_id, body.model, body.tokens, body.images, body.calls)}


@router.get("/sustainability/summary")
async def sustainability_summary(project_id: str) -> dict:
    """Aggregerad förbrukning för ett projekt."""
    return sustainability.summary(project_id)


@router.get("/sustainability/top")
async def sustainability_top(n: int = 10) -> dict:
    """Mest energikrävande appar + totalsumma (för översikt/vägledning)."""
    return {"top": sustainability.top(n), "totals": sustainability.totals()}
