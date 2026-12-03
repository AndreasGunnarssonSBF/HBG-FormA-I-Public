"""Behörighet per post (2026-11-20, plan: PLAN_behorighet_per_post_och_extern_proxy.md, del A).

Varje samling i en app (`./data/<samling>`) kan få en regel. Servern bestämmer och appen
följer: låsen ligger i data-proxyn och peer-proxyn, aldrig i appens egen kod.

| Regel                    | Läsa                  | Skapa          | Ändra och radera           |
|--------------------------|-----------------------|----------------|----------------------------|
| delad (standard)         | alla med åtkomst      | alla           | alla                       |
| alla_laser_egna_andrar   | alla                  | alla           | egna, eller `hantera`      |
| alla_laser_roller_andrar | alla                  | bara `hantera` | bara `hantera`             |
| egna                     | egna, eller `se_alla` | alla           | egna, eller `hantera`      |
| inlamning                | bara `se_alla`        | alla           | bara `hantera`             |
| bara_roller              | bara `se_alla`        | bara `hantera` | bara `hantera`             |

Det man inte får se finns inte: en post man inte får läsa ser ut precis som en post som inte
finns, och en lista man inte får läsa är tom. Bara när man försöker skapa något man inte
får svarar servern 403, och likaså när man försöker ändra en post man ser men inte får
ändra (`alla_laser_roller_andrar`).

Fail-closed: en okänd regel nekar allt.
"""
from __future__ import annotations

import json as _json
import re as _re
from dataclasses import dataclass

DELAD = "delad"
REGLER = (DELAD, "alla_laser_egna_andrar", "alla_laser_roller_andrar", "egna", "inlamning", "bara_roller")

# Regler där vanliga användare inte får se andras poster. Används för att dölja
# samlingens antal poster i `_collections`.
DOLJER_ANDRAS = ("egna", "inlamning", "bara_roller")


@dataclass(frozen=True)
class Beslut:
    utfall: str            # "tillat" | "filtrera" | "tom" | "finns_inte" | "nekad"
    meddelande: str = ""


TILLAT = Beslut("tillat")
FILTRERA = Beslut("filtrera")         # bara egna poster: formai-data filtrerar på skaparen
TOM = Beslut("tom")                   # lista: tom, som om samlingen saknade poster
FINNS_INTE = Beslut("finns_inte")     # en post: som om den inte fanns


def beslut(regel: str, metod: str, har_post_id: bool, se_alla: bool, hantera: bool) -> Beslut:
    """Vad får den här personen göra med den här samlingen?"""
    metod = metod.upper()
    if regel == DELAD:
        return TILLAT
    if regel not in REGLER:
        return Beslut("nekad", "Samlingen har en okänd behörighetsregel. Kontakta appens ägare.")

    if metod == "GET":
        if regel in ("alla_laser_egna_andrar", "alla_laser_roller_andrar") or se_alla:
            return TILLAT
        if regel == "egna":
            return FILTRERA
        return FINNS_INTE if har_post_id else TOM          # inlamning, bara_roller

    if metod == "POST":
        if regel in ("bara_roller", "alla_laser_roller_andrar") and not hantera:
            return Beslut("nekad", "Bara personer med en roll i appen får lägga till här.")
        return TILLAT

    # PUT och DELETE
    if hantera:
        return TILLAT
    if regel in ("alla_laser_egna_andrar", "egna"):
        return FILTRERA
    if regel == "alla_laser_roller_andrar":                 # posten syns, så 403 och inte 404
        return Beslut("nekad", "Alla kan läsa här, men bara personer med en roll i appen får ändra.")
    return FINNS_INTE                                       # inlamning, bara_roller


# ---- Förslag från bygget (steg 3) ----------------------------------------------------
# AI:n får FÖRESLÅ regler i `formai-behorighet.json` i appens källkod. Filen aktiverar
# ingenting: fliken Behörighet visar förslaget och ägaren bekräftar. Innehållet kommer
# från en modell och behandlas som otillförlitlig indata — bara kända regler, giltiga
# samlingsnamn och korta texter släpps igenom.
FORSLAGSFIL = "formai-behorighet.json"
_SAMLING = _re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def _text(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def las_forslag(text: str | None) -> dict:
    """Tolka förslagsfilen. Trasig eller saknad fil → inga förslag (aldrig ett fel)."""
    tomt = {"forslag": [], "roller": []}
    if not text:
        return tomt
    try:
        d = _json.loads(text)
    except ValueError:
        return tomt
    if not isinstance(d, dict):
        return tomt
    forslag, sedda = [], set()
    for f in (d.get("forslag") if isinstance(d.get("forslag"), list) else [])[:20]:
        if not isinstance(f, dict):
            continue
        samling, regel = str(f.get("samling") or ""), str(f.get("regel") or "")
        if not _SAMLING.match(samling) or regel not in REGLER or regel == DELAD or samling in sedda:
            continue
        sedda.add(samling)
        forslag.append({"samling": samling, "regel": regel, "varfor": _text(f.get("varfor"), 200)})
    roller, rsedda = [], set()
    for r in (d.get("roller") if isinstance(d.get("roller"), list) else [])[:10]:
        if not isinstance(r, dict):
            continue
        namn = _text(r.get("roll"), 60)
        if not namn or namn.lower() in rsedda:
            continue
        rsedda.add(namn.lower())
        roller.append({"roll": namn, "se_alla": r.get("se_alla") is True, "hantera": r.get("hantera") is True})
    return {"forslag": forslag, "roller": roller}
