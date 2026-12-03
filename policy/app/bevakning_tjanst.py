"""Självbetjäningen för omvärldsbevakningen (Fas 2) — logiken bakom /bevakning.

En intressent ska kunna sätta upp och justera sin egen bevakning utan att någon av
oss rör en YAML-fil: beskriv behovet → AI:n föreslår frågor och källor → provkör →
spara. Motorn (bevakning.py) kör sedan profilen i morgonkörningen som vilken annan.

Tre saker styr utformningen:

* **Bara den öppna delen.** Fritext som innehåller faktiska personuppgifter
  (personnummer, e-postadress) stoppas. Ämnesord som "hälsa" gör det INTE — att bevaka
  nyheter OM äldreomsorg är öppen data. Mottagaradresserna ligger i ett eget fält.
* **Modellen får aldrig hitta på en källa.** AI-förslaget väljer ur en kontrollerad
  katalog (config/bevakning_katalog.yaml) eller formulerar sökfrågor — adresserna bygger
  vi själva (Google News, OpenAlex). En påhittad RSS-adress hade bevakat ingenting, tyst.
* **Varje knapptryckning kostar.** Tak per person och timme på allt som anropar en
  modell, tak på antal källor och profiler, och provkörningen bedömer högst 40 poster.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from typing import Callable

import yaml

from . import bevakning, bevakning_behov, bevakning_inkorg, bevakning_panel, mail
from .admins import is_admin
from .classification import harda_traffar
from .config import settings
from . import adresser

MODELL = adresser.OPPEN_MODELL          # FORMAI_OPEN_MODEL (standard GPT-5.5, pilotbeslut 2026-09-30)
TAK_PROFILER_PER_PERSON = 5
TAK_KALLOR = 12
TAK_MOTTAGARE = 10
TAK_FRAGOR = 5
POSTER_I_PROV = 40
KALLTAK = 10
TAK_EGNA_KALLOR = 8
# Anrop per person och timme. Missbruksspärr, inte kvot — det riktiga kostnadstaket
# sitter i gatewayen. I minnet: policy är EN process (se ratelimit.py för avvägningen).
ANROPSTAK = {"forslag": 20, "provkor": 10, "snabbrapport": 6, "provmejl": 3, "analys": 4, "fraga": 30, "nyhetsbrev": 6,
             "behov": 10, "provkalla": 40}

_las = threading.Lock()
_anrop: dict[tuple[str, str], deque] = defaultdict(deque)


class Nekad(Exception):
    """Behörighet eller tak — visas för användaren som det är."""


# ---- Grindar ------------------------------------------------------------------

def krav_tak(epost: str, typ: str) -> None:
    nu = time.time()
    with _las:
        q = _anrop[(epost, typ)]
        while q and nu - q[0] > 3600:
            q.popleft()
        if len(q) >= ANROPSTAK[typ]:
            raise Nekad(f"Du har nått taket för den här åtgärden ({ANROPSTAK[typ]} per timme). "
                        "Försök igen om en stund.")
        q.append(nu)


def personuppgifter_i(*texter: str) -> list[str]:
    """Faktiska personuppgifter i fritext. Ämnesord räknas inte — se modulens topp."""
    return sorted({h for t in texter for h in harda_traffar(t or "") if not h.startswith("känsligt")})


def krav_oppen(*texter: str) -> None:
    fynd = personuppgifter_i(*texter)
    if fynd:
        raise ValueError("Omvärldsbevakningen är öppen del och får inte innehålla personuppgifter "
                         f"(hittade: {', '.join(fynd)}). Ta bort dem och försök igen.")


def ar_agare(profil: dict, epost: str) -> bool:
    return bool(epost) and (profil.get("agare", "").lower() == epost.lower() or is_admin(epost))


def far_andra(profil: dict, epost: str) -> bool:
    """Ägaren, en medägare (teamet) eller en admin. Medägare får göra allt utom att ta
    bort bevakningen och ändra vilka som är medägare — det är ägarens."""
    return ar_agare(profil, epost) or (bool(epost) and epost.lower() in profil.get("medagare", []))


# ---- Källkatalogen ----------------------------------------------------------------

def katalog() -> list[dict]:
    try:
        with open(os.path.join(settings.config_dir, "bevakning_katalog.yaml"), encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except OSError:
        return []
    return [k for k in data.get("kallor", []) if isinstance(k, dict) and k.get("id") and k.get("url")]


def _kallval_till_kallor(kallval: list[dict]) -> list[dict]:
    """Sidans källval → motorns källor. Adresserna byggs HÄR, aldrig av en modell."""
    kat = {k["id"]: k for k in katalog()}
    ut = []
    for v in kallval:
        typ = v.get("typ")
        if typ == "katalog" and v.get("id") in kat:
            k = kat[v["id"]]
            # Katalogen kan ge en källa eget tak (Vinnova: alla öppna utlysningar, inte 10).
            rad = {"namn": k["namn"], "typ": k.get("typ") or "rss", "url": k["url"],
                   "tak": max(1, min(int(k.get("tak") or KALLTAK), 50))}
            if k.get("monster"):
                rad["monster"] = k["monster"]          # sidbevakning: bara nyhetslänkarna
            ut.append(rad)
        elif typ == "nyheter" and str(v.get("sok") or "").strip():
            sprak = "en" if v.get("sprak") == "en" else "sv"
            sok = str(v["sok"]).strip()[:150]
            ut.append({"namn": f"Nyheter ({sprak}): {sok}"[:60], "typ": "rss",
                       "url": bevakning.gn_url(sok, sprak, 30), "tak": KALLTAK})
        elif typ == "forskning" and str(v.get("sok") or "").strip():
            sok = str(v["sok"]).strip()[:150]
            ut.append({"namn": f"Forskning: {sok}"[:60], "typ": "openalex", "sok": sok, "tak": KALLTAK})
        elif typ == "egen" and v.get("url"):
            # Egen källa (bevakning_kalla.py): provad på sidan innan den lades till.
            rad = {"namn": v.get("namn") or v["url"], "typ": v["form"], "url": v["url"], "tak": KALLTAK}
            if v["form"] == "sida":
                rad["monster"] = v["monster"]
            ut.append(rad)
    return ut


def _rensa_kallval(kallval) -> list[dict]:
    ut = []
    for v in (kallval or [])[:TAK_KALLOR]:
        if not isinstance(v, dict):
            continue
        typ = v.get("typ")
        if typ == "katalog":
            ut.append({"typ": "katalog", "id": str(v.get("id") or "")[:40]})
        elif typ in ("nyheter", "forskning"):
            rad = {"typ": typ, "sok": str(v.get("sok") or "").strip()[:150]}
            if typ == "nyheter":
                rad["sprak"] = "en" if v.get("sprak") == "en" else "sv"
            ut.append(rad)
        elif typ == "egen":
            url = str(v.get("url") or "").strip()[:500]
            form = v.get("form") if v.get("form") in ("rss", "sida") else ""
            monster = str(v.get("monster") or "").strip()[:80]
            if url.startswith("https://") and form and (form == "rss" or monster):
                rad = {"typ": "egen", "url": url, "form": form,
                       "namn": re.sub(r"\s+", " ", str(v.get("namn") or "")).strip()[:60] or url[8:68]}
                if form == "sida":
                    rad["monster"] = monster
                ut.append(rad)
    return ut


def egna_kallor_ok(kallval: list[dict], befintliga: list[dict] | None = None) -> list[str]:
    """Fel för egna källor: tak, och att adressen fortfarande får hämtas (publik, ej spärrad).
    Ingen hämtning här — den gjordes när källan provades; spärrkollen är billig."""
    from . import bevakning_kalla
    fel = []
    egna = [v for v in kallval if v["typ"] == "egen"]
    if len(egna) > TAK_EGNA_KALLOR:
        fel.append(f"Högst {TAK_EGNA_KALLOR} egna källor.")
    for v in egna:
        try:
            bevakning_kalla.kontrollera(v["url"])
        except bevakning_kalla.Spärr as e:
            fel.append(f"{v['namn']}: {e}")
    return fel


# ---- Profiler ---------------------------------------------------------------------

def _slug(s: str) -> str:
    s = s.lower().translate(str.maketrans("åäöéü", "aaoeu"))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:24] or "bevakning"


def bygg_profil(utkast: dict, agare: str, pid: str, befintlig: dict | None = None) -> dict:
    """Sidans utkast → en profil som motorn kan köra. Kastar ValueError med ett
    begripligt besked (det visas rakt av på sidan)."""
    namn = str(utkast.get("namn") or "").strip()[:80]
    beskrivning = str(utkast.get("beskrivning") or "").strip()[:500]
    fragor = [str(f).strip()[:300] for f in (utkast.get("fragor") or []) if str(f).strip()]
    kallval = _rensa_kallval(utkast.get("kallval"))
    mottagare = [str(m).strip().lower() for m in (utkast.get("mottagare") or []) if str(m).strip()]
    mottagare = list(dict.fromkeys(mottagare)) or [agare.lower()]
    fel = []
    # Behov → utlysningar → projektidéer (bevakning_behov.py). Med behov ersätts frågorna:
    # varje behov blir en fråga, så att urvalet kan säga vilket behov en utlysning passar.
    fel_behov: list[str] = []
    behov = bevakning_behov.validera(utkast.get("behov"), fel_behov)
    for b in behov:
        b["agare"] = b["agare"] or agare.lower()
        if not mail.mottagare_ok(b["agare"]):
            fel_behov.append(f"{b['agare']} kan inte vara behovsägare (bara {', '.join(mail.TILLATNA_DOMANER)}).")
    fel += [f.capitalize().rstrip(".") + "." for f in fel_behov]
    if behov:
        fragor = bevakning_behov.fragor(behov)
    # Granskningspanelen (bevakning_panel.py): 1–3 hattar med var sin modell.
    fel_panel: list[str] = []
    granskning = bevakning_panel.validera(utkast.get("granskning"), fel_panel)
    fel += [f.capitalize().rstrip(".") + "." for f in fel_panel]
    if not namn:
        fel.append("Ge bevakningen ett namn.")
    if not fragor:
        fel.append("Skriv minst en bevakningsfråga, eller lägg till behov.")
    if len(fragor) > TAK_FRAGOR and not behov:
        fel.append(f"Högst {TAK_FRAGOR} frågor.")
    if len(mottagare) > TAK_MOTTAGARE:
        fel.append(f"Högst {TAK_MOTTAGARE} mottagare.")
    for m in mottagare:
        if not mail.mottagare_ok(m):
            fel.append(f"{m} är ingen tillåten mottagare (bara {', '.join(mail.TILLATNA_DOMANER)}).")
    kallor = _kallval_till_kallor(kallval)
    inkorg = (befintlig or {}).get("inkorg", "")      # adressen skapas och tas bort med egna knappar
    if not kallor and not inkorg:
        fel.append("Välj minst en källa.")
    fel += egna_kallor_ok(kallval)
    # Fas 3: analyscykel (tom = bara dagliga träffar) och nivå per mottagare.
    an_in = utkast.get("analys") or {}
    analys = {}
    if isinstance(an_in, dict) and an_in.get("mall"):
        if an_in.get("mall") not in bevakning.ANALYSMALLAR or an_in.get("cykel", "veckovis") not in bevakning.CYKLER:
            fel.append("Okänd analysmall eller cykel.")
        else:
            analys = {"mall": an_in["mall"], "cykel": an_in.get("cykel") or "veckovis",
                      "instruktion": str(an_in.get("instruktion") or "").strip()[:1000]}
            if analys["mall"] == "egen" and not analys["instruktion"]:
                fel.append("En egen analysmall behöver en instruktion.")
    # Medägare: bara ägaren (eller en admin) får ändra listan. En medägare som sparar
    # behåller den lista som finns — annars kunde vem som helst i teamet ta över.
    agare_nu = ((befintlig or {}).get("agare") or agare).lower()
    if befintlig and not ar_agare(befintlig, agare):
        medagare = list(befintlig.get("medagare") or [])
    else:
        medagare = [str(m).strip().lower() for m in (utkast.get("medagare") or []) if str(m).strip()]
        medagare = [m for m in dict.fromkeys(medagare) if m != agare_nu]
        if len(medagare) > TAK_MOTTAGARE:
            fel.append(f"Högst {TAK_MOTTAGARE} medägare.")
        for m in medagare:
            if not mail.mottagare_ok(m):
                fel.append(f"{m} kan inte vara medägare (bara {', '.join(mail.TILLATNA_DOMANER)}).")
    # Teams-adressen: SAKNAS fältet behålls den som finns (sidan och chatten får aldrig se
    # adressen, så de kan inte skicka tillbaka den). "" = koppla bort. En adress = byt.
    if utkast.get("teams_webhook") is None:
        teams_webhook = (befintlig or {}).get("teams_webhook", "")
    else:
        teams_webhook = str(utkast["teams_webhook"]).strip()
        if teams_webhook and not bevakning.teams_ok(teams_webhook):
            fel.append("Teams-adressen måste vara en Workflows-adress från Microsoft (börjar med https:// och "
                       "slutar på …logic.azure.com/… eller …powerplatform.com/…). Se hjälptexten.")
    try:
        direkt_troskel = int(utkast.get("direkt_troskel") or 0)
    except (TypeError, ValueError):
        direkt_troskel = 0
    direkt_troskel = 0 if direkt_troskel < 80 else min(direkt_troskel, 100)
    niva_in = utkast.get("mottagare_niva") or {}
    mottagare_niva = {m: str(niva_in.get(m)) for m in mottagare
                      if isinstance(niva_in, dict) and str(niva_in.get(m)) in bevakning.NIVAER
                      and str(niva_in.get(m)) != "bada"}
    if fel:
        raise ValueError(" ".join(fel))
    krav_oppen(namn, beskrivning, *fragor, *[v.get("sok", "") for v in kallval], analys.get("instruktion", ""),
               *[h["instruktion"] for h in granskning.get("hattar", [])], *[h["namn"] for h in granskning.get("hattar", [])])

    kadens = utkast.get("kadens") if utkast.get("kadens") in bevakning.KADENSER else "vardagar"
    try:
        troskel = max(40, min(int(utkast.get("troskel") or 70), 95))
    except (TypeError, ValueError):
        troskel = 70
    nu = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "id": pid, "namn": namn, "agare": agare_nu, "medagare": medagare,
        "aktiv": bool(utkast.get("aktiv", True)), "klass": "oppen", "kadens": kadens,
        "format": "signal", "mottagare": mottagare, "mottagare_niva": mottagare_niva,
        "beskrivning": beskrivning, "fragor": fragor, "kallval": kallval, "kallor": kallor,
        "analys": analys, "teams_webhook": teams_webhook, "direkt_troskel": direkt_troskel,
        "granskning": granskning, "behov": behov, "inkorg": inkorg,
        "projektideer": bool(utkast.get("projektideer", True)) if behov else False,
        "urval": {"modell": MODELL, "troskel": troskel, "max_traffar": 8, "sats": 25,
                  "max_tokens": 6000, "reasoning_effort": "low"},
        "skapad": (befintlig or {}).get("skapad") or nu, "uppdaterad": nu,
    }


def hitta(pid: str) -> dict | None:
    profiler, _ = bevakning.las_profiler()
    return next((p for p in profiler if p["id"] == pid), None)


def _senaste_korningar(rader: list[dict] | None = None) -> dict[str, dict]:
    rader = bevakning._korlogg() if rader is None else rader
    ut: dict[str, dict] = {}
    for r in rader:
        ut.setdefault(r.get("profil"), r)          # journalen är nyast först
    return ut


def teams_status(p: dict) -> dict:
    """Vad sidan får veta om Teams-kopplingen. Aldrig adressen — den är en nyckel: den
    som har den kan posta i kanalen."""
    if p.get("teams_webhook"):
        return {"kopplad": True, "via": "profil", "slut": "…" + p["teams_webhook"][-6:]}
    if p.get("teams_webhook_env"):
        return {"kopplad": bool(bevakning.teams_adress(p)), "via": "server", "slut": ""}
    return {"kopplad": False, "via": "", "slut": ""}


def sammanfattning(p: dict, senaste: dict, korlogg: list[dict] | None = None) -> dict:
    s = senaste.get(p["id"]) or {}
    return {
        "id": p["id"], "namn": p["namn"], "ursprung": p.get("ursprung", "egen"), "aktiv": p["aktiv"],
        "agare": p["agare"], "medagare": p.get("medagare", []), "kadens": p["kadens"], "beskrivning": p.get("beskrivning", ""),
        "fragor": p.get("fragor", []), "kallval": p.get("kallval", []),
        "kallor": [k["namn"] for k in p["kallor"]], "mottagare": p["mottagare"],
        "mottagare_niva": p.get("mottagare_niva", {}), "analys": p.get("analys", {}),
        "troskel": p["urval"]["troskel"], "direkt_troskel": p.get("direkt_troskel", 0),
        "teams": teams_status(p),
        "granskning": p.get("granskning") or {}, "behov": p.get("behov") or [],
        "projektideer": bool(p.get("projektideer")),
        "inkorg": bevakning_inkorg.adress(p["inkorg"]) if p.get("inkorg") else "",
        "senast": {"tid": s.get("tid"), "traffar": s.get("traffar"), "bedomda": s.get("bedomda"),
                   "larm": s.get("larm")} if s else None,
        # Källhälsa för ägaren: döda källor i senaste körningen och hur länge de varit döda.
        "doda_kallor": bevakning.kallhalsa(p["id"], korlogg) if korlogg is not None else {},
    }


def mina(epost: str) -> list[dict]:
    """Profiler man äger eller är medägare i. Admins ser alla. `roll` styr vad sidan
    visar: medägare ser inte "Ta bort"."""
    profiler, _ = bevakning.las_profiler()
    logg = bevakning._korlogg()
    senaste = _senaste_korningar(logg)
    return [sammanfattning(p, senaste, logg) | {"roll": "agare" if ar_agare(p, epost) else "medagare"}
            for p in profiler if far_andra(p, epost)]


# ---- Förvaltningsvyn (admin) -----------------------------------------------------------------

def forvaltning(idag: date | None = None) -> dict:
    """Alla bevakningar för den som förvaltar tjänsten: ägare, senaste körning, larm och
    döda källor de senaste 30 dagarna. Bara siffror och namn — inga träffar."""
    idag = idag or date.today()
    profiler, fel = bevakning.las_profiler()
    logg = bevakning._korlogg()
    senaste = _senaste_korningar(logg)
    grans = (idag - timedelta(days=30)).isoformat()
    rader = []
    for p in profiler:
        egna = [r for r in logg if r.get("profil") == p["id"] and (r.get("tid") or "") >= grans]
        rader.append(sammanfattning(p, senaste, logg) | {
            "korningar_30": len(egna), "larm_30": sum(1 for r in egna if r.get("larm")),
            "traffar_30": sum(int(r.get("traffar") or 0) for r in egna),
            "bedomda_30": sum(int(r.get("bedomda") or 0) for r in egna),
            "leveransfel_30": sum(1 for r in egna for d in r.get("leveranser") or [] if not d.get("ok")),
            "skapad": p.get("skapad", ""), "antal_kallor": len(p["kallor"])})
    personer = {a for r in rader for a in [r["agare"], *r["medagare"]]}
    return {"profiler": rader, "profilfel": fel,
            "totalt": {"bevakningar": len(rader), "aktiva": sum(1 for r in rader if r["aktiv"]),
                       "personer": len(personer), "med_teams": sum(1 for r in rader if r["teams"]["kopplad"]),
                       "med_direkt": sum(1 for r in rader if r["direkt_troskel"]),
                       "doda_kallor": sum(len(r["doda_kallor"]) for r in rader),
                       "larm_30": sum(r["larm_30"] for r in rader)}}


def satt_aktiv(pid: str, aktiv: bool, epost: str) -> dict:
    """Pausa/aktivera en egen bevakning utan att röra något annat i den."""
    p = hitta(pid)
    if not p:
        raise KeyError(pid)
    if p.get("ursprung") != "egen":
        raise Nekad("Systemprofiler pausas i repot (aktiv: false i YAML-filen).")
    if not far_andra(p, epost):
        raise Nekad("Bara ägaren, medägarna och förvaltningen kan pausa bevakningen.")
    with open(os.path.join(bevakning.anvandarkatalog(), f"{pid}.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    data["aktiv"] = bool(aktiv)
    data["uppdaterad"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    bevakning.spara_egen_profil(data)
    return {"id": pid, "aktiv": bool(aktiv)}


def teams_test(epost: str, url: str | None = None, pid: str | None = None,
               skicka: Callable = bevakning.skicka_teams) -> dict:
    """Ett provmeddelande till kanalen — med en ny adress (innan man sparar) eller med den
    sparade. Svaret säger rakt ut om Teams tog emot det."""
    if url:
        url = url.strip()
        if not bevakning.teams_ok(url):
            raise ValueError("Det där är ingen Workflows-adress från Microsoft. Se hjälptexten om hur du skapar den.")
        namn = "din nya bevakning"
    elif pid:
        p = krav_lasratt(pid, epost)
        url, namn = bevakning.teams_adress(p), p["namn"]
        if not url:
            raise ValueError("Bevakningen har ingen Teams-kanal kopplad.")
    else:
        raise ValueError("Ange en Teams-adress.")
    ok, notis = skicka(url, bevakning.teams_meddelande(
        "✅ Omvärldsbevakningen är kopplad hit",
        f"Det här är ett provmeddelande från FormA(I). Träffarna från {namn} kommer att hamna i den "
        f"här kanalen. Skickat av {epost}.", f"{adresser.SKAPA}/bevakning", "Öppna bevakningen"))
    return {"ok": ok, "besked": "Teams tog emot provmeddelandet — titta i kanalen." if ok
            else f"Teams tog inte emot meddelandet ({notis}). Kontrollera adressen och att flödet är påslaget."}


def spara(utkast: dict, epost: str, pid: str | None = None) -> dict:
    befintlig = None
    if pid:
        befintlig = hitta(pid)
        if not befintlig:
            raise KeyError(pid)
        if befintlig.get("ursprung") == "system":
            raise Nekad("Systemprofiler ändras i repot (config/bevakning/), inte här.")
        if not far_andra(befintlig, epost):
            raise Nekad("Bara ägaren och medägarna kan ändra bevakningen.")
    else:
        egna = [p for p in bevakning.las_profiler()[0]
                if p.get("ursprung") == "egen" and p["agare"].lower() == epost.lower()]
        if len(egna) >= TAK_PROFILER_PER_PERSON and not is_admin(epost):
            raise Nekad(f"Du har redan {TAK_PROFILER_PER_PERSON} bevakningar. Ta bort en först.")
        pid = f"u-{_slug(str(utkast.get('namn') or ''))}-{secrets.token_hex(2)}"
    profil = bygg_profil(utkast, epost, pid, befintlig)
    bevakning.spara_egen_profil(profil)
    return sammanfattning(bevakning.validera(profil, f"{pid}.json") | {"ursprung": "egen"}, {})


def ta_bort(pid: str, epost: str) -> None:
    p = hitta(pid)
    if not p:
        raise KeyError(pid)
    if p.get("ursprung") == "system":
        raise Nekad("Systemprofiler tas bort i repot, inte här.")
    if not ar_agare(p, epost):
        raise Nekad("Bara ägaren kan ta bort bevakningen.")
    bevakning.arkivera_egen_profil(pid)


def krav_lasratt(pid: str, epost: str) -> dict:
    p = hitta(pid)
    if not p:
        raise KeyError(pid)
    if not far_andra(p, epost):
        raise Nekad("Bara ägaren och medägarna kan se bevakningens träffar.")
    return p


# ---- AI-förslag -------------------------------------------------------------------

_FORSLAG_PROMPT = adresser.fyll("""Du hjälper en medarbetare i [[ORG_NAMN]] att sätta upp en omvärldsbevakning.
Bevakningen är ÖPPEN: bara publika nyheter, myndighetskällor och forskning.

Utgå från medarbetarens beskrivning och föreslå:
- ett kort namn på bevakningen
- en mening om vem som bevakar och varför (roll, verksamhet)
- 2–4 konkreta bevakningsfrågor
- 2–4 nyhetssökningar i Google News. KORTA: 2–4 ord, inga citattecken, inget OR. Långa
  sökningar ger noll träffar. Svenska sökningar på svenska; engelska bara när ämnet är internationellt.
- 0–4 källor ur KATALOGEN nedan, bara om de passar (ange id)
- en forskningssökning på engelska om forskning är relevant (2–5 ord, inget OR), annars tom sträng

KATALOG (id — namn — ämne):
{katalog}

Svara ENBART med JSON, ingen text före eller efter:
{{"namn":"","beskrivning":"","fragor":[""],"nyheter":[{{"sok":"","sprak":"sv|en"}}],"katalog":[""],"forskning":""}}""")


def forslag(beskrivning: str, anropa: Callable[..., tuple[str, str]] = bevakning.anropa_gateway) -> dict:
    beskrivning = (beskrivning or "").strip()[:1500]
    if len(beskrivning) < 10:
        raise ValueError("Beskriv lite mer vad du vill hålla koll på.")
    krav_oppen(beskrivning)
    kat = katalog()
    system = _FORSLAG_PROMPT.format(katalog="\n".join(f"{k['id']} — {k['namn']} — {k.get('amne', '')}" for k in kat))
    svar, _ = anropa(MODELL, system, beskrivning, 3000, "low")
    m = re.search(r"\{[\s\S]*\}", svar or "")
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise RuntimeError("AI:n gav inget användbart förslag. Försök igen, eller fyll i själv.")
    kat_ids = {k["id"] for k in kat}
    kallval = [{"typ": "katalog", "id": i} for i in data.get("katalog") or [] if i in kat_ids][:4]
    for n in (data.get("nyheter") or [])[:4]:
        if isinstance(n, dict) and str(n.get("sok") or "").strip():
            kallval.append({"typ": "nyheter", "sok": str(n["sok"]).strip()[:150],
                            "sprak": "en" if n.get("sprak") == "en" else "sv"})
    if str(data.get("forskning") or "").strip():
        kallval.append({"typ": "forskning", "sok": str(data["forskning"]).strip()[:150]})
    return {"namn": str(data.get("namn") or "")[:80],
            "beskrivning": str(data.get("beskrivning") or "")[:500],
            "fragor": [str(f)[:300] for f in (data.get("fragor") or []) if str(f).strip()][:TAK_FRAGOR],
            "kallval": kallval[:TAK_KALLOR], "kadens": "vardagar", "troskel": 70}


# ---- Provkörning och prov-mejl ----------------------------------------------------------

def provkor(utkast: dict, epost: str, pid: str | None = None, *,
            hamta: Callable = bevakning.hamta_http, anropa: Callable = bevakning.anropa_gateway) -> dict:
    """Kör utkastet på riktigt, men torrt: inget skickas, inget sparas. Visar ALLT som
    bedömdes, med tröskeln markerad — så att intressenten ser vad hen skulle få."""
    profil = bevakning.validera(bygg_profil(utkast, epost, pid or "prov"), f"{pid or 'prov'}.json")
    rap = bevakning.kor_profil(profil, date.today(), hamta=hamta, anropa=anropa, torr=True,
                               alla_poster=True, max_poster=POSTER_I_PROV)
    return {"kallor": rap["kallor"], "poster": rap["poster"], "bedomda_antal": rap["nya"],
            "troskel": profil["urval"]["troskel"], "larm": rap["larm"],
            "sammanfattning": rap.get("sammanfattning") or "", "panel": rap.get("panel"),
            "projektideer": [{k: i[k] for k in ("behov", "titel", "ide", "varfor", "nasta_steg", "sista_dag",
                                                "utlysning", "lank")} for i in rap.get("projektideer") or []],
            "bedomda": [{"titel": o.get("titel", ""), "relevans": o["relevans"], "varfor": o.get("varfor", ""),
                         "lank": bevakning.saker_lank(o.get("lank")), "kalla": o.get("kalla", ""),
                         **{k: o[k] for k in ("granskning", "relevans_urval", "panel_avvisad") if o.get(k)}}
                        for o in rap.get("alla_bedomda", [])]}


def provmejl(pid: str, epost: str, *, hamta: Callable = bevakning.hamta_http,
             anropa: Callable = bevakning.anropa_gateway) -> dict:
    """Skicka ett riktigt utskick — men bara till den som frågar, och utan att något
    markeras som sett. Så ser man hur mejlet blir innan morgonkörningen."""
    p = krav_lasratt(pid, epost)
    rap = bevakning.kor_profil(p, date.today(), hamta=hamta, anropa=anropa, alla_poster=True,
                               max_poster=POSTER_I_PROV, testmottagare=epost)
    if rap["larm"]:
        return {"ok": False, "besked": "Urvalet gick inte att läsa just nu. Försök igen om en stund."}
    if not rap["traffar"]:
        return {"ok": True, "besked": f"Inga träffar över tröskeln bland {rap['nya']} poster — inget mejl skickades."}
    ok = all(d["ok"] for d in rap["leveranser"])
    return {"ok": ok, "besked": (f"{len(rap['traffar'])} träffar skickade till {epost}." if ok
                                 else "Mejlet gick inte fram: " + "; ".join(d["notis"] for d in rap["leveranser"]))}


# ---- Snabbrapport -------------------------------------------------------------------

_RAPPORT_PROMPT = adresser.fyll("""Du skriver en kort lägesbild åt en medarbetare i [[ORG_NAMN]].
ÄMNE: {amne}
PERIOD: de senaste {dagar} dagarna. DAGENS DATUM: {idag}.

Underlaget är nyhetsrubriker (ibland med en kort text), numrerade. Gör så här: notera först för
dig själv vad posterna faktiskt säger. Skriv SEDAN lägesbilden — bara utifrån underlaget. Hitta
inte på fakta, siffror eller slutsatser som inte står där. Hänvisa till posterna med deras nummer.
Rubriker räcker ofta inte för säkra slutsatser: säg det hellre än att fylla i.

Svara ENBART med JSON, ingen text före eller efter:
{{"sammanfattning":"3–5 meningar","teman":[{{"rubrik":"","text":"2–4 meningar","kallor":[1,2]}}],"saknas":"vad underlaget inte räcker till"}}
Högst 5 teman. Finns inget relevant i underlaget, säg det i sammanfattningen och lämna teman tomt.""")


def _engelska_sokord(amne: str, anropa: Callable) -> str:
    """Ämnet som korta engelska sökord. Faller tillbaka på ämnet självt om modellen
    inte svarar — en sämre engelsk sökning är bättre än ingen rapport."""
    try:
        svar, _ = anropa(MODELL, "Översätt ämnet till 2–5 engelska sökord för en nyhetssökning. "
                                 "Svara ENBART med sökorden, inga citattecken, inget OR.", amne, 200, "low")
    except Exception:  # noqa: BLE001
        return amne
    ord_ = re.sub(r"[\"'\n]+", " ", svar or "").strip()[:100]
    return ord_ or amne


def snabbrapport(amne: str, dagar: int, *, hamta: Callable = bevakning.hamta_http,
                 anropa: Callable = bevakning.anropa_gateway) -> dict:
    """En engångsrapport utan att först bygga en bevakning (Epigram har den; den är en
    låg tröskel in). Underlaget är Google News på svenska och engelska."""
    amne = (amne or "").strip()[:200]
    if len(amne) < 3:
        raise ValueError("Skriv ett ämne.")
    krav_oppen(amne)
    dagar = dagar if dagar in (7, 14, 30, 90) else 30
    idag = date.today()
    cache: dict = {}
    poster: list[dict] = []
    # Den engelska sökningen måste vara på engelska: "AI i skolan" i en engelsk Google
    # News-sökning gav vietnamesiska skolnyheter (första skarpa provet 2026-09-30).
    sokord = {"sv": amne, "en": _engelska_sokord(amne, anropa)}
    for sprak in ("sv", "en"):
        k = {"namn": f"Nyheter ({sprak})", "typ": "rss", "adress": bevakning.gn_url(sokord[sprak], sprak, dagar), "tak": 20}
        res = bevakning.hamta_kalla(k, idag, hamta, cache)
        poster += [{**p, "kalla": k["namn"]} for p in res.get("poster", [])]
    poster = bevakning.unika(poster)[:40]
    if not poster:
        return {"amne": amne, "dagar": dagar, "sammanfattning": "Hittade inga nyheter om ämnet under perioden.",
                "teman": [], "saknas": "", "kallor": []}
    lista = "\n".join(bevakning.post_rad(i, p) for i, p in enumerate(poster, 1))
    system = _RAPPORT_PROMPT.format(amne=amne, dagar=dagar, idag=idag.isoformat())
    svar, _ = anropa(MODELL, system, "Underlag:\n" + lista, 8000, "low")
    m = re.search(r"\{[\s\S]*\}", svar or "")
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise RuntimeError("Rapporten gick inte att läsa ut. Försök igen om en stund.")
    teman = []
    for t in (data.get("teman") or [])[:5]:
        if isinstance(t, dict):
            nr = [n for n in (t.get("kallor") or []) if isinstance(n, int) and 1 <= n <= len(poster)]
            teman.append({"rubrik": str(t.get("rubrik") or "")[:200], "text": str(t.get("text") or "")[:1200],
                          "kallor": nr})
    return {"amne": amne, "dagar": dagar, "sammanfattning": str(data.get("sammanfattning") or "")[:2000],
            "teman": teman, "saknas": str(data.get("saknas") or "")[:600],
            "kallor": [{"n": i, "titel": p["titel"], "lank": bevakning.saker_lank(p["lank"]),
                        "publicerad": p.get("publicerad", "")} for i, p in enumerate(poster, 1)]}


# ---- E-postinkorgen (nyhetsbrev) ------------------------------------------------------------

def satt_inkorg(pid: str, epost: str, pa: bool) -> dict:
    """Skapa (pa=True) eller ta bort bevakningens e-postadress. En ny adress ersätter aldrig en
    befintlig — då slutar prenumerationerna fungera. Borttagen adress = brev studsar."""
    p = hitta(pid)
    if not p:
        raise KeyError(pid)
    if p.get("ursprung") != "egen":
        raise Nekad("Systemprofiler ändras i repot, inte här.")
    if not far_andra(p, epost):
        raise Nekad("Bara ägaren och medägarna kan ändra bevakningen.")
    rå = _las_egen(pid)
    if pa and not rå.get("inkorg"):
        rå["inkorg"] = bevakning_inkorg.ny_lokaldel()
    elif not pa:
        rå["inkorg"] = ""
    rå["uppdaterad"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    bevakning.spara_egen_profil(rå)
    return {"adress": bevakning_inkorg.adress(rå["inkorg"]) if rå.get("inkorg") else "",
            "brev": bevakning_inkorg.lista(pid)}


def _las_egen(pid: str) -> dict:
    with open(os.path.join(bevakning.anvandarkatalog(), f"{pid}.json"), encoding="utf-8") as fh:
        return json.load(fh)
