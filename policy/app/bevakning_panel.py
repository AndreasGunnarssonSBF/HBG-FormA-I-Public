"""Granskningspanelen — flera modeller med olika "hattar" innan något skickas (planen §2.10).

Fråga från en pilotanvändare (2026-11-18): "kan jag låta en bevakning gå via 2–3 AI-modeller som
utvärderar med olika hattar, innan den sammanfattar?". Nu kan han: en profil får 1–3 hattar
(namn, instruktion, modell). Efter urvalet läser varje hatt dagens kandidater — det som
nådde tröskeln — och ger en egen relevans och en kommentar. Regeln avgör vad panelen får
göra, och en sista modell kan skriva en sammanfattning av dagen där oenighet sägs ut.

Varför efter urvalet och inte i stället för det: urvalet läser 100+ poster per dag; panelen
läser högst MAX_KANDIDATER. Tre modeller på allt hade tredubblat kostnaden för att
granska brus. Billig sållning först, flera ögon sent (planen: "billig modell tidigt,
frontier-modell sent").

Tre regler:
- **kommentar** — hattarna kommenterar, urvalet bestämmer (standard: ingen träff försvinner
  för att en hatt var tveksam, men läsaren ser tveksamheten).
- **snitt** — relevansen blir medelvärdet av urvalet och hattarna; tröskeln prövas igen.
- **majoritet** — en träff skickas bara om minst hälften av hattarna når tröskeln.

Fel: en hatt som inte svarar räknas inte (den varken fäller eller lyfter något) och det
syns i rapporten och mejlets fot. Svarar INGEN hatt gäller urvalet som förut — en trasig
panel får inte tysta bevakningen (samma princip som larmet i bevakning.py).

Bara modeller som den öppna klassen tillåter (klassning.yaml): bevakningen är öppen del.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date
from typing import Callable
from . import adresser

MAX_HATTAR = 3
MAX_KANDIDATER = 15
REGLER = ("kommentar", "snitt", "majoritet")
# Visningsnamn. Nycklarna MÅSTE finnas bland öppen-klassens tillåtna modeller.
MODELLER = {
    "formai-cloud": "GPT-5.5 (OpenAI)",
    "formai-frontier": "Claude Opus (Anthropic)",
    "formai-coder": "Lokal modell (organisationens server, långsammare)",
}
STANDARDMODELL = adresser.OPPEN_MODELL          # FORMAI_OPEN_MODEL
SAMMANFATTNINGSMODELL = adresser.OPPEN_MODELL

# Färdiga hattar på sidan — en startpunkt, instruktionen går att skriva om.
HATTMALLAR = [
    {"namn": "Skeptikern", "modell": "formai-frontier",
     "instruktion": "Var källkritisk. Är det här verkligt nytt, belagt och mer än marknadsföring "
                    "eller en enskild röst? Sänk relevansen för hype, upprepningar och tunna underlag."},
    {"namn": "Verksamhetsnyttan", "modell": STANDARDMODELL,
     "instruktion": adresser.fyll("Bedöm vad det här konkret betyder för en kommunal verksamhet i [[ORG_ORT]]: "
                    "går det att använda, påverkar det arbetet eller invånarna inom ett år?")},
    {"namn": "Risk och regelverk", "modell": STANDARDMODELL,
     "instruktion": "Se på juridik, dataskydd, informationssäkerhet, upphandling och ekonomi. "
                    "Lyft det som innebär en risk eller ett krav som organisationen måste hantera."},
    {"namn": "Invånarperspektivet", "modell": "formai-frontier",
     "instruktion": adresser.fyll("Bedöm från invånarens håll: blir något bättre, sämre eller mer tillgängligt "
                    "för den som bor, verkar eller vistas i [[ORG_ORT]]?")},
]


def validera(g, fel: list[str]) -> dict:
    """Profilens `granskning` → normaliserad form, eller {} (= ingen panel). Fel läggs i `fel`."""
    if not g:
        return {}
    if not isinstance(g, dict):
        fel.append("granskning måste vara en mappning")
        return {}
    hattar = []
    for i, h in enumerate((g.get("hattar") or [])[:MAX_HATTAR + 1]):
        if not isinstance(h, dict):
            fel.append(f"granskning.hattar[{i}] är inte en mappning")
            continue
        namn = str(h.get("namn") or "").strip()[:40]
        instr = str(h.get("instruktion") or "").strip()[:600]
        modell = str(h.get("modell") or STANDARDMODELL)
        if not namn or not instr:
            fel.append(f"hatt {i + 1}: namn och instruktion behövs")
            continue
        if modell not in MODELLER:
            fel.append(f"hatt {i + 1}: modellen '{modell}' är inte tillåten i den öppna delen")
            continue
        hattar.append({"namn": namn, "instruktion": instr, "modell": modell})
    if len(hattar) > MAX_HATTAR:
        fel.append(f"högst {MAX_HATTAR} hattar")
        hattar = hattar[:MAX_HATTAR]
    regel = str(g.get("regel") or "kommentar")
    if regel not in REGLER:
        fel.append(f"granskning.regel måste vara en av {', '.join(REGLER)}")
        regel = "kommentar"
    if not hattar:
        return {}
    return {"hattar": hattar, "regel": regel, "sammanfatta": bool(g.get("sammanfatta", True))}


def _hatt_prompt(profil: dict, hatt: dict, idag: date) -> str:
    fragor = "\n".join(f"{i}. {f}" for i, f in enumerate(profil.get("fragor") or [], 1)) or "(se beskrivningen)"
    vem = profil.get("beskrivning") or adresser.fyll("en medarbetare i [[ORG_NAMN]]")
    return (
        f"Du sitter i en granskningspanel för en omvärldsbevakning åt {vem}.\n"
        f"DIN ROLL: {hatt['namn']}. {hatt['instruktion']}\n\n"
        f"BEVAKNINGSFRÅGOR:\n{fragor}\n\nDAGENS DATUM: {idag.isoformat()}.\n\n"
        "Ett första urval har redan valt posterna nedan. Bedöm VARJE post ur din roll: hur "
        "relevant är den för bevakningen, sett med dina ögon (0–100)? Utgå bara från det som "
        "står i posten — hitta inte på fakta.\n\n"
        "Svara ENBART med en JSON-array, ett objekt per post, i samma ordning:\n"
        '[{"n":1,"relevans":0-100,"kommentar":"en mening ur din roll"}]')


def _lista(svar: str) -> list[dict]:
    m = re.search(r"\[[\s\S]*\]", svar or "")
    if not m:
        return []
    try:
        v = json.loads(m.group(0))
    except ValueError:
        return []
    return [o for o in v if isinstance(o, dict)] if isinstance(v, list) else []


def _tal(v) -> int | None:
    try:
        return max(0, min(int(float(v)), 100))
    except (TypeError, ValueError):
        return None


def granska(profil: dict, kandidater: list[dict], poster: dict[str, dict], idag: date,
            anropa: Callable[..., tuple[str, str]]) -> dict:
    """Låt panelen läsa kandidaterna. Ändrar dem på plats (fältet `granskning`, ev. ny
    relevans) och returnerar {kandidater, avvisade, sammanfattning, fel, hattar_svar}.

    `poster` = originalposterna per länk — panelen ska läsa källan, inte bara urvalets
    "varför" (beslut på sammanfattning blir sämre, LTH)."""
    g = profil.get("granskning") or {}
    hattar = g.get("hattar") or []
    ut = {"kandidater": kandidater, "avvisade": [], "sammanfattning": "", "fel": [], "hattar_svar": 0}
    if not hattar or not kandidater:
        return ut
    urval = kandidater[:MAX_KANDIDATER]
    rader = []
    for i, o in enumerate(urval, 1):
        p = poster.get(str(o.get("lank") or "")) or {}
        text = (p.get("text") or "")[:700]
        rader.append(f"{i}. [{o.get('kalla') or p.get('kalla') or ''} · {o.get('publicerad') or p.get('publicerad') or 'datum okänt'}] "
                     f"{o.get('titel') or p.get('titel') or ''}" + (f" — {text}" if text else "")
                     + f"\n   Urvalets motivering: {o.get('varfor') or ''}")
    underlag = "Poster:\n" + "\n".join(rader)
    for o in urval:
        o["relevans_urval"] = o["relevans"]
        o["granskning"] = []
    for h in hattar:
        try:
            svar, _ = anropa(h["modell"], _hatt_prompt(profil, h, idag), underlag, 3000, "low")
        except Exception as e:  # noqa: BLE001 — en hatt som faller ska synas, inte fälla körningen
            ut["fel"].append(f"{h['namn']} ({MODELLER.get(h['modell'], h['modell'])}) svarade inte: {type(e).__name__}")
            continue
        lst = _lista(svar)
        if not lst:
            ut["fel"].append(f"{h['namn']} ({MODELLER.get(h['modell'], h['modell'])}) gav inget begripligt svar")
            continue
        ut["hattar_svar"] += 1
        per_n = {}
        for j, v in enumerate(lst, 1):
            n = _tal(v.get("n")) or j
            per_n.setdefault(n, v)
        for i, o in enumerate(urval, 1):
            v = per_n.get(i)
            r = _tal(v.get("relevans")) if v else None
            if r is None:
                continue
            o["granskning"].append({"hatt": h["namn"], "modell": h["modell"], "relevans": r,
                                    "kommentar": str(v.get("kommentar") or "")[:300]})
    if not ut["hattar_svar"]:
        for o in urval:
            o.pop("granskning", None)
            o.pop("relevans_urval", None)
        ut["fel"].append("Ingen hatt i panelen svarade — dagens träffar är urvalets som vanligt.")
        return ut

    troskel = profil["urval"]["troskel"]
    regel = g.get("regel", "kommentar")
    behall = []
    for o in urval:
        bed = [x["relevans"] for x in o["granskning"]]
        if regel == "snitt" and bed:
            o["relevans"] = round((o["relevans_urval"] + sum(bed)) / (1 + len(bed)))
        if regel == "majoritet" and bed:
            ja = sum(1 for r in bed if r >= troskel)
            if ja < math.ceil(len(bed) / 2):
                o["panel_avvisad"] = True
        if regel == "snitt" and o["relevans"] < troskel:
            o["panel_avvisad"] = True
        (ut["avvisade"] if o.get("panel_avvisad") else behall).append(o)
    behall += kandidater[MAX_KANDIDATER:]
    behall.sort(key=lambda o: o["relevans"], reverse=True)
    ut["kandidater"] = behall
    if g.get("sammanfatta") and behall:
        ut["sammanfattning"] = _sammanfatta(profil, behall, idag, anropa, ut["fel"])
    return ut


def _sammanfatta(profil: dict, traffar: list[dict], idag: date, anropa: Callable, fel: list[str]) -> str:
    rader = []
    for i, o in enumerate(traffar[:MAX_KANDIDATER], 1):
        syn = "; ".join(f"{x['hatt']}: {x['relevans']} % — {x['kommentar']}" for x in o.get("granskning") or [])
        rader.append(f"{i}. {o.get('titel') or ''} ({o['relevans']} %). Urvalet: {o.get('varfor') or ''}"
                     + (f"\n   Panelen: {syn}" if syn else ""))
    system = ("Du skriver dagens sammanfattning av en omvärldsbevakning åt "
              f"{profil.get('beskrivning') or 'en medarbetare i Exempelby kommun'}. DAGENS DATUM: {idag.isoformat()}.\n"
              "Skriv 3–5 meningar på svenska: vad är viktigast i dag och varför. Där panelens hattar är "
              "oense, säg det rakt ut. Hitta inte på något som inte står i underlaget. Ingen rubrik, ingen lista.")
    try:
        svar, _ = anropa(SAMMANFATTNINGSMODELL, system, "Dagens träffar:\n" + "\n".join(rader), 1500, "low")
    except Exception as e:  # noqa: BLE001
        fel.append(f"Sammanfattningen kunde inte skrivas: {type(e).__name__}")
        return ""
    return re.sub(r"\s+", " ", svar or "").strip()[:1500]
