"""CSV-import till appens ./data (2026-11-23). Tolkningen ligger i `app/csvimport.py`.

  POST /apps/{id}/dataimport  {samling, csv, kolumner?, las_in?}

Bara appens ägare eller en admin. Utan `las_in` (eller med fel i filen) är det en
förhandsgranskning: kolumner, typer, några exempelposter, fel och varningar. Inget sparas.
Med `las_in: true` och en felfri fil skrivs posterna med `_batch`, 100 åt gången och i
den ordning de skapades i den gamla tjänsten. Varje omgång är allt eller inget; faller en
omgång stannar importen och svaret säger hur många som kom in.

Klassningen är golvet: en app som inte är klassad personuppgift eller känslig får inte ta
emot e-postadresser eller personnummer. Ägaren kan välja bort kolumnen eller ändra appens
klass först. Kolumner som bara har personnamn i rubriken ger en varning, inget stopp.
"""
from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Body, Header, HTTPException

from .. import csvimport
from .. import formaidata_client as hd
from .._common import _dataklass, _norm_email, _require_owner_or_admin, reg

router = APIRouter()
log = logging.getLogger("dataimport")

_SAMLINGSNAMN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")   # samma som runtime._SAMLINGSNAMN
_FAR_PERSONUPPGIFTER = ("personuppgift", "känslig", "kanslig")
OMGANG = 100


def _klass(project_id: str) -> str:
    k = _dataklass(project_id) or ""
    return {"oppen": "öppen", "kanslig": "känslig"}.get(k, k)


@router.post("/apps/{project_id}/dataimport")
async def dataimport(project_id: str, body: dict = Body(default={}),
                     x_admin_key: str | None = Header(default=None),
                     x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    app = reg.get(project_id)
    if not app:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    if not app.get("project_key"):
        raise HTTPException(status_code=409, detail="Appen har ingen databas än. Bygg den först.")
    samling = str(body.get("samling") or "").strip()
    if not _SAMLINGSNAMN.match(samling):
        raise HTTPException(status_code=400, detail="Ange samlingens namn som i appen, till exempel \"bokningar\" "
                                                    "(bokstäver, siffror, - och _).")
    text = body.get("csv")
    if not isinstance(text, str):
        raise HTTPException(status_code=400, detail="Skicka filens innehåll som text i fältet csv.")
    valda = body.get("kolumner")
    valda = [str(v) for v in valda] if isinstance(valda, list) else None

    try:
        schema = (await hd.scheman(project_id) or {}).get(samling)
    except Exception:  # noqa: BLE001 — utan datamodell gissas typerna
        schema = None
    try:
        f = csvimport.forbered(text, schema, valda)
    except csvimport.CsvFel as e:
        raise HTTPException(status_code=422, detail=str(e)) from None

    klass = _klass(project_id)
    stopp = []
    if f["personuppgifter"] and klass not in _FAR_PERSONUPPGIFTER:
        delar = [f"{k} ({', '.join(t)})" for k, t in f["personuppgifter"].items()]
        stopp.append(
            f"Filen innehåller personuppgifter i {', '.join(delar)}, och appen är klassad "
            f"{klass or 'utan klass'}. Välj bort kolumnerna, eller ändra appens klass till personuppgift "
            "först. Data i en app med personuppgifter stannar på organisationens server och hanteras av den lokala AI:n.")

    svar = {
        "samling": samling, "klass": klass or None, "antal": f["antal"],
        "kolumner": f["kolumner"], "exempel": f["poster"][:csvimport.EXEMPEL],
        "fel": f["fel"], "stopp": stopp, "varningar": f["varningar"],
        "har_datamodell": bool(schema), "kan_lasas_in": not f["fel"] and not stopp and f["antal"] > 0,
        "inlasta": 0,
    }
    if not body.get("las_in") or not svar["kan_lasas_in"]:
        return svar

    mail = _norm_email(x_auth_request_email)
    huvuden = {"X-Forma-Skapare": mail} if mail else {}
    poster = f["poster"]
    for start in range(0, len(poster), OMGANG):
        ops = [{"op": "skapa", "samling": samling, "data": p} for p in poster[start:start + OMGANG]]
        status, payload = await hd.proxy("POST", project_id, "_batch", app["project_key"],
                                         json_body={"operationer": ops}, extra_headers=huvuden)
        if status >= 300:
            detalj = payload.get("detail") if isinstance(payload, dict) else None
            if isinstance(detalj, list):
                detalj = "; ".join(map(str, detalj[:5]))
            svar["avbruten"] = (f"Importen stannade efter {start} poster: datalagret svarade {status}"
                                + (f" ({str(detalj)[:300]})" if detalj else "") + ". De som kom in ligger kvar.")
            break
        svar["inlasta"] = start + len(ops)
    log.info("dataimport app=%s samling=%s av=%s poster=%s av %s klass=%s", project_id, samling,
             mail or "admin", svar["inlasta"], len(poster), klass or "-")
    return svar
