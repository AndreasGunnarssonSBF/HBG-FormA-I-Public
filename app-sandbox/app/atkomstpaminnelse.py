"""Påminnelse till ägaren när en apps åtkomstperiod närmar sig sitt slut (2026-10-13).

Hela organisationen och Publik gäller en period (3/6/12 månader) och faller sedan tillbaka till
Privat av sig själva (registry.atkomstniva). Utan förvarning märker ägaren det först när
kollegorna hör av sig och inte kommer in. Därför två mejl per period:

  * FORE_DAGAR före slutdatumet: "förnya om appen fortfarande ska vara öppen",
  * när perioden gått ut: "appen är nu privat".

Varje mejl skickas EN gång per period: registret minns vilket slutdatum det gällde
(atkomst_paminnd_for / atkomst_utgang_for). Förnyas perioden får den ett nytt slutdatum
— och då en ny påminnelse när det är dags.

Körs av samma körning som appars påminnelser (paminnelser_kor.py, cron var 15:e minut)
och använder samma mejlväg (policy /notify/mejl). Mejlet säger ATT något ska göras och
VAR — aldrig något om appens innehåll.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from ._common import reg

FORE_DAGAR = 14
NIVANAMN = {"organisationen": "hela organisationen (alla med stadskonto)", "publik": "publik (öppen utan inloggning)"}
from .adresser import FORMA  # noqa: F401


def _tolka(v: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def att_skicka(nu: datetime | None = None) -> list[dict]:
    """Mejl som ska gå ut nu: [{app_id, till, amne, text, typ, atkomst_till}]."""
    nu = nu or datetime.now(timezone.utc)
    con = reg._conn()
    rader = [dict(r) for r in con.execute(
        "SELECT project_id, title, owner_email, visibility, atkomst_till, "
        "atkomst_paminnd_for, atkomst_utgang_for FROM apps "
        "WHERE visibility IN ('organisationen','publik') AND atkomst_till IS NOT NULL "
        "AND owner_email IS NOT NULL AND owner_email != ''").fetchall()]
    con.close()
    ut: list[dict] = []
    for a in rader:
        till = _tolka(a["atkomst_till"])
        if till is None:
            continue
        namn = a.get("title") or a["project_id"]
        niva = NIVANAMN.get(a["visibility"], a["visibility"])
        datum = till.astimezone(timezone.utc).strftime("%Y-%m-%d")
        if nu >= till:
            if a.get("atkomst_utgang_for") != a["atkomst_till"]:
                ut.append({
                    "app_id": a["project_id"], "till": a["owner_email"], "typ": "utgang",
                    "atkomst_till": a["atkomst_till"],
                    "amne": f"FormA(I): \"{namn}\" är privat igen",
                    "text": (f"Perioden då appen \"{namn}\" var {niva} gick ut {datum}. Appen är nu "
                             "privat: bara du, de du delat med och administratörer kommer in.\n\n"
                             "Ska den vara öppen igen? Öppna Mina appar, välj Åtkomst och begär en ny "
                             f"period: {FORMA}"),
                })
        elif nu >= till - timedelta(days=FORE_DAGAR):
            if a.get("atkomst_paminnd_for") != a["atkomst_till"]:
                dagar = max(1, math.ceil((till - nu).total_seconds() / 86400))   # 4 d 23 h = "5 dagar"
                ut.append({
                    "app_id": a["project_id"], "till": a["owner_email"], "typ": "fore",
                    "atkomst_till": a["atkomst_till"],
                    "amne": f"FormA(I): \"{namn}\" blir privat om {dagar} dagar",
                    "text": (f"Appen \"{namn}\" är {niva} till och med {datum}. Därefter blir den "
                             "privat av sig själv, och kollegorna som använder den kommer inte in.\n\n"
                             "Ska den fortsätta vara öppen? Öppna Mina appar, välj Åtkomst och begär en "
                             f"ny period — en administratör godkänner: {FORMA}\n\n"
                             "Behövs den inte längre behöver du inte göra något."),
                })
    return ut


def kvittera(rad: dict) -> None:
    """Minns att mejlet för just det här slutdatumet är skickat."""
    kolumn = "atkomst_utgang_for" if rad["typ"] == "utgang" else "atkomst_paminnd_for"
    con = reg._conn()
    with con:
        con.execute(f"UPDATE apps SET {kolumn}=? WHERE project_id=?",  # noqa: S608 — kolumnen är vår
                    (rad["atkomst_till"], rad["app_id"]))
    con.close()
