"""Upptäck prompter som beskriver ett FLÖDE, inte en app — och ta emot beställningen.

Bakgrund (2026-09-10): en användare skrev en genomtänkt kravspec för en app som skulle
bevaka event, hämta från externa källor och mejla honom när något dök upp. Först EFTER
att han tryckt Bygg fick han veta att halva specen inte går: en byggd app har ingen
internetåtkomst (`connect-src 'self'`), ingen bakgrundsprocess och ingen e-post.

Det är medvetna gränser, inte brister. Men att låta någon skriva färdigt och sedan säga
nej är fel ordning — och slutsatsen blir "verktyget är svagt", inte "uppgiften hörde
hemma någon annanstans". Plattformen HAR en plats för sådant: n8n, som når internet och
kan skicka e-post.

Den här modulen gör två saker:
  1. `upptack()` — läser en prompt och avgör om den beskriver automation.
  2. `registrera()` / `begaranden()` — tar emot en beställning av ett n8n-flöde.

⚠️ Detektorn BLOCKERAR ingenting. Den är ett erbjudande, inte en grind. Fel gissning
kostar en notis som går att ignorera; att tiga kostar en användares förtroende.
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone

from . import mail
from .config import settings

log = logging.getLogger(__name__)

# Fyra kategorier. Ett ensamt ord räcker INTE — "skicka e-post" kan vara en mailto-länk
# i en helt vanlig app, och "automatiskt" säger folk om det mesta. Kravet på träff i
# minst TVÅ kategorier är det som skiljer en notis från brus.
#
# ⚠️ `*` betyder "resten av ordet". Utan det bryter svensk böjning frasmatchningen på
# en enda bokstav: "bevakaR marknaden" matchar inte "bevaka marknaden", och "skickaR
# e-post" inte "skicka e-post". Uppmätt när testet föll — två kategorier missade samma
# mening av samma skäl. Stjärnan tar -r, -de, -t och -s i ett svep.
SIGNALER: dict[str, tuple[str, ...]] = {
    # VECKODAGARNA SAKNADES (2026-09-17). Den första riktiga beställningen i kön lyder
    # "Varje fredag: hämta nya beslut från kommunfullmäktiges protokoll och mejla mig
    # en sammanfattning" — ett läroboksexempel på ett flöde, som detektorn ändå teg om:
    # "varje fredag" fanns inte bland orden, så bara `avisera` träffade och kravet på två
    # kategorier föll. Folk skriver den dag de menar, inte "varje vecka".
    # Formerna som tas med: "varje fredag", "på fredagar", "fredagsmorgon" — alla
    # innehåller dagens namn, så en ensam delsträng per dag räcker. Den betalas med en
    # smula brus ("boka fredagar"), och det är rätt pris: en ensam schema-träff utlöser
    # aldrig något på egen hand.
    "schema": (
        "varje dag", "dagligen", "varje vecka", "veckovis", "varje morgon", "varje natt",
        "varje månad", "månadsvis", "schemalag", "schemalägg", "regelbundet",
        "kontinuerligt", "löpande", "med jämna mellanrum", "cron", "en gång om dagen",
        # Veckodagar — täcker "varje måndag", "på måndagar", "måndagsmorgon".
        "måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag",
        # Övriga perioder folk faktiskt skriver.
        "varje kvartal", "kvartalsvis", "varje år", "årligen", "varje timme", "timvis",
        "varje kväll", "varje helg", "varje dygn", "nattligen", "halvtimme",
        "varannan dag", "varannan vecka", "varannan timme", "varje arbetsdag",
        "en gång i veckan", "en gång i månaden", "en gång per", "gånger om dagen",
        "gånger i veckan", "vid månadsskiftet", "i slutet av varje", "i början av varje",
        "återkommande", "periodisk", "vid en bestämd tid", "automatiskt varje",
    ),
    "hamta": (
        # ORDEN EMELLAN SAKNADES (2026-09-18). "hämta* från" krävde att `från` kom
        # direkt efter verbet — men ingen skriver så. Den första riktiga rapporten löd
        # "hämtar nya statsbidrag från Statsbidragsportalen en gång i veckan": tre ord
        # emellan, noll träff, ingen blå ruta. Användaren fick i stället bygg-modellens
        # nej-lista ("appen har ingen internetåtkomst") och trodde att n8n-kopplingen
        # var trasig. `~` = upp till fyra ord emellan.
        "hämta~från", "hämta~webben", "hämta~sajten", "hämta~hemsidan",
        "hämta* från", "webbskrap", "skrapa*", "scanna* marknaden", "rss",
        "extern källa", "externa källor", "externt api", "från internet", "från webben",
        "meetup", "eventbrite", "linkedin", "omvärldsbevak", "bevaka* marknaden",
        "sök* på nätet",
        # "bevaka" utan objekt: folk skriver "bevaka Statsbidragsportalen", inte
        # "bevaka marknaden". Kan träffa internt ("bevaka våra ärenden") — men en
        # ensam kategori utlöser aldrig rutan, och rutan är ett erbjudande, inte en grind.
        "bevaka*", "håll* koll på",
    ),
    "avisera": (
        "skicka* e-post", "skicka* mejl", "skicka* mail", "mejla* mig", "maila* mig",
        "notisutskick", "rapporter* tillbaka", "påminnelse", "avisering", "larma* mig",
        "påminn* mig", "påminn* oss", "påminn* om", "hör* av sig", "mejla* ut",
        "notifier*", "skicka* en rapport", "sammanfattning varje",
    ),
    "bakgrund": (
        "i bakgrunden", "utan att jag", "när jag inte", "även när", "själv scanna",
        "själva scanna", "autonom", "av sig själv", "utan att någon",
    ),
}


# FÖRKORTNINGAR MÅSTE MATCHA SOM EGET ORD. "rss" som delsträng träffar *Ande**rss**on* —
# och därmed Larsson, Persson, Karlsson: några av Sveriges vanligaste efternamn. Upptäckt
# 2026-09-17 när detektorn kördes mot de 92 byggda apparnas titlar och flaggade en app
# som bara innehöll ett personnamn. Samma fälla gäller "cron" (Cronqvist). Långa ord som
# "meetup" eller "omvärldsbevak" klarar sig som delsträngar; korta bokstavskombinationer
# gör det inte. Listan är explicit — inte en regel om ordlängd, eftersom "mejl" måste
# fortsätta träffa "mejlar".
ORDGRANS: frozenset[str] = frozenset({"rss", "cron"})

# PASSIV FORM ÄR EN BESKRIVNING, INTE EN BESTÄLLNING (2026-10-14). Den som klistrar in
# en NIS 2-text får "sårbarheter bevakas" och "hot bevakas löpande" — hur verksamheten
# arbetar, inte vad appen ska göra. Den som vill ha ett flöde skriver "bevaka", "bevakar",
# "bevakning". Bara `-s` direkt efter stammen utesluts; "bevakades" träffar fortfarande.
INTE_PASSIV: frozenset[str] = frozenset({"bevaka*"})


# ORDEN MÅSTE BÖRJA DÄR ETT ORD BÖRJAR (2026-10-14). "regelbundet" som delsträng träffar
# *o**regelbundet*** — motsatsen. En användare klistrade in mognadsnivåer för NIS 2
# ("uppföljningen sker oregelbundet") och fick n8n-rutan mitt i sin app. Svenska sätter
# ihop ord, men våra mönster är skrivna som ordets BÖRJAN ("omvärldsbevak", "schemalag"),
# så en vänstergräns kostar ingenting. Slutet lämnas öppet — böjningen bor där.
_START = r"(?<!\w)"


def _matchar(monster: str, low: str) -> bool:
    """`*` = resten av ordet. `~` = resten av ordet + upp till fyra ord emellan.

    Alla mönster måste börja vid en ordgräns; utan `*`/`~` är slutet öppet ändå."""
    if monster in ORDGRANS:
        return re.search(rf"\b{re.escape(monster)}\b", low) is not None
    if "~" in monster:
        lucka = r"\w*(?:\s+\S+){0,4}\s+"
        return re.search(_START + lucka.join(re.escape(d) for d in monster.split("~")),
                         low) is not None
    if monster in INTE_PASSIV:
        # "sårbarheter bevakas" beskriver hur verksamheten arbetar, inte vad appen ska göra.
        return re.search(_START + re.escape(monster.rstrip("*")) + r"(?!s\b)\w*",
                         low) is not None
    return re.search(_START + r"\w*".join(re.escape(d) for d in monster.split("*")),
                     low) is not None


def upptack(text: str) -> dict:
    """Beskriver texten ett flöde? Returnerar {'flode': bool, 'kategorier': {...}}."""
    low = (text or "").lower()
    traffar = {
        kategori: [ord_ for ord_ in ord_lista if _matchar(ord_, low)]
        for kategori, ord_lista in SIGNALER.items()
    }
    traffade = {k: v for k, v in traffar.items() if v}
    # SCHEMA + AVISERA RÄCKER INTE LÄNGRE (2026-09-23). Sedan appar kan lägga egna
    # påminnelser (`./paminnelser`) klarar en app "påminn ansvarig varje kvartal" själv.
    # Att ändå skicka den användaren till n8n vore att be henne lära sig plattformens
    # arkitektur för att lösa sitt jobb — beställarens invändning, ordagrant: "våra
    # användare ska inte kunna n8n eller att en app ska delas i 3 delar."
    # Kvar som flöde: att HÄMTA något utifrån, och att köra HELT utan att någon öppnar
    # appen (`bakgrund`) — det kan en app fortfarande inte.
    kvar = {k for k in traffade if k in ("hamta", "bakgrund")}
    return {
        "flode": len(traffade) >= 2 and bool(kvar),
        "kategorier": traffade,
        # Vad appen inte kan — formulerat som fakta om plattformen, inte som ett nej.
        "varfor": _varfor(traffade),
    }


def _varfor(traffade: dict) -> list[str]:
    skal = []
    if "hamta" in traffade:
        skal.append("Byggda appar har ingen internetåtkomst — de kan inte hämta från "
                    "externa källor.")
    if "bakgrund" in traffade:
        skal.append("En app kör bara när någon har den öppen. Det finns ingen "
                    "bakgrundsprocess som fortsätter när du loggat ut.")
    # SCHEMA + AVISERA nämns INTE längre som hinder: appen kan lägga påminnelser via
    # ./paminnelser och plattformen skickar dem. Stod det kvar här skulle rutan säga
    # att appen inte kan något den faktiskt kan.
    return skal


# ---- Beställningar ---------------------------------------------------------
# Fil-backat och atomiskt, samma mönster som registry.py/reviews.py/larm.py.

def _sokvag() -> str:
    return os.path.join(settings.projects_dir, "_automation_begaranden.json")


def _las() -> list[dict]:
    try:
        with open(_sokvag(), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, list) else []
    except Exception:  # noqa: BLE001 — saknad/trasig fil → tom lista, aldrig krasch
        return []


def _skriv(rader: list[dict]) -> None:
    p = _sokvag()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(rader, fh, ensure_ascii=False)
    os.replace(tmp, p)


def _notifiera(rad: dict) -> None:
    """Tala om för en människa att det kommit en beställning.

    ⚠️ DET HÄR VAR HELA POÄNGEN, OCH DET SAKNADES (upptäckt 2026-09-16).
    Knappen svarade "Tack — beställningen är noterad. Någon hör av sig." Ingen hörde
    av sig: raden skrevs till en JSON-fil som ingenting läste, och menyvalet
    "Automation (n8n)" pekade på n8n självt, inte på kön. En kö som ingen ser är
    sämre än ingen kö — den bär ett löfte den inte kan hålla.

    Mejlet får aldrig fälla beställningen: går posten inte fram är raden ändå
    sparad, och den syns i admin-vyn. Samma val som integritetsvakten gör.
    """
    mottagare = (os.environ.get("AUTOMATION_MAIL_TO")
                 or os.environ.get("INTEGRITY_MAIL_TO") or "").strip()
    if not mottagare:
        log.info("automation: ingen mottagare satt (AUTOMATION_MAIL_TO) — hoppar notis")
        return
    prompt = rad.get("prompt") or ""
    kategorier = ", ".join(rad.get("kategorier") or []) or "—"
    text = (
        f"En medarbetare har bett om ett n8n-flöde.\n\n"
        f"Från:       {rad.get('av') or 'okänd'}\n"
        f"Kategorier: {kategorier}\n"
        f"Beställning-id: {rad.get('id')}\n\n"
        f"Beskrivning:\n{prompt}\n\n"
        f"Hantera i FormA(I) under Admin → Flödesbeställningar.\n\n"
        f"—\nFormA(I) · automation"
    )
    html = (
        '<!DOCTYPE html><html lang="sv"><body style="margin:0;padding:0;background:#f4f5f7;">'
        '<div style="max-width:640px;margin:0 auto;padding:24px 16px;font-family:-apple-system,'
        'Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#1a1a1a;">'
        '<div style="background:#fff;border:1px solid #e3e5e8;border-radius:12px;padding:24px;">'
        '<h1 style="margin:0 0 4px;font-size:20px;color:#0b5c5c;">Ny beställning av n8n-flöde</h1>'
        f'<p style="margin:0 0 18px;font-size:14px;color:#5a6570;">Från {_esc(rad.get("av") or "okänd")}'
        f' · kategorier: {_esc(kategorier)}</p>'
        f'<div style="border:1px solid #e3e5e8;border-radius:10px;padding:16px;font-size:15px;'
        f'line-height:1.55;white-space:pre-wrap;">{_esc(prompt)}</div>'
        f'<p style="margin:16px 0 0;font-size:13px;color:#5a6570;">Beställning-id '
        f'<code>{_esc(rad.get("id") or "")}</code> · hantera under Admin → Flödesbeställningar.</p>'
        '</div></div></body></html>'
    )
    ok, notis = mail.skicka(mottagare, "Ny beställning av n8n-flöde", text,
                            kontrollera_doman=False, html=html)
    log.info("automation: notis om %s: %s", rad.get("id"), notis)
    if not ok:
        log.warning("automation: notisen gick inte fram (%s) — beställningen är ändå "
                    "sparad och syns i admin-vyn", notis)


def _esc(s: str) -> str:
    """Beställningstexten är användarens fritext och går in i ett HTML-mejl."""
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


def registrera(prompt: str, av: str | None, app_id: str | None = None) -> dict:
    """Ta emot en beställning av ett n8n-flöde."""
    rad = {
        "id": uuid.uuid4().hex[:12],
        "prompt": (prompt or "").strip()[:4000],
        "av": (av or "").strip().lower() or None,
        "app_id": app_id or None,
        "status": "ny",
        "skapad": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kategorier": sorted(upptack(prompt).get("kategorier", {}).keys()),
    }
    rader = _las()
    rader.insert(0, rad)
    _skriv(rader[:500])
    try:
        _notifiera(rad)
    except Exception as e:  # noqa: BLE001 — en trasig mejlväg får inte tappa beställningen
        log.warning("automation: notis kastade %s: %s", type(e).__name__, e)
    return rad


def begaranden(status: str | None = None) -> list[dict]:
    rader = _las()
    return [r for r in rader if not status or r.get("status") == status]


def satt_status(begaran_id: str, status: str) -> dict | None:
    """'ny' → 'pabörjad' → 'klar' (eller 'avvisad'). Fritt fält; ingen validering
    utöver att posten finns — statusspråket får växa utan kodändring."""
    rader = _las()
    for r in rader:
        if r.get("id") == begaran_id:
            r["status"] = status
            r["uppdaterad"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            _skriv(rader)
            return r
    return None
