"""Granskningsflaggor (auto-klassning/transparens/bias): lista, räkna, besluta.

OBS ordning: /reviews/_counts MÅSTE ligga före param-routen /reviews/{review_id}.

BEHÖRIGHET (skärpt 2026-09-08, genomlysningens fynd #2): samtliga endpoints kräver
**admin**. Tidigare räckte det att vara inloggad — och beslutet bar dessutom en
självdeklarerad `reviewer` ur anropets kropp, så vem som helst kunde godkänna en
klassningsflagga och skriva vem som helst som beslutsfattare.

Det här är funktionen som ska fånga när auto-klassningen flaggar personuppgifter
eller känsligt innehåll (F-11). Går beslutet att fatta av vem som helst, och spåret
att förfalska, håller inte kedjan. Beslutsfattaren tas nu ur den inloggade
identiteten och kan inte anges av anroparen.

Enda konsumenten är admin-sidan i `admin.py`; ingen M2M-väg anropar dem (kontrollerat
vid ändringen), så skärpningen bryter inget."""
from __future__ import annotations

from fastapi import APIRouter, Header
from pydantic import BaseModel

from .. import reviews
from .._common import _current_user, _require_admin

router = APIRouter()


@router.get("/reviews")
async def get_reviews(
    status: str | None = None,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lista granskningsflaggor (filtrera med ?status=pending|approved|rejected).
    Endast admins — listan innehåller appbeskrivningar och klassningsskäl."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"reviews": await _med_agare(reviews.list_reviews(status))}


async def _med_agare(items: list[dict]) -> list[dict]:
    """Lägg ägaren på varje granskningspost.

    Granskaren behöver veta VEMS app hen tar ställning till — ett app-id räcker inte
    för att kunna fråga någon vad appen gör. Ägaren bor i app-sandbox register, inte
    i granskningsposten, så vi slår upp den vid visning. EN förfrågan för hela listan,
    inte en per rad.

    Bäst-ansträngning: går uppslaget fel visas listan ändå, utan ägare. Att dölja
    granskningskön för att en sidouppgift saknas vore sämre."""
    if not items:
        return items
    agare: dict[str, str] = {}
    nuklass: dict[str, str] = {}
    try:
        from .. import apps_overview
        data = await apps_overview._get("/apps")
        for a in data.get("apps", []):
            pid = str(a.get("project_id") or "")
            if pid:
                agare[pid] = a.get("owner_email") or ""
                nuklass[pid] = a.get("dataklass") or ""
    except Exception:  # noqa: BLE001 — app-sandbox nere → lista utan ägare
        return items
    for r in items:
        pid = str(r.get("project_id") or "")
        r["owner_email"] = agare.get(pid) or ""
        # Appens klass NU. Granskningsposten beskriver vad automatiken föreslog vid ett
        # tillfälle — appen kan ha byggts om och klassats om sedan dess. Utan det här
        # ser en gammal post ut som om appen fortfarande vore rödklassad.
        r["klass_nu"] = nuklass.get(pid) or ""
        r["inaktuell"] = bool(r["klass_nu"]) and r["klass_nu"] != (r.get("klass") or "")
    return items


@router.get("/reviews/_counts")
async def review_counts(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Antal per status (badge på admin-sidan). Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return reviews.counts()


@router.get("/reviews/{review_id}")
async def get_one_review(
    review_id: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """En enskild flagga. Endast admins."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    r = reviews.get_review(review_id)
    return r if r else {"found": False}


class Decision(BaseModel):
    decision: str
    comment: str = ""
    # `reviewer` tas INTE längre emot. Fältet står kvar som accepterad indata bara för
    # att gamla anrop inte ska få 422 — värdet ignoreras och skrivs över med den
    # inloggade identiteten. Ta bort fältet när inga gamla klienter finns kvar.
    reviewer: str = ""


@router.post("/reviews/{review_id}/decision")
async def decide_review_ep(
    review_id: str,
    body: Decision,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Godkänn ('approved') eller rata ('rejected') en flagga, med kommentar.

    Endast admins. Beslutsfattaren hämtas ur den inloggade identiteten — `body.reviewer`
    ignoreras, annars går spåret att förfalska."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    granskare = _current_user(cf_access_authenticated_user_email, x_auth_request_email) or ""
    try:
        r = reviews.decide_review(review_id, body.decision, body.comment, granskare)
    except ValueError as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    if not r:
        return {"ok": False, "error": "Granskning saknas."}
    return {"ok": True, "review": r}
