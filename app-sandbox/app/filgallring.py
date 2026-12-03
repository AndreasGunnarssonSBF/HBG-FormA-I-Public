"""Gallring av UNDERLAG som laddats upp i byggda appar (./files).

Bakgrund (2026-09-23): pilotappen för HVB-uppföljning tar emot bemanningsscheman,
personalförteckningar och närvarodata. De ligger kvar i appens fillager tills någon
raderar dem för hand — och ingen gör det. Ett underlag som ingen gallrar blir ett
register ingen beslutat om.

⚠️ FRISTEN ÄR INTE ETT UTVECKLARBESLUT. Den här modulen VERKSTÄLLER en frist som
dataskyddssamordnaren beslutat och som står i `config/gallring.yaml` (uppgiftsslaget
`appfiler`). Står `frist_dagar: null` där raderas ingenting — samma fail-closed som
resten av gallringen: en glömd frist leder till att data BEHÅLLS.

Arkivlagen går före minimeringen: ett underlag som utgör allmän handling ska diarieföras
i verksamhetens system, inte leva vidare i en app. Gallringen här tar bort KOPIAN i
appen, inte originalet.

Motorn i policy anropar `POST /admin/filgallring` (admin-nyckel). Torrkörning är
standard; skarpt läge kräver att anroparen ber om det.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import formaidata_client as hd
from ._common import reg


def _tolka(ts: str | None) -> datetime | None:
    """Tidsstämpel → tidpunkt. Går den inte att tolka BEHÅLLS filen (None)."""
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


async def inventera(dagar: int, nu: datetime | None = None) -> dict:
    """Vilka uppladdade filer har passerat fristen? Läser bara — raderar aldrig."""
    tid = nu or datetime.now(timezone.utc)
    grans = tid - timedelta(days=int(dagar))
    gamla: list[dict] = []
    behallna_otolkbara = 0
    appar = 0
    for a in reg.list():
        pid, nyckel = a.get("project_id"), a.get("project_key")
        if not pid or not nyckel:
            continue
        appar += 1
        status, payload = await hd.proxy("GET", pid, "_files", nyckel)
        if status != 200 or not isinstance(payload, dict):
            continue
        for f in payload.get("files") or []:
            skapad = _tolka(f.get("created_at"))
            if skapad is None:
                behallna_otolkbara += 1
                continue
            if skapad <= grans:
                gamla.append({
                    "app_id": pid,
                    "file_id": f.get("id"),
                    "namn": f.get("name"),
                    "storlek": f.get("size"),
                    "skapad": skapad.isoformat(timespec="seconds"),
                    "alder_dagar": (tid - skapad).days,
                })
    return {
        "appar_genomsokta": appar,
        "gamla": gamla,
        "behallna_otolkbar_tid": behallna_otolkbara,
        "frist_dagar": int(dagar),
    }


async def gallra(dagar: int, torrkorning: bool = True, tak: int = 500,
                 nu: datetime | None = None) -> dict:
    """Radera filer som passerat fristen. Torrkörning är standard.

    `tak` finns för att en felaktig frist (t.ex. 0 dagar) inte ska kunna tömma hela
    fillagret i en enda körning innan någon hinner läsa rapporten.
    """
    rapport = await inventera(dagar, nu)
    kandidater = rapport["gamla"][:tak]
    rapport["tak_traffat"] = len(rapport["gamla"]) > tak
    rapport["torrkorning"] = bool(torrkorning)
    if torrkorning:
        rapport["raderade"] = 0
        return rapport

    raderade = 0
    fel: list[dict] = []
    for post in kandidater:
        a = reg.get(post["app_id"])
        if not a or not a.get("project_key"):
            continue
        status, _ = await hd.proxy("DELETE", post["app_id"],
                                   f"_files/{post['file_id']}", a["project_key"])
        if status == 200:
            raderade += 1
        else:
            fel.append({"app_id": post["app_id"], "file_id": post["file_id"],
                        "status": status})
    rapport["raderade"] = raderade
    rapport["fel"] = fel
    return rapport
