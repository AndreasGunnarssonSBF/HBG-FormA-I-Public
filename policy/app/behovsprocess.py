"""Behovsprocessen — vägen från ett behov till en levererad lösning (2026-10-08).

Förslaget kom från en pilotanvändare: innan man börjar prompta fram en
lösning ska verksamheten beskriva behovet, förankra det hos ansvarig chef och ta
ställning till ägarfrågan; när lösningen är byggd ska den testas och valideras och
resultatet återrapporteras till chefen. Det här är den processen som data:

    vantar_chef ──chefen säger ja──▶ forankrat ──app kopplas──▶ byggs
         │                                                         │
         └──chefen säger nej──▶ avslaget        validerat ◀──test──┘
                                                    │
                                     återrapport ──▶ levererat

**Byggd men inte påslagen.** Funktionsflaggan `behovsprocess` är AV som standard
(`default_pa: False` i funktioner.py). Medan den är av:
  * når bara admins sidan och API:t (för att kunna prova flödet),
  * skickas INGA mejl — varje mejl som hade gått iväg loggas i ärendets historik
    som "ej skickat", så att man kan se exakt vad som HADE hänt.
Inget i bygget kräver i dag ett förankrat behov. Den spärren är ett senare beslut.

Varför chefen själv måste klicka, och inte en admin åt hen: hela poängen med
förankringen är att den som äger tiden och verksamhetsfrågan har sagt ja. En admin som
godkänner i chefens ställe hade gjort steget till en formalitet.

Lagring: en JSON-fil i projekt-volymen, samma mönster som needs.py och admins.py.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone

from . import admins, funktioner
from .config import settings
from . import adresser

FID = "behovsprocess"

STATUSAR = ("vantar_chef", "forankrat", "avslaget", "byggs", "validerat", "levererat")
STATUS_NAMN = {
    "vantar_chef": "Väntar på chefens förankring",
    "forankrat": "Förankrat — redo att byggas",
    "avslaget": "Avslaget av chefen",
    "byggs": "Byggs",
    "validerat": "Testat och validerat",
    "levererat": "Levererat och återrapporterat",
}

TYPER = ("visualisering", "analys", "verksamhetsstod", "annat")
DATAKLASSER = ("öppen", "intern", "personuppgift", "känslig", "vet ej")

# Valideringen är en checklista, inte en fritext: varje punkt är ett påstående som
# någon står för med sitt namn. Alla måste vara ikryssade.
VALIDERING = {
    "testad_av_anvandare": "Lösningen är testad av de som ska använda den.",
    "dataklass_stammer": "Dataklassen stämmer med vilka uppgifter lösningen faktiskt hanterar.",
    "ai_innehall_granskat": "AI-genererat innehåll (texter, siffror, slutsatser) är granskat.",
    "agare_bekraftad": "Systemägaren känner till lösningen och tar ansvar för den.",
}

MAX_TEXT = 4000


class ProcessFel(ValueError):
    """Ett regelbrott i processen — routern gör det till 400/403/409."""

    def __init__(self, meddelande: str, status: int = 400):
        super().__init__(meddelande)
        self.status = status


# ---- lagring ----------------------------------------------------------------

def _path() -> str:
    p = settings.behovsprocess_path or os.path.join(settings.projects_dir, "_behovsprocess.json")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


def _load() -> list[dict]:
    p = _path()
    if not os.path.exists(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001 — trasig fil ska inte ta ned tjänsten
        return []


def _save(items: list[dict]) -> None:
    p = _path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _norm(e: str | None) -> str:
    return (e or "").strip().lower()


def _text(v, falt: str, kravs: bool = True, max_len: int = MAX_TEXT) -> str:
    s = (v or "").strip() if isinstance(v, str) else ""
    if kravs and not s:
        raise ProcessFel(f"{falt} måste fyllas i.")
    if len(s) > max_len:
        raise ProcessFel(f"{falt} är för lång (max {max_len} tecken).")
    return s


def _epost(v, falt: str, kravs: bool = True) -> str:
    from . import mail
    e = _norm(v if isinstance(v, str) else "")
    if not e:
        if kravs:
            raise ProcessFel(f"{falt} måste anges (e-postadress).")
        return ""
    if not mail.mottagare_ok(e):
        raise ProcessFel(adresser.fyll(f"{falt}: ange en adress i organisationen (…@[[MEJLDOMAN]])."))
    return e


def _logga(arende: dict, av: str, handelse: str, kommentar: str = "") -> None:
    arende.setdefault("historik", []).append(
        {"tid": _now(), "av": av, "handelse": handelse, "kommentar": kommentar})
    arende["uppdaterad"] = _now()


# ---- mejl -------------------------------------------------------------------

def _mejla(arende: dict, till: str, amne: str, text: str, skicka=None) -> None:
    """Skicka — men bara om funktionen är påslagen. Annars loggas mejlet som 'ej
    skickat', så att en admin som provar flödet ser vad som HADE gått iväg."""
    if not funktioner.ar_pa(FID):
        _logga(arende, "systemet", "mejl ej skickat (funktionen är avstängd)",
               f"Till {till}: {amne}")
        return
    if skicka is None:
        from . import mail
        skicka = lambda t, a, x: mail.skicka(t, a, x)  # noqa: E731
    ok, notis = skicka(till, amne, text)
    _logga(arende, "systemet", "mejl skickat" if ok else "mejl misslyckades",
           f"Till {till}: {amne}" + ("" if ok else f" ({notis})"))


def _lank(arende: dict) -> str:
    return f"{adresser.FORMA}/behov#{arende['id']}"


# ---- roller -----------------------------------------------------------------

def roller(arende: dict, epost: str | None) -> set[str]:
    e = _norm(epost)
    r: set[str] = set()
    if not e:
        return r
    if e == arende.get("bestallare"):
        r.add("bestallare")
    if e == arende.get("chef"):
        r.add("chef")
    if e == arende.get("systemagare"):
        r.add("systemagare")
    if e and e == arende.get("systemforvaltare"):
        r.add("systemforvaltare")
    if admins.is_admin(e):
        r.add("admin")
    return r


def far_se(arende: dict, epost: str | None) -> bool:
    return bool(roller(arende, epost))


def _kravs_roll(arende: dict, epost: str, tillatna: set[str], vad: str) -> set[str]:
    r = roller(arende, epost)
    if not (r & tillatna):
        raise ProcessFel(f"Du har inte rätt roll för att {vad}.", 403)
    return r


def _kravs_status(arende: dict, *statusar: str) -> None:
    if arende.get("status") not in statusar:
        nu = STATUS_NAMN.get(arende.get("status"), arende.get("status"))
        raise ProcessFel(f"Ärendet är i läget ”{nu}” — det här steget går inte nu.", 409)


# ---- steg 1: behovsformuläret ------------------------------------------------

def skapa(bestallare: str, f: dict, skicka=None) -> dict:
    """Behovsformuläret. Ägarfrågan (systemägare) besvaras redan här, och chefen får
    ett mejl med en länk för att förankra."""
    bestallare = _norm(bestallare)
    if not bestallare:
        raise ProcessFel("Du måste vara inloggad.", 403)
    typ = _text(f.get("typ"), "Typ av verktyg", max_len=40)
    if typ not in TYPER:
        raise ProcessFel(f"Typ av verktyg måste vara en av: {', '.join(TYPER)}.")
    dataklass = _text(f.get("dataklass"), "Förväntad dataklass", max_len=20)
    if dataklass not in DATAKLASSER:
        raise ProcessFel(f"Förväntad dataklass måste vara en av: {', '.join(DATAKLASSER)}.")
    chef = _epost(f.get("chef"), "Ansvarig chef")
    if chef == bestallare:
        raise ProcessFel("Ansvarig chef kan inte vara du själv — förankringen ska göras "
                         "av någon annan än den som beställer.")
    arende = {
        "id": "beh-" + uuid.uuid4().hex[:10],
        "skapad": _now(),
        "uppdaterad": _now(),
        "status": "vantar_chef",
        "bestallare": bestallare,
        "verksamhet": _text(f.get("verksamhet"), "Verksamhet", max_len=200),
        "titel": _text(f.get("titel"), "Rubrik", max_len=200),
        "behov": _text(f.get("behov"), "Varför behövs verktyget"),
        "typ": typ,
        "malgrupp": _text(f.get("malgrupp"), "Vem ska använda det", max_len=500),
        "dataklass": dataklass,
        "tid_uppskattning": _text(f.get("tid_uppskattning"), "Uppskattad arbetstid",
                                  kravs=False, max_len=200),
        "chef": chef,
        "systemagare": _epost(f.get("systemagare"), "Systemägare"),
        "systemforvaltare": _epost(f.get("systemforvaltare"), "Systemförvaltare", kravs=False),
        "historik": [],
    }
    _logga(arende, bestallare, "behovet registrerat")
    _mejla(arende, chef, f"FormA(I): förankra behovet ”{arende['titel']}”",
           f"Hej!\n\n{bestallare} vill bygga ett verktyg i FormA(I) och har angett dig som "
           f"ansvarig chef.\n\nBehov: {arende['titel']}\nVerksamhet: {arende['verksamhet']}\n"
           f"Varför: {arende['behov']}\nSystemägare: {arende['systemagare']}\n\n"
           f"Innan arbetet börjar behöver du ta ställning: finns behovet, och kan tid "
           f"avsättas för arbetet?\n\nSvara här: {_lank(arende)}\n", skicka)
    items = _load()
    items.append(arende)
    _save(items)
    return arende


# ---- steg 2: chefens förankring ----------------------------------------------

def forankra(arende_id: str, epost: str, ja: bool, kommentar: str = "",
             tid_avsatt: str = "", skicka=None) -> dict:
    items = _load()
    a = _hitta(items, arende_id)
    # Bara chefen — inte admin. Se modulens docstring.
    if "chef" not in roller(a, epost):
        raise ProcessFel("Bara den chef som angetts i behovet kan förankra det.", 403)
    _kravs_status(a, "vantar_chef")
    kommentar = _text(kommentar, "Kommentar", kravs=not ja, max_len=1000)
    if ja:
        tid_avsatt = _text(tid_avsatt, "Avsatt tid")
    a["chef_beslut"] = {"ja": bool(ja), "kommentar": kommentar,
                        "tid_avsatt": tid_avsatt if ja else "", "tid": _now()}
    a["status"] = "forankrat" if ja else "avslaget"
    _logga(a, _norm(epost), "förankrat av chefen" if ja else "avslaget av chefen", kommentar)
    _mejla(a, a["bestallare"],
           f"FormA(I): ”{a['titel']}” är {'förankrat' if ja else 'avslaget'}",
           (f"Din chef har förankrat behovet. Avsatt tid: {tid_avsatt}.\n\nDu kan nu börja "
            f"bygga. Koppla appen till behovet när den finns: {_lank(a)}\n" if ja else
            f"Din chef har inte förankrat behovet.\n\nKommentar: {kommentar}\n\n{_lank(a)}\n"),
           skicka)
    _save(items)
    return a


# ---- steg 3: lösningen byggs -------------------------------------------------

def koppla_app(arende_id: str, epost: str, project_id: str) -> dict:
    items = _load()
    a = _hitta(items, arende_id)
    _kravs_roll(a, epost, {"bestallare", "systemagare", "systemforvaltare", "admin"},
                "koppla en app")
    _kravs_status(a, "forankrat", "byggs")
    pid = _text(project_id, "App-id", max_len=80)
    a["app_id"] = pid
    a["status"] = "byggs"
    _logga(a, _norm(epost), "app kopplad", pid)
    _save(items)
    return a


# ---- steg 4: test och validering ----------------------------------------------

def validera(arende_id: str, epost: str, checklista: dict, kommentar: str = "") -> dict:
    items = _load()
    a = _hitta(items, arende_id)
    _kravs_roll(a, epost, {"bestallare", "systemagare", "systemforvaltare"}, "validera")
    _kravs_status(a, "byggs")
    saknas = [txt for nyckel, txt in VALIDERING.items() if not (checklista or {}).get(nyckel)]
    if saknas:
        raise ProcessFel("Alla punkter i valideringen måste vara uppfyllda. Saknas: "
                         + " · ".join(saknas))
    a["validering"] = {"av": _norm(epost), "tid": _now(),
                       "kommentar": _text(kommentar, "Kommentar", kravs=False, max_len=1000),
                       "checklista": {k: True for k in VALIDERING}}
    a["status"] = "validerat"
    _logga(a, _norm(epost), "testat och validerat", a["validering"]["kommentar"])
    _save(items)
    return a


# ---- steg 5: återrapport till chefen -------------------------------------------

def aterrapportera(arende_id: str, epost: str, resultat: str, skicka=None) -> dict:
    items = _load()
    a = _hitta(items, arende_id)
    _kravs_roll(a, epost, {"bestallare", "systemagare", "systemforvaltare"}, "återrapportera")
    _kravs_status(a, "validerat")
    resultat = _text(resultat, "Resultat")
    a["aterrapport"] = {"av": _norm(epost), "tid": _now(), "resultat": resultat}
    a["status"] = "levererat"
    _logga(a, _norm(epost), "levererat och återrapporterat")
    _mejla(a, a["chef"], f"FormA(I): ”{a['titel']}” är levererat",
           f"Hej!\n\nLösningen för behovet ”{a['titel']}” är byggd, testad och validerad.\n\n"
           f"Resultat och leverans:\n{resultat}\n\nApp: {a.get('app_id') or '—'}\n"
           f"Systemägare: {a['systemagare']}\n\nHela ärendet: {_lank(a)}\n", skicka)
    _save(items)
    return a


# ---- läsning ------------------------------------------------------------------

def _hitta(items: list[dict], arende_id: str) -> dict:
    for a in items:
        if a.get("id") == arende_id:
            return a
    raise ProcessFel("Ärendet finns inte.", 404)


def hamta(arende_id: str, epost: str) -> dict:
    a = _hitta(_load(), arende_id)
    if not far_se(a, epost):
        raise ProcessFel("Ärendet finns inte.", 404)  # 404, inte 403: läck inte att det finns
    return a


def mina(epost: str) -> list[dict]:
    """Ärenden där jag har en roll. Admin ser alla."""
    e = _norm(epost)
    if not e:
        return []
    alla = _load()
    ut = alla if admins.is_admin(e) else [a for a in alla if far_se(a, e)]
    return sorted(ut, key=lambda a: a.get("uppdaterad") or "", reverse=True)
