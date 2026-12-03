"""API för behörighet per post (2026-11-20, steg 1 i planen: inget gränssnitt än).

Appens ägare eller en admin sätter en regel per samling och kopplar personer till roller.
Reglerna ligger i registret, som AI:n aldrig skriver i, och verkställs i data-proxyn
(`runtime._data_anrop`). Se `app/behorighet.py` för vad varje regel betyder.

  GET    /apps/{id}/behorighet                    regler och roller
  PUT    /apps/{id}/behorighet/samlingar/{samling} {"regel": "egna"}
  PUT    /apps/{id}/behorighet/roller/{email}      {"roll": "handläggare", "se_alla": true, "hantera": false}
  DELETE /apps/{id}/behorighet/roller/{email}
"""
from __future__ import annotations

import os
import re

from fastapi import APIRouter, Body, Header, HTTPException

from .. import behorighet
from .. import formaidata_client as hd
from .._common import _norm_email, _require_owner_or_admin, _src_dir, reg

router = APIRouter()

_EPOST = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _app_finns(project_id: str) -> None:
    if not reg.get(project_id):
        raise HTTPException(status_code=404, detail="Appen finns inte.")


@router.get("/apps/{project_id}/behorighet")
async def visa(project_id: str, x_admin_key: str | None = Header(default=None),
               x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    _app_finns(project_id)
    regler = reg.regler(project_id)
    return {"regler": regler, "roller": reg.roller(project_id),
            "mojliga_regler": list(behorighet.REGLER),
            "samlingar": await _samlingar(project_id, regler),
            "forslag": _forslag(project_id, regler),
            # Del C5: datamodellen från bygget (bara läsning — ändras genom ett nytt bygge).
            "datamodell": await hd.scheman(project_id) if (reg.get(project_id) or {}).get("project_key") else {}}


def _forslag(project_id: str, regler: dict[str, str]) -> dict:
    """Bygg-AI:ns förslag (steg 3) ur `formai-behorighet.json` i appens källkod. Förslag som
    redan gäller visas inte. Inget aktiveras härifrån — ägaren bekräftar i fliken."""
    p = os.path.join(_src_dir(project_id), behorighet.FORSLAGSFIL)
    try:
        with open(p, encoding="utf-8") as fh:
            text = fh.read(64_000)
    except OSError:
        text = None
    f = behorighet.las_forslag(text)
    f["forslag"] = [x for x in f["forslag"] if regler.get(x["samling"]) != x["regel"]]
    return f


async def _samlingar(project_id: str, regler: dict[str, str]) -> list[dict]:
    """Samlingarna som fliken Behörighet visar (steg 2): de som har poster i appens
    datalager, plus de som har en regel men ännu inga poster. Ägaren ser alltid alla.
    Om datalagret inte svarar visas bara samlingarna med regler, i stället för ett fel."""
    antal: dict[str, int] = {}
    a = reg.get(project_id) or {}
    if a.get("project_key"):
        try:
            status, payload = await hd.proxy("GET", project_id, "_collections", a["project_key"])
        except Exception:  # noqa: BLE001 — fliken ska gå att öppna även om formai-data hickar
            status, payload = 0, None
        if status == 200 and isinstance(payload, dict):
            for c in payload.get("collections") or []:
                namn = str(c.get("collection") or "")
                if namn and not namn.startswith("_"):
                    antal[namn] = int(c.get("count") or 0)
    namn_alla = sorted(set(antal) | set(regler))
    return [{"samling": s, "antal": antal.get(s, 0), "regel": regler.get(s, behorighet.DELAD)}
            for s in namn_alla]


@router.put("/apps/{project_id}/behorighet/samlingar/{samling}")
async def satt_regel(project_id: str, samling: str, payload: dict = Body(default={}),
                     x_admin_key: str | None = Header(default=None),
                     x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    _app_finns(project_id)
    regel = str(payload.get("regel") or "")
    if regel not in behorighet.REGLER:
        raise HTTPException(status_code=422,
                            detail=f"Okänd regel. Välj en av: {', '.join(behorighet.REGLER)}.")
    if samling.startswith("_"):
        raise HTTPException(status_code=422, detail="Samlingar som börjar med _ är reserverade.")
    reg.satt_regel(project_id, samling, regel, _norm_email(x_auth_request_email))
    return {"regler": reg.regler(project_id)}


@router.put("/apps/{project_id}/behorighet/roller/{email}")
async def satt_roll(project_id: str, email: str, payload: dict = Body(default={}),
                    x_admin_key: str | None = Header(default=None),
                    x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    _app_finns(project_id)
    mail = _norm_email(email)
    if not _EPOST.match(mail):
        raise HTTPException(status_code=422, detail="Ange en giltig e-postadress.")
    roll = str(payload.get("roll") or "").strip()[:60]
    if not roll:
        raise HTTPException(status_code=422, detail="Ange ett namn på rollen.")
    reg.satt_roll(project_id, mail, roll, bool(payload.get("se_alla")),
                  bool(payload.get("hantera")), _norm_email(x_auth_request_email))
    return {"roller": reg.roller(project_id)}


@router.delete("/apps/{project_id}/behorighet/roller/{email}")
async def ta_bort_roll(project_id: str, email: str,
                       x_admin_key: str | None = Header(default=None),
                       x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    _app_finns(project_id)
    if not reg.ta_bort_roll(project_id, email):
        raise HTTPException(status_code=404, detail="Personen har ingen roll i appen.")
    return {"roller": reg.roller(project_id)}
