"""Fråga bevakningen — ställ en fråga till allt en bevakning har samlat in.

Maniolas Radar har det (RAG över signalerna), Epigram likaså: bevakningen blir ett arkiv
man kan fråga, inte bara ett mejl som kommer och går. Hos oss finns allt redan: varje
daglogg sparar ALLT som bedömdes med originaltext (dölj, radera inte), och varje cykel
har sin analys och sina beslut. Den här modulen hämtar det som rör frågan och låter
modellen svara MED KÄLLHÄNVISNINGAR.

Varför nyckelordssökning och inte ett vektorindex: underlaget är några tusen rubriker
per bevakning. Ordsökning med svensk stamning räcker, kostar ingenting att hålla i drift
och går att förklara ("hittade 14 poster med 'robot'"). Blir arkiven stora byter vi.

Samma regler som resten av bevakningen: öppen del, frågan kontrolleras mot
personuppgifter, modellen får bara svara ur underlaget och ska säga när det inte räcker.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from . import adresser
from . import bevakning, bevakning_analys as analys, bevakning_tjanst as tj

MODELL = adresser.OPPEN_MODELL          # FORMAI_OPEN_MODEL (standard GPT-5.5, pilotbeslut 2026-09-30)
DAGAR = 180                 # hur långt bakåt i dagloggarna frågan når
MAX_POSTER = 30             # poster in i svaret — mest träffsäkra först

_STOPPORD = set("""och att det som för med den till är på av har inte ett ska kan om vi de
jag du hur vad vilka vilken vilket när var finns fanns någon något några alla mer mest sig
sin sina från eller men också bara efter under över inom mellan detta denna dessa the and
for with what how which who when are was were have has into about from this that
gör göra görs gjort händer hänt hända senaste veckan veckor andra annat finns""".split())
_KORTA = {"ai", "it", "eu", "ux", "vr", "ar", "5g"}      # tvåbokstavsord som bär betydelse


def ord_i(text: str) -> list[str]:
    """Sökord ur en fråga: små bokstäver, utan stoppord, stammade grovt (5 tecken räcker
    för att 'robotar', 'robotarna' och 'robotisering' ska hitta varandra)."""
    ut = []
    for o in re.findall(r"[a-zåäöéü0-9]{2,}", (text or "").lower()):
        if len(o) == 2 and o not in _KORTA:
            continue
        if o not in _STOPPORD:
            ut.append(o[:5] if len(o) > 5 else o)
    return list(dict.fromkeys(ut))


def _poang(rad: dict, sokord: list[str]) -> float:
    rubrik = f"{rad.get('titel', '')} {rad.get('originaltitel', '')}".lower()
    ovrigt = f"{rad.get('text', '')} {rad.get('varfor', '')} {rad.get('kalla', '')}".lower()
    p = 0.0
    for o in sokord:
        # Ordgräns i början: "rss" ska inte hitta "Larsson" (se reference_delstrang_ar_inte_ord).
        # Korta ord (AI, EU) kräver ordgräns i båda ändar — annars är "ai" en del av "aim".
        slut = r"(?![a-zåäö0-9])" if len(o) <= 2 else ""
        m = re.compile(rf"(?<![a-zåäö0-9]){re.escape(o)}{slut}")
        p += 2 * len(m.findall(rubrik)) + len(m.findall(ovrigt))
    if p and rad.get("status") == "traff":
        p += 1                                   # sådant som nådde tröskeln väger lite tyngre
    return p


def sok(pids: list[str], fraga: str, dagar: int = DAGAR) -> list[dict]:
    """De poster i bevakningarnas arkiv som bäst matchar frågan. Utan en enda ordträff
    (frågor som "vad har hänt senaste veckan?") blir underlaget de senaste träffarna."""
    sokord = ord_i(fraga)
    rader = [r | {"bevakning": pid} for pid in pids for r in bevakning.las_traffar(pid, dagar)]
    sett, unika = set(), []
    for r in rader:
        nyckel = r["lank"] or r["titel"]
        if nyckel and nyckel not in sett and r["betyg"] >= 0:
            sett.add(nyckel)
            unika.append(r)
    poangsatta = [(p, r) for r in unika if (p := _poang(r, sokord)) > 0]
    if poangsatta:
        poangsatta.sort(key=lambda x: (x[0], x[1]["datum"]), reverse=True)
        return [r for _, r in poangsatta[:MAX_POSTER]]
    return [r for r in unika if r["status"] == "traff"][:MAX_POSTER]


def _analyser_och_beslut(pids: list[str]) -> str:
    """De senaste analysernas sammanfattningar och besluten — så att frågan "vad
    bestämde vi om X?" går att besvara, inte bara "vad skrevs om X?"."""
    delar = []
    for pid in pids:
        for c in analys.lista_cykler(pid)[:3]:
            cykel = analys.las_cykel(pid, c["id"]) or {}
            if cykel.get("sammanfattning"):
                delar.append(f"- Analys {c['fran']} – {c['till']}: {cykel['sammanfattning'][:400]}")
        for b in analys.alla_beslut(pid)[:10]:
            delar.append(f"- Beslut {b.get('tid', '')[:10]} om \"{b['rubrik'][:120]}\": {b['beslut']}"
                         + (f" ({b['motivering'][:150]})" if b.get("motivering") else ""))
    return "\n".join(delar)


_PROMPT = adresser.fyll("""Du svarar på frågor om en omvärldsbevakning åt en medarbetare i [[ORG_NAMN]].
DAGENS DATUM: {idag}.

Underlaget är poster som bevakningen har samlat in (numrerade: källa, datum, rubrik, ibland
ett utdrag) och bevakningens senaste analyser och beslut. Svara BARA utifrån underlaget.
Hitta inte på fakta, siffror eller källor. Hänvisa till posterna med deras nummer. Räcker
underlaget inte: säg det rakt ut och föreslå vad som kunde bevakas för att få svar.

Svara ENBART med JSON, ingen text före eller efter:
{{"svar":"2–8 meningar","kallor":[1,2],"saknas":"vad underlaget inte räcker till, eller tom sträng"}}""")


def fraga(pids: list[str], fragan: str, *, anropa: Callable | None = None,
          idag: str | None = None) -> dict:
    from datetime import date
    anropa = anropa or bevakning.anropa_gateway      # vid anropet, inte vid import (testbart)
    fragan = (fragan or "").strip()[:500]
    if len(fragan) < 3:
        raise ValueError("Skriv en fråga.")
    tj.krav_oppen(fragan)
    poster = sok(pids, fragan)
    kontext = _analyser_och_beslut(pids)
    if not poster and not kontext:
        return {"svar": "Bevakningen har inte samlat in något ännu — det finns inget att svara ur.",
                "kallor": [], "saknas": "", "underlag": 0, "sokord": ord_i(fragan)}
    lista = "\n".join(
        f"{i}. [{r['kalla']} · {r['publicerad'] or r['datum']}] {r['originaltitel'] or r['titel']}"
        + (f" — {r['text'][:300]}" if r.get("text") else (f" — {r['varfor']}" if r.get("varfor") else ""))
        for i, r in enumerate(poster, 1))
    anv = f"FRÅGA: {fragan}\n\nPOSTER:\n{lista or '(inga poster matchade)'}"
    if kontext:
        anv += f"\n\nANALYSER OCH BESLUT:\n{kontext}"
    svar, _ = anropa(MODELL, _PROMPT.format(idag=idag or date.today().isoformat()), anv, 6000, "low")
    m = re.search(r"\{[\s\S]*\}", svar or "")
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not str(data.get("svar") or "").strip():
        raise RuntimeError("Svaret gick inte att läsa ut. Försök igen om en stund.")
    nr = [n for n in (data.get("kallor") or []) if isinstance(n, int) and 1 <= n <= len(poster)]
    return {"svar": str(data["svar"])[:3000], "saknas": str(data.get("saknas") or "")[:600],
            "underlag": len(poster), "sokord": ord_i(fragan),
            "kallor": [{"n": n, "titel": poster[n - 1]["originaltitel"] or poster[n - 1]["titel"],
                        "lank": poster[n - 1]["lank"], "kalla": poster[n - 1]["kalla"],
                        "publicerad": poster[n - 1]["publicerad"] or poster[n - 1]["datum"]}
                       for n in dict.fromkeys(nr)]}
