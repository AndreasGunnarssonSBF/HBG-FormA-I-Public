"""Intag av riktiga fel från drift → felfixarens kö.

Kedjan:
  forma-ui (webbläsaren) ──/clientlog──┐
                                       ├─► app-sandbox obslog ──POST /intake/obs──► här
  app-sandbox ohanterat undantag ──────┘        (bara level=error, typ client/server)

Här sker, i ordning:
  1. **Takt:** högst `MAX_PER_MIN` händelser/minut tas emot; resten släpps direkt.
  2. **Sanering + triage** (`sanering.py`): brus och icke-kodfel sorteras bort men RÄKNAS,
     så att sidan visar vad som kommit in och varför det inte blev ett ärende.
  3. **Deduplicering:** samma signatur = samma fel. EN rad per signatur, med antal,
     antal olika personer (pseudonymer) och första/senaste tid.
  4. **Tröskel:** klientfel kräver `CLIENT_MIN_USERS` olika personer — /clientlog är öppen
     för alla inloggade, och en enda person ska inte kunna styra en kodagent med egen
     text. Serverfel kommer från vår egen kod och tas vid första förekomsten.
  5. **Kvoter:** ett ärende per signatur och `COOLDOWN_DAGAR`; högst `MAX_JOBB_PER_DYGN`
     automatiska ärenden per dygn. Det som slår i taket väntar och tas vid nästa förekomst.

Inga personuppgifter lagras: e-post kommer aldrig hit (app-sandbox skickar en pseudonym),
och meddelande/stack är sanerade innan de skrivs.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from typing import Callable

from . import sanering

MAX_PER_MIN = int(os.environ.get("FIXER_INTAKE_MAX_PER_MIN", "60"))
MAX_JOBB_PER_DYGN = int(os.environ.get("FIXER_INTAKE_MAX_JOBS_PER_DAY", "5"))
CLIENT_MIN_USERS = int(os.environ.get("FIXER_INTAKE_CLIENT_MIN_USERS", "2"))
SERVER_MIN_COUNT = int(os.environ.get("FIXER_INTAKE_SERVER_MIN_COUNT", "1"))
COOLDOWN_DAGAR = int(os.environ.get("FIXER_INTAKE_COOLDOWN_DAYS", "14"))
AKTIV = os.environ.get("FIXER_INTAKE_ENABLED", "true").strip().lower() in ("1", "true", "yes", "ja")

_takt: deque[float] = deque()
_takt_lock = threading.Lock()
_beslut_lock = threading.Lock()   # en signatur i taget → aldrig två ärenden för samma fel


def skapa_tabell(con) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS signals(
            sig TEXT PRIMARY KEY, kind TEXT, stage TEXT, message TEXT, frames TEXT, path TEXT,
            count INTEGER, users TEXT, first_seen TEXT, last_seen TEXT,
            decision TEXT, reason TEXT, report_id TEXT, last_obs_id TEXT)"""
    )


def _inom_takt() -> bool:
    nu = time.monotonic()
    with _takt_lock:
        while _takt and nu - _takt[0] > 60:
            _takt.popleft()
        if len(_takt) >= MAX_PER_MIN:
            return False
        _takt.append(nu)
        return True


def _iso(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t if t is not None else time.time()))


def ta_emot(ev: dict, db: Callable, skapa_arende: Callable[[str, dict], str]) -> dict:
    """Ta emot EN obslog-händelse. Returnerar {beslut, skal, sig?, report_id?}.

    `db()` ger en sqlite-anslutning; `skapa_arende(beskrivning, sanerad)` lägger ett
    ärende i kön och returnerar dess id."""
    if not AKTIV:
        return {"beslut": "avstangt", "skal": "intaget är avstängt (FIXER_INTAKE_ENABLED)"}
    if not _inom_takt():
        return {"beslut": "strypt", "skal": f"över {MAX_PER_MIN} händelser/minut"}

    s = sanering.sanera(ev)
    tas, skal = sanering.bedom(s)
    sig = sanering.signatur(s)
    nu = _iso()

    with _beslut_lock:
        con = db()
        try:
            skapa_tabell(con)
            rad = con.execute("SELECT * FROM signals WHERE sig=?", (sig,)).fetchone()
            users: list[str] = json.loads(rad["users"]) if rad and rad["users"] else []
            if s["user_ref"] and s["user_ref"] not in users and len(users) < 50:
                users.append(s["user_ref"])
            antal = (rad["count"] if rad else 0) + 1
            if rad is None:
                con.execute(
                    "INSERT INTO signals(sig,kind,stage,message,frames,path,count,users,first_seen,"
                    "last_seen,decision,reason,report_id,last_obs_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (sig, s["kind"], s["stage"], s["message"], json.dumps(s["frames"], ensure_ascii=False),
                     s["path"], antal, json.dumps(users), nu, nu, "", "", None, s["obs_id"]))
                forsta = nu
                report_id = None
            else:
                forsta = rad["first_seen"]
                report_id = rad["report_id"]
                con.execute("UPDATE signals SET count=?, users=?, last_seen=?, last_obs_id=? WHERE sig=?",
                            (antal, json.dumps(users), nu, s["obs_id"], sig))

            def _satt(beslut: str, varfor: str, rid: str | None = None) -> dict:
                con.execute("UPDATE signals SET decision=?, reason=?, report_id=COALESCE(?, report_id) "
                            "WHERE sig=?", (beslut, varfor, rid, sig))
                con.commit()
                ut = {"beslut": beslut, "skal": varfor, "sig": sig}
                if rid or report_id:
                    ut["report_id"] = rid or report_id
                return ut

            if not tas:
                return _satt("ignoreras", skal)

            # Redan ett ärende för det här felet inom karenstiden?
            if report_id:
                r = con.execute("SELECT created_at FROM reports WHERE id=?", (report_id,)).fetchone()
                if r and r["created_at"] and time.time() - _parse(r["created_at"]) < COOLDOWN_DAGAR * 86400:
                    return _satt("arende_finns", f"ärende {report_id} finns redan (karens {COOLDOWN_DAGAR} dygn)")

            if s["kind"] == "client" and len(users) < CLIENT_MIN_USERS:
                return _satt("bevakas", f"väntar på fler drabbade ({len(users)}/{CLIENT_MIN_USERS} personer)")
            if s["kind"] == "server" and antal < SERVER_MIN_COUNT:
                return _satt("bevakas", f"väntar på fler förekomster ({antal}/{SERVER_MIN_COUNT})")

            idag = time.strftime("%Y-%m-%d", time.gmtime())
            idag_antal = con.execute(
                "SELECT COUNT(*) FROM reports WHERE source='auto' AND substr(created_at,1,10)=?",
                (idag,)).fetchone()[0]
            if idag_antal >= MAX_JOBB_PER_DYGN:
                return _satt("vantar_kvot", f"dygnskvoten ({MAX_JOBB_PER_DYGN} automatiska ärenden) är nådd")

            con.commit()
            beskrivning = sanering.beskrivning_for_agenten(s, antal, max(1, len(users)), forsta, nu)
            rid = skapa_arende(beskrivning, {**s, "sig": sig})
            return _satt("arende", "ärende skapat", rid)
        finally:
            con.close()


def _parse(iso: str) -> float:
    try:
        import calendar
        return calendar.timegm(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, TypeError):
        return 0.0


def lista(con, limit: int = 40) -> list[dict]:
    skapa_tabell(con)
    rader = con.execute(
        "SELECT sig,kind,stage,message,path,count,users,first_seen,last_seen,decision,reason,report_id "
        "FROM signals ORDER BY last_seen DESC LIMIT ?", (limit,)).fetchall()
    ut = []
    for r in rader:
        d = dict(r)
        d["personer"] = len(json.loads(d.pop("users") or "[]"))
        ut.append(d)
    return ut
