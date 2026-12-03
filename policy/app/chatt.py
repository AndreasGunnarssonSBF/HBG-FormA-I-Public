"""Enkel chatt — för den som bara vill prata med en AI, utan att bygga en app.

**Varför den här modulen finns:** chatt är den vanligaste och mest frekventa
AI-användningen som finns. Byggd naivt mot den lokala modellen blir den därför också
det som sänker plattformen: en L4 mättas av EN ström (~20 tok/s totalt, uppmätt
2026-09-07), så tio samtidiga chattare betyder tio gångers latens för alla.

Därför ruttar chatten mellan lokal och moln — och gör det enligt samma regel som
resten av FormA(I):

    Användaren väljer AVSIKT. Klassningen sätter GOLVET. Golvet kan aldrig kringgås.

- **Öppet läge** → molnmodell (`formai-frontier`). Skalar obehindrat; här hamnar de
  flesta vardagsfrågor ("skriv om den här texten", "förklara X").
- **Internt läge** → lokal modell. Allt stannar på organisationens server.
- **Oavsett val:** hittar klassningen signaler om personuppgifter eller känsliga
  uppgifter i meddelandet tvingas svaret till den lokala modellen och användaren
  får veta varför. Det är den asymmetriska riktningsregeln (F-11): eskalera
  autonomt, de-eskalera aldrig tyst.

**Ingen historik sparas.** Konversationen lever i webbläsaren och skickas med varje
fråga; servern lagrar ingenting. Det gör chatten fri från de gallrings- och
registerfrågor som en sparad chatthistorik hade dragit med sig.
"""
from __future__ import annotations

import os
import re

from . import adresser
from . import classification, rag_answer

# Hur många meddelanden bakåt som får följa med (skydd mot att kontexten skenar).
MAX_HISTORIK = int(os.getenv("CHATT_MAX_HISTORIK", "12"))
MAX_TECKEN = int(os.getenv("CHATT_MAX_TECKEN", "8000"))

SYSTEM_PROMPT = (
    adresser.fyll("Du är FormA(I):s assistent för medarbetare i [[ORG_NAMN]]. Svara på svenska, "
    "kort och konkret, i klarspråk. Är du osäker: säg det i stället för att gissa. "
    "Du har inte tillgång till organisationens interna system eller dokument i den här chatten — "
    "hänvisa till FormA(I):s andra funktioner (Fråga intranätet, Fråga SharePoint) när "
    "frågan gäller organisationens eget material.")
)


def _lokal_modell() -> str:
    """Den lokala modellen enligt klassningspolicyn (aldrig hårdkodad här)."""
    return classification.decide_model(classification.DataClass.INTERNAL).default_model


def _historiktext(historik: list[dict] | None) -> str:
    """Texten i den historik som FAKTISKT skickas med (samma urval som _bygg_meddelanden)."""
    return "\n".join(m["content"] for m in _bygg_meddelanden("", historik)[1:-1])


def valj_modell(meddelande: str, oppet_lage: bool,
                historik: list[dict] | None = None) -> dict:
    """Avgör vilken modell som ska svara, och varför.

    Returnerar `{modell, klass, tvingad_lokal, orsak}`. `tvingad_lokal` är sant när
    användaren bad om öppet läge men innehållet drog ned det — då ska gränssnittet
    tala om det, inte tyst byta modell bakom ryggen på människan.

    HELA SAMTALET KLASSAS, inte bara den nya frågan (kodgenomgången 2026-11-21, K-1).
    Historiken skickas med till modellen, så den måste också klassas: förut kunde ett
    ärende med namn och hälsouppgifter (som tvingades lokalt) följas av "kan du göra
    texten kortare?" i öppet läge — och då gick hela historiken till molnmodellen.
    Maskningen tar bara identifierare (personnummer, telefon, e-post), inte namn eller
    hälsa. Har samtalet en gång haft personuppgifter stannar det alltså lokalt.
    """
    signaler = classification.detect_signals(meddelande or "")
    kansligt = signaler.get("sensitive") or []
    personuppgift = signaler.get("personal") or []
    fran_historiken = False
    if not (kansligt or personuppgift) and historik:
        h = classification.detect_signals(_historiktext(historik))
        kansligt = h.get("sensitive") or []
        personuppgift = h.get("personal") or []
        fran_historiken = bool(kansligt or personuppgift)

    if kansligt or personuppgift:
        klass = (classification.DataClass.SENSITIVE if kansligt
                 else classification.DataClass.PERSONAL)
        traffar = ", ".join(kansligt or personuppgift)
        var = "Samtalet innehåller tidigare" if fran_historiken else "Meddelandet innehåller"
        return {
            "modell": classification.decide_model(klass).default_model,
            "klass": klass.value,
            "tvingad_lokal": bool(oppet_lage),
            "orsak": (f"{var} ord som tyder på {klass.value} "
                      f"({traffar}) → svaret ges av AI:n på organisationens egen server."
                      + (" Börja ett nytt samtal för att använda den snabbare AI:n igen."
                         if fran_historiken and oppet_lage else "")),
        }

    if oppet_lage:
        beslut = classification.decide_model(classification.DataClass.OPEN)
        return {
            "modell": beslut.default_model,
            "klass": classification.DataClass.OPEN.value,
            "tvingad_lokal": False,
            "orsak": "Öppet läge: inga signaler om personuppgifter → molnmodell (snabbare).",
        }

    return {
        "modell": _lokal_modell(),
        "klass": classification.DataClass.INTERNAL.value,
        "tvingad_lokal": False,
        "orsak": "Internt läge: svaret ges av AI:n på organisationens egen server.",
    }


def _bygg_meddelanden(fraga: str, historik: list[dict] | None) -> list[dict]:
    """Systemprompt + beskuren historik + den nya frågan."""
    ut: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for m in (historik or [])[-MAX_HISTORIK:]:
        roll = m.get("role")
        text = (m.get("content") or "")[:MAX_TECKEN]
        if roll in ("user", "assistant") and text:
            ut.append({"role": roll, "content": text})
    ut.append({"role": "user", "content": (fraga or "")[:MAX_TECKEN]})
    return ut


# Ord som kopplar in omvärldsbevakningens verktyg. Verktygsanrop kan inte strömmas, så
# vanliga frågor ska INTE betala för dem — bara de som handlar om bevakningen.
_BEVAKNINGSORD = re.compile(r"bevak|omvärld|omvarld|snabbrapport|lägesbild|\bkäll|träff", re.IGNORECASE)


def verktyg_galler(fraga: str, val: dict, epost: str | None) -> bool:
    """Bevakningens verktyg i chatten: bara i den öppna delen (svaret ges redan av
    molnmodellen), bara för en inloggad användare, bara med funktionen påslagen och
    öppnad för den användaren, och bara när frågan handlar om bevakning."""
    from . import funktioner, funktionsgrupper
    return (bool(epost) and val.get("klass") == classification.DataClass.OPEN.value
            and not val.get("tvingad_lokal") and funktioner.ar_pa("bevakning")
            and funktionsgrupper.har_tillgang("bevakning", epost)
            and bool(_BEVAKNINGSORD.search(fraga)))


def stream(fraga: str, historik: list[dict] | None = None, oppet_lage: bool = False,
           epost: str | None = None):
    """Strömmande chattsvar (SSE-händelser, samma format som övriga agenter).

    Första händelsen är alltid `modell` — gränssnittet visar vilken AI som svarar och
    varför INNAN texten börjar komma, så att valet är synligt medan man läser svaret.
    """
    fraga = (fraga or "").strip()
    if not fraga:
        yield {"type": "error", "reason": "Skriv något först."}
        return

    val = valj_modell(fraga, oppet_lage, historik)
    yield {"type": "modell", **val}

    meddelanden = _bygg_meddelanden(fraga, historik)
    if verktyg_galler(fraga, val, epost):
        from . import bevakning_verktyg
        try:
            yield from bevakning_verktyg.samtal(meddelanden, val["modell"], epost)
        except Exception as e:  # noqa: BLE001
            yield {"type": "error", "reason": f"Kunde inte svara just nu ({type(e).__name__})."}
            return
        yield {"type": "done", "model": val["modell"]}
        return
    nagot = False
    try:
        for bit in rag_answer._chat_stream(meddelanden, model=val["modell"]):
            nagot = True
            yield {"type": "token", "text": bit}
    except Exception as e:  # noqa: BLE001 — vänligt fel, aldrig stacktrace mot användaren
        if not nagot:
            yield {"type": "error", "reason": f"Kunde inte svara just nu ({type(e).__name__})."}
            return
    yield {"type": "done", "model": val["modell"]}
