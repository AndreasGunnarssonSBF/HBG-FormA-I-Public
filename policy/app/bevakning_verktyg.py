"""Omvärldsbevakningen som verktyg i chatten (Fas 2) — "styr bevakningen genom att prata".

Chatten får verktyg för att läsa (mina bevakningar, träffar, källkatalogen, snabbrapport)
och för att FÖRESLÅ ändringar (lägg till/ta bort källa, ändra frågor eller inställningar,
skapa en bevakning). Ett förslag genomförs aldrig av modellen: det blir en väntande åtgärd
som människan bekräftar med en knapp (POST /chatt/bekrafta), med SIN identitet.

Varför knappen och inte "modellen frågar först": en modell som lovar att fråga kan låta
bli, eller missförstå ett "ok" i fel sammanhang. En knapp i gränssnittet kan den inte
trycka på. Samma princip som flödesbygget — förslag landar alltid avstängda.

Varför bara i den öppna delen: bevakningen hanterar öppen data, och verktygen kör på
molnmodellen. Chatten kopplar in verktygen bara när svaret redan ska ges av molnmodellen
(öppet läge, inga personuppgiftssignaler) — se chatt.py.
"""
from __future__ import annotations

import json
import secrets
import threading
import time
from typing import Callable

import httpx

from . import bevakning, bevakning_tjanst as tj
from .config import settings
from .gateway import guardrails_for, resonemang_for
from .llm_user import pseudonym

GILTIG_SEKUNDER = 15 * 60
_las = threading.Lock()
_vantande: dict[str, dict] = {}

SYSTEMTILLAGG = (
    "\n\nDu kan hjälpa användaren med hens OMVÄRLDSBEVAKNINGAR via verktygen: visa bevakningar "
    "och träffar, svara på frågor ur det bevakningen samlat in (fraga_bevakning), skriva en "
    "snabbrapport, och föreslå ändringar. VIKTIGT: du genomför aldrig en "
    "ändring själv. Ett ändringsverktyg skapar ett FÖRSLAG som användaren bekräftar med en knapp "
    "under ditt svar — säg det kort. Hitta aldrig på träffar, källor eller siffror: använd "
    "verktygen. Bevakningen är öppen del: bara publika källor, inga personuppgifter."
)

_BEV = {"type": "string", "description": "Bevakningens namn eller id (se lista_bevakningar)."}

VERKTYG: list[dict] = [
    {"type": "function", "function": {
        "name": "lista_bevakningar",
        "description": "Lista användarens omvärldsbevakningar med frågor, källor, kadens och senaste körning.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "visa_traffar",
        "description": "Visa de senaste träffarna (över tröskeln) för en bevakning.",
        "parameters": {"type": "object", "properties": {
            "bevakning": _BEV,
            "dagar": {"type": "integer", "description": "Hur många dagar bakåt (1–30).", "default": 7}},
            "required": ["bevakning"]}}},
    {"type": "function", "function": {
        "name": "fraga_bevakning",
        "description": ("Svara på en fråga ur allt som användarens bevakningar har samlat in (upp till ett "
                        "halvår), plus deras analyser och beslut. Svaret har källhänvisningar. Utelämna "
                        "'bevakning' för att söka i alla."),
        "parameters": {"type": "object", "properties": {
            "fraga": {"type": "string"},
            "bevakning": _BEV},
            "required": ["fraga"]}}},
    {"type": "function", "function": {
        "name": "visa_kallkatalog",
        "description": "Lista de kontrollerade källor (RSS) som går att lägga till i en bevakning.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "snabbrapport",
        "description": "Skriv en kort lägesbild om ett ämne ur färska nyheter, utan att skapa en bevakning.",
        "parameters": {"type": "object", "properties": {
            "amne": {"type": "string"},
            "dagar": {"type": "integer", "enum": [7, 14, 30, 90], "default": 30}},
            "required": ["amne"]}}},
    {"type": "function", "function": {
        "name": "lagg_till_kalla",
        "description": ("FÖRESLÅ att en källa läggs till i en bevakning (användaren bekräftar). "
                        "typ=nyheter: sok = 2–4 sökord i Google News. typ=forskning: sok = engelska "
                        "sökord i OpenAlex. typ=katalog: katalog_id ur visa_kallkatalog."),
        "parameters": {"type": "object", "properties": {
            "bevakning": _BEV,
            "typ": {"type": "string", "enum": ["nyheter", "forskning", "katalog"]},
            "sok": {"type": "string"},
            "sprak": {"type": "string", "enum": ["sv", "en"], "default": "sv"},
            "katalog_id": {"type": "string"}},
            "required": ["bevakning", "typ"]}}},
    {"type": "function", "function": {
        "name": "ta_bort_kalla",
        "description": "FÖRESLÅ att en källa tas bort ur en bevakning (användaren bekräftar).",
        "parameters": {"type": "object", "properties": {
            "bevakning": _BEV,
            "kalla": {"type": "string", "description": "Källans namn eller en del av det."}},
            "required": ["bevakning", "kalla"]}}},
    {"type": "function", "function": {
        "name": "andra_fragor",
        "description": "FÖRESLÅ nya bevakningsfrågor (1–5) som ersätter de nuvarande (användaren bekräftar).",
        "parameters": {"type": "object", "properties": {
            "bevakning": _BEV,
            "fragor": {"type": "array", "items": {"type": "string"}}},
            "required": ["bevakning", "fragor"]}}},
    {"type": "function", "function": {
        "name": "andra_installning",
        "description": "FÖRESLÅ att en bevakning pausas/aktiveras, byter kadens eller tröskel (användaren bekräftar).",
        "parameters": {"type": "object", "properties": {
            "bevakning": _BEV,
            "aktiv": {"type": "boolean"},
            "kadens": {"type": "string", "enum": ["dagligen", "vardagar", "veckovis"]},
            "troskel": {"type": "integer", "description": "40–95. Lägre = fler träffar."}},
            "required": ["bevakning"]}}},
    {"type": "function", "function": {
        "name": "skapa_bevakning",
        "description": "FÖRESLÅ en ny bevakning utifrån en beskrivning av behovet (användaren bekräftar).",
        "parameters": {"type": "object", "properties": {
            "beskrivning": {"type": "string", "description": "Vem som bevakar och vad hen vill hålla koll på."}},
            "required": ["beskrivning"]}}},
]

ANDRINGAR = {"lagg_till_kalla", "ta_bort_kalla", "andra_fragor", "andra_installning", "skapa_bevakning"}


# ---- Hjälpare ------------------------------------------------------------------

def _hitta(epost: str, ref: str) -> dict:
    """En av användarens bevakningar, på id eller namn. Kastar ValueError med besked."""
    mina = tj.mina(epost)
    ref = (ref or "").strip().lower()
    exakt = [p for p in mina if p["id"] == ref or p["namn"].lower() == ref]
    if len(exakt) == 1:
        return exakt[0]
    delvis = [p for p in mina if ref and ref in p["namn"].lower()]
    if len(delvis) == 1:
        return delvis[0]
    namn = ", ".join(f"'{p['namn']}'" for p in mina) or "inga"
    if not delvis:
        raise ValueError(f"Hittar ingen bevakning som heter '{ref}'. Dina bevakningar: {namn}.")
    raise ValueError(f"'{ref}' passar flera bevakningar ({', '.join(p['namn'] for p in delvis)}). Var mer exakt.")


def _andringsbar(p: dict) -> None:
    if p["ursprung"] != "egen":
        raise ValueError(f"'{p['namn']}' är en systemprofil och ändras i repot, inte här.")


def _utkast(p: dict) -> dict:
    # ALLA fält som sidan kan sätta måste med — ett som saknas här raderas tyst när någon
    # ändrar bevakningen från chatten (analysen och mottagarnivåerna kom i Fas 3, medägarna
    # efter jämförelsen med Epigram).
    return {k: p.get(k) for k in ("namn", "beskrivning", "fragor", "kallval", "kadens", "troskel",
                                  "mottagare", "aktiv", "analys", "mottagare_niva", "medagare",
                                  "direkt_troskel", "granskning", "behov", "projektideer")}
    # teams_webhook är MED FLIT utelämnad: chatten ser aldrig adressen, och ett utkast utan
    # fältet behåller den som finns (bygg_profil).


def _kallnamn(v: dict) -> str:
    if v["typ"] == "katalog":
        kat = {k["id"]: k["namn"] for k in tj.katalog()}
        return kat.get(v["id"], v["id"])
    return f"{'Nyheter' if v['typ'] == 'nyheter' else 'Forskning'}: {v.get('sok', '')}"


def _vanta(epost: str, text: str, pid: str | None, utkast: dict) -> dict:
    """Lägg en åtgärd på väntan och ge tillbaka det modellen och gränssnittet behöver."""
    token = secrets.token_urlsafe(12)
    nu = time.time()
    with _las:
        for k in [k for k, v in _vantande.items() if nu - v["tid"] > GILTIG_SEKUNDER]:
            _vantande.pop(k, None)
        _vantande[token] = {"epost": epost, "text": text, "pid": pid, "utkast": utkast, "tid": nu}
    return {"bekrafta": {"id": token, "text": text},
            "meddelande": "Förslaget väntar på att användaren klickar Bekräfta. Inget är ändrat än."}


def bekrafta(epost: str, token: str) -> dict:
    """Genomför en väntande åtgärd — bara för den som skapade den, och bara en gång."""
    with _las:
        a = _vantande.get(token)
        if not a or a["epost"] != epost or time.time() - a["tid"] > GILTIG_SEKUNDER:
            raise tj.Nekad("Förslaget finns inte längre (det kan ha gått ut). Be chatten om det igen.")
        _vantande.pop(token, None)
    p = tj.spara(a["utkast"], epost, a["pid"])
    return {"ok": True, "text": f"Klart: {a['text']}", "bevakning": p["namn"]}


def avbryt(epost: str, token: str) -> None:
    with _las:
        a = _vantande.get(token)
        if a and a["epost"] == epost:
            _vantande.pop(token, None)


# ---- Verktygen ---------------------------------------------------------------------

def kor(epost: str, namn: str, args: dict, *,
        hamta: Callable = bevakning.hamta_http, anropa: Callable = bevakning.anropa_gateway) -> dict:
    """Kör ett verktyg åt `epost`. Fel blir ett besked till modellen, aldrig ett undantag."""
    try:
        return _kor(epost, namn, args or {}, hamta, anropa)
    except KeyError:
        return {"fel": "Bevakningen finns inte."}
    except (ValueError, tj.Nekad, RuntimeError) as e:
        return {"fel": str(e)}


def _kor(epost: str, namn: str, a: dict, hamta: Callable, anropa: Callable) -> dict:
    if namn == "lista_bevakningar":
        return {"bevakningar": [{"namn": p["namn"], "id": p["id"], "aktiv": p["aktiv"], "kadens": p["kadens"],
                                 "fragor": p["fragor"], "kallor": p["kallor"], "troskel": p["troskel"],
                                 "andringsbar": p["ursprung"] == "egen", "senast": p["senast"]}
                                for p in tj.mina(epost)]}
    if namn == "visa_traffar":
        p = _hitta(epost, a.get("bevakning", ""))
        dagar = max(1, min(int(a.get("dagar") or 7), 30))
        rader = [r for r in bevakning.las_traffar(p["id"], dagar) if r["status"] == "traff"][:12]
        return {"bevakning": p["namn"], "dagar": dagar, "traffar": [
            {k: r[k] for k in ("datum", "relevans", "titel", "varfor", "lank")} for r in rader]}
    if namn == "fraga_bevakning":
        from . import bevakning_fraga
        pids = ([_hitta(epost, a["bevakning"])["id"]] if a.get("bevakning")
                else [p["id"] for p in tj.mina(epost)])
        tj.krav_tak(epost, "fraga")
        return bevakning_fraga.fraga(pids, str(a.get("fraga") or ""), anropa=anropa)
    if namn == "visa_kallkatalog":
        return {"katalog": [{"id": k["id"], "namn": k["namn"], "amne": k.get("amne", "")} for k in tj.katalog()]}
    if namn == "snabbrapport":
        tj.krav_tak(epost, "snabbrapport")
        r = tj.snabbrapport(str(a.get("amne") or ""), int(a.get("dagar") or 30), hamta=hamta, anropa=anropa)
        return {**r, "kallor": [{"n": k["n"], "titel": k["titel"], "lank": k["lank"]} for k in r["kallor"]]}

    # ---- Förslag på ändringar: valideras NU, genomförs först vid bekräftelse ----
    if namn == "skapa_bevakning":
        tj.krav_tak(epost, "forslag")
        u = tj.forslag(str(a.get("beskrivning") or ""), anropa=anropa)
        u["mottagare"] = [epost]
        tj.bygg_profil(u, epost, "u-prov-0000")
        text = (f"Skapa bevakningen '{u['namn']}' med {len(u['fragor'])} frågor och "
                f"{len(u['kallval'])} källor, vardagar kl 06:30 till {epost}")
        return {**_vanta(epost, text, None, u), "forslag": u}

    if namn not in ANDRINGAR:
        raise ValueError(f"Okänt verktyg: {namn}")
    p = _hitta(epost, a.get("bevakning", ""))
    _andringsbar(p)
    u = _utkast(p)
    if namn == "lagg_till_kalla":
        typ = a.get("typ")
        if typ == "katalog":
            ny = {"typ": "katalog", "id": str(a.get("katalog_id") or "")}
            if ny["id"] not in {k["id"] for k in tj.katalog()}:
                raise ValueError("Okänd katalogkälla. Använd visa_kallkatalog för giltiga id.")
        elif typ in ("nyheter", "forskning"):
            ny = {"typ": typ, "sok": str(a.get("sok") or "").strip()[:150]}
            if typ == "nyheter":
                ny["sprak"] = "en" if a.get("sprak") == "en" else "sv"
            if not ny["sok"]:
                raise ValueError("Sökord saknas.")
        else:
            raise ValueError("typ måste vara nyheter, forskning eller katalog.")
        if ny in u["kallval"]:
            raise ValueError("Källan finns redan i bevakningen.")
        u["kallval"] = u["kallval"] + [ny]
        text = f"Lägg till källan '{_kallnamn(ny)}' i '{p['namn']}'"
    elif namn == "ta_bort_kalla":
        ref = str(a.get("kalla") or "").lower().strip()
        traffar = [v for v in u["kallval"] if ref and ref in _kallnamn(v).lower()]
        if len(traffar) != 1:
            alla = ", ".join(f"'{_kallnamn(v)}'" for v in u["kallval"])
            raise ValueError(f"Ange exakt en källa. Källorna i '{p['namn']}': {alla}.")
        u["kallval"] = [v for v in u["kallval"] if v is not traffar[0]]
        text = f"Ta bort källan '{_kallnamn(traffar[0])}' ur '{p['namn']}'"
    elif namn == "andra_fragor":
        u["fragor"] = [str(f).strip() for f in (a.get("fragor") or []) if str(f).strip()]
        text = f"Byt frågorna i '{p['namn']}' till: " + " | ".join(u["fragor"])
    else:  # andra_installning
        delar = []
        if "aktiv" in a:
            u["aktiv"] = bool(a["aktiv"])
            delar.append("aktivera" if u["aktiv"] else "pausa")
        if a.get("kadens") in bevakning.KADENSER:
            u["kadens"] = a["kadens"]
            delar.append(f"kör {a['kadens']}")
        if a.get("troskel") is not None:
            u["troskel"] = max(40, min(int(a["troskel"]), 95))
            delar.append(f"tröskel {u['troskel']} %")
        if not delar:
            raise ValueError("Ange aktiv, kadens eller troskel.")
        text = f"'{p['namn']}': " + ", ".join(delar)
    tj.bygg_profil(u, epost, p["id"])          # samma kontroller som sidan — fel syns direkt
    return _vanta(epost, text, p["id"], u)


# ---- Modellanrop med verktyg ---------------------------------------------------------------

def chatta(modell: str, meddelanden: list[dict]) -> dict:
    """Ett icke-strömmande anrop med verktygen. Returnerar assistentens meddelande."""
    payload: dict = {"model": modell, "messages": meddelanden, "tools": VERKTYG, "temperature": 0.2,
                     "user": pseudonym(bevakning.KOSTNADSETIKETT), "max_tokens": 3000}
    if modell == "formai-cloud":
        # GPT-5.5 resonerar: utan låg budget kan hela max_tokens gå åt till resonemang och
        # svaret bli TOMT (reference_gpt55_tomt_svar). Öppna chatten går hit sedan 2026-09-30.
        payload["reasoning_effort"] = "low"
    elif resonemang_for(modell):
        # Lokal modell: inget resonemang – samma verktygsval, 3,7 → 0,8 s (mätt 2026-11-29).
        payload["reasoning_effort"] = resonemang_for(modell)
    gr = guardrails_for(modell)
    if gr:
        payload["guardrails"] = gr
    r = httpx.post(f"{settings.gateway_base_url}/chat/completions",
                   headers={"Authorization": f"Bearer {settings.gateway_api_key}"},
                   json=payload, timeout=180)
    r.raise_for_status()
    return (r.json().get("choices") or [{}])[0].get("message") or {}


def samtal(meddelanden: list[dict], modell: str, epost: str, *,
           chatta_fn: Callable[[str, list[dict]], dict] | None = None, kor_fn: Callable | None = None,
           max_varv: int = 4):
    """Verktygsslingan. Yield:ar SSE-händelser: `verktyg` (vad som används), `bekrafta`
    (förslag som väntar på knappen) och till sist `token` med svaret."""
    chatta_fn, kor_fn = chatta_fn or chatta, kor_fn or kor     # slås upp vid anropet, inte vid import
    msgs = [dict(m) for m in meddelanden]
    if msgs and msgs[0].get("role") == "system":
        msgs[0]["content"] += SYSTEMTILLAGG
    for _ in range(max_varv):
        svar = chatta_fn(modell, msgs)
        anrop = svar.get("tool_calls") or []
        if not anrop:
            yield {"type": "token", "text": svar.get("content") or "Klart."}
            return
        msgs.append({"role": "assistant", "content": svar.get("content") or "", "tool_calls": anrop})
        for tc in anrop:
            fn = tc.get("function") or {}
            namn = fn.get("name", "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            yield {"type": "verktyg", "namn": namn}
            res = kor_fn(epost, namn, args)
            if "bekrafta" in res:
                yield {"type": "bekrafta", **res["bekrafta"]}
            msgs.append({"role": "tool", "tool_call_id": tc.get("id", ""),
                         "content": json.dumps(res, ensure_ascii=False)[:12000]})
    yield {"type": "token", "text": "Jag kom inte hela vägen fram — försök formulera frågan enklare."}
