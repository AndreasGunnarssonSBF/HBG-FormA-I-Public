"""Kärn-endpoints: hälsa, project.md, deploy-grind, bildgenerering, mallar."""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from .. import (
    bias,
    classification,
    eneo,
    funktionsgrupper,
    gateway,
    project_md,
    redlines,
    safety,
    sustainability,
    templates,
    transparency,
)
from .._common import _ensure_bias_flag, _ensure_transparency_flag, _user_email
from ..config import settings

router = APIRouter()


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


class ProjectMd(BaseModel):
    project_id: str
    content: str


@router.post("/project-md")
async def post_project_md(body: ProjectMd) -> dict:
    path = project_md.write_project_md(body.project_id, body.content)
    v = project_md.validate_structure(body.content)
    return {"saved": True, "path": path, "structure_ok": v.ok, "issues": v.issues}


@router.post("/project-md/{project_id}/ensure")
async def ensure_project_md_endpoint(project_id: str, title: str | None = None) -> dict:
    """Skapa en project.md (byggdagbok) från mallen om den saknas — anropas när ett
    bygge STARTAR så att dagboken finns från första prompten. Idempotent: rör aldrig
    en befintlig fil."""
    existed = project_md.has_project_md(project_id)
    path = project_md.ensure_project_md(project_id, title)
    return {"ensured": True, "created": not existed, "path": path}


@router.post("/deploy-gate/{project_id}")
async def deploy_gate(project_id: str) -> dict:
    content = project_md.read_project_md(project_id)
    if content is None:
        return {"allowed": False, "reason": "Ingen project.md finns."}
    v = project_md.validate_structure(content)
    if not v.ok:
        return {"allowed": False, "issues": v.issues}
    # Röda linjer (fail-closed backstop): en förbjuden användning stoppar deploy.
    rl = redlines.check(content)
    if rl.hits:
        redlines.log_hit(project_id, rl, context="deploy-gate")
    if rl.blocked:
        return {"allowed": False, "redlines": rl.as_dict(), "reason": rl.reason}
    # Transparens (lagnära): flagga i samma granskningsflöde om appen genererar
    # AI-innehåll men inte beskrivit hur det märks. Blockerar bara om enforce.
    tr = transparency.check_project(content)
    if not tr.ok:
        _ensure_transparency_flag(project_id, content, tr)
    # Bias (rättvisa): flagga i samma granskningsflöde om en beslutsstödjande app
    # saknar bias-bedömning. Blockerar bara om enforce.
    br = bias.check_project(content, project_id)
    if not br.ok:
        _ensure_bias_flag(project_id, content, br)
    review = await eneo.review_project_md(content)
    allowed = not (review.reviewed and review.verdict == "fail")
    if settings.require_eneo_review and review.verdict != "pass":
        allowed = False
    if (tr.enforce and not tr.ok) or (br.enforce and not br.ok):
        allowed = False
    return {"allowed": allowed, "eneo_verdict": review.verdict, "feedback": review.feedback,
            "redlines": rl.as_dict(), "transparency": tr.as_dict(), "bias": br.as_dict()}


class ImageReq(BaseModel):
    prompt: str
    size: str = "1024x1024"
    n: int = 1
    project_id: str | None = None


@router.post("/images")
async def images(
    body: ImageReq,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
) -> dict:
    """Skapa bild. Anropas av både /bild-sidan och läget „Skapa bild” i promptrutan —
    därför sitter grinden här och inte bara på sidan (funktioner.py, funktionsgrupper.py)."""
    anvandare = _user_email(cf_access_authenticated_user_email, x_auth_request_email)
    funktionsgrupper.krav_tillgang("bild", anvandare)
    # Persondata i bildprompten stoppas HÄR, inte bara i klassningsrutan. Bildmodellen
    # är alltid en molnmodell (settings.image_model — det finns ingen lokal bildväg), och
    # husets regel är att persondata bara får mötas av den lokala modellen. Grinden måste
    # sitta i endpointen: förhandsvisningen i promptrutan säger samma sak, och en visning
    # som säger nej medan endpointen säger ja är värre än ingen visning alls.
    kl = classification.auto_classify(body.prompt or "", None)
    if kl.klass in (classification.DataClass.PERSONAL, classification.DataClass.SENSITIVE):
        return {
            "ok": False,
            "blocked": True,
            "reason": "Bilder skapas alltid av en molnmodell — beskriv därför inga "
                      "personuppgifter. " + (kl.rationale or ""),
        }
    s = await safety.check_image_prompt(body.prompt)
    if not s.allowed:
        return {"ok": False, "blocked": True, "reason": s.reason}
    # Kostnadsuppföljning: identiteten går vidare som pseudonym till gatewayen (llm_user.py).
    # Samma identitet som grinden ovan – bara SSO-headern. Förut föll kostnaden tillbaka
    # på Cf-Access-headern, som bara kan komma från klienten (2026-12-11, F-SAK-02).
    result = await gateway.generate_image(
        body.prompt, size=body.size, n=body.n, user_email=anvandare or None,
    )
    # Transparensmärkning: märk bilderna (synlig etikett + metadata) automatiskt.
    marked = transparency.mark_image_payload(result)
    # Hållbarhet: registrera energiåtgång för bildgenereringen.
    sustainability.record(body.project_id, settings.image_model, images=body.n)
    return {
        "ok": True,
        "data": marked.get("data", []),
        "ai_generated": True,
        "disclosure": marked["disclosure"],
        "marked_images": marked["marked_images"],
    }


@router.get("/templates")
async def list_templates() -> dict:
    """Lista tillgängliga mallar/startpunkter (F-06)."""
    items = templates.list_templates()
    return {
        "templates": [
            {
                "id": t.id,
                "namn": t.namn,
                "beskrivning": t.beskrivning,
                "kategori": t.kategori,
                "ikon": t.ikon,
                "nar": t.nar,
                "dataklass": t.dataklass,
                "startprompt": t.startprompt,
                "has_scaffold": bool(t.scaffold_path),
                "exakt": t.exakt,
            }
            for t in items
        ]
    }


@router.get("/templates/{template_id}/scaffold")
async def template_scaffold(template_id: str) -> dict:
    """A4: hämta mallens körbara kod-skelett som [{path, content}] (relativa sökvägar).
    Tomt om mallen saknar skelett. Används av bolt-UI (förladda workbench) + e2e-harnessen."""
    files = templates.read_template_scaffold(template_id)
    return {"template_id": template_id, "has_scaffold": files is not None,
            "files": files or []}


@router.post("/templates/{template_id}/instantiate/{project_id}")
async def instantiate_template(template_id: str, project_id: str) -> dict:
    """Skapa ett projekt från en mall (skriver förifylld project.md).

    Skriver ALDRIG över en befintlig project.md (kodgenomgången 2026-11-21, F-SAK-10):
    routen nås av alla inloggade, och project.md bär appens dataklass – en överskrivning
    hade kunnat flytta någon annans app från 'personuppgift' till 'öppen'."""
    if project_md.has_project_md(project_id):
        raise HTTPException(status_code=409, detail="Projektet har redan en project.md – mallen skriver inte över den.")
    return templates.instantiate(project_id, template_id)
