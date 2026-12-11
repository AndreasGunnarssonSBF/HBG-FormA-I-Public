"""Hjälp till den lokala byggmodellen: plan före koden, granskning efter, och modellens egna samplingvärden.

Bakgrund (förbättringsprovet 2026-12-11): Qwen4-35B-A3B är tre gånger snabbare än
Qwen3.8-27B men skriver appar som domarna ger lägre betyg – oftast för att delar av beställningen saknas.
Det som provas här kostar ingen data: allt körs på den LOKALA modellen (formai-coder), så klassningen och
regeln att intern information och personuppgifter stannar lokalt är oförändrade. Molnmodellerna rörs inte.

  LOKAL_PLANERING   "" (av) | none | low | medium | high – en byggplan före koden; värdet är modellens
                    reasoning_effort för planen. Bara nya appar (ingen historik).
  LOKAL_GRANSKNING  true – efter svaret granskar modellen sin app mot beställningen och skriver om de filer
                    som behöver det, innan filerna skickas till webbläsaren.
  LOKAL_BYGG_SAMPLING  "" (bygget som förut, temperature 0.2) | qwen | qwen-utan-straff | JSON-objekt.
  LOKAL_BYGG_RESONEMANG  "" | low | medium | high – modellen tänker innan den skriver koden; svarstaket höjs
                    med RESONEMANG_EXTRA_TOKENS.
  LOKAL_KODKOLL     true – appens kod kontrolleras mot kända felmönster (kodkoll.py: datum, ref, ljudfil,
                    importer, odefinierade namn); fynden går samma väg som språkkollens.
  LOKAL_SPRAKKOLL   true – appens svenska gränssnittstext kontrolleras mot en lokal ordlista (sprakkoll.py);
                    fynden läggs i granskningen, eller får en egen språkrunda om granskningen är av.
  LOKAL_RECEPT      true – byggrecept för apptypen (app/recept/, skrivna i förväg utan användardata) läggs
                    efter systemprompten. Matchningen sker här, lokalt, på hela ord.

Allt är av som standard. Ett fel i planen eller granskningen fäller aldrig bygget: då byggs appen som förut.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from functools import lru_cache

import httpx

# Qwens rekommendation för icke-tänkande läge (modellkortet Qwen/Qwen4-35B-A3B-FP8, 2026-12):
# temperature 0.7, top_p 0.8, top_k 20, min_p 0, presence_penalty 1.5. top_k/min_p är inte
# OpenAI-parametrar och går därför i extra_body (LiteLLM skickar dem vidare till vLLM).
SAMPLING_FORVAL: dict[str, dict] = {
    "qwen": {"temperature": 0.7, "top_p": 0.8, "presence_penalty": 1.5,
             "extra_body": {"top_k": 20, "min_p": 0.0}},
    # Kod upprepar legitimt samma ord (className, import …); presence_penalty kan straffa det.
    "qwen-utan-straff": {"temperature": 0.7, "top_p": 0.8,
                         "extra_body": {"top_k": 20, "min_p": 0.0}},
}


# Bara samplingnycklar släpps igenom: ett JSON-värde får aldrig kunna byta modell, meddelanden eller
# guardrails (maskningen räknas på den modell klassningen valde, inte på det som står i payloaden).
TILLATNA_NYCKLAR = {"temperature", "top_p", "presence_penalty", "frequency_penalty", "extra_body"}
TILLATNA_EXTRA = {"top_k", "min_p", "repetition_penalty"}


def sampling(varde: str) -> dict:
    v = (varde or "").strip()
    if not v:
        return {}
    if v in SAMPLING_FORVAL:
        d = json.loads(json.dumps(SAMPLING_FORVAL[v]))
    else:
        try:
            d = json.loads(v)
        except ValueError:
            return {}
        if not isinstance(d, dict):
            return {}
    ut = {k: d[k] for k in d if k in TILLATNA_NYCKLAR and k != "extra_body"}
    if isinstance(d.get("extra_body"), dict):
        ut["extra_body"] = {k: x for k, x in d["extra_body"].items() if k in TILLATNA_EXTRA}
    return ut


PLAN_INSTRUKTION = """Skriv INGEN kod nu. Gör först en byggplan för appen ovan, på svenska, högst 350 ord, med exakt de här rubrikerna:

KRAV – en numrerad lista. Varje sak beställningen ber om blir en egen punkt, med beställningens egna ord. Lägg sedan till det en användare tar för givet: vad som visas innan det finns data, medan något laddas och när något går fel.
FLÖDE – vad användaren ser och gör, steg för steg.
DATA – varje ./data-samling med fält (namnen på engelska utan å/ä/ö, t.ex. bookings, date, amount), och vilken testdata som ska finnas från start (minst 5 realistiska poster om appen visar en lista, ett diagram eller bokningar). Skriv "ingen" om appen inte sparar något.
FILER – varje fil med sökväg (engelska namn) och vad den ansvarar för. Håll App.jsx liten; dela upp i komponenter.
KONTROLL – tre saker som måste fungera när appen öppnas första gången.

Skriv bara planen."""

PLAN_INLEDNING = ("\n\nBYGGPLAN (gjord före koden – följ den; varje punkt under KRAV ska finnas och fungera i appen, "
                  "och DATA:s testdata ska finnas från start):\n")

GRANSKNING_INSTRUKTION = """Granska nu appen du just skrev mot beställningen{plan}, som en noggrann testare som öppnar den för första gången:
1. Gå igenom varje krav i beställningen. Finns det, och fungerar det på riktigt (inte bara en knapp eller en platshållare)?
2. Visar appen något vettigt direkt – testdata där beställningen vill ha data, text när en lista är tom, laddning och fel?
3. Finns kodfel: variabler som inte är definierade, importer av filer eller exporter som inte finns, fel sökvägar, datum som jämförs som text mot Date, toISOString() för ett datum (förskjuts ett dygn)?
4. Är all text i gränssnittet korrekt svenska (stavning, å ä ö, inga engelska ord)?

Är allt rätt: svara bara OK.
Annars: skriv EN mening om vad du rättar, och sedan HELA de filer du ändrar eller lägger till, i samma <boltAction type="file" filePath="...">-format som förut. Skriv inte om filer som redan är rätt."""


# Regler mot det som domarna oftast hittade i Qwen4:s appar (felmönsteranalysen 2026-12-11): krav som
# försvinner när modellen bygger ut, datumbuggar, en canvas som renderas villkorligt, engelska ord i UI:t.
TILLAGG_SYSTEM = """

EXTRA REGLER FÖR DEN LOKALA MODELLEN (följ dem):
- Kärnfunktionen först. Bygg exakt det beställningen ber om innan du lägger till något eget; lägg inte till val som riskerar kärnan.
- Använd beställningens exakta namn när den anger dem: fältnamn, endpoints, format (t.ex. multipart/form-data med fältet 'file').
- Ber beställningen om testdata, eller visar appen listor, diagram eller bokningar: lägg in minst 5 realistiska poster som syns direkt.
- Datum: räkna med lokala datum som 'YYYY-MM-DD'-strängar (bygg dem med getFullYear/getMonth/getDate); använd aldrig toISOString() för en dag, och jämför aldrig Date-objekt med strängar.
- Ett element med ref (canvas, video, input) renderas alltid – dölj det med CSS, villkorsrendera det inte.
- All text i gränssnittet på korrekt svenska med å, ä och ö. Inga engelska ord.
- Namn du väljer själv (variabler, funktioner, komponenter, filer, samlingar, fält) skrivs på engelska utan å, ä och ö.
- Varje variabel och funktion du använder måste vara definierad; varje import måste peka på en fil du skriver."""


# ~12k tokens svar: systemprompt (~16k) + beställning + plan + svar + ett nytt svar på upp till 16k ryms
# då i vLLM:s 64k-fönster. Längre svar levereras ogranskade.
MAX_GRANSKAT_SVAR = 48_000

# Tänkandet räknas mot svarstaket (16k för den lokala modellen). Kontexten är 64k: systemprompt ~16k +
# beställning + 16k svar + 12k tänkande ryms.
RESONEMANG_EXTRA_TOKENS = 12_288

# Texten användaren ser medan planen och granskningen pågår (SSE-eventet 'steg' i generate.py).
# Skriven för en medarbetare utan teknisk bakgrund: vad som händer, att det tar en stund och att
# inget har hängt sig. Inga modellnamn.
STEG_TEXT = {
    "planerar": "AI:n planerar appen utifrån din beskrivning innan den börjar skriva koden. "
                "Det tar en liten stund.",
    "granskar": "AI:n kontrollerar appen mot din beskrivning och rättar det som saknas. "
                "Det tar en liten stund – appen visas när kontrollen är klar.",
}


async def anropa(url: str, headers: dict, payload: dict, timeout: float = 600.0) -> tuple[str, str | None]:
    """Ett icke-strömmat anrop till gatewayen. Returnerar (text, finish_reason)."""
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(url, json={**payload, "stream": False}, headers=headers)
        r.raise_for_status()
        ch = (r.json().get("choices") or [{}])[0]
        return (ch.get("message") or {}).get("content") or "", ch.get("finish_reason")


async def med_keepalive(coro, intervall: float = 15.0):
    """Kör `coro` och ger ": keepalive" var 15:e sekund så att webbläsarens vakt inte bryter
    medan planen eller granskningen pågår. Sista värdet som ges är ("klart", resultat)."""
    t = asyncio.ensure_future(coro)
    try:
        while True:
            done, _ = await asyncio.wait({t}, timeout=intervall)
            if done:
                yield ("klart", t.result())
                return
            yield ": keepalive\n\n"
    finally:
        if not t.done():
            t.cancel()


def plan_payload(model: str, msgs: list[dict], effort: str, user: str | None) -> dict:
    p = {"model": model, "messages": msgs + [{"role": "user", "content": PLAN_INSTRUKTION}],
         "max_tokens": 6000 if effort in ("low", "medium", "high") else 1500, "temperature": 0.3,
         "reasoning_effort": effort or "none"}
    if user:
        p["user"] = user
    return p


FYND_INSTRUKTION = """Rätta det som de lokala kontrollerna hittade i appen.

{fynd}

Skriv EN mening om vad du rättar, och sedan HELA de filer du ändrar, i samma <boltAction type="file" filePath="...">-format som förut. Ändra bara det fynden gäller – inget annat. Är ett fynd inget fel: låt det stå. Är inget fel: svara bara OK."""


def granskning_payload(model: str, msgs: list[dict], svar: str, har_plan: bool,
                       max_tokens: int, bas: dict, user: str | None,
                       fynd: str = "", bara_fynd: bool = False) -> dict:
    """fynd: text ur språk- och kodkollen. bara_fynd: granskningen är av, så rundan gäller bara fynden."""
    if bara_fynd:
        instr = FYND_INSTRUKTION.format(fynd=fynd)
    else:
        instr = GRANSKNING_INSTRUKTION.format(plan=" och byggplanen" if har_plan else "")
        if fynd:
            instr += "\n\n" + fynd
    p = {"model": model, **bas, "max_tokens": max_tokens,
         "messages": msgs + [{"role": "assistant", "content": svar},
                             {"role": "user", "content": instr}]}
    p.setdefault("temperature", 0.2)
    if user:
        p["user"] = user
    return p


def sla_ihop(filer: list[dict], nya: list[dict]) -> list[dict]:
    """Granskningens filer ersätter de gamla med samma sökväg; nya läggs till sist."""
    ut = {f["path"]: f for f in filer}
    for f in nya:
        ut[f["path"]] = f
    return list(ut.values())


# --- Byggrecept (app/recept/index.yaml beskriver matchningen) ------------------------------------
RECEPT_DIR = os.path.join(os.path.dirname(__file__), "recept")


def _norm(t: str) -> str:
    return " " + re.sub(r"[^0-9a-zåäöéü]+", " ", (t or "").lower()).strip() + " "


@lru_cache(maxsize=1)
def _recept_index() -> dict:
    import yaml
    with open(os.path.join(RECEPT_DIR, "index.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _las(fil: str) -> str:
    with open(os.path.join(RECEPT_DIR, os.path.basename(fil)), encoding="utf-8") as f:
        return f.read().strip()


def valj_recept(bestallning: str) -> list[str]:
    """Receptens id för beställningen, bäst först (högst `max_recept`). Hela ord, aldrig delsträngar."""
    ix = _recept_index()
    text = _norm(bestallning)
    poang = []
    for r in ix.get("recept") or []:
        p = sum(3 for o in r.get("starka") or [] if _norm(o) in text)
        p += sum(1 for o in r.get("nyckelord") or [] if _norm(o) in text)
        if p >= int(ix.get("min_poang", 3)):
            poang.append((p, r["id"]))
    poang.sort(key=lambda x: -x[0])
    valda = poang[:1]
    for p, rid in poang[1:int(ix.get("max_recept", 2))]:
        if valda and p >= float(ix.get("andra_minst_andel", 0.5)) * valda[0][0]:
            valda.append((p, rid))
    return [rid for _, rid in valda]


def andringsrecept() -> str:
    """Kort recept för ändringar av en befintlig app (recept/_andring.md). Tomt om filen saknas."""
    try:
        return "\n\nÄNDRINGSRECEPT (gäller när du ändrar en befintlig app):\n\n" + _las("_andring.md")
    except Exception:  # noqa: BLE001 — receptet är en hjälp, aldrig ett hinder
        return ""


def recepttext(bestallning: str) -> str:
    """Texten som läggs efter systemprompten: det gemensamma receptet, AI-receptet vid behov och apptypernas."""
    try:
        ix = _recept_index()
        per_id = {r["id"]: r for r in ix.get("recept") or []}
        valda = valj_recept(bestallning)
        delar = [_las(ix["alltid"])] if ix.get("alltid") else []
        behover_ai = any(per_id[r].get("ai") for r in valda) or " ai " in _norm(bestallning)
        if behover_ai and ix.get("ai"):
            delar.append(_las(ix["ai"]))
        delar += [_las(per_id[r]["fil"]) for r in valda]
        if not delar:
            return ""
        return ("\n\nBYGGRECEPT (beprövade mönster för den här sortens app – följ dem där de passar beställningen; "
                "beställningen går alltid först):\n\n" + "\n\n---\n\n".join(delar))
    except Exception:  # noqa: BLE001 — recepten är en hjälp, aldrig ett hinder
        return ""
