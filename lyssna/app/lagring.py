"""Sessionslagring — en JSON-fil per möte i botens volym.

Medvetet enkelt (samma mönster som `admins.py`/`funktioner.py` i policy): filen
läses och skrivs vid varje ändring, ingen cache, ingen databas. En session är
några kilobyte text och skrivningarna sker var 30:e sekund.

**Ljudet lagras aldrig här.** Ljudsegmenten ligger i spool-katalogen och raderas
så fort whisper kvitterat texten — se `session.py`. Det som blir kvar av ett möte
är transkriptet, inget annat.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import uuid

from .config import settings

# Livscykel. `vantar_i_lobby` är egen status med flit: det är det vanligaste
# stället en körning fastnar på, och då ska det synas i gränssnittet vad som
# hänt (ingen har släppt in boten) i stället för ett anonymt "startar".
STATUSAR = ("startar", "vantar_i_lobby", "spelar_in", "stoppar", "klar", "fel")


def _nu() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def ny_id() -> str:
    return uuid.uuid4().hex[:12]


def _fil(sid: str) -> str:
    return os.path.join(settings.sessioner_dir, f"{sid}.json")


def skapa(lank: str, bestallare: str, sprak: str, visningsnamn: str,
          mottagare: str = "") -> dict:
    os.makedirs(settings.sessioner_dir, exist_ok=True)
    sess = {
        "id": ny_id(),
        "lank": lank,
        "bestallare": bestallare,
        "sprak": sprak,
        "visningsnamn": visningsnamn,
        # Adressen transkriptet mejlas till nar motet ar slut. Kommer fran
        # SSO i policy — aldrig fran klienten.
        "mottagare": mottagare,
        "mejlat": None,          # None=inte forsokt, True/False=utfall
        "mejl_forklaring": None,
        "slutorsak": None,
        "status": "startar",
        "skapad": _nu(),
        "andrad": _nu(),
        "fel": None,
        "segment": [],          # [{"n": 1, "text": "...", "sekunder": 30}]
        "stopp_begard": False,
    }
    spara(sess)
    return sess


def spara(sess: dict) -> None:
    """Atomisk skrivning — en halvskriven fil vid omstart ska inte kunna ta
    transkriptet med sig."""
    os.makedirs(settings.sessioner_dir, exist_ok=True)
    sess["andrad"] = _nu()
    mapp = settings.sessioner_dir
    fd, tmp = tempfile.mkstemp(dir=mapp, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(sess, f, ensure_ascii=False, indent=2)
        os.replace(tmp, _fil(sess["id"]))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def hamta(sid: str) -> dict | None:
    try:
        with open(_fil(sid), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def alla() -> list[dict]:
    try:
        namn = sorted(os.listdir(settings.sessioner_dir))
    except OSError:
        return []
    ut = []
    for n in namn:
        if not n.endswith(".json"):
            continue
        s = hamta(n[:-5])
        if s:
            ut.append(s)
    ut.sort(key=lambda s: s.get("skapad", ""), reverse=True)
    return ut


def transkript(sess: dict) -> str:
    delar = sorted(sess.get("segment", []), key=lambda d: d.get("n", 0))
    return "\n".join(d["text"] for d in delar if d.get("text", "").strip()).strip()


def satt_status(sess: dict, status: str, fel: str | None = None) -> dict:
    if status not in STATUSAR:
        raise ValueError(f"okänd status: {status}")
    sess["status"] = status
    if fel is not None:
        sess["fel"] = fel
    spara(sess)
    return sess
