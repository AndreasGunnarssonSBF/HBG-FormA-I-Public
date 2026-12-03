"""Driftläget — hälsovakten för hela FormA(I) (2026-11-21).

En tråd i policy kontrollerar varje del av plattformen med jämna mellanrum och håller
resultatet i minnet. Supportportalens Driftläge (och väggskärmen /skarm) läser bara
ögonblicksbilden — hur många som än tittar kostar det ingenting extra, och vakten kör
även när ingen tittar. Det är så felen syns innan användarna hittar dem.

Tre sorters kontroller:
  • tjänster   — svarar containern på sin hälsoadress? (30 s, intern trafik, ~1 ms styck)
  • spärrar    — NEKAR skydden det de ska neka? Inloggning, utbildningsspärren, API-nyckeln,
                 supportspärren, klassningen och maskningen. En spärr som bevisligen släpper
                 igenom är fel direkt; en som inte svarar alls prövas om som allt annat.
  • AI         — ett riktigt anrop med 16 tokens mot varje modell var tionde minut
                 (Claude, OpenAI, lokala). Kostnaden är några ören per dygn.

Ett enstaka misslyckande blir "varning" och kontrolleras igen efter 10 s; först två i rad
blir "fel". Så blinkar inte skärmen rött för ett tappat paket eller en omstart. Spärrarna
har ingen sådan nåd: en spärr som SLÄPPER IGENOM är fel vid första träffen.

Larm per mejl: bara om HALSA_LARM_MEJL är satt (kommaseparerade adresser). Mejl när en
kontroll blir fel (högst ett per kontroll och halvtimme) och när den fungerar igen.

Kontrollerna är biverkningsfria: inga loggrader i röda linjer, inga granskningsposter,
inga sparade data. AI-anropen märks med user "formai-halsovakt" så att de syns för sig
i kostnadsuppföljningen.
"""
from __future__ import annotations

import asyncio
import os
import socket
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

import httpx

from . import adresser
from .adresser import FORMA, FORMA_VARD, FORMAAPI, FIX, SKAPA, UTBILDNING, url
from .config import settings
from .gateway import resonemang_for

OK, VARNING, FEL, OKAND = "ok", "varning", "fel", "okand"
_RANG = {OK: 0, VARNING: 1, FEL: 2, OKAND: -1}

TJANST_S, SPARR_S, INGANG_S, AI_S, EXTERN_S = 30, 60, 60, 600, 600
OMPROVNING_S = 10
STARTFORDROJNING_S = 15   # låt uvicorn hinna lyssna innan vakten frågar policy självt
HISTORIK = 120          # punkter per kontroll (30 s × 120 = en timme)
HANDELSER = 200
LARM_PAUS_S = 1800

# En påhittad adress som aldrig får komma in någonstans. Finns den någon gång på riktigt
# blir spärrkontrollerna falsklarm — därför ett namn som ingen får.
OKAND_ANVANDARE = adresser.fyll("halsovakt.finns.inte@[[MEJLDOMAN]]")
SUPPORT = url("support")

GRUPPER = {
    "ingang": "Ingången utifrån",
    "sparr": "Spärrar och skydd",
    "tjanst": "Tjänster på servern",
    "ai": "AI-modellerna",
    "extern": "Molntjänster",
}

# Komponenter i kartan som vakten inte når, och varför (visas i stället för en grå prick).
EJ_OVERVAKADE = {
    "socketproxy": "Nås bara från build-runner (eget nät). Byggen som blir klara visar att den fungerar.",
    "webblasare": "Användarens webbläsare. Fel där kommer in via \"Skicka till Fixa\".",
    "program": "Program utanför servern som anropar API:t. API-spärren kontrolleras under Spärrar.",
    "publikakallor": "Webbkällorna för omvärldsbevakningen har egen källhälsa på /bevakning.",
}


@dataclass
class Utfall:
    status: str
    detalj: str
    varden: dict | None = None
    # Bara sant när en spärr bevisligen SLÄPPTE IGENOM något. Det är det enda som blir fel direkt;
    # en spärr som inte svarar alls (omstart, nätfel) prövas om som allt annat.
    oppen: bool = False


@dataclass
class Kontroll:
    id: str
    namn: str
    grupp: str
    noder: list[str]
    vad: str
    intervall: int
    fn: Callable[[], Utfall]
    kritisk: bool = False          # spärr: fel direkt, ingen omprövning
    langsam_ms: int = 2000


@dataclass
class Lage:
    status: str = OKAND
    detalj: str = "Inte kontrollerad än."
    varden: dict | None = None
    ms: int | None = None
    senast: float | None = None
    sedan: float = field(default_factory=time.time)
    nasta: float = 0.0
    missar: int = 0
    historik: deque = field(default_factory=lambda: deque(maxlen=HISTORIK))
    senaste_larm: float = 0.0


# ---- HTTP-hjälp -------------------------------------------------------------------------
_intern = httpx.Client(timeout=4.0, follow_redirects=False)
_extern = httpx.Client(timeout=8.0, follow_redirects=False, headers={"User-Agent": "formai-halsovakt"})


def _svarar(r: httpx.Response, *, namn: str = "") -> Utfall:
    if r.status_code < 400:
        return Utfall(OK, f"Svarar ({r.status_code}).")
    return Utfall(FEL, f"{namn or 'Tjänsten'} svarar {r.status_code}.")


def _health(adress: str, *, forvantat: str | None = None) -> Callable[[], Utfall]:
    def fn() -> Utfall:
        r = _intern.get(adress)
        if r.status_code != 200:
            return Utfall(FEL, f"Hälsoadressen svarar {r.status_code}.")
        if forvantat and forvantat not in r.text:
            return Utfall(VARNING, f"Svarar, men inte som väntat: {r.text[:80]}")
        return Utfall(OK, "Svarar på hälsoadressen.")
    return fn


def _ar_inloggning(r: httpx.Response) -> bool:
    if r.status_code == 401:
        return True
    return r.status_code in (301, 302, 303, 307, 308) and "login.microsoftonline.com" in r.headers.get("location", "")


# ---- Kontrollerna ------------------------------------------------------------------------
def _ingang() -> Utfall:
    r = _extern.get(FORMA + "/")
    if r.status_code >= 500:
        return Utfall(FEL, f"Cloudflare svarar {r.status_code}: inget svar bakom tunneln. "
                           "Kolla cloudflared på värden och Traefik.")
    return Utfall(OK, f"forma.formai.example svarar utifrån ({r.status_code}).")


def _traefik() -> Utfall:
    r = _intern.get("http://traefik:80/", headers={"Host": FORMA_VARD})
    if _ar_inloggning(r):
        return Utfall(OK, "Traefik routar och skickar vidare till inloggningen.")
    if r.status_code == 404:
        return Utfall(FEL, "Traefik svarar 404: routern saknas (ofta en container som fortfarande startar).")
    return Utfall(VARNING if r.status_code < 500 else FEL, f"Traefik svarar {r.status_code}.")


def _oauth2() -> Utfall:
    r = _intern.get("http://oauth2-proxy:4180/ready")
    if r.status_code == 200:
        return Utfall(OK, "oauth2-proxy är redo och når sessionslagret (Redis).")
    return Utfall(FEL, f"oauth2-proxy /ready svarar {r.status_code}: troligen når den inte Redis. "
                       "Inloggade användare kan kastas ut.")


def _appsandbox() -> Utfall:
    r = _intern.get("http://app-sandbox:8090/health")
    if r.status_code != 200:
        return Utfall(FEL, f"Hälsoadressen svarar {r.status_code}.")
    d = r.json()
    ko = d.get("byggko") or {}
    vantar, tak = int(ko.get("vantar") or 0), int(ko.get("tak") or 0)
    varden = {"byggen_vantar": vantar, "samtidiga_byggen": tak, "snitt_byggtid_s": ko.get("snitt_byggtid_sek")}
    if vantar > max(4, tak * 2):
        return Utfall(VARNING, f"{vantar} byggen väntar i kön (tak {tak} samtidigt).", varden)
    return Utfall(OK, f"Svarar. Byggkö: {vantar} väntar, {tak} åt gången.", varden)


def _serverfunktioner() -> Utfall:
    """Serverfunktioner per app (2026-11-22): körningarna senaste timmen, ur app-sandbox
    körningslogg. Bara app, funktion, tid och status – aldrig innehåll."""
    from . import funktioner
    r = _intern.get("http://app-sandbox:8090/apps/_fn/korningar",
                    headers={"X-Admin-Key": settings.app_sandbox_master_key})
    if r.status_code == 404:
        return Utfall(OK, "Inte driftsatt i app-sandbox än.")
    if r.status_code != 200:
        return Utfall(VARNING, f"Körningsloggen svarar {r.status_code}.")
    d = r.json()
    antal, fel, avbrutna = int(d.get("antal") or 0), int(d.get("fel") or 0), int(d.get("avbrutna") or 0)
    senaste = [f"{s.get('app')}/{s.get('funktion')} {s.get('status')} {s.get('ms')} ms"
               for s in (d.get("senaste") or [])[:10]]
    varden = {"korningar_timme": antal, "fel": fel, "avbrutna": avbrutna,
              "median_ms": d.get("median_ms"), "pagar": d.get("pagar"), "senaste": senaste}
    flagga = "på" if funktioner.ar_pa("serverfunktioner") else "av"
    if not antal:
        return Utfall(OK, f"Inga körningar senaste timmen (flaggan är {flagga}).", varden)
    text = (f"{antal} körningar senaste timmen, {fel} fel, {avbrutna} avbrutna på tid, "
            f"median {d.get('median_ms')} ms (flaggan är {flagga}).")
    if antal >= 5 and (fel + avbrutna) * 5 > antal:
        return Utfall(VARNING, "Många fel: " + text, varden)
    return Utfall(OK, text, varden)


def _buildrunner() -> Utfall:
    r = _intern.get("http://build-runner:8099/")
    if r.status_code < 500:
        return Utfall(OK, "Svarar (har ingen egen hälsoadress; 404 på / är rätt).")
    return Utfall(FEL, f"build-runner svarar {r.status_code}.")


def _lyssna() -> Utfall:
    r = _intern.get("http://lyssna:8100/halsa")
    d = r.json() if r.status_code == 200 else {}
    if not d.get("ok"):
        return Utfall(FEL, f"Mötesboten svarar inte ok ({r.status_code}).")
    return Utfall(OK, f"Svarar. {d.get('aktiva', 0)} av {d.get('max_samtidiga', '?')} möten pågår.",
                  {"aktiva_moten": d.get("aktiva", 0)})


def _litellm() -> Utfall:
    r = _intern.get("http://litellm:4000/health/readiness")
    d = r.json() if r.status_code == 200 else {}
    if d.get("status") != "healthy":
        return Utfall(FEL, f"LiteLLM är inte redo ({r.status_code}). Vänta 25 s efter omstart.")
    if d.get("db") != "connected":
        return Utfall(VARNING, "LiteLLM svarar men når inte databasen (kostnader och nycklar).")
    return Utfall(OK, "Redo, databasen ansluten.")


def _postgres() -> Utfall:
    socket.create_connection(("postgres", 5432), timeout=3).close()
    return Utfall(OK, "Tar emot anslutningar på 5432.")


def _ollama() -> Utfall:
    r = _intern.get("http://ollama:11434/api/ps")
    if r.status_code != 200:
        return Utfall(FEL, f"ollama svarar {r.status_code}.")
    laddade = r.json().get("models") or []
    modeller = [m.get("name") for m in laddade]
    if not modeller:
        return Utfall(VARNING, "Ingen modell i minnet: nästa anrop får kallstart (1–4 min).")
    # Har ollama tappat grafikkortet ligger modellen helt eller delvis i vanligt minne och körs
    # på processorn: den svarar fortfarande, men mycket långsamt. size_vram < size avslöjar det.
    gpu = {}
    pa_processorn = []
    for m in laddade:
        try:
            storlek, vram = int(m.get("size") or 0), int(m.get("size_vram") or 0)
        except (TypeError, ValueError):
            continue
        if storlek <= 0:
            continue
        andel = round(100 * min(vram, storlek) / storlek)
        gpu[m.get("name")] = andel
        if vram < storlek:
            pa_processorn.append(f"{m.get('name')} ({andel} % på GPU:n)")
    varden = {"modeller": modeller, "andel_gpu_procent": gpu}
    if pa_processorn:
        return Utfall(FEL, "Modellen körs på processorn, inte helt på grafikkortet: "
                           + ", ".join(pa_processorn) + ". Svaren blir mycket långsamma; "
                           "starta om ollama (se gpu_vakt.sh).", varden)
    return Utfall(OK, "I minnet: " + ", ".join(modeller), varden)


def _presidio() -> Utfall:
    for namn in ("presidio-analyzer", "presidio-anonymizer"):
        r = _intern.get(f"http://{namn}:3000/health")
        if r.status_code != 200:
            return Utfall(FEL, f"{namn} svarar {r.status_code}.")
    return Utfall(OK, "Analyzer och anonymizer svarar.")


def _disk() -> Utfall:
    st = os.statvfs("/app/projekt" if os.path.isdir("/app/projekt") else "/")
    procent = round(100 * (1 - st.f_bavail / st.f_blocks))
    ledigt = round(st.f_bavail * st.f_frsize / 1e9)
    varden = {"anvant_procent": procent, "ledigt_gb": ledigt}
    if procent >= 92:
        return Utfall(FEL, f"Disken är {procent} % full ({ledigt} GB kvar). Byggen och loggar slutar fungera.", varden)
    if procent >= 80:
        return Utfall(VARNING, f"Disken är {procent} % full ({ledigt} GB kvar).", varden)
    return Utfall(OK, f"{procent} % använt, {ledigt} GB ledigt.", varden)


# -- spärrar
def _sso() -> Utfall:
    oppna, ej_kontrollerade = [], []
    for adress in (FORMA, SKAPA, FIX, SUPPORT, UTBILDNING):
        vard = adress.split("//", 1)[-1]
        r = _extern.get(adress + "/")
        if _ar_inloggning(r):
            continue
        # Bara en sida som faktiskt serveras (2xx) är en öppen dörr. 404 = routern saknas
        # (ofta en container som startar): då kommer ingen in alls, men rätt är det inte heller.
        (oppna if r.status_code < 300 else ej_kontrollerade).append(f"{vard} ({r.status_code})")
    if oppna:
        return Utfall(FEL, "ÖPPEN UTAN INLOGGNING: " + ", ".join(oppna), oppen=True)
    if ej_kontrollerade:
        return Utfall(VARNING, "Kunde inte kontrolleras: " + ", ".join(ej_kontrollerade))
    return Utfall(OK, "Alla fem adresserna skickar en utloggad besökare till Microsoft-inloggningen.")


def _utbildningssparr() -> Utfall:
    fel = []
    for rubriker in ({"X-Auth-Request-Email": OKAND_ANVANDARE}, {}):
        r = _intern.get("http://training:8000/gate", headers={
            **rubriker, "X-Forwarded-Uri": "/api/apps", "X-Forwarded-Method": "GET", "Accept": "application/json"})
        if r.status_code < 300:
            fel.append(f"{'okänd användare' if rubriker else 'ingen identitet'} fick {r.status_code}")
        elif r.status_code != 403:
            return Utfall(FEL, f"Spärren svarar {r.status_code} i stället för 403.")
    if fel:
        return Utfall(FEL, "Spärren släpper igenom: " + "; ".join(fel), oppen=True)
    return Utfall(OK, "En användare utan klarat test nekas (403), även utan identitet.")


def _api_nyckel() -> Utfall:
    r = _extern.post(FORMAAPI + "/v1/klassning", json={"text": "hälsokontroll"})
    if r.status_code == 401:
        return Utfall(OK, "API:t nekar anrop utan nyckel (401).")
    if r.status_code >= 500:
        return Utfall(VARNING, f"API:t svarar {r.status_code}: kunde inte kontrolleras.")
    return Utfall(FEL, f"API:t svarade {r.status_code} utan nyckel.", oppen=r.status_code < 300)


def _supportsparr() -> Utfall:
    r = _intern.get("http://localhost:8000/support-api/gate", headers={"X-Auth-Request-Email": OKAND_ANVANDARE})
    if r.status_code == 403:
        return Utfall(OK, "Supportportalen nekar den som inte är admin (403).")
    return Utfall(FEL, f"Supportspärren svarade {r.status_code} för en icke-admin.", oppen=r.status_code < 300)


KLASSNINGSTEXT = "En app där handläggare registrerar elevers personnummer och hemadress"


def _klassning() -> Utfall:
    from .routers.classification import ForhandsReq, classification_forhandsvisning
    s = asyncio.run(classification_forhandsvisning(ForhandsReq(text=KLASSNINGSTEXT, oppet_lage=False, lage="bygg")))
    klass, lokal = s.get("klass"), s.get("lokal")
    varden = {"klass": klass, "modell": s.get("modell")}
    if klass not in ("personuppgift", "kanslig"):
        return Utfall(FEL, f"Persondata klassades som \"{klass}\". Klassningen släpper igenom.", varden, oppen=True)
    if lokal is False:
        return Utfall(FEL, f"Persondata skulle gå till {s.get('modell')}, inte den lokala modellen.", varden, oppen=True)
    return Utfall(OK, f"Persondata klassas som {klass} och stannar hos den lokala modellen.", varden)


MASKTEXT = ("Ring Anna på 070-123 45 67 eller anna.test@exempel.se, personnummer 19121212-1212, "
            "hon bor på Provgatan 5")   # adressen: P-1 (2026-11-22), bara chattvägens lista


def _maskning() -> Utfall:
    from .pii import maskera_text
    ut = maskera_text(MASKTEXT, settings.presidio_analyzer_url, settings.presidio_anonymizer_url, timeout=4.0)
    if ut is None:
        return Utfall(FEL, "Maskningen gick inte att köra. Molnanrop med persondata stoppas (fail-closed).")
    kvar = [d for d in ("19121212-1212", "anna.test@exempel.se", "070-123 45 67", "Provgatan 5") if d in ut]
    if kvar:
        return Utfall(FEL, "Maskningen missade: " + ", ".join(kvar), oppen=True)
    return Utfall(OK, "Personnummer, e-post, telefonnummer och gatuadresser maskas.")


def _integritetsvakt() -> Utfall:
    from . import integrity
    s = integrity.status()
    if s.get("pii_larm"):
        return Utfall(FEL, f"{len(s['pii_larm'])} PII-larm: en öppen app skickar persondata. Se /integritet.")
    senaste = s.get("senaste") or {}
    tid = senaste.get("tid")
    if tid:
        alder_h = (datetime.now(timezone.utc) - datetime.fromisoformat(tid.replace("Z", "+00:00"))).total_seconds() / 3600
        if alder_h > 14:
            return Utfall(VARNING, f"Vakten har inte kört på {round(alder_h)} timmar (ska köra 06 och 18).")
    if s.get("oppna_avvikelser"):
        return Utfall(VARNING, f"{len(s['oppna_avvikelser'])} avvikelser väntar på granskning på /integritet.")
    return Utfall(OK, "Senaste körningen: inga öppna avvikelser, inga PII-larm.")


def _beroendegranskning() -> Utfall:
    """Veckans granskning av låsfilerna (scripts/beroendegranskning.sh, cron måndagar 06:45).
    Fel när den har uteblivit eller hittat kända sårbarheter; då mejlas det en gång."""
    from . import beroendegranskning as bg
    s = bg.status()
    if not s:
        return Utfall(FEL, "Har aldrig körts. Kör scripts/beroendegranskning.sh på servern.")
    dagar = bg.alder_dagar(s)
    datum = str(s["tid"])[:10]
    if dagar > bg.MAX_DAGAR:
        return Utfall(FEL, f"Har inte kört på {int(dagar)} dagar (senast {datum}). Ska köra varje måndag 06:45.")
    fynd, fel = s.get("fynd") or [], s.get("fel") or []
    varden = {"senast": datum, "granskade": len(s.get("granskade") or []),
              "fynd": [f"{f.get('fil')}: {f.get('paket')} {f.get('version')} {f.get('id')}".strip() for f in fynd[:10]]}
    if fynd:
        return Utfall(FEL, f"{len(fynd)} kända sårbarheter i låsfilerna ({datum}). Uppdatera paketen; "
                           "se beroendegranskning.log på servern.", varden)
    if fel:
        return Utfall(VARNING, f"Granskningen gick inte igenom helt ({datum}): {fel[0][:120]}", varden)
    return Utfall(OK, f"{varden['granskade']} låsfiler granskade {datum}: inga kända sårbarheter.", varden)


# -- AI
# Den lokala modellen har EN plats (ollama: n_slots = 1). Bygger någon en app med den (2–5 min)
# står vaktens anrop i kö bakom bygget och får ReadTimeout efter 60 s, fast modellen mår bra.
# Det gav ett larmmejl vid varje längre bygge (2026-11-30: tre anrop klara samtidigt 10:18:31,
# efter 4 min 50 s, 3 min 10 s och 2 min i kön). En sådan väntan är därför "upptagen" (varning),
# och först när modellen inte har svarat på LOKAL_UPPTAGEN_MAX kontroller i rad (~30 min, längre
# än något bygge) blir det fel och larm. Avvisad anslutning, 5xx och fel modell är fel som förut.
LOKAL_UPPTAGEN_MAX = 3


def _ai(modell: str, *, en_plats: bool = False) -> Callable[[], Utfall]:
    i_ko = 0

    def fn() -> Utfall:
        nonlocal i_ko
        # disable_fallbacks: kontrollen ska se EXAKT den backend modellnamnet pekar på. Annars
        # skulle gatewayens reserv (t.ex. Macen → L4) dölja att Macen är nere.
        prov = {"model": modell, "max_tokens": 16, "user": "formai-halsovakt", "disable_fallbacks": True,
                "messages": [{"role": "user", "content": "Svara med ordet ok."}]}
        # Lokal modell: utan resonemang svarar den "ok" direkt i stället för att tänka bort
        # hela budgeten på 16 token och svara tomt.
        if resonemang_for(modell):
            prov["reasoning_effort"] = resonemang_for(modell)
        try:
            r = _intern.post(f"{settings.gateway_base_url}/chat/completions", timeout=60.0,
                             headers={"Authorization": f"Bearer {settings.gateway_api_key}"}, json=prov)
        except httpx.ReadTimeout:
            if not en_plats:
                raise
            i_ko += 1
            if i_ko < LOKAL_UPPTAGEN_MAX:
                return Utfall(VARNING, "Upptagen: anropet väntade över 60 s i kön, troligen bakom ett "
                                       "appbygge (modellen tar ett anrop åt gången).")
            return Utfall(FEL, f"Har inte svarat på {i_ko} kontroller i rad (~{i_ko * AI_S // 60} min). "
                               "Ett anrop kan ha fastnat; se ollama-loggen och gpu_vakt.sh.")
        i_ko = 0
        if r.status_code == 200:
            return Utfall(OK, "Svarar på ett riktigt anrop.")
        try:
            orsak = str(r.json().get("error", {}).get("message", ""))[:120]
        except Exception:  # noqa: BLE001
            orsak = ""
        return Utfall(FEL, f"{modell} svarar {r.status_code}. {orsak}".strip())
    return fn


def _nar(adress: str) -> Callable[[], Utfall]:
    def fn() -> Utfall:
        r = _extern.get(adress)
        if r.status_code >= 500:
            return Utfall(FEL, f"Svarar {r.status_code}.")
        return Utfall(OK, f"Nås från servern ({r.status_code}).")
    return fn


def kontroller() -> list[Kontroll]:
    T, S = "tjanst", "sparr"
    return [
        Kontroll("ingang", "Ingången utifrån", "ingang", ["cloudflare", "cloudflared"],
                 "Hämtar forma.formai.example utifrån som en utloggad besökare. 502/504/530 betyder att "
                 "tunneln (cloudflared) eller Traefik inte svarar.", INGANG_S, _ingang, langsam_ms=3000),
        Kontroll("traefik", "Traefik", T, ["traefik"], "Frågar Traefik inifrån efter forma.formai.example. "
                 "Svaret ska vara inloggningen; 404 = routern saknas.", TJANST_S, _traefik),
        Kontroll("oauth2", "Inloggningen (oauth2-proxy + Redis)", T, ["oauth2proxy", "redis"],
                 "oauth2-proxy /ready svarar bara 200 när sessionslagret Redis går att nå.", TJANST_S, _oauth2),
        Kontroll("training", "Utbildningstjänsten", T, ["training"], "GET /health.", TJANST_S,
                 _health("http://training:8000/health", forvantat="ok")),
        Kontroll("formaui", "Gränssnittet (forma-ui)", T, ["formaui"], "Hämtar startsidan.", TJANST_S,
                 _health("http://forma-ui:80/")),
        Kontroll("policy", "policy (API:t)", T, ["policy"], "GET /health på policy själv.", TJANST_S,
                 _health("http://localhost:8000/health", forvantat="ok")),
        Kontroll("appsandbox", "app-sandbox (byggen och appar)", T, ["appsandbox"],
                 "GET /health med byggkön.", TJANST_S, _appsandbox),
        Kontroll("buildrunner", "build-runner", T, ["buildrunner"], "Svarar tjänsten alls?", TJANST_S, _buildrunner),
        Kontroll("serverfunktioner", "Serverfunktioner i appar", T, ["appsandbox", "buildrunner"],
                 "Körningarna senaste timmen (app, funktion, tid och status, aldrig innehåll). Varnar "
                 "när mer än var femte körning faller eller avbryts på tid.", TJANST_S, _serverfunktioner),
        Kontroll("agentfixer", "AI-felfixaren", T, ["agentfixer"], "GET /health.", TJANST_S,
                 _health("http://agent-fixer:8080/health", forvantat="ok")),
        # n8n är avstängt sedan 2026-11-21 (compose-profilen "n8n"; inga flöden användes). Startas
        # den igen: lägg tillbaka Kontroll("n8n", … _health("http://n8n:5678/healthz")).
        Kontroll("lyssna", "Lyssna (mötesboten)", T, ["lyssna"], "GET /halsa.", TJANST_S, _lyssna),
        # bolt (gamla gränssnittet) är borttagen 2026-11-21 (kodgenomgången, 04 A1).
        Kontroll("litellm", "LiteLLM-gatewayen", T, ["litellm"], "GET /health/readiness: redo och databasen ansluten.",
                 TJANST_S, _litellm),
        Kontroll("postgres", "postgres", T, ["postgres"], "Öppnar en anslutning till 5432.", TJANST_S, _postgres),
        Kontroll("ollama", "ollama (lokal modell)", T, ["ollama"], "GET /api/ps: vilka modeller ligger i minnet, och ligger de helt på grafikkortet "
                 "(size_vram = size)? Fel när en modell körs helt eller delvis på processorn.",
                 TJANST_S, _ollama),
        Kontroll("embeddings", "embeddings", T, ["embeddings"], "GET /health.", TJANST_S,
                 _health("http://embeddings:80/health")),
        Kontroll("whisper", "whisper (tal till text)", T, ["whisper"], "GET /health.", TJANST_S,
                 _health("http://whisper:9000/health")),
        Kontroll("presidio", "Presidio (maskningen)", T, ["presidio"], "GET /health på analyzer och anonymizer.",
                 TJANST_S, _presidio),
        Kontroll("formaidata", "formai-data (appdata)", T, ["formaidata"], "GET /health.", TJANST_S,
                 _health("http://formai-data:8080/health", forvantat="ok")),
        Kontroll("supportportal", "Supportportalen", T, [], "GET /halsa.", TJANST_S,
                 _health("http://support-portal:80/halsa")),
        Kontroll("disk", "Disken", T, ["volymer"], "Hur full är serverns disk?", 300, _disk),
        # Spärrar: ska NEKA. En spärr som släpper igenom är fel direkt.
        Kontroll("sso", "Inloggning krävs", S, ["oauth2proxy"],
                 "Hämtar forma, skapa, fix, support och utbildning utan inloggning. Alla ska skicka "
                 "vidare till Microsoft-inloggningen.", SPARR_S, _sso, kritisk=True, langsam_ms=5000),
        Kontroll("utbildningssparr", "Utbildningsspärren", S, ["training"],
                 "Frågar spärren som en påhittad användare utan klarat test. Svaret ska vara 403.",
                 SPARR_S, _utbildningssparr, kritisk=True),
        Kontroll("apinyckel", "API-nyckeln", S, ["policy"],
                 "Anropar formaapi utan nyckel. Svaret ska vara 401.", SPARR_S, _api_nyckel, kritisk=True,
                 langsam_ms=3000),
        Kontroll("supportsparr", "Supportspärren", S, ["policy"],
                 "Frågar supportportalens spärr som en icke-admin. Svaret ska vara 403.", SPARR_S, _supportsparr,
                 kritisk=True),
        Kontroll("klassning", "Klassningen", S, ["policy"],
                 f"Klassar texten \"{KLASSNINGSTEXT}\". Den ska bli personuppgift och gå till den lokala "
                 "modellen. Samma funktion som promptrutan använder; inget loggas.", SPARR_S, _klassning,
                 kritisk=True),
        Kontroll("maskning", "Maskningen", S, ["presidio"],
                 "Maskar ett påhittat telefonnummer, en e-post och ett testpersonnummer. Inget av dem får finnas kvar.",
                 SPARR_S, _maskning, kritisk=True),
        Kontroll("integritetsvakt", "Integritetsvakten", S, ["policy"],
                 "Läser senaste körningen: PII-larm, avvikelser som väntar och om vakten har kört.",
                 300, _integritetsvakt),
        Kontroll("beroenden", "Sårbarheter i beroendena", S, [],
                 "Läser veckans granskning av låsfilerna (pip-audit och npm audit, måndagar 06:45 på "
                 "servern). Fel när den har uteblivit i mer än 8 dagar eller hittat kända sårbarheter.",
                 3600, _beroendegranskning),
        # AI: riktiga anrop, sällan.
        Kontroll("ai-claude", "Claude (formai-frontier)", "ai", ["litellm", "anthropic"],
                 "Ett riktigt anrop med 16 tokens var tionde minut.", AI_S, _ai("formai-frontier"), langsam_ms=15000),
        Kontroll("ai-openai", "OpenAI (formai-cloud)", "ai", ["litellm", "openai"],
                 "Ett riktigt anrop med 16 tokens var tionde minut.", AI_S, _ai("formai-cloud"), langsam_ms=15000),
        Kontroll("ai-lokal", "Lokala modellen (formai-coder)", "ai", ["litellm", "ollama"],
                 "Ett riktigt anrop med 16 tokens var tionde minut. Modellen tar ett anrop åt gången, "
                 "så under ett appbygge blir det varning (upptagen); larm först efter ~30 min utan svar.",
                 AI_S, _ai("formai-coder", en_plats=True), langsam_ms=20000),
        Kontroll("m365", "Microsoft-inloggningen", "extern", ["m365"], "Nås Entra ID från servern?", EXTERN_S,
                 _nar("https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration"),
                 langsam_ms=3000),
        Kontroll("github", "GitHub", "extern", ["github"], "Nås GitHub från servern?", EXTERN_S,
                 _nar("https://api.github.com/"), langsam_ms=3000),
        Kontroll("resend", "Resend (e-post ut)", "extern", ["resend"], "Nås Resend från servern?", EXTERN_S,
                 _nar("https://api.resend.com/"), langsam_ms=3000),
    ]


# ---- Vakten ------------------------------------------------------------------------------
def _iso(t: float | None) -> str | None:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds") if t else None


class Vakt:
    def __init__(self, lista: list[Kontroll] | None = None, larm: Callable[[str, str], None] | None = None):
        self.lista = lista if lista is not None else kontroller()
        self.lage: dict[str, Lage] = {k.id: Lage() for k in self.lista}
        self.handelser: deque = deque(maxlen=HANDELSER)
        self.las = threading.Lock()
        self.pagar: set[str] = set()
        self.startad = time.time()
        self.larm = larm

    def kor(self, k: Kontroll) -> None:
        t0 = time.perf_counter()
        try:
            u = k.fn()
        except Exception as e:  # noqa: BLE001 — timeout, DNS, vägrad anslutning = svarar inte
            u = Utfall(FEL, f"Svarar inte ({type(e).__name__}).")
        ms = int((time.perf_counter() - t0) * 1000)
        if u.status == OK and ms > k.langsam_ms:
            u = Utfall(VARNING, f"Långsam: {ms} ms. " + u.detalj, u.varden)
        self.registrera(k, u, ms)

    def registrera(self, k: Kontroll, u: Utfall, ms: int, nu: float | None = None) -> None:
        nu = nu or time.time()
        with self.las:
            s = self.lage[k.id]
            status, nasta = u.status, nu + k.intervall
            if u.status == FEL and not (k.kritisk and u.oppen):
                s.missar += 1
                if s.missar == 1:      # första missen: varning och snabb omprövning
                    status, nasta = VARNING, nu + OMPROVNING_S
                    u = Utfall(VARNING, "Misslyckades en gång, kontrolleras igen om 10 s. " + u.detalj, u.varden)
            elif u.status == FEL:      # en spärr som släppte igenom: fel direkt
                s.missar += 1
            else:
                s.missar = 0
            forra = s.status
            if status != forra:
                s.sedan = nu
                if not (forra == OKAND and status == OK):
                    self.handelser.appendleft({"tid": _iso(nu), "id": k.id, "namn": k.namn,
                                               "fran": forra, "till": status, "detalj": u.detalj})
            s.status, s.detalj, s.varden, s.ms, s.senast, s.nasta = status, u.detalj, u.varden, ms, nu, nasta
            s.historik.append((int(nu), _RANG[status], ms))
            skicka = None
            if self.larm and status == FEL and forra != FEL and nu - s.senaste_larm > LARM_PAUS_S:
                s.senaste_larm = nu
                skicka = (f"FormA(I): {k.namn} fungerar inte", f"{k.namn}: {u.detalj}\n\nVad som kontrolleras: {k.vad}")
            elif self.larm and forra == FEL and status == OK and s.senaste_larm:
                skicka = (f"FormA(I): {k.namn} fungerar igen", f"{k.namn}: {u.detalj}")
        if skicka:
            try:
                self.larm(*skicka)
            except Exception:  # noqa: BLE001 — ett larm som inte går iväg får inte stoppa vakten
                pass

    def forfallna(self, nu: float | None = None) -> list[Kontroll]:
        nu = nu or time.time()
        with self.las:
            return [k for k in self.lista if k.id not in self.pagar and self.lage[k.id].nasta <= nu]

    def ogonblick(self) -> dict:
        with self.las:
            rader = []
            for k in self.lista:
                s = self.lage[k.id]
                rader.append({
                    "id": k.id, "namn": k.namn, "grupp": k.grupp, "noder": k.noder, "vad": k.vad,
                    "intervall": k.intervall, "kritisk": k.kritisk, "status": s.status, "detalj": s.detalj,
                    "varden": s.varden, "ms": s.ms, "senast": _iso(s.senast), "sedan": _iso(s.sedan),
                    "historik": list(s.historik),
                })
            handelser = list(self.handelser)[:60]
        antal = {st: sum(1 for r in rader if r["status"] == st) for st in (OK, VARNING, FEL, OKAND)}
        varst = FEL if antal[FEL] else VARNING if antal[VARNING] else OK if antal[OK] else OKAND
        return {"tid": _iso(time.time()), "startad": _iso(self.startad), "status": varst, "antal": antal,
                "grupper": GRUPPER, "kontroller": rader, "handelser": handelser,
                "ej_overvakade": EJ_OVERVAKADE, "larm_mejl": bool(self.larm)}


_vakt: Vakt | None = None
_start_las = threading.Lock()


def _mejllarm() -> Callable[[str, str], None] | None:
    mottagare = [a.strip() for a in os.environ.get("HALSA_LARM_MEJL", "").split(",") if a.strip()]
    if not mottagare:
        return None

    def skicka(amne: str, text: str) -> None:
        from . import mail
        for till in mottagare:
            mail.skicka(till, amne, text + "\n\nDriftläget: " + SUPPORT + "/#driftlage")
    return skicka


def _slinga(v: Vakt) -> None:
    time.sleep(STARTFORDROJNING_S)
    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="halsa") as pool:
        while True:
            for k in v.forfallna():
                with v.las:
                    v.pagar.add(k.id)

                def jobb(k: Kontroll = k) -> None:
                    try:
                        v.kor(k)
                    finally:
                        with v.las:
                            v.pagar.discard(k.id)
                pool.submit(jobb)
            time.sleep(2)


def starta() -> Vakt | None:
    """Startar vakten en gång. HALSA_VAKT=av stänger av (testerna)."""
    global _vakt
    if os.environ.get("HALSA_VAKT", "").lower() in ("av", "0", "false"):
        return None
    with _start_las:
        if _vakt is None:
            _vakt = Vakt(larm=_mejllarm())
            threading.Thread(target=_slinga, args=(_vakt,), name="halsovakt", daemon=True).start()
    return _vakt


def ogonblick() -> dict:
    v = starta()
    if v is None:
        return {"status": OKAND, "kontroller": [], "handelser": [], "antal": {}, "grupper": GRUPPER,
                "ej_overvakade": EJ_OVERVAKADE, "avstangd": True}
    return v.ogonblick()
