"""Lättviktig observability för studio-vägen (B8 cutover).

Beslut 2026-06-26: flippa forma→forma-ui DIREKT (ingen formell pilot) men
**bygg in tydliga loggar när något går fel** så att FormA(I):s drift/admins (eller nästa
LLM) snabbt kan diagnosera och åtgärda. Observability ersätter pilotens skyddsperiod.

Designen är medvetet beroendefri:
  * **Durabel:** varje fel skrivs som EN strukturerad rad till stdout med prefixet
    `FORMA_OBS ` → fångas av `docker compose logs app-sandbox` och är greppbar:
        docker compose logs app-sandbox | grep FORMA_OBS | grep '"level": "error"'
  * **Snabb-överblick utan SSH:** en minnes-ringbuffert (senaste 200) exponeras för
    admins via `GET /obs/recent` (app-sandbox) → kan visas i ett admin-UI senare.
  * **Korrelations-id:** varje händelse får ett kort `id`; samma id surfas till
    användaren ("fel-id: …") och till klient-loggen → en rapport kan spåras hela vägen.

Ingen PII utöver e-post (samma identitet som redan loggas i grindarna). Meddelanden
trunkeras (skydd mot loggsvällning) och kända nyckel-mönster maskas best-effort.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import sys
import threading
import time
import uuid
from collections import deque
from threading import Lock

_LOG = logging.getLogger("forma.obs")
if not _LOG.handlers:  # idempotent vid reload/import
    _h = logging.StreamHandler(sys.stdout)
    _h.setFormatter(logging.Formatter("%(message)s"))  # raden ÄR redan strukturerad
    _LOG.addHandler(_h)
    _LOG.setLevel(logging.INFO)
    _LOG.propagate = False

_RING: deque[dict] = deque(maxlen=200)
_LOCK = Lock()

# Maska uppenbara hemligheter om de råkar hamna i ett felmeddelande (best-effort).
_SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{8,}|Bearer\s+[A-Za-z0-9._-]{8,}|[A-Za-z0-9]{32,})")
_MAXLEN = 600


def _clean(s: str | None) -> str:
    if not s:
        return ""
    s = _SECRET_RE.sub("«maskad»", str(s))
    return s[:_MAXLEN]


def log_event(
    kind: str,
    *,
    level: str = "error",
    app_id: str | None = None,
    user: str | None = None,
    model: str | None = None,
    stage: str | None = None,
    message: str | None = None,
    **extra,
) -> str:
    """Logga en händelse durabelt (stdout) + i ringbufferten. Returnerar korrelations-id.
    `kind`: 'generate' | 'build' | 'client' | … · `level`: 'error' | 'warn' | 'info'."""
    ev = {
        "ts": round(time.time(), 3),
        "id": uuid.uuid4().hex[:10],
        "kind": kind,
        "level": level,
        "app_id": app_id,
        "user": user,
        "model": model,
        "stage": stage,
        "message": _clean(message),
    }
    for k, v in extra.items():
        if isinstance(v, str):
            v = _clean(v)
        ev[k] = v
    line = "FORMA_OBS " + json.dumps(ev, ensure_ascii=False, default=str)
    (_LOG.error if level == "error" else _LOG.info)(line)
    with _LOCK:
        _RING.append(ev)
    _till_felfixaren(ev)
    return ev["id"]


# ---------------------------------------------------------------------------
# Vidarebefordran till AI-felfixaren (2026-11-09)
# ---------------------------------------------------------------------------
# Ringbufferten ovan töms vid varje omstart och docker-loggen roteras med containern —
# ett fel som ingen tittade på samma dag var i praktiken borta. Fel på nivå `error` av
# typerna `client` (forma-ui) och `server` (ohanterat undantag här) skickas därför till
# felfixaren, som deduplicerar, sorterar bort brus och avgör om det blir ett ärende.
#
# * Bara internt (http://agent-fixer:8080 på formai-net), med delad nyckel.
# * E-posten följer ALDRIG med — bara en pseudonym (samma HMAC som kostnadsloggen), så att
#   felfixaren kan räkna OLIKA drabbade utan att veta vilka.
# * Fire-and-forget i en egen tråd med begränsad kö: loggning får aldrig göra en
#   förfrågan långsam, och en nere felfixare får aldrig fylla minnet.
_FIXER_URL = os.environ.get("FIXER_INTAKE_URL", "").strip()
_FIXER_KEY = os.environ.get("FIXER_INTAKE_KEY", "").strip()
_VIDARE_TYPER = frozenset({"client", "server"})
_UT: "queue.Queue[dict]" = queue.Queue(maxsize=200)
_trad_startad = False
_trad_lock = Lock()


def _pseudonym(user: str | None) -> str:
    if not user:
        return ""
    try:
        from .llm_user import pseudonym
        return pseudonym(user)
    except Exception:  # noqa: BLE001
        return ""


def _skickare() -> None:
    import httpx
    with httpx.Client(timeout=5.0) as c:
        while True:
            ev = _UT.get()
            try:
                c.post(_FIXER_URL, json=ev, headers={"X-Fixer-Intake-Key": _FIXER_KEY})
            except Exception:  # noqa: BLE001 — felfixaren nere: tappa händelsen, aldrig krascha
                pass


def _till_felfixaren(ev: dict) -> None:
    global _trad_startad
    if not (_FIXER_URL and _FIXER_KEY):
        return
    if ev.get("level") != "error" or ev.get("kind") not in _VIDARE_TYPER:
        return
    ut = {k: v for k, v in ev.items() if k != "user"}
    ut["user_ref"] = _pseudonym(ev.get("user"))
    ut.pop("app_id", None)
    try:
        _UT.put_nowait(ut)
    except queue.Full:
        return
    if not _trad_startad:
        with _trad_lock:
            if not _trad_startad:
                threading.Thread(target=_skickare, name="obs-till-felfixaren", daemon=True).start()
                _trad_startad = True


def recent(limit: int = 50, level: str | None = None) -> list[dict]:
    """Senaste händelser (nyast först) för admin-överblick. Filtrera ev. på level."""
    with _LOCK:
        items = list(_RING)
    if level:
        items = [e for e in items if e.get("level") == level]
    return list(reversed(items[-max(1, min(limit, 200)):]))
