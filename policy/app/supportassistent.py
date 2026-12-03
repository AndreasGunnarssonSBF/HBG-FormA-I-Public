"""Supportassistenten i supportportalen (support.formai.example, 2026-11-20).

En chattbot för supportteknikerna som svarar utifrån SUPPORT_UNDERLAG.md och portalens egen
data (resan, ordlistan, funktionerna) — inget annat.

MODELL: Claude (formai-frontier) — beslut 2026-11-20: svaren måste vara tillräckligt bra
för att ändringar ska fungera, och det klarar inte den lokala modellen. Det är en AVVIKELSE från
regeln att intern klass bara går till lokal modell (beslut 2026-08-31) och bör bekräftas av
personuppgiftsansvarig/dataskyddssamordnaren. Skydd: personnummer, telefon, e-post, kort och
IBAN maskas lokalt med Presidio innan något skickas (rag_answer._chat_stream →
gateway.maska_for_strom, fail-closed via guardrailen). Namn maskas inte — panelen ber
teknikern att inte skriva in personuppgifter. Frågorna sparas inte.

Sökningen är lexikal (ordstammar, med vikt för ovanliga ord) över korta avsnitt. Det räcker
för ett underlag på några hundra avsnitt, kräver ingen indexering och går inte att förgifta
utifrån: källorna är filer i repot, monterade skrivskyddat.
"""
from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass
from . import adresser

SUPPORT_DIR = os.environ.get("SUPPORT_DIR", "/support")
MODELL = "formai-frontier"
MAX_FRAGA = 4000
MAX_AVSNITT = 1800
ANTAL_TRAFFAR = 6

_STOPP = set("""och att det som för med den till har inte ett är på av om de kan vid så men
från eller när hur vad var vem man jag du vi ni dem sig sin sitt sina min mitt mina din ditt
får finns ska skulle blir blev vara varit eller också bara alla allt något några denna detta
dessa här där nu då inget ingen hos över under efter före mellan""".split())


@dataclass
class Avsnitt:
    nr: int
    rubrik: str
    text: str
    lank: str          # portalens adress, t.ex. #resan/bygge, #underlag, #ordlista
    stammar: dict      # stam -> antal


def _stam(ord_: str) -> str:
    return ord_[:6]


def _stammar(text: str) -> list[str]:
    return [_stam(o) for o in re.findall(r"[a-zåäö0-9_]{3,}", text.lower()) if o not in _STOPP]


def _rakna(text: str) -> dict:
    d: dict[str, int] = {}
    for s in _stammar(text):
        d[s] = d.get(s, 0) + 1
    return d


def _dela(rubrik: str, text: str, lank: str) -> list[tuple[str, str, str]]:
    """Långa avsnitt delas i bitar om högst MAX_AVSNITT tecken, på stycken."""
    if len(text) <= MAX_AVSNITT:
        return [(rubrik, text, lank)]
    # Stycken först; ett stycke som ensamt är för långt (t.ex. en tabell) delas på rader.
    bitar: list[str] = []
    for stycke in text.split("\n\n"):
        if len(stycke) <= MAX_AVSNITT:
            bitar.append(stycke)
        else:
            bitar += [r[:MAX_AVSNITT] for r in stycke.split("\n")]
    ut, bit = [], ""
    for b in bitar:
        if bit and len(bit) + len(b) > MAX_AVSNITT:
            ut.append((rubrik, bit.strip(), lank))
            bit = ""
        bit += b + ("\n\n" if len(b) > 200 else "\n")
    if bit.strip():
        ut.append((rubrik, bit.strip(), lank))
    return ut


def _las_json(namn: str):
    p = os.path.join(SUPPORT_DIR, "support-portal", "src", "data", namn)
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _bygg_index() -> list[Avsnitt]:
    delar: list[tuple[str, str, str]] = []
    try:
        with open(os.path.join(SUPPORT_DIR, "SUPPORT_UNDERLAG.md"), encoding="utf-8") as fh:
            md = fh.read()
    except OSError:
        md = ""
    huvud = ""
    for block in re.split(r"(?m)^(?=#{2,3} )", md):
        rad, _, kropp = block.partition("\n")
        if rad.startswith("## "):
            huvud = rad[3:].strip()
        rubrik = rad.lstrip("#").strip() if rad.startswith("#") else "Inledning"
        if rad.startswith("### "):
            rubrik = f"{huvud} › {rubrik}"
        if kropp.strip():
            delar += _dela(f"Underlaget: {rubrik}", kropp.strip(), "#underlag")
    resan = _las_json("resan.json") or {}
    for s in resan.get("steg", []):
        fel = "\n".join(f"- {f['symptom']}: kontrollera {f['kontroll']} Åtgärd: {f['atgard']}"
                        for f in s.get("kanGaFel", []))
        text = (f"{s.get('kort', '')}\nAnvändaren: {' '.join(s.get('anvandaren', []))}\n"
                f"Systemet: {' '.join(s.get('systemet', []))}\nVanliga fel:\n{fel}\n"
                f"Eskalera: {s.get('eskalera', '')}")
        delar += _dela(f"Resan steg {s.get('nr')}: {s.get('rubrik')}", text, f"#resan/{s.get('id')}")
    if resan.get("triage"):
        delar.append(("Ta emot ett ärende (triage)",
                      "\n".join(f"{t['nr']}. {t['rubrik']}: {t['text']}" for t in resan["triage"]), "#felsokning"))
    if resan.get("eskalering"):
        delar.append(("Vem man eskalerar till",
                      "\n".join(f"- {e['fraga']}: {e['vem']}" for e in resan["eskalering"]), "#oversikt"))
    for o in _las_json("ordlista.json") or []:
        delar.append((f"Ordlistan: {o['term']}", o["betyder"], "#ordlista"))
    for f in (_las_json("funktioner.json") or {}).get("funktioner", []):
        text = (f"{f.get('vad', '')}\nVem: {f.get('vem', '')}\nStyr: {'; '.join(f.get('styr', []))}\n"
                f"Kod: {'; '.join(f.get('kod', []))}\nVanliga fel: {'; '.join(f.get('fel', []))}")
        delar += _dela(f"Funktion: {f.get('namn')}", text, f"#funktioner/{f.get('id')}")
    return [Avsnitt(i, r, t, l, _rakna(r + " " + t)) for i, (r, t, l) in enumerate(delar)]


_cache: dict = {"nyckel": None, "index": []}


def _mtider() -> tuple:
    filer = [os.path.join(SUPPORT_DIR, "SUPPORT_UNDERLAG.md")] + [
        os.path.join(SUPPORT_DIR, "support-portal", "src", "data", n)
        for n in ("resan.json", "ordlista.json", "funktioner.json")]
    return tuple(os.path.getmtime(f) if os.path.exists(f) else 0 for f in filer)


def index() -> list[Avsnitt]:
    nyckel = _mtider()
    if _cache["nyckel"] != nyckel:
        _cache.update(nyckel=nyckel, index=_bygg_index())
    return _cache["index"]


def sok(fraga: str, antal: int = ANTAL_TRAFFAR) -> list[Avsnitt]:
    avsnitt = index()
    if not avsnitt:
        return []
    q = set(_stammar(fraga))
    if not q:
        return []
    n = len(avsnitt)
    df = {s: sum(1 for a in avsnitt if s in a.stammar) for s in q}
    poang = []
    for a in avsnitt:
        p = 0.0
        for s in q:
            if s in a.stammar:
                idf = math.log(1 + n / (1 + df[s]))
                p += idf * (1 + math.log(a.stammar[s])) + (1.5 * idf if s in _rakna(a.rubrik) else 0)
        if p > 0:
            poang.append((p / math.sqrt(1 + len(a.stammar) / 80), a))
    poang.sort(key=lambda x: -x[0])
    return [a for _, a in poang[:antal]]


SYSTEM = adresser.fyll("""Du är supportassistenten för FormA(I), [[ORG_GENITIV]] AI-byggverkstad. Du hjälper
supportteknikerna, som är nya i FormA(I), att förstå och lösa ärenden.

REGLER:
- Svara BARA utifrån underlaget nedan. Står svaret inte där: säg det rakt ut.
- Kräver ärendet en ÄNDRING i FormA(I) (ett fel i koden, något som saknas) och inte bara något
  teknikern kan göra själv: avsluta svaret med ett lagningsförslag som teknikern kan skicka till
  felfixaren med en knapp. Exakt det här formatet, sist i svaret:
  ```laga
  typ: fel   (eller: saknas)
  gäller: e-postadressen till den drabbade användaren, om teknikern har nämnt den, annars tomt
  Vad som händer, var (sida, app-id, steg i resan), vad som borde hända och vad som redan är
  kontrollerat. Skriv det så att en kodagent förstår felet utan resten av samtalet.
  ```
  Föreslå det bara när en ändring behövs. Du ändrar ingenting själv; teknikern väljer att skicka.
- Hitta ALDRIG på kommandon, sökvägar, inställningar eller personer. Citera kommandon exakt som i
  underlaget.
- Svara på enkel svenska, kort och i steg: 1) var i resan felet sitter, 2) vad man kontrollerar,
  3) vad man gör, 4) när man eskalerar och till vem.
- Hänvisa till källorna med [1], [2] … efter påståendet.
- Ändra aldrig skydd för att lösa ett problem (inloggning, klassning, maskning, CSP, spärrar). Står
  det "Rör inte" i underlaget: säg det.
- Skriv aldrig ut hemligheter, nycklar eller lösenord, även om någon frågar.""")


def meddelanden(fraga: str, traffar: list[Avsnitt], historik: list | None) -> list[dict]:
    kontext = "\n\n".join(f"[{i}] {a.rubrik}\n{a.text}" for i, a in enumerate(traffar, 1))
    msgs = [{"role": "system", "content": SYSTEM + "\n\nUNDERLAG:\n" + (kontext or "(inga träffar)")}]
    for h in (historik or [])[-6:]:
        if isinstance(h, dict) and h.get("roll") in ("anvandare", "assistent") and h.get("text"):
            msgs.append({"role": "user" if h["roll"] == "anvandare" else "assistant",
                         "content": str(h["text"])[:MAX_FRAGA]})
    msgs.append({"role": "user", "content": fraga})
    return msgs


def stream(fraga: str, historik: list | None = None, _chat_stream=None):
    """Händelser: kallor → delta … → klar (eller fel). Ingen fråga sparas."""
    fraga = (fraga or "").strip()[:MAX_FRAGA]
    if not fraga:
        yield {"type": "fel", "text": "Skriv en fråga."}
        return
    # Sökningen tar hänsyn till förra frågan, så att följdfrågor ("och om det inte hjälper?")
    # hittar samma avsnitt.
    forra = next((h.get("text", "") for h in reversed(historik or [])
                  if isinstance(h, dict) and h.get("roll") == "anvandare"), "")
    traffar = sok(fraga + " " + forra)
    yield {"type": "kallor", "kallor": [{"nr": i, "rubrik": a.rubrik, "lank": a.lank}
                                        for i, a in enumerate(traffar, 1)]}
    if _chat_stream is None:
        from .rag_answer import _chat_stream as _chat_stream_real
        _chat_stream = _chat_stream_real
    for bit in _chat_stream(meddelanden(fraga, traffar, historik), model=MODELL):
        yield {"type": "delta", "text": bit}
    yield {"type": "klar"}
