"""Onboarding v4 (utvecklarpaketet 2026-11-09): kunskapstest och förbindelse som API.

Utbildningen visas i FormA(I):s eget gränssnitt (forma-ui). Den här modulen äger det
som inte får ligga i webbläsaren: rätta svar, rättningen och förbindelsen.

Innehållet kommer ordagrant ur `innehall/kunskapstest.json` (utvecklarpaketet). Ändra
inte texten här; be innehållsansvarig om en ny version av filen.
"""
from __future__ import annotations

import hashlib
import json
import math
import os

_FIL = os.path.join(os.path.dirname(__file__), "innehall", "kunskapstest.json")

with open(_FIL, encoding="utf-8") as _fh:
    _DATA = json.load(_fh)

FRAGOR: list[dict] = _DATA["questions"]
FORBINDELSE: str = _DATA["pledge"]["text"]
# Versionen är förbindelsetextens fingeravtryck: ändras ett ord blir det en ny version,
# och loggen visar vilken text användaren faktiskt godkände.
FORBINDELSE_VERSION = hashlib.sha256(FORBINDELSE.encode("utf-8")).hexdigest()[:12]


def minsta_antal_ratt() -> int:
    """`ceil(0,8 × antal frågor)`, så att gränsen följer med om antalet ändras."""
    return math.ceil(0.8 * len(FRAGOR))


def test_utan_svar() -> dict:
    """Frågorna som de visas i webbläsaren: utan rätt svar och utan förklaringar."""
    return {
        "titel": _DATA.get("title", "Kunskapstest"),
        "intro": _DATA.get("introText", ""),
        "minsta_antal_ratt": minsta_antal_ratt(),
        "antal": len(FRAGOR),
        "fragor": [
            {"id": q["id"], "text": q["text"], "viktig": bool(q.get("important")),
             "alternativ": [{"id": o["id"], "text": o["text"]} for o in q["options"]]}
            for q in FRAGOR
        ],
    }


def obesvarade(svar: dict) -> list[int]:
    giltiga = {q["id"]: {o["id"] for o in q["options"]} for q in FRAGOR}
    return [qid for qid, alt in giltiga.items() if svar.get(str(qid)) not in alt]


def ratta(svar: dict) -> dict:
    """Rätta ett inlämnat test. `svar` = {fråge-id som text: alternativ-id}.

    Godkänt när minst `minsta_antal_ratt()` är rätt OCH alla frågor märkta Viktig är rätt."""
    ratt = 0
    fel = []
    for q in FRAGOR:
        valt = svar.get(str(q["id"]))
        korrekt = next(o for o in q["options"] if o.get("correct"))
        if valt == korrekt["id"]:
            ratt += 1
            continue
        mitt = next((o for o in q["options"] if o["id"] == valt), None)
        fel.append({
            "id": q["id"], "text": q["text"], "viktig": bool(q.get("important")),
            "ditt_svar": mitt["text"] if mitt else None,
            "ratt_svar": korrekt["text"],
            "forklaring": q.get("explanation") or None,
        })
    missade_viktiga = sum(1 for f in fel if f["viktig"])
    return {
        "ratt": ratt,
        "antal": len(FRAGOR),
        "minsta_antal_ratt": minsta_antal_ratt(),
        "missade_viktiga": missade_viktiga,
        "godkand": ratt >= minsta_antal_ratt() and missade_viktiga == 0,
        "fel": fel,
    }
