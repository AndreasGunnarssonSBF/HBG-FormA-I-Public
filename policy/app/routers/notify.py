"""Notis-endpoint: låt n8n (och andra interna flöden) skicka mejl via plattformen.

Varför den finns: n8n:s e-postnod kräver en egen credential i n8n:s nyckelhantering.
Att lägga SMTP-uppgifterna DÄR hade gett plattformen två sändare — två ställen att ändra
den dag organisationen ger oss en riktig relay, och två ställen att glömma. Nu går allt genom
`app/mail.py`.

⚠️ EN ENDPOINT SOM SKICKAR MEJL ÄR EN SPAM-RELAY om den inte gatas. Tre lås:
  1. Delad hemlighet (`NOTIFY_TOKEN`) — samma mönster som BUILD_RUNNER_TOKEN.
     Saknas den är endpointen AVSTÄNGD; den startar aldrig öppen av misstag.
  2. Mottagaren måste ligga på en tillåten domän (`mail.mottagare_ok`, `@kommun.example`).
  3. Ett tak per timme, så ett flöde som fastnar i en loop inte mejlar sönder någons
     inkorg innan en människa hinner märka det.

Journalen (`_notis_logg.json`) sparar UTFALL och avsändande flöde — aldrig mejlets
innehåll. Ett spår över utgående post ska inte självt bli en kopia av posten.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from .. import mail
from ..config import settings

log = logging.getLogger(__name__)
router = APIRouter()

TOKEN = os.environ.get("NOTIFY_TOKEN", "").strip()


def _ratt_token(given: str | None) -> bool:
    """Jämförelse i konstant tid (kodgenomgången 2026-11-21, F-SAK-15)."""
    return bool(TOKEN) and bool(given) and hmac.compare_digest(TOKEN.encode(), given.encode())
TAK_PER_TIMME = max(1, int(os.environ.get("NOTIFY_MAX_PER_HOUR", "20") or "20"))

# Räknare i minnet. Räcker för sitt syfte: bromsa en skenande loop. En omstart nollar
# den — det är OK, skyddet gäller minuter. Journalen på disk är revisionen.
_skickade: list[float] = []


class NotisReq(BaseModel):
    till: str
    amne: str
    text: str
    kalla: str = "okand"          # vilket flöde — hamnar i journalen, inte i mejlet
    # Formaterad version. Frivillig, och ALLTID ett komplement: `text` måste finnas
    # och skickas med som fallback (se mail.skicka). Ett flöde som bara vill ha
    # oformaterad post lämnar fältet tomt och märker ingen skillnad.
    html: str | None = None


def _journal_vag() -> str:
    return os.path.join(settings.projects_dir, "_notis_logg.json")


def _journalfor(post: dict) -> None:
    """Atomiskt, samma mönster som automation.py/larm.py. Får aldrig fälla svaret:
    att mejlet gick fram är viktigare än att raden hamnade i journalen."""
    try:
        p = _journal_vag()
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        try:
            with open(p, encoding="utf-8") as fh:
                rader = json.load(fh)
            if not isinstance(rader, list):
                rader = []
        except Exception:  # noqa: BLE001 — saknad/trasig fil → börja om
            rader = []
        rader.insert(0, post)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(rader[:200], fh, ensure_ascii=False)
        os.replace(tmp, p)
    except Exception as e:  # noqa: BLE001
        log.warning("notis: kunde inte journalföra: %s", e)


@router.post("/notify/mejl")
async def notis(body: NotisReq, x_notify_token: str | None = Header(default=None)) -> dict:
    if not TOKEN:
        raise HTTPException(status_code=503,
                            detail="Notis-endpointen är avstängd (NOTIFY_TOKEN saknas).")
    if not _ratt_token(x_notify_token):
        raise HTTPException(status_code=401, detail="Fel eller saknad X-Notify-Token.")
    if not mail.mottagare_ok(body.till):
        raise HTTPException(
            status_code=422,
            detail=f"Mottagaren tillåts inte (endast {', '.join(mail.TILLATNA_DOMANER)}).")

    nu = time.time()
    _skickade[:] = [t for t in _skickade if nu - t < 3600]
    if len(_skickade) >= TAK_PER_TIMME:
        log.warning("notis: taket %s/h nått — nekade %s", TAK_PER_TIMME, body.kalla)
        _journalfor({"tid": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "kalla": body.kalla, "till": body.till, "ok": False,
                     "notis": f"taket {TAK_PER_TIMME}/h nått"})
        raise HTTPException(status_code=429,
                            detail=f"Taket {TAK_PER_TIMME} mejl/timme är nått.")

    ok, notis_text = mail.skicka(body.till, body.amne, body.text, html=body.html)
    if ok:
        _skickade.append(nu)
    _journalfor({"tid": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "kalla": body.kalla, "till": body.till, "ok": ok, "notis": notis_text,
                 "amne_tecken": len(body.amne or ""), "text_tecken": len(body.text or ""),
                 "html_tecken": len(body.html or "")})
    log.info("notis %s: %s", body.kalla, notis_text)
    if not ok:
        raise HTTPException(status_code=502, detail=notis_text)
    return {"ok": True, "notis": notis_text}


@router.get("/notify/logg")
async def logg(x_notify_token: str | None = Header(default=None)) -> dict:
    """Journalen. Bakom samma nyckel — den avslöjar vilka adresser som fått post."""
    if not TOKEN or not _ratt_token(x_notify_token):
        raise HTTPException(status_code=401, detail="Fel eller saknad X-Notify-Token.")
    try:
        with open(_journal_vag(), encoding="utf-8") as fh:
            rader = json.load(fh)
    except Exception:  # noqa: BLE001
        rader = []
    return {"poster": rader if isinstance(rader, list) else [],
            "tak_per_timme": TAK_PER_TIMME}
