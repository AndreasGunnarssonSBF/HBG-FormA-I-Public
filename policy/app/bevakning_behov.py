"""Behov → utlysningar → projektidéer (Teodors fall, 2026-11-18).

"Ladda upp en verksamhetsplan, låt AI:n hitta behoven, matcha mot utlysningskällor och
föreslå projektidéer som skickas till behovsägaren." Byggt i bevakningsmotorn i stället
för som ett eget flöde — motorn har redan källor, "sedda", urval, panel och leverans:

1. **Behov ur dokument** (`behov_ur_dokument`): texten läses ur PDF/Word, personuppgifter
   maskas (namn, e-post, telefon; personnummer stoppar), och en modell föreslår behov med
   dokumentets egna ord. Dokumentet SPARAS INTE — bara de behov ägaren väljer, i profilen.
2. **Behoven blir bevakningsfrågor.** Fråga n = behov n, så urvalets `"fraga"` säger vilket
   behov en utlysning passar (och trenderna i ./bevakning visar det per behov). Urvalet får
   en egen prompt: utlysningar bedöms på sista ansökningsdag och på om en kommun kan söka.
3. **Projektidéer.** För varje träff skriver en modell en idé (vad, varför just den här
   utlysningen, nästa steg) som mejlas till BEHOVSÄGAREN — inte till alla mottagare — och
   sparas under `_bevakning/<id>/projektideer/<datum>.json`.

Allt i den öppna delen: utlysningar är publika, och behoven är formulerade ur ett dokument
som ska vara publikt (verksamhetsplaner är det normalt). Behovsägarnas adresser går aldrig
till modellen.
"""
from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from datetime import date
from typing import Callable

from . import adresser
from . import bevakning
from .classification import _EPOST, _PNR, _ar_fornamn

MAX_BEHOV = 8
MAX_DOKUMENT_TECKEN = 60000
MAX_FIL_BYTE = 20 * 1024 * 1024
MAX_IDEER = 8
MODELL = adresser.OPPEN_MODELL          # FORMAI_OPEN_MODEL (standard GPT-5.5, pilotbeslut 2026-09-30)


# ---- Profilfältet ------------------------------------------------------------------

def validera(behov, fel: list[str]) -> list[dict]:
    if not behov:
        return []
    if not isinstance(behov, list):
        fel.append("behov måste vara en lista")
        return []
    ut = []
    for i, b in enumerate(behov):
        if not isinstance(b, dict):
            fel.append(f"behov[{i}] är inte en mappning")
            continue
        titel = re.sub(r"\s+", " ", str(b.get("titel") or "")).strip()[:120]
        if not titel:
            continue
        agare = str(b.get("agare") or "").strip().lower()[:120]
        if agare and "@" not in agare:
            fel.append(f"behov {i + 1}: behovsägaren måste vara en e-postadress")
        ut.append({"titel": titel, "beskrivning": re.sub(r"\s+", " ", str(b.get("beskrivning") or "")).strip()[:500],
                   "agare": agare})
    if len(ut) > MAX_BEHOV:
        fel.append(f"högst {MAX_BEHOV} behov per bevakning")
    return ut[:MAX_BEHOV]


def fragor(behov: list[dict]) -> list[str]:
    """Behovet som bevakningsfråga. Numreringen följer behovslistan — det är kopplingen."""
    return [(f"{b['titel']} — {b['beskrivning'][:200]}" if b.get("beskrivning") else b["titel"])[:300]
            for b in behov]


def bygg_prompt(p: dict) -> str:
    behov = "\n".join(f"{i}. {f}" for i, f in enumerate(fragor(p["behov"]), 1))
    vem = p.get("beskrivning") or adresser.fyll("en verksamhet i [[ORG_NAMN]]")
    return (
        f"Du letar EXTERN FINANSIERING åt {vem} — en kommun.\n\n"
        f"STADENS BEHOV (numrerade):\n{behov}\n\n"
        "DAGENS DATUM: {idag}.\n\n"
        "För varje post: är det en utlysning, ett bidrag, ett program, en innovationstävling eller "
        "en samverkansmöjlighet som kan finansiera eller driva något av behoven? Notera först för dig "
        "själv vad posten faktiskt säger, bedöm sedan. Hitta aldrig på fakta.\n"
        "- Bedöm på SISTA ANSÖKNINGSDAG, inte publiceringsdatum. Stängd utlysning = relevans 0.\n"
        "- En kommun måste kunna vara sökande eller partner. Bara för företag eller forskare utan "
        "offentlig part: högst 50.\n"
        "- Vanliga nyheter om ämnet utan pengar eller program att söka: högst 40.\n\n"
        "Svara ENBART med en JSON-array, bara poster med relevans 40 eller mer:\n"
        '{"titel":"","kalla":"","publicerad":"","fraga":<behovets nummer>,"relevans":0-100,'
        '"varfor":"en mening: vad utlysningen ger och varför den passar behovet","sista_dag":"ÅÅÅÅ-MM-DD eller tom","lank":""}\n\n'
        "Relevans: 90+ = öppen, kommunen kan söka och den passar behovet rakt av. 70-89 = tydlig "
        "möjlighet. 40-69 = i utkanten. Inget relevant: svara [].")


# ---- Behov ur dokument ---------------------------------------------------------------

_ORD = r"[A-ZÅÄÖ][a-zåäöéü]+(?:-[A-ZÅÄÖ][a-zåäöéü]+)?"
# Ren lookahead (noll bredd): varje ord prövas som förnamn, även det som var efterled i
# föregående par. Slutet på paret är m.end(2).
_FORE_EFTERNAMN = re.compile(rf"\b(?=({_ORD})\s+({_ORD})\b)")
_TELEFON = re.compile(r"(?<!\d)(?:\+46|0)[\s-]?\d{1,3}(?:[\s-]?\d{2,3}){2,4}(?!\d)")


def rensa_dokument(text: str) -> tuple[str, int]:
    """Maska namn, e-post och telefonnummer. Personnummer maskas inte — de stoppar (se
    behov_ur_dokument): ett styrdokument med personnummer är fel dokument."""
    antal = 0

    def byt(ersatt):
        def f(m):
            nonlocal antal
            antal += 1
            return ersatt
        return f
    text = _EPOST.sub(byt("[e-post]"), text)
    text = _TELEFON.sub(byt("[telefon]"), text)

    # Förnamn + efternamn. Ordparen prövas med lookahead, inte med _NAMN_PAR.sub: där
    # förbrukar "Förvaltningschef Anna" ordet Anna, och "Anna Svensson" blev kvar.
    delar, pos = [], 0
    for m in _FORE_EFTERNAMN.finditer(text):
        if m.start() < pos or not _ar_fornamn(m.group(1)):
            continue
        delar += [text[pos:m.start()], "[namn]"]
        pos = m.end(2)
        antal += 1
    text = "".join(delar) + text[pos:]
    return text, antal


_DOKUMENT_PROMPT = adresser.fyll("""Du läser ett styrdokument från [[ORG_NAMN]], till exempel en verksamhetsplan.
Ta fram de BEHOV, UTMANINGAR och UTVECKLINGSOMRÅDEN som dokumentet beskriver och som skulle kunna
drivas som ett projekt med extern finansiering (utlysningar, bidrag, EU-program, innovationsupphandling).

- Bara sådant som faktiskt står i texten. Hitta inte på behov.
- Konkret före allmänt: "färre fallolyckor i hemtjänsten" hellre än "god kvalitet".
- Högst 10, viktigast först.

Svara ENBART med en JSON-array:
[{"titel":"kort, högst 10 ord","beskrivning":"1–2 meningar med dokumentets egna ord","avsnitt":"var i dokumentet (rubrik eller sida)"}]""")


def behov_ur_dokument(data: bytes, filnamn: str, *, anropa: Callable = bevakning.anropa_gateway,
                      las: Callable | None = None) -> dict:
    """Föreslå behov ur ett uppladdat dokument. Kastar ValueError med ett begripligt besked."""
    if not data:
        raise ValueError("Filen är tom.")
    if las is None:
        from .ingest import extract_text as las
    try:
        res = las(data, filnamn or "dokument")
    except ValueError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"Dokumentet gick inte att läsa ({type(e).__name__}). Pröva PDF eller Word.") from e
    text = re.sub(r"[ \t]+", " ", str(res.get("text") or "")).strip()
    if len(text) < 200:
        raise ValueError("Hittade nästan ingen text i dokumentet. Är det en inskannad bild? Pröva en PDF med text.")
    if _PNR.search(text):
        raise ValueError("Dokumentet innehåller något som liknar ett personnummer. Omvärldsbevakningen är "
                         "öppen del — använd ett publikt styrdokument utan personuppgifter.")
    text, maskerade = rensa_dokument(text)
    kapad = len(text) > MAX_DOKUMENT_TECKEN
    text = text[:MAX_DOKUMENT_TECKEN]
    try:
        svar, finish = anropa(MODELL, _DOKUMENT_PROMPT, text, 6000, "low")
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("AI:n svarade inte just nu. Försök igen om en stund.") from e
    lst = bevakning.json_lista(svar) or []
    behov = []
    for b in lst:
        if isinstance(b, dict) and str(b.get("titel") or "").strip():
            behov.append({"titel": str(b["titel"]).strip()[:120],
                          "beskrivning": str(b.get("beskrivning") or "").strip()[:500],
                          "avsnitt": str(b.get("avsnitt") or "").strip()[:120]})
    if not behov:
        raise RuntimeError("AI:n hittade inga behov i dokumentet. Pröva ett annat dokument, eller skriv behoven själv.")
    return {"behov": behov[:10], "tecken": len(text), "kapad": kapad, "maskerade": maskerade,
            "sidor": res.get("pages")}


# ---- Projektidéer ------------------------------------------------------------------

_IDE_PROMPT = adresser.fyll("""Du hjälper [[ORG_NAMN]] att göra projektidéer av utlysningar. Varje PAR nedan är ett
behov i organisationen och en utlysning som en första bedömning tror passar. Skriv för varje par en kort
projektidé som behovsägaren kan ta ställning till.

- Utgå bara från behovet och utlysningstexten. Hitta inte på belopp, datum eller villkor.
- Står inte sista ansökningsdag i underlaget: lämna sista_dag tom.
- Passar paret inte alls när du läser noga: sätt "passar": false och förklara i varfor.
DAGENS DATUM: {idag}.

Svara ENBART med en JSON-array, ett objekt per par:
[{"n":1,"passar":true,"titel":"projektidéns namn","ide":"2–4 meningar: vad organisationen skulle göra",
"varfor":"varför just den här utlysningen passar behovet","nasta_steg":"1–2 konkreta steg","sista_dag":"ÅÅÅÅ-MM-DD eller tom"}]""")


def projektideer(profil: dict, traffar: list[dict], poster: dict[str, dict], idag: date,
                 anropa: Callable) -> tuple[list[dict], list[str]]:
    """En idé per träff som är kopplad till ett behov. Returnerar (idéer, fel)."""
    behov = profil.get("behov") or []
    par = []
    for o in traffar:
        n = bevakning.fraga_nr(o.get("fraga"))
        if n is None and len(behov) == 1:
            n = 1
        if n is None or not 1 <= n <= len(behov):
            continue
        par.append((behov[n - 1], n, o))
    par = par[:MAX_IDEER]
    if not par:
        return [], []
    rader = []
    for i, (b, _n, o) in enumerate(par, 1):
        p = poster.get(str(o.get("lank") or "")) or {}
        rader.append(f"PAR {i}\nBEHOV: {b['titel']} — {b['beskrivning']}\n"
                     f"UTLYSNING: {o.get('titel') or p.get('titel') or ''} ({o.get('kalla') or p.get('kalla') or ''})\n"
                     f"{(p.get('text') or '')[:900]}\n"
                     f"Första bedömningen: {o.get('varfor') or ''}"
                     + (f" Sista dag enligt bedömningen: {o['sista_dag']}." if o.get("sista_dag") else ""))
    try:
        svar, _ = anropa(MODELL, _IDE_PROMPT.replace("{idag}", idag.isoformat()),
                         "\n\n".join(rader), 5000, "low")
    except Exception as e:  # noqa: BLE001
        return [], [f"Projektidéerna kunde inte skrivas: {type(e).__name__}"]
    lst = bevakning.json_lista(svar)
    if lst is None:
        return [], ["Projektidéerna gick inte att läsa ut ur AI:ns svar."]
    per_n = {}
    for j, v in enumerate(lst, 1):
        if isinstance(v, dict):
            try:
                per_n.setdefault(int(v.get("n") or j), v)
            except (TypeError, ValueError):
                per_n.setdefault(j, v)
    ideer = []
    for i, (b, n, o) in enumerate(par, 1):
        v = per_n.get(i)
        if not v or v.get("passar") is False or not str(v.get("ide") or "").strip():
            continue
        ideer.append({
            "behov_nr": n, "behov": b["titel"], "behovsagare": b.get("agare") or profil["agare"],
            "utlysning": o.get("titel") or "", "lank": bevakning.saker_lank(o.get("lank")),
            "kalla": o.get("kalla") or "", "relevans": o.get("relevans"),
            "titel": str(v.get("titel") or o.get("titel") or "")[:150],
            "ide": str(v.get("ide") or "")[:1200], "varfor": str(v.get("varfor") or "")[:600],
            "nasta_steg": str(v.get("nasta_steg") or "")[:500],
            "sista_dag": str(v.get("sista_dag") or o.get("sista_dag") or "")[:10],
        })
    return ideer, []


def per_agare(ideer: list[dict]) -> dict[str, list[dict]]:
    ut: dict[str, list[dict]] = defaultdict(list)
    for i in ideer:
        ut[i["behovsagare"]].append(i)
    return dict(ut)


def formatera(profil: dict, ideer: list[dict], idag: date) -> dict:
    """Mejlet till EN behovsägare: {amne, text, html}."""
    esc = bevakning.esc
    amne = (f"Projektidé: {ideer[0]['titel']}" if len(ideer) == 1
            else f"{len(ideer)} projektidéer från {profil['namn']}")
    text_delar, kort = [], []
    for i in ideer:
        sista = f"Sista ansökningsdag: {i['sista_dag']}" if i["sista_dag"] else "Sista ansökningsdag: se utlysningen"
        text_delar.append("\n".join([f"## {i['titel']}", f"Behov: {i['behov']}",
                                     f"Utlysning: {i['utlysning']} ({i['kalla']})", sista, "",
                                     i["ide"], "", f"Varför den passar: {i['varfor']}",
                                     f"Nästa steg: {i['nasta_steg']}", f"Länk: {i['lank']}"]))
        lank = i["lank"]
        kort.append(
            '<div style="border:1px solid #e3e5e8;border-radius:10px;padding:16px;margin:0 0 14px;">'
            f'<div style="font-size:12px;font-weight:700;color:#0b5c5c;letter-spacing:.04em;margin:0 0 6px;">BEHOV: {esc(i["behov"]).upper()}</div>'
            f'<div style="font-size:16px;font-weight:600;line-height:1.35;margin:0 0 8px;">{esc(i["titel"])}</div>'
            f'<div style="font-size:13px;color:#5a6570;margin:0 0 10px;"><strong style="color:#1a1a1a;">Utlysning:</strong> '
            f'{esc(i["utlysning"])} · {esc(i["kalla"])} · <strong style="color:#1a1a1a;">Sista dag:</strong> '
            f'{esc(i["sista_dag"] or "se utlysningen")}</div>'
            f'<p style="font-size:14px;line-height:1.5;margin:0 0 8px;">{esc(i["ide"])}</p>'
            f'<p style="font-size:14px;line-height:1.5;margin:0 0 8px;color:#3a4450;"><strong>Varför den passar:</strong> {esc(i["varfor"])}</p>'
            f'<p style="font-size:14px;line-height:1.5;margin:0 0 12px;color:#3a4450;"><strong>Nästa steg:</strong> {esc(i["nasta_steg"])}</p>'
            + (f'<a href="{esc(lank)}" style="display:inline-block;padding:8px 14px;background:#0b5c5c;color:#ffffff;'
               'text-decoration:none;border-radius:6px;font-size:13px;font-weight:600;">Läs utlysningen &rarr;</a>' if lank else "")
            + '</div>')
    ingress = ("Omvärldsbevakningen hittade en utlysning som kan passa ett behov du äger. Idén är ett "
               "AI-förslag att ta ställning till — läs utlysningen innan du går vidare.")
    text = (ingress + "\n\n" + "\n\n".join(text_delar) +
            f"\n\n—\nFormA(I) · omvärldsbevakning · {profil['namn']} · ägare {profil['agare']}")
    html = bevakning._sida(profil, esc("Projektidéer från omvärldsbevakningen"),
                           f"{esc(ingress)} · {idag.isoformat()}", "".join(kort))
    return {"amne": amne, "text": text, "html": html}


def _katalog(pid: str) -> str:
    return os.path.join(bevakning._tillstand_dir(pid), "projektideer")


def spara(pid: str, idag: date, ideer: list[dict]) -> None:
    """Samma dag två gånger lägger till — en idé ska inte försvinna för att körningen gjordes om."""
    vag = os.path.join(_katalog(pid), f"{idag.isoformat()}.json")
    try:
        with open(vag, encoding="utf-8") as fh:
            gamla = json.load(fh)
    except (OSError, ValueError):
        gamla = []
    bevakning._skriv_json(vag, (gamla if isinstance(gamla, list) else []) + ideer)


def lista(pid: str, dagar: int = 180, idag: date | None = None) -> list[dict]:
    idag = idag or date.today()
    k = _katalog(pid)
    if not os.path.isdir(k):
        return []
    grans = date.fromordinal(idag.toordinal() - dagar).isoformat()
    ut = []
    for namn in sorted(os.listdir(k), reverse=True):
        if namn.endswith(".json") and namn[:-5] >= grans:
            try:
                with open(os.path.join(k, namn), encoding="utf-8") as fh:
                    ut += [{**i, "datum": namn[:-5]} for i in json.load(fh) if isinstance(i, dict)]
            except (OSError, ValueError):
                continue
    return ut
