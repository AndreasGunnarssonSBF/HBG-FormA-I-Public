"""GitHub-repo som källa för importen (2026-11-23). Tolkningen ligger i `app/github_kalla.py`.

  POST /apps/_import/github  {adress}  → repots zip (application/zip)

Kräver admin-nyckeln (nginx) och en inloggad användare. Svaret är zippen oförändrad;
webbläsaren packar upp den som en vald ZIP-fil. Headern `X-Forma-Undermapp` säger vilken
mapp i repot användaren pekade på, `X-Forma-Ref` vilken gren som hämtades.
"""
from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Body, Header, HTTPException
from fastapi.responses import Response

from .. import github_kalla as gk
from .._common import _check_admin, _norm_email

router = APIRouter()
log = logging.getLogger("github_import")


async def _hamta(klient: httpx.AsyncClient, url: str) -> bytes | None:
    """Zippen, eller None vid 404. Stoppar vid MAX_BYTE utan att läsa resten."""
    async with klient.stream("GET", url) as r:
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail=f"GitHub svarade {r.status_code}. Försök igen om en stund.")
        langd = int(r.headers.get("content-length") or 0)
        if langd > gk.MAX_BYTE:
            raise HTTPException(status_code=413, detail=_FOR_STORT)
        data = bytearray()
        async for bit in r.aiter_bytes():
            data.extend(bit)
            if len(data) > gk.MAX_BYTE:
                raise HTTPException(status_code=413, detail=_FOR_STORT)
        return bytes(data)


_FOR_STORT = (f"Repot är större än {gk.MAX_BYTE // (1024 * 1024)} MB som zip. Ladda ner det som ZIP, "
              "ta bort det som inte hör till appen (till exempel stora bilder eller data) och välj filen.")


@router.post("/apps/_import/github")
async def hamta_github(
    payload: dict = Body(default={}),
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    _check_admin(x_admin_key)
    if not (x_auth_request_email or "").strip():
        raise HTTPException(status_code=401, detail="Ingen inloggad användare.")
    try:
        kandidater = gk.tolka(str(payload.get("adress") or ""))
    except gk.GithubFel as e:
        raise HTTPException(status_code=400, detail=str(e)) from None

    # Inga omdirigeringar: codeload svarar direkt, och en omdirigering vore ett tecken på
    # att något annat än GitHub svarar.
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0),
                                 follow_redirects=False,
                                 headers={"User-Agent": "FormAI-import"}) as klient:
        for k in kandidater:
            for url in ([k.url] if k.ref == "HEAD" else [k.url, k.tag_url]):
                try:
                    data = await _hamta(klient, url)
                except httpx.HTTPError as e:
                    log.warning("github: %s/%s gick inte att nå: %s", k.agare, k.repo, type(e).__name__)
                    raise HTTPException(status_code=502, detail="Kunde inte nå GitHub. Försök igen om en stund.") from None
                if data is None:
                    continue
                log.info("github: %s hämtade %s/%s ref=%s mapp=%s (%d byte)",
                         _norm_email(x_auth_request_email), k.agare, k.repo, k.ref, k.undermapp or "-", len(data))
                return Response(content=data, media_type="application/zip", headers={
                    "X-Forma-Ref": k.ref,
                    "X-Forma-Undermapp": k.undermapp,
                    "X-Forma-Repo": f"{k.agare}/{k.repo}",
                    "Cache-Control": "no-store",
                })
    k = kandidater[0]
    raise HTTPException(status_code=404, detail=(
        f"Hittade inget publikt repo på github.com/{k.agare}/{k.repo}"
        + (f" med grenen {k.ref}" if k.ref != "HEAD" else "")
        + ". Är repot privat: ladda ner det som ZIP i GitHub (Code → Download ZIP) och välj filen under Ladda upp filer."))
