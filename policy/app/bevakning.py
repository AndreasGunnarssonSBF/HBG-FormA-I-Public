"""Omvärldsbevakning — motorn (Fas 1 i PLAN_omvarldsbevakning.md).

Ersätter ett n8n-flöde PER behov med EN motor som läser PROFILER. En profil är en
YAML-fil i `config/bevakning/<id>.yaml`: frågor (prompten), källor, tröskel, kadens och
mottagare. Ny intressent = ny fil, inte ett nytt flöde att kopiera och glömma.

Varför inte fortsätta i n8n: det höll för fem flöden men inte för femtio, och n8n har
redan kostat tid — `import` avaktiverar flödet, `execute` krockar med servern, och
`Limit`-noden kapar globalt så att en pratig källa kvävde de smala (2026-09-11).

Cykeln i Fas 1: HÄMTA → FILTRERA SEDDA → URVAL (modellen poängsätter) → LEVERERA.
Analys och beslut kommer i Fas 3.

Tre regler som är dyrt inlärda i n8n-flödet och som bor kvar här:
  1. Tak PER KÄLLA, aldrig globalt — annars tränger en pratig källa ut de smala.
  2. Tomt modellsvar ≠ inga träffar. Går inget att läsa larmar vi i stället för att tiga.
  3. Modellen saknar klocka: dagens datum och varje posts publiceringsdatum följer med.

Och en regel från planen: DÖLJ, RADERA INTE. Varje post som bedömdes sparas i dagens
logg med sin poäng — även de som inte nådde tröskeln. Då går det att se vad filtret
missar, vilket är det enda sättet att veta om tröskeln är rätt.

⚠️ BEVAKNINGEN BOR I DEN ÖPPNA DELEN (Skapa / öppna lanen) — beslut 2026-09-30.
Bara öppen data: publika nyhets-, bransch-, myndighets- och forskningskällor. Inga
interna källor (intranät, SharePoint), inga personuppgifter, ingen intern klass. Det
är därför molnmodellerna får göra urvalet. En profil med någon annan klass än `oppen`
stoppas av valideringen — vill någon bevaka interna dokument hör det hemma i den
säkra delen, och då är det en annan tjänst, inte en flagga här.
"""
from __future__ import annotations

import html as _html
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

import httpx
import yaml

from .config import settings
from .gateway import guardrails_for, resonemang_for
from .llm_user import pseudonym
from . import adresser, bevakning_panel

# Egen kostnadsetikett i gatewayen (`user`). Bevakningen körs varje dag för varje
# profil — den ska gå att peka ut i spend-loggen, inte gömma sig i "formai-system".
KOSTNADSETIKETT = "formai-bevakning"

USER_AGENT = f"FormAI-omvarldsbevakning/1.0 (+{adresser.FORMA})"
HAMTA_TIMEOUT = 20.0
MODELL_TIMEOUT = 180.0

# ⚠️ FOSSILGRÄNSEN. Branschfeedar ligger kvar i åratal: Internetstiftelsens feed gav
# ett "Öppet webbinarium 14 mars" från FEBRUARI 2025 (574 dagar gammalt) som mejlades
# ut som 82 %-träff. Gränsen är generös med flit — ESPC annonserar sin decemberkonferens
# i marsposter. Om själva EVENTET har varit avgör modellen, med datum i prompten.
MAX_ALDER_DAGAR = 400

# Hur länge en sedd länk minns. MÅSTE vara längre än fossilgränsen: en post som
# fortfarande ligger i en feed får aldrig glömmas och mejlas ut en gång till.
SEDDA_DAGAR = MAX_ALDER_DAGAR + 30

KADENSER = ("dagligen", "vardagar", "veckovis")
NIVAER = ("signaler", "analys", "bada")
ANALYSMALLAR = ("trendsyntes", "signalkort", "pestel", "swot", "konsekvens", "framsyn", "aktorer", "egen")
CYKLER = ("veckovis", "manadsvis")
FORMAT = ("event", "signal")
KALLTYPER = ("rss", "openalex", "sida", "vinnova", "inkorg")
# Vinnovas öppna API: ansökningsomgångar som ändrats de senaste dagarna. Nyhetslistan på
# vinnova.se byggs med JavaScript (förkastad 2026-09-30) — API:t har dessutom sista dag.
VINNOVA_API = "https://data.vinnova.se/api/ansokningsomgangar"
VINNOVA_DAGAR = 120
# Teams i självbetjäningen: en Workflows-adress ("Post to a channel when a webhook request
# is received") som ägaren klistrar in. Servern postar dit — därför bara Microsofts egna
# värdar, aldrig en godtycklig adress (annars kunde vem som helst få policy att anropa
# vad som helst). De gamla "Incoming webhook"-adresserna (*.webhook.office.com) tas också.
TEAMS_VARDAR = (".logic.azure.com", ".api.powerplatform.com", ".webhook.office.com")
# Direktnotis: bedömningar från den timvisa körningen sparas så här länge, så att morgonens
# körning kan återanvända dem i stället för att fråga modellen en gång till.
DIREKT_DAGAR = 3
# Källhälsa: så många körningar i rad utan svar innan ägaren får ett mejl om källan.
DOD_KALLA_LARM = 3
# Sidbevakning: högst så här många nya sidposter per profil och körning får hämtas en
# gång till för ingress och datum. Varje hämtning är ett anrop mot någon annans webbplats.
MAX_BERIKA = 15
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")


# ---- Profiler ---------------------------------------------------------------

def profilkatalog() -> str:
    return os.path.join(settings.config_dir, "bevakning")


def validera(data: dict, filnamn: str) -> dict:
    """Kontrollera en profil och fyll i standardvärden. Kastar ValueError med ALLA fel
    på en gång — den som redigerar en YAML-fil ska inte behöva gissa i tre omgångar."""
    fel: list[str] = []
    if not isinstance(data, dict):
        raise ValueError(f"{filnamn}: profilen är inte en YAML-mappning")
    p = dict(data)
    stam = os.path.splitext(os.path.basename(filnamn))[0]

    pid = str(p.get("id") or "")
    if not _ID_RE.match(pid):
        fel.append("id saknas eller innehåller otillåtna tecken (a-z, 0-9, _ och -)")
    elif pid != stam:
        fel.append(f"id '{pid}' måste vara samma som filnamnet ('{stam}')")
    if not str(p.get("namn") or "").strip():
        fel.append("namn saknas")
    # Ingen profil utan utpekad ägare (planen §2, lärdom 6): någon ska kunna svara på
    # varför just de här källorna bevakas, och få larmet när något går sönder.
    if "@" not in str(p.get("agare") or ""):
        fel.append("agare (e-post) saknas")

    # Medägare (team): kan se, ändra och besluta som ägaren. Epigram låter ett team dela en
    # bevakning — en omvärldsbevakning som bara en person kan besluta i dör med semestern.
    med = p.get("medagare") or []
    if isinstance(med, str):
        med = [med]
    p["medagare"] = list(dict.fromkeys(str(m).strip().lower() for m in med
                                       if "@" in str(m) and str(m).strip().lower() != str(p.get("agare") or "").lower()))[:10]

    p["aktiv"] = bool(p.get("aktiv", True))
    p["klass"] = str(p.get("klass") or "oppen")
    if p["klass"] != "oppen":
        fel.append("klass måste vara 'oppen' — omvärldsbevakningen körs bara i den öppna delen")
    p["kadens"] = str(p.get("kadens") or "dagligen")
    if p["kadens"] not in KADENSER:
        fel.append(f"kadens måste vara en av {', '.join(KADENSER)}")
    p["format"] = str(p.get("format") or "signal")
    if p["format"] not in FORMAT:
        fel.append(f"format måste vara en av {', '.join(FORMAT)}")

    mott = p.get("mottagare") or []
    if isinstance(mott, str):
        mott = [mott]
    p["mottagare"] = [str(m).strip() for m in mott if str(m).strip()]
    # Nivå per mottagare (Fas 3): "signaler" = dagliga träffar, "analys" = bara cykelns
    # analys, "bada" = allt. Saknas en adress här gäller "bada" — så beter sig alla
    # profiler som skrevs innan nivåerna fanns.
    niva = p.get("mottagare_niva") or {}
    p["mottagare_niva"] = {str(k).strip().lower(): str(v) for k, v in niva.items()
                           if str(v) in NIVAER} if isinstance(niva, dict) else {}
    # Analyscykeln (Fas 3). Tom = ingen analys, bara dagliga träffar som förut.
    an = p.get("analys") or {}
    if an and not isinstance(an, dict):
        fel.append("analys måste vara en mappning")
        an = {}
    p["analys"] = {}
    if an:
        mall, cykel = str(an.get("mall") or "trendsyntes"), str(an.get("cykel") or "veckovis")
        if mall not in ANALYSMALLAR:
            fel.append(f"analys.mall måste vara en av {', '.join(ANALYSMALLAR)}")
        if cykel not in CYKLER:
            fel.append(f"analys.cykel måste vara en av {', '.join(CYKLER)}")
        p["analys"] = {"mall": mall, "cykel": cykel, "instruktion": str(an.get("instruktion") or "")[:1000]}
    p["teams_webhook_env"] = str(p.get("teams_webhook_env") or "").strip()
    p["teams_webhook"] = str(p.get("teams_webhook") or "").strip()
    if p["teams_webhook"] and not teams_ok(p["teams_webhook"]):
        fel.append("teams_webhook måste vara en Workflows-adress hos Microsoft (https, *.logic.azure.com "
                   "eller *.api.powerplatform.com)")
    if not p["mottagare"] and not p["teams_webhook_env"] and not p["teams_webhook"]:
        fel.append("minst en mottagare, teams_webhook eller teams_webhook_env krävs")
    # Direktnotis: 0 = av. Annars skickas en träff med minst så hög relevans direkt från den
    # timvisa körningen, i stället för nästa morgon.
    try:
        p["direkt_troskel"] = int(p.get("direkt_troskel") or 0)
    except (TypeError, ValueError):
        p["direkt_troskel"] = -1
    if p["direkt_troskel"] and not 80 <= p["direkt_troskel"] <= 100:
        fel.append("direkt_troskel måste vara 0 (av) eller 80–100")

    kallor = []
    for i, k in enumerate(p.get("kallor") or []):
        if not isinstance(k, dict):
            fel.append(f"kallor[{i}] är inte en mappning")
            continue
        # Okända nycklar är nästan alltid ett YAML-fel: ett oquotat komma i en {…}-rad
        # blir en egen nyckel ("ADDA (utbildning" + " offentlig sektor)"). Säg det högt.
        okanda = set(k) - {"namn", "typ", "url", "sok", "tak", "monster"}
        if okanda:
            fel.append(f"kallor[{i}]: okända fält {sorted(okanda)} — citera namnet om det har kommatecken")
        typ = str(k.get("typ") or "rss")
        adress = str(k.get("url") or k.get("sok") or "").strip()
        if typ not in KALLTYPER:
            fel.append(f"kallor[{i}]: typ måste vara en av {', '.join(KALLTYPER)}")
        if not adress:
            fel.append(f"kallor[{i}]: url (rss/sida) eller sok (openalex) saknas")
        elif typ in ("rss", "sida") and not adress.startswith("https://"):
            fel.append(f"kallor[{i}]: url måste börja med https://")
        # Sidbevakning utan mönster tar med menyer och sidfötter — varje sida har sina
        # egna nyhetsadresser ("/nyheter/20" hos DIGG), så mönstret är obligatoriskt.
        monster = str(k.get("monster") or "").strip()
        if typ == "sida" and not monster:
            fel.append(f"kallor[{i}]: en sida behöver `monster` — den del av adressen som bara nyheterna har")
        rad = {"namn": str(k.get("namn") or adress)[:60], "typ": typ,
               "adress": adress, "tak": max(1, min(int(k.get("tak") or 10), 50))}
        if monster:
            rad["monster"] = monster[:80]
        kallor.append(rad)
    # E-postinkorgen (nyhetsbrev): finns en adress är inkorgen en källa som alla andra.
    p["inkorg"] = str(p.get("inkorg") or "")
    if p["inkorg"]:
        kallor.append({"namn": "Nyhetsbrev (e-post)", "typ": "inkorg", "adress": pid, "tak": 40})
    if not kallor:
        fel.append("kallor saknas")
    p["kallor"] = kallor

    u = dict(p.get("urval") or {})
    u["modell"] = str(u.get("modell") or adresser.OPPEN_MODELL)
    u["troskel"] = int(u.get("troskel") if u.get("troskel") is not None else 70)
    u["max_traffar"] = int(u.get("max_traffar") or 8)
    # SATSER: formai-cloud är gpt-5.5, en RESONERANDE modell. Med 116 poster i ett svep
    # brann den upp hela max_tokens på resonemang och svarade TOMT (2026-09-11). Små
    # satser, låg reasoning-budget och gott om utrymme för själva svaret.
    u["sats"] = max(1, min(int(u.get("sats") or 25), 40))
    u["max_tokens"] = int(u.get("max_tokens") or 6000)
    u["reasoning_effort"] = str(u.get("reasoning_effort") or "")
    u["prompt"] = str(u.get("prompt") or "")
    # Egna profiler (skapade på /bevakning) har ingen fri prompt, bara frågor och en
    # beskrivning av vem som bevakar. Prompten byggs av en mall, så att reglerna — datum,
    # JSON-formatet, "hitta inte på" — inte kan redigeras bort av misstag.
    # Behov → utlysningar (bevakning_behov.py): behoven ÄR frågorna, i samma ordning, så att
    # urvalets "fraga" pekar ut behovet. Upp till 8 — därför är taket här 8 och inte 5
    # (självbetjäningens egna frågor har fortfarande TAK_FRAGOR = 5).
    from . import bevakning_behov
    p["behov"] = bevakning_behov.validera(p.get("behov"), fel)
    p["projektideer"] = bool(p.get("projektideer", True)) if p["behov"] else False
    if p["behov"]:
        p["fragor"] = bevakning_behov.fragor(p["behov"])
    p["fragor"] = [str(f).strip()[:300] for f in (p.get("fragor") or []) if str(f).strip()][:8]
    p["beskrivning"] = str(p.get("beskrivning") or "").strip()[:500]
    p["granskning"] = bevakning_panel.validera(p.get("granskning"), fel)
    if not u["prompt"] and p["fragor"]:
        if p["format"] != "signal":
            fel.append("frågebaserade profiler måste ha format 'signal'")
        u["prompt"] = bevakning_behov.bygg_prompt(p) if p["behov"] else bygg_prompt(p)
    if "{idag}" not in u["prompt"]:
        # Modellen saknar klocka — utan dagens datum kom ett webbinarium från 2025 med
        # som 82 %-träff. Kravet ligger i valideringen så att ingen profil kan glömma det.
        fel.append("urval.prompt måste innehålla {idag} (modellen saknar klocka)")
    p["urval"] = u

    if fel:
        raise ValueError(f"{filnamn}: " + "; ".join(fel))
    return p


def bygg_prompt(p: dict) -> str:
    """Urvalsprompten för en frågebaserad profil. Generate-Knowledge-First: modellen
    noterar först vad posten faktiskt säger och bedömer sedan — gav bäst faktakonsistens
    av fyra varianter i LTH-examensarbetet om just Exempelbys omvärldsbevakning."""
    fragor = "\n".join(f"{i}. {f}" for i, f in enumerate(p["fragor"], 1))
    vem = p.get("beskrivning") or adresser.fyll("en medarbetare i [[ORG_NAMN]]")
    return (
        f"Du bevakar omvärlden åt {vem}.\n\n"
        f"BEVAKNINGSFRÅGOR:\n{fragor}\n\n"
        "DAGENS DATUM: {idag}. Varje post är märkt med sitt publiceringsdatum. Det som är "
        "äldre än ett par månader är sällan nytt — ta bara med det om det är ovanligt viktigt.\n\n"
        "Gör så här för varje post: notera först för dig själv vad posten faktiskt säger — bara "
        "det som står i rubriken och texten. Bedöm SEDAN hur väl den svarar mot "
        "bevakningsfrågorna. Hitta aldrig på fakta som inte står i posten.\n\n"
        "Svara ENBART med en JSON-array. Ingen text före eller efter. Ta bara med poster med "
        "relevans 40 eller mer. Varje objekt:\n"
        '{"titel":"","kalla":"","publicerad":"","fraga":1,"relevans":0-100,'
        '"varfor":"en mening: vad posten säger och varför det spelar roll för frågan","lank":""}\n\n'
        "Relevans: 90+ = direkt svar på en fråga och något att agera på. 70-89 = tydligt "
        "relevant. 40-69 = i utkanten. Hittar du inget relevant, svara med [].")


def anvandarkatalog() -> str:
    """Egna profiler, skapade på /bevakning. I projektvolymen — config/ är skrivskyddad."""
    return os.path.join(settings.projects_dir, "_bevakning", "profiler")


def _las_katalog(k: str, fel: list[str]) -> list[dict]:
    ut = []
    if not os.path.isdir(k):
        return ut
    for namn in sorted(os.listdir(k)):
        if not namn.endswith((".yaml", ".yml", ".json")):
            continue
        try:
            with open(os.path.join(k, namn), encoding="utf-8") as fh:
                data = json.load(fh) if namn.endswith(".json") else yaml.safe_load(fh)
            ut.append(validera(data, namn))
        except Exception as e:  # noqa: BLE001
            fel.append(str(e))
    return ut


def las_profiler(katalog: str | None = None) -> tuple[list[dict], list[str]]:
    """Alla profiler. Returnerar (giltiga, fel). En trasig fil stoppar inte de andra —
    men felet rapporteras, så att den inte tyst slutar bevaka.

    Utan argument: systemprofilerna i repot (config/bevakning/) OCH de egna i
    projektvolymen. Med `katalog`: bara den katalogen (testerna)."""
    fel: list[str] = []
    if katalog:
        if not os.path.isdir(katalog):
            return [], [f"profilkatalogen {katalog} finns inte"]
        return _las_katalog(katalog, fel), fel
    system = _las_katalog(profilkatalog(), fel)
    for p in system:
        p["ursprung"] = "system"
    upptagna = {p["id"] for p in system}
    egna = []
    for p in _las_katalog(anvandarkatalog(), fel):
        if p["id"] in upptagna:
            fel.append(f"{p['id']}: id:t är upptaget av en systemprofil")
            continue
        p["ursprung"] = "egen"
        egna.append(p)
    return system + egna, fel


def spara_egen_profil(data: dict) -> dict:
    """Validera och skriv en egen profil. Kastar ValueError om den inte håller."""
    p = validera(data, f"{data.get('id', '')}.json")
    rad = {k: data[k] for k in data if k not in ("ursprung",)}
    _skriv_json(os.path.join(anvandarkatalog(), f"{p['id']}.json"), rad)
    return p


def arkivera_egen_profil(pid: str) -> bool:
    """Ta bort en egen profil ur bevakningen. Filen flyttas till arkivet, den raderas
    inte — samma princip som livscykelvakten: ett misstag ska gå att ångra."""
    kalla = os.path.join(anvandarkatalog(), f"{pid}.json")
    if not _ID_RE.match(pid) or not os.path.exists(kalla):
        return False
    arkiv = os.path.join(settings.projects_dir, "_bevakning", "arkiv")
    os.makedirs(arkiv, exist_ok=True)
    os.replace(kalla, os.path.join(arkiv, f"{pid}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.json"))
    return True


def ska_kora(kadens: str, idag: date) -> bool:
    if kadens == "vardagar":
        return idag.weekday() < 5
    if kadens == "veckovis":
        return idag.weekday() == 0          # måndagar
    return True


# ---- Källor -----------------------------------------------------------------

def _ta_ut(tagg: str, block: str) -> str:
    m = re.search(rf"<{tagg}[^>]*>([\s\S]*?)</{tagg}>", block, re.I)
    if not m:
        return ""
    s = re.sub(r"<!\[CDATA\[([\s\S]*?)\]\]>", r"\1", m.group(1))
    s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _tolka_datum(s: str) -> datetime | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)                     # RSS: RFC 822
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))   # Atom: ISO 8601
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parsa_rss(xml: str, tak: int, idag: date) -> tuple[list[dict], int]:
    """RSS och Atom utan beroenden. Returnerar (poster, antal fossiler bortsorterade).

    Nyast först innan taket kapar — en osorterad feed ska inte lura oss att ta de äldsta."""
    poster, fossiler = [], 0
    for b in re.findall(r"<(?:item|entry)\b[\s\S]*?</(?:item|entry)>", xml, re.I):
        lank = _ta_ut("link", b)
        if not lank:
            a = re.search(r"<link[^>]*href=[\"']([^\"']+)[\"']", b, re.I)
            lank = a.group(1) if a else ""
        if not lank:
            # ADDA:s feed har ingen <link> alls — adressen står bara i <guid> (2026-10-01:
            # en puff i nyhetsbrevet blev utan länk). Bara om guid:en faktiskt är en adress.
            g = _ta_ut("guid", b)
            lank = g if re.match(r"^https?://", g) else ""
        text = _ta_ut("description", b) or _ta_ut("summary", b) or _ta_ut("content", b)
        # Google News-skräp: beskrivningen ÄR länken. Bättre tom text än brus.
        if "news.google.com/rss/articles" in text or len(text) < 25:
            text = ""
        tid = _tolka_datum(_ta_ut("pubDate", b) or _ta_ut("updated", b) or _ta_ut("published", b))
        alder = (idag - tid.date()).days if tid else None
        if alder is not None and alder > MAX_ALDER_DAGAR:
            fossiler += 1
            continue
        poster.append({
            "titel": _ta_ut("title", b)[:200],
            "lank": lank.strip(),
            "publicerad": tid.date().isoformat() if tid else "",
            "alder_dagar": alder,
            "text": text[:400],
        })
    poster.sort(key=lambda p: p["alder_dagar"] if p["alder_dagar"] is not None else 9999)
    return poster[:tak], fossiler


def _abstrakt(inv: dict | None) -> str:
    """OpenAlex lagrar sammanfattningen som ett inverterat index (ord → positioner)."""
    if not inv:
        return ""
    ord_pa_plats: dict[int, str] = {}
    for ordet, platser in inv.items():
        for pos in platser:
            ord_pa_plats[pos] = ordet
    return " ".join(ord_pa_plats[i] for i in sorted(ord_pa_plats))


def parsa_openalex(data: dict, tak: int, idag: date) -> list[dict]:
    poster = []
    for w in (data or {}).get("results", [])[:tak]:
        pub = str(w.get("publication_date") or "")
        try:
            alder = (idag - date.fromisoformat(pub)).days
        except ValueError:
            alder = None
        plats = (w.get("primary_location") or {}).get("landing_page_url") or ""
        poster.append({
            "titel": str(w.get("display_name") or "")[:200],
            "lank": str(w.get("doi") or plats or w.get("id") or ""),
            "publicerad": pub,
            "alder_dagar": alder,
            "text": _abstrakt(w.get("abstract_inverted_index"))[:400],
        })
    return poster


def parsa_vinnova(data: list, tak: int, idag: date) -> tuple[list[dict], int]:
    """Vinnovas ansökningsomgångar → poster. Bara de som är ÖPPNA eller KOMMANDE (sista dag
    i dag eller senare): en stängd utlysning är ingen möjlighet. Returnerar (poster, stängda).

    Publiceringsdatumet är öppningsdagen, men posten är aktuell så länge den är öppen —
    därför ålder 0 (annars föll en öppen utlysning från 2023 på fossilgränsen) och sista
    dagen först i texten, där urvalet ser den."""
    poster, stangda = [], 0
    for o in data:
        if not isinstance(o, dict) or not o.get("Publik", 1):
            continue
        stang = str(o.get("Stangningsdatum") or "")[:10]
        if not stang or stang < idag.isoformat():
            stangda += 1
            continue
        oppnar = str(o.get("Oppningsdatum") or "")[:10]
        titel = re.sub(r"\s+", " ", str(o.get("Titel") or "")).strip()[:200]
        if not titel:
            continue
        lankar = [str(x.get("URL") or "") for x in (o.get("LankLista") or []) if isinstance(x, dict)]
        lank = next((u for u in lankar if u.startswith("https://")), "") or \
            str(httpx.URL("https://www.vinnova.se/sok-finansiering/", params={"q": titel}))
        status = "öppen" if oppnar and oppnar <= idag.isoformat() else f"öppnar {oppnar}"
        text = _ren_text(str(o.get("Beskrivning") or ""))[:500]
        poster.append({"titel": titel, "lank": lank, "publicerad": oppnar, "alder_dagar": 0,
                       "text": f"Utlysning ({status}), sista ansökningsdag {stang}. {text}".strip()})
    poster.sort(key=lambda p: p["publicerad"], reverse=True)
    return poster[:tak], stangda


def openalex_url(sok: str, tak: int, idag: date) -> str:
    """Forskning (planen §6): OpenAlex är öppet och gratis. Senaste 30 dagarna, nyast först."""
    fran = (idag - timedelta(days=30)).isoformat()
    params = {"search": sok, "filter": f"from_publication_date:{fran}",
              "sort": "publication_date:desc", "per-page": str(tak)}
    mailto = os.environ.get("BEVAKNING_OPENALEX_MAILTO", "").strip()
    if mailto:
        params["mailto"] = mailto          # OpenAlex "polite pool": stabilare svarstider
    return str(httpx.URL("https://api.openalex.org/works", params=params))


def gn_url(sok: str, sprak: str = "sv", dagar: int = 30) -> str:
    """Google News-sökning som RSS. Alltid en giltig adress — till skillnad från en
    RSS-URL som en modell föreslår, som ofta inte finns (därför bygger vi den själva)."""
    region = {"sv": ("sv", "SE", "SE:sv"), "en": ("en-GB", "GB", "GB:en")}[sprak if sprak == "en" else "sv"]
    q = f"{sok.strip()} when:{max(1, min(int(dagar), 365))}d"
    return str(httpx.URL("https://news.google.com/rss/search",
                         params={"q": q, "hl": region[0], "gl": region[1], "ceid": region[2]}))


# ---- Sidbevakning (källor utan RSS) -------------------------------------------------
#
# DIGG, AI Sweden och många myndigheter har ingen RSS — det var den vanligaste orsaken
# till att en källa förkastades (se event.yaml). Epigram och Radar läser sidorna själva.
# Här: läs nyhetslistan, plocka länkarna som matchar källans `monster`, och låt "sedda"
# göra resten. Första gången en sida läses blir allt på den en BASLINJE (markeras som
# sett, skickas inte vidare) — annars kom hela arkivet som "nytt" dag ett.

_MANADER = {m: i for i, m in enumerate(
    ("januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september",
     "oktober", "november", "december"), 1)}
_MANADER.update({m: i for i, m in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"), 1)})
_ALLMANNA_LANKTEXTER = {"läs mer", "läs hela", "läs hela nyheten", "läs artikeln", "read more",
                        "more", "mer", "här", "klicka här", "gå till nyheten"}


def _ren_text(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", _html.unescape(s)).strip()


def _datum_i(s: str) -> date | None:
    """Första rimliga datum i en text eller adress: 2026-09-24 eller 24 september 2026."""
    m = re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", s or "")
    try:
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.search(r"\b(\d{1,2})\s+([a-zåäö]+)\s+(20\d\d)\b", (s or "").lower())
        if m and m.group(2) in _MANADER:
            return date(int(m.group(3)), _MANADER[m.group(2)], int(m.group(1)))
    except ValueError:
        return None
    return None


def _vard(url: str) -> str:
    return (httpx.URL(url).host or "").lower().removeprefix("www.")


def parsa_sida(html_: str, bas: str, monster: str, tak: int, idag: date) -> tuple[list[dict], int]:
    """En nyhetslista som HTML → poster i sidans ordning (nyhetslistor är nyast först).
    Returnerar (poster, fossiler). Bara länkar på SAMMA webbplats och som innehåller
    `monster` — det är både brusfiltret och spärren mot att följa länkar ut på nätet."""
    ren = re.sub(r"<(script|style|noscript|nav|footer|header)\b[\s\S]*?</\1>", " ", html_, flags=re.I)
    vard = _vard(bas)
    sett: dict[str, dict] = {}
    ordning: list[str] = []
    for m in re.finditer(r"<a\b[^>]*?href=[\"']([^\"'#]+)[\"'][^>]*>([\s\S]*?)</a>", ren, re.I):
        try:
            lank = str(httpx.URL(bas).join(_html.unescape(m.group(1).strip())))
        except Exception:  # noqa: BLE001 — trasiga adresser i sidan är inte vårt problem
            continue
        if not lank.startswith("https://") or _vard(lank) != vard or monster not in lank:
            continue
        lank = lank.split("?")[0] if "?_t_" in lank else lank       # IMY:s sökspårning
        if lank.rstrip("/") == bas.rstrip("/"):
            continue
        text = _ren_text(m.group(2))
        # "Läs mer"-knappar: rubriken står i närmaste rubrik FÖRE länken (AI Sweden).
        start = m.start()
        if len(text) < 20 or text.lower() in _ALLMANNA_LANKTEXTER:
            rubriker = list(re.finditer(r"<h[1-6]\b[^>]*>([\s\S]*?)</h[1-6]>", ren[max(0, start - 1500):start], re.I))
            if rubriker:
                text = _ren_text(rubriker[-1].group(1))
                start = max(0, start - 1500) + rubriker[-1].start()
        if len(text) < 12:
            continue
        omrade = _ren_text(ren[start:m.end()])
        d = _datum_i(lank) or _datum_i(text) or _datum_i(omrade)
        ingress = omrade.replace(text, "", 1).strip() if len(omrade) > len(text) + 30 else ""
        ingress = re.sub(r"^(20\d\d-\d\d-\d\d|\d{1,2} [a-zåäö]+ 20\d\d)\s*", "", ingress, flags=re.I)
        if lank in sett:
            continue
        sett[lank] = {"titel": re.sub(r"\s*\d{1,2} [a-zåäö]+ 20\d\d\s*$", "", text, flags=re.I)[:200],
                      "lank": lank, "publicerad": d.isoformat() if d else "",
                      "alder_dagar": (idag - d).days if d else None, "text": ingress[:400]}
        ordning.append(lank)
    poster, fossiler = [], 0
    for lank in ordning:
        p = sett[lank]
        if p["alder_dagar"] is not None and p["alder_dagar"] > MAX_ALDER_DAGAR:
            fossiler += 1
            continue
        poster.append(p)
    return poster[:tak], fossiler


def berika_sidpost(post: dict, hamta: Callable[[str], tuple[int, str]], idag: date) -> dict:
    """Hämta själva artikeln EN gång: rubrik, ingress och datum ur dess metadata.
    Listsidan ger ofta bara rubriken; utan ingress har urvalet för lite att gå på."""
    try:
        status, text = hamta(post["lank"])
    except Exception:  # noqa: BLE001
        return post
    if status != 200:
        return post
    huvud = text[:60000]

    def meta(*namn: str) -> str:
        for n in namn:
            m = (re.search(rf"<meta[^>]+(?:property|name)=[\"']{n}[\"'][^>]*content=[\"']([^\"']*)", huvud, re.I)
                 or re.search(rf"<meta[^>]+content=[\"']([^\"']*)[\"'][^>]*(?:property|name)=[\"']{n}[\"']", huvud, re.I))
            if m and m.group(1).strip():
                return _html.unescape(m.group(1)).strip()
        return ""

    ut = dict(post)
    titel = meta("og:title")
    if titel and (len(post.get("titel") or "") < 25 or post["titel"].lower() in _ALLMANNA_LANKTEXTER):
        ut["titel"] = titel[:200]
    ingress = meta("og:description", "description")
    if not ingress:
        # DIGG har ingen metabeskrivning: ta första riktiga stycket efter rubriken.
        h1 = re.search(r"</h1>", huvud, re.I)
        for m in re.finditer(r"<p\b[^>]*>([\s\S]*?)</p>", huvud[h1.end() if h1 else 0:], re.I):
            if len(_ren_text(m.group(1))) >= 60:
                ingress = _ren_text(m.group(1))
                break
    if ingress and len(ingress) > len(post.get("text") or ""):
        ut["text"] = _ren_text(ingress)[:400]
    if not post.get("publicerad"):
        tid = meta("article:published_time", "date", "dcterms.date")
        if not tid:
            t = re.search(r"<time[^>]+datetime=[\"']([^\"']+)", huvud, re.I)
            tid = t.group(1) if t else ""
        d = _tolka_datum(tid)
        if d:
            ut["publicerad"] = d.date().isoformat()
            ut["alder_dagar"] = (idag - d.date()).days
    return ut


def hamta_http(url: str) -> tuple[int, str]:
    """Standardhämtaren. Utbytbar i testerna — inget test ska gå ut på nätet.

    Sedan 2026-11-18 (egna källor) den SÄKRA hämtaren för alla källor: bara https mot
    publika adresser, även efter omdirigering, och förvaltningens spärrlista gäller.
    Se bevakning_kalla.py — en användare bestämmer nu vart policy gör anrop."""
    from .bevakning_kalla import hamta
    return hamta(url)


def hamta_kalla(kalla: dict, idag: date, hamta: Callable[[str], tuple[int, str]],
                cache: dict) -> dict:
    """En källa → {poster, totalt, fossiler} eller {fel}. `cache` delas mellan profiler
    i samma körning: två profiler som bevakar samma feed hämtar den EN gång."""
    if kalla["typ"] == "inkorg":
        # Nyhetsbrev via e-post (bevakning_inkorg.py): inget nätanrop, breven ligger på disk.
        from . import bevakning_inkorg
        poster = bevakning_inkorg.poster(kalla["adress"], idag, kalla["tak"])
        return {"poster": poster, "totalt": len(poster), "fossiler": 0}
    if kalla["typ"] in ("rss", "sida"):
        url = kalla["adress"]
    elif kalla["typ"] == "vinnova":
        url = f"{kalla['adress'].rstrip('/')}/{(idag - timedelta(days=VINNOVA_DAGAR)).isoformat()}"
    else:
        url = openalex_url(kalla["adress"], kalla["tak"], idag)
    if url not in cache:
        try:
            cache[url] = hamta(url)
        except Exception as e:  # noqa: BLE001
            cache[url] = (0, f"__FEL__{type(e).__name__}: {str(e)[:60]}")
    status, text = cache[url]
    if text.startswith("__FEL__"):
        return {"fel": text[7:]}
    if status != 200:
        return {"fel": f"HTTP {status}"}
    if kalla["typ"] == "openalex":
        try:
            data = json.loads(text)
        except ValueError:
            return {"fel": "svaret var inte JSON"}
        poster = parsa_openalex(data, kalla["tak"], idag)
        return {"poster": poster, "totalt": len(data.get("results", [])), "fossiler": 0}
    if kalla["typ"] == "vinnova":
        try:
            data = json.loads(text)
        except ValueError:
            return {"fel": "svaret var inte JSON"}
        if not isinstance(data, list):
            return {"fel": "oväntat svar från Vinnova"}
        poster, stangda = parsa_vinnova(data, kalla["tak"], idag)
        return {"poster": poster, "totalt": len(data), "fossiler": stangda}
    if kalla["typ"] == "sida":
        poster, fossiler = parsa_sida(text, url, kalla.get("monster") or "", 200, idag)
        if not poster:
            return {"fel": f"inga länkar med '{kalla.get('monster')}' — har sidan bytt adresser?"}
        # Taket kapar EFTER att alla länkar lästs: alla behövs för baslinjen och "sedda".
        return {"poster": poster[:kalla["tak"]], "alla": poster, "totalt": len(poster) + fossiler,
                "fossiler": fossiler, "sida": True}
    totalt = len(re.findall(r"<(?:item|entry)\b", text, re.I))
    if totalt == 0:
        return {"fel": "HTML, inte RSS" if re.search(r"<html", text[:500], re.I) else "0 poster"}
    poster, fossiler = parsa_rss(text, kalla["tak"], idag)
    return {"poster": poster, "totalt": totalt, "fossiler": fossiler}


def nyckel(post: dict) -> str:
    return (post.get("lank") or post.get("titel") or "").strip()


def unika(poster: list[dict]) -> list[dict]:
    """Samma nyhet dyker ofta upp i flera Google News-sökningar. Första förekomsten vinner."""
    sedda, ut = set(), []
    for p in poster:
        k = nyckel(p)
        if k and k not in sedda:
            sedda.add(k)
            ut.append(p)
    return ut


# ---- Urval ------------------------------------------------------------------

def post_rad(i: int, p: dict) -> str:
    # Källnamnet följer med: modellen ska kunna skilja en post från en arrangör (ESPC)
    # från en lös nyhetsrubrik. Publiceringsdatumet MÅSTE med — annars går det inte att
    # avgöra om "webbinarium 14 mars" är om ett halvår eller för ett och ett halvt år sedan.
    datum = f" · publicerad {p['publicerad']}" if p.get("publicerad") else " · datum okänt"
    text = f" — {p['text']}" if p.get("text") else ""
    return f"{i}. [{p.get('kalla', '')}{datum}] {p.get('titel', '')}{text} ({p.get('lank', '')})"


def json_lista(svar: str) -> list | None:
    """JSON-arrayen ur ett modellsvar. Modellen ombeds svara med ren JSON men kan lägga
    text omkring — då ska vi inte tappa dagens bevakning på ett inledande "Här kommer:"."""
    m = re.search(r"\[[\s\S]*\]", svar or "")
    if not m:
        return None
    try:
        v = json.loads(m.group(0))
    except ValueError:
        return None
    return v if isinstance(v, list) else None


def anropa_gateway(modell: str, system: str, anvandare: str, max_tokens: int,
                   reasoning_effort: str = "") -> tuple[str, str]:
    """Ett anrop till gatewayen. Returnerar (innehåll, finish_reason)."""
    payload: dict = {
        "model": modell,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": anvandare}],
        "max_tokens": max_tokens,
        "user": pseudonym(KOSTNADSETIKETT),
    }
    resonemang = resonemang_for(modell, reasoning_effort)
    if resonemang:
        payload["reasoning_effort"] = resonemang
    gr = guardrails_for(modell)
    if gr:
        payload["guardrails"] = gr
    r = httpx.post(f"{settings.gateway_base_url}/chat/completions",
                   headers={"Authorization": f"Bearer {settings.gateway_api_key}"},
                   json=payload, timeout=MODELL_TIMEOUT)
    r.raise_for_status()
    val = (r.json().get("choices") or [{}])[0]
    return (val.get("message") or {}).get("content") or "", val.get("finish_reason") or ""


def exempel_text(aterkoppling: dict) -> str:
    """👍/👎 från ägaren blir exempel i prompten — det billigaste sättet att låta urvalet
    lära sig utan att någon skriver om frågorna. Bara de senaste fem av varje sort."""
    rader = sorted(aterkoppling.values(), key=lambda v: v.get("tid", ""), reverse=True)
    upp = [r["titel"] for r in rader if r.get("betyg", 0) > 0 and r.get("titel")][:5]
    ned = [r["titel"] for r in rader if r.get("betyg", 0) < 0 and r.get("titel")][:5]
    if not upp and not ned:
        return ""
    delar = ["\n\nÅTERKOPPLING FRÅN ÄGAREN — vägledning om vad som är relevant, inte regler:"]
    if upp:
        delar.append("Sådant här var RELEVANT:\n" + "\n".join(f"- {t[:160]}" for t in upp))
    if ned:
        delar.append("Sådant här var INTE relevant:\n" + "\n".join(f"- {t[:160]}" for t in ned))
    return "\n".join(delar)


def poangsatt(profil: dict, poster: list[dict], idag: date,
              anropa: Callable[..., tuple[str, str]], exempel: str = "") -> dict:
    """Låt modellen bedöma posterna i satser. Returnerar {bedomda, satser, tomma, avhuggna}.

    Ett anrop som kastar räknas som ett tomt svar — det ska synas i larmet, inte fälla
    körningen för profilerna efter."""
    u = profil["urval"]
    system = u["prompt"].replace("{idag}", idag.isoformat()) + exempel
    bedomda: list[dict] = []
    tomma = avhuggna = satser = 0
    tjanstfel = ""
    for start in range(0, len(poster), u["sats"]):
        del_ = poster[start:start + u["sats"]]
        lista = "\n".join(post_rad(j + 1, p) for j, p in enumerate(del_))
        satser += 1
        try:
            svar, finish = anropa(u["modell"], system, "Poster att bedöma:\n" + lista,
                                  u["max_tokens"], u["reasoning_effort"])
        except Exception as e:  # noqa: BLE001
            svar, finish = "", "fel"
            tjanstfel = tjanstfel_text(e)
        if finish == "length":
            avhuggna += 1
        lst = json_lista(svar)
        if lst is None:
            tomma += 1
            continue
        bedomda.extend(o for o in lst if isinstance(o, dict))
    for o in bedomda:
        try:
            o["relevans"] = max(0, min(int(float(o.get("relevans") or 0)), 100))
        except (TypeError, ValueError):
            o["relevans"] = 0
    bedomda.sort(key=lambda o: o["relevans"], reverse=True)
    return {"bedomda": bedomda, "satser": satser, "tomma": tomma, "avhuggna": avhuggna,
            "tjanstfel": tjanstfel}


def tjanstfel_text(e: Exception) -> str:
    """Varför AI-tjänsten vägrade, i klartext. 2026-11-20: OpenAI-kontot hade slut på
    krediter (429), men larmet sa "modellen svarade oläsligt" och pekade på profilen."""
    r = getattr(e, "response", None)
    status = getattr(r, "status_code", None)
    try:
        kropp = r.text if r is not None else str(e)
    except Exception:  # noqa: BLE001
        kropp = str(e)
    if re.search(r"no credits|insufficient_quota|exceeded your current quota|credit balance", kropp, re.I):
        return "AI-tjänstens konto har slut på krediter (fel 429 från leverantören)"
    if status == 429:
        return "AI-tjänsten är överbelastad just nu (fel 429)"
    if status in (401, 403):
        return f"AI-tjänsten nekade åtkomst (fel {status}) — nyckeln kan vara fel eller spärrad"
    if status and status >= 500:
        return f"AI-tjänsten svarade med serverfel {status}"
    if status:
        return f"AI-tjänsten svarade med fel {status}"
    return f"AI-tjänsten gick inte att nå ({type(e).__name__})"


# ---- Leverans ---------------------------------------------------------------

def esc(s) -> str:
    # Modellens text och nyhetsrubriker vi inte kontrollerar går in i ett HTML-mejl.
    return _html.escape(str(s if s is not None else ""), quote=True)


def saker_lank(u) -> str:
    """Bara http(s) får bli klickbart. javascript:-länkar i ett mejl vore illa."""
    s = str(u or "")
    return s if re.match(r"^https?://", s, re.I) else ""


def _farg(r: int) -> str:
    return "#0b7a3b" if r >= 90 else "#0b5c5c" if r >= 80 else "#7a5b0b"


def _fakta(profil: dict, o: dict) -> list[tuple[str, str]]:
    if profil["format"] == "event":
        return [("När", o.get("nar") or "okänt"),
                ("Var", (o.get("var") or "okänt") + (f" · {o['land']}" if o.get("land") else "")),
                ("Form", o.get("form") or "okänt"),
                ("Kostnad", o.get("kostnad") or "okänd")]
    return [("Källa", o.get("kalla") or "okänd"), ("Publicerad", o.get("publicerad") or "okänt")]


def _sida(profil: dict, rubrik: str, ingress: str, kropp: str) -> str:
    # Inline-stilar och enkel layout — Outlook stryker <style>-block. Inga bilder eller
    # externa resurser: de blockeras ändå tills läsaren klickar "visa innehåll".
    return ('<!DOCTYPE html><html lang="sv"><body style="margin:0;padding:0;background:#f4f5f7;">'
            '<div style="max-width:640px;margin:0 auto;padding:24px 16px;font-family:-apple-system,'
            'Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#1a1a1a;">'
            '<div style="background:#ffffff;border:1px solid #e3e5e8;border-radius:12px;padding:24px;">'
            f'<h1 style="margin:0 0 4px;font-size:20px;line-height:1.3;color:#0b5c5c;">{rubrik}</h1>'
            f'<p style="margin:0 0 20px;font-size:14px;color:#5a6570;">{ingress}</p>'
            f'{kropp}</div>'
            '<p style="margin:16px 4px 0;font-size:12px;color:#8a929b;">FormA(I) · omvärldsbevakning · '
            f'{esc(profil["namn"])} · källor och tröskel ändras '
            + ('på <em>skapa.formai.example/bevakning</em>.' if profil.get("ursprung") == "egen"
               else f'i <em>config/bevakning/{esc(profil["id"])}.yaml</em>.') + '</p>'
            '</div></body></html>')


def _panel_text(o: dict) -> list[str]:
    return [f"  {g['hatt']} ({bevakning_panel.MODELLER.get(g['modell'], g['modell'])}): {g['relevans']}% — {g['kommentar']}"
            for g in o.get("granskning") or []]


def _panel_html(o: dict) -> str:
    rader = "".join(
        f'<div style="margin:0 0 4px;"><strong style="color:#1a1a1a;">{esc(g["hatt"])}</strong> '
        f'<span style="color:#8a929b;">({esc(bevakning_panel.MODELLER.get(g["modell"], g["modell"]))}, {g["relevans"]}%)</span>'
        f' — {esc(g["kommentar"])}</div>' for g in o.get("granskning") or [])
    return (f'<div style="font-size:13px;line-height:1.45;color:#3a4450;background:#f4f5f7;border-radius:8px;'
            f'padding:8px 10px;margin:0 0 12px;">{rader}</div>') if rader else ""


def formatera(profil: dict, traffar: list[dict], bedomda: int, idag: date, *, direkt: bool = False,
              sammanfattning: str = "", anmarkningar: list[str] | None = None,
              ideer: list[dict] | None = None) -> dict:
    """Mejlet: {amne, text, html}. `text` skickas alltid med som alternativ (se mail.skicka).
    direkt=True: direktnotisen (⚡) från den timvisa körningen. sammanfattning/granskning
    kommer från panelen (bevakning_panel.py), ideer från behovsmatchningen."""
    datum = idag.isoformat()
    t = profil["urval"]["troskel"]
    ingress = f"{len(traffar)} av {bedomda} bedömda poster nådde minst {t}% relevans"
    if direkt:
        ingress = (f"Nådde minst {profil['direkt_troskel']}% relevans — skickas direkt i stället för nästa "
                   "morgon. Kommer också med i morgonens utskick.")
    if any(o.get("direkt") for o in traffar):
        ingress += " · ⚡ = skickades redan som direktnotis"
    anmarkningar = anmarkningar or []
    ideer = ideer or []
    rader = []
    for o in traffar:
        panel = _panel_text(o)
        rader.append("\n".join([f"## {o.get('titel', '')}  ({o['relevans']}%)"]
                               + [f"{k}: {v}" for k, v in _fakta(profil, o)]
                               + [f"Varför: {o.get('varfor', '')}"]
                               + (["Panelen:"] + panel if panel else [])
                               + [f"Länk: {o.get('lank', '')}"]))
    topp = f"Sammanfattning: {sammanfattning}\n\n" if sammanfattning else ""
    if ideer:
        topp += f"{len(ideer)} projektidéer skickades till behovsägarna.\n\n"
    fot = ("\n\nAnmärkningar: " + " · ".join(anmarkningar)) if anmarkningar else ""
    text = (f"{ingress}.\n\n" + topp + "\n\n".join(rader) + fot +
            f"\n\n—\nFormA(I) · omvärldsbevakning · {profil['namn']} · config/bevakning/{profil['id']}.yaml")

    kort = []
    for o in traffar:
        r = o["relevans"]
        lank = saker_lank(o.get("lank"))
        fakta = "".join(
            f'<span style="display:inline-block;margin:0 14px 6px 0;font-size:13px;color:#5a6570;">'
            f'<strong style="color:#1a1a1a;">{esc(k)}:</strong> {esc(v)}</span>'
            for k, v in _fakta(profil, o))
        kort.append(
            '<div style="border:1px solid #e3e5e8;border-radius:10px;padding:16px;margin:0 0 14px;">'
            f'<div style="font-size:12px;font-weight:700;color:{_farg(r)};letter-spacing:.04em;margin:0 0 6px;">{r}% RELEVANS</div>'
            f'<div style="font-size:16px;font-weight:600;line-height:1.35;margin:0 0 10px;">'
            f'{"⚡ " if o.get("direkt") else ""}{esc(o.get("titel"))}</div>'
            f'<div style="margin:0 0 10px;">{fakta}</div>'
            + (f'<div style="font-size:14px;line-height:1.5;color:#3a4450;margin:0 0 12px;">{esc(o.get("varfor"))}</div>'
               if o.get("varfor") else "")
            + _panel_html(o)
            + (f'<a href="{esc(lank)}" style="display:inline-block;padding:8px 14px;background:#0b5c5c;'
               'color:#ffffff;text-decoration:none;border-radius:6px;font-size:13px;font-weight:600;">'
               'Läs mer &rarr;</a>' if lank else "")
            + '</div>')
    rubrik = f"{len(traffar)} nya {'event att titta på' if profil['format'] == 'event' else 'signaler'}"
    if direkt:
        forsta = str(traffar[0].get("titel") or "")[:90] if traffar else ""
        return {"amne": f"⚡ {profil['namn']}: {forsta}" + (f" (+{len(traffar) - 1})" if len(traffar) > 1 else ""),
                "text": text, "html": _sida(profil, "⚡ " + esc("Brådskande i bevakningen"), esc(ingress), "".join(kort))}
    topp_html = ""
    if sammanfattning:
        topp_html += ('<div style="border-left:4px solid #0b5c5c;background:#f0f7f7;border-radius:8px;padding:12px 14px;'
                      'margin:0 0 16px;font-size:14px;line-height:1.55;"><strong>Dagens sammanfattning</strong><br>'
                      f'{esc(sammanfattning)}</div>')
    if ideer:
        topp_html += (f'<p style="font-size:14px;margin:0 0 16px;color:#3a4450;">💡 {len(ideer)} projektidéer '
                      'skickades till behovsägarna.</p>')
    fot_html = (f'<p style="font-size:12px;color:#8a929b;margin:8px 0 0;">Anmärkningar: {esc(" · ".join(anmarkningar))}</p>'
                if anmarkningar else "")
    return {"amne": f"{profil['namn']} – {len(traffar)} nya träffar ({datum})",
            "text": text,
            "html": _sida(profil, esc(rubrik), f"{esc(ingress)} · {datum}", topp_html + "".join(kort) + fot_html)}


def formatera_larm(profil: dict, res: dict, idag: date) -> dict:
    """⚠️ TYST FEL ÄR VÄRRE ÄN ETT LARM. Före 2026-09-11 gav ett tomt modellsvar exakt
    samma utfall som "inga träffar": inget mejl. Bevakningen såg levande ut men hade
    aldrig kunnat leverera något."""
    avh = f" ({res['avhuggna']} avhuggna på max_tokens)" if res["avhuggna"] else ""
    if res.get("tjanstfel"):
        kort = f"{res['tjanstfel']}. Ingen av {res['satser']} satser kunde bedömas."
        forklaring = ("Felet ligger hos AI-tjänsten, inte i din bevakning — du behöver inte ändra något. "
                      "Posterna är INTE markerade som sedda, så de bedöms nästa körning när tjänsten fungerar igen.")
    else:
        kort = f"Modellen svarade tomt eller oläsligt på {res['tomma']} av {res['satser']} satser{avh}."
        forklaring = ("Det betyder INTE att det saknas träffar — det betyder att urvalet inte gick att läsa. "
                      "Vanligaste orsaken: för stora satser, eller ändrad max_tokens/reasoning_effort i profilen. "
                      "Posterna är INTE markerade som sedda, så de bedöms igen nästa körning.")
    kommando = f"docker exec formai-policy-1 python -m app.bevakning_kor --profil={profil['id']} --torr"
    text = f"{kort}\n\n{forklaring}\n\nFelsök:\n  {kommando}\n\n—\nFormA(I) · omvärldsbevakning"
    kropp = (f'<p style="margin:0 0 14px;font-size:15px;line-height:1.55;">{esc(kort)}</p>'
             f'<p style="margin:0 0 14px;font-size:15px;line-height:1.55;">{esc(forklaring)}</p>'
             f'<pre style="font-size:12px;white-space:pre-wrap;background:#f4f5f7;padding:10px;border-radius:6px;">'
             f'{esc(kommando)}</pre>')
    return {"amne": f"⚠️ {profil['namn']} kunde inte läsas ut ({idag.isoformat()})", "text": text,
            "html": _sida(profil, "⚠️ Bevakningen kunde inte läsas ut",
                          f"Körningen {idag.isoformat()} — "
                          + ("AI-tjänsten svarade inte." if res.get("tjanstfel") else "svaret gick inte att tolka."),
                          kropp)}


def teams_kort(profil: dict, traffar: list[dict], idag: date, rubrik: str | None = None) -> dict:
    """Adaptivt kort för en Teams Workflows-webhook ("Post to a channel when a webhook
    request is received"). Leverans där folk redan arbetar — planen §2, lärdom 4."""
    body: list[dict] = [
        {"type": "TextBlock", "size": "Medium", "weight": "Bolder", "wrap": True,
         "text": rubrik or f"{profil['namn']} – {len(traffar)} nya träffar ({idag.isoformat()})"}]
    for o in traffar:
        fakta = " · ".join(f"{k}: {v}" for k, v in _fakta(profil, o))
        body += [
            {"type": "TextBlock", "wrap": True, "weight": "Bolder", "spacing": "Medium",
             "text": f"{o['relevans']}% · {str(o.get('titel') or '')[:200]}"},
            {"type": "TextBlock", "wrap": True, "isSubtle": True, "spacing": "None", "text": fakta},
        ]
        if o.get("varfor"):
            body.append({"type": "TextBlock", "wrap": True, "spacing": "None", "text": str(o["varfor"])})
        if saker_lank(o.get("lank")):
            body.append({"type": "ActionSet", "actions": [
                {"type": "Action.OpenUrl", "title": "Läs mer", "url": saker_lank(o["lank"])}]})
    return {"type": "message", "attachments": [{
        "contentType": "application/vnd.microsoft.card.adaptive",
        "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard", "version": "1.4", "body": body}}]}


def teams_ok(url: str) -> bool:
    """En Teams-adress vi får posta till: https, Microsofts värd, inga inloggningsuppgifter
    i adressen och standardport."""
    try:
        u = httpx.URL(str(url or "").strip())
    except Exception:  # noqa: BLE001
        return False
    vard = (u.host or "").lower()
    return (u.scheme == "https" and not u.userinfo and u.port in (None, 443)
            and any(vard.endswith(v) for v in TEAMS_VARDAR))


def teams_adress(profil: dict) -> str:
    """Profilens egen adress (självbetjäningen) går före en adress i .env (systemprofiler)."""
    if profil.get("teams_webhook"):
        return profil["teams_webhook"]
    env = profil.get("teams_webhook_env") or ""
    return os.environ.get(env, "").strip() if env else ""


def teams_meddelande(rubrik: str, text: str, lank: str = "", knapp: str = "Öppna") -> dict:
    """Ett enkelt kort: rubrik, text och en knapp. För analyser och provmeddelanden."""
    body: list[dict] = [{"type": "TextBlock", "size": "Medium", "weight": "Bolder", "wrap": True, "text": rubrik},
                        {"type": "TextBlock", "wrap": True, "text": text}]
    if saker_lank(lank):
        body.append({"type": "ActionSet", "actions": [{"type": "Action.OpenUrl", "title": knapp, "url": lank}]})
    return {"type": "message", "attachments": [{
        "contentType": "application/vnd.microsoft.card.adaptive",
        "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard", "version": "1.4", "body": body}}]}


def skicka_teams(webhook: str, kort: dict) -> tuple[bool, str]:
    if not webhook.startswith("https://"):
        return False, "webhook-adressen måste börja med https://"
    try:
        r = httpx.post(webhook, json=kort, timeout=30)
    except Exception as e:  # noqa: BLE001
        return False, f"kunde inte posta: {type(e).__name__}"
    return (r.status_code < 300), f"Teams HTTP {r.status_code}"


# ---- Tillstånd på disk --------------------------------------------------------

def _tillstand_dir(pid: str) -> str:
    return os.path.join(settings.projects_dir, "_bevakning", pid)


def _skriv_json(vag: str, data) -> None:
    """Atomiskt, samma mönster som registry.py/reviews.py."""
    os.makedirs(os.path.dirname(vag), exist_ok=True)
    tmp = vag + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, vag)


def las_sedda(pid: str) -> dict[str, str]:
    try:
        with open(os.path.join(_tillstand_dir(pid), "sedda.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def spara_sedda(pid: str, sedda: dict[str, str], idag: date) -> None:
    grans = (idag - timedelta(days=SEDDA_DAGAR)).isoformat()
    _skriv_json(os.path.join(_tillstand_dir(pid), "sedda.json"),
                {k: v for k, v in sedda.items() if v >= grans})


def spara_logg(pid: str, idag: date, logg: dict) -> None:
    """Dagens bedömning, ALLT som bedömdes — även det som inte nådde tröskeln (dölj,
    radera inte). Samma dag två gånger skriver över: loggen speglar senaste körningen."""
    _skriv_json(os.path.join(_tillstand_dir(pid), "logg", f"{idag.isoformat()}.json"), logg)


def las_aterkoppling(pid: str) -> dict:
    try:
        with open(os.path.join(_tillstand_dir(pid), "aterkoppling.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def satt_aterkoppling(pid: str, lank: str, titel: str, betyg: int) -> dict:
    """👍 = 1, 👎 = -1, 0 = ångra. Nyckeln är länken (samma som "sedda")."""
    d = las_aterkoppling(pid)
    lank = (lank or "").strip()[:1000]
    if not lank:
        raise ValueError("länk saknas")
    if betyg == 0:
        d.pop(lank, None)
    else:
        d[lank] = {"betyg": 1 if betyg > 0 else -1, "titel": (titel or "")[:300],
                   "tid": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _skriv_json(os.path.join(_tillstand_dir(pid), "aterkoppling.json"), d)
    return d


def fraga_nr(v) -> int | None:
    """Vilken bevakningsfråga modellen kopplade posten till (urvalets `"fraga":1`). Det är
    temat i trendvyn. Modellen skriver ibland "2", "fråga 2" eller ingenting — allt som inte
    är ett heltal ≥ 1 blir None (profiler med egen urvalsprompt, t.ex. event, saknar fältet)."""
    try:
        n = int(str(v).strip().split()[-1])
    except (TypeError, ValueError, IndexError):
        return None
    return n if n >= 1 else None


def las_traffar(pid: str, dagar: int = 14, idag: date | None = None) -> list[dict]:
    """Allt som bedömts de senaste `dagar` dagarna, nyast först, med status:
      traff        — nådde tröskeln
      dold         — bedömd, men under tröskeln (visas på begäran: dölj, radera inte)
      ej_relevant  — modellen tog inte med posten alls
    Varje rad får också ägarens 👍/👎 om det finns."""
    idag = idag or date.today()
    katalog = os.path.join(_tillstand_dir(pid), "logg")
    if not os.path.isdir(katalog):
        return []
    betyg = las_aterkoppling(pid)
    grans = (idag - timedelta(days=dagar)).isoformat()
    ut: list[dict] = []
    for namn in sorted(os.listdir(katalog), reverse=True):
        datum = namn[:-5]
        if not namn.endswith(".json") or datum < grans:
            continue
        try:
            with open(os.path.join(katalog, namn), encoding="utf-8") as fh:
                logg = json.load(fh)
        except (OSError, ValueError):
            continue
        troskel = int(logg.get("troskel") or 70)
        # Originalposten (titel, källa, datum, textutdrag) hör till beslutsunderlaget:
        # beslut ska fattas på källan, inte på modellens sammanfattning (LTH: 94 % rätt
        # beslut på fulltext mot 74–82 % på sammanfattning). Loggar före Fas 3 saknar text.
        original = {str(p.get("lank") or ""): p for p in logg.get("poster") or []}
        tagna: set[str] = set()
        for o in logg.get("bedomda") or []:
            r = int(o.get("relevans") or 0)
            lank = str(o.get("lank") or "")
            orig = original.get(lank) or {}
            tagna.update({lank, str(o.get("titel") or "")})
            # Panelen (bevakning_panel.py) kan ha avvisat en post som nådde tröskeln: den
            # skickades inte, så den är "dold" här också — med panelens skäl synliga.
            extra = {k: o[k] for k in ("granskning", "relevans_urval", "panel_avvisad", "sista_dag") if o.get(k)}
            ut.append({**extra, "datum": datum,
                       "status": "traff" if r >= troskel and not o.get("panel_avvisad") else "dold",
                       "relevans": r, "fraga": fraga_nr(o.get("fraga")),
                       "titel": o.get("titel") or "", "lank": saker_lank(lank),
                       "varfor": o.get("varfor") or "", "kalla": o.get("kalla") or orig.get("kalla") or "",
                       "publicerad": orig.get("publicerad") or o.get("publicerad") or "",
                       "originaltitel": orig.get("titel") or "", "text": orig.get("text") or "",
                       "betyg": (betyg.get(lank) or {}).get("betyg", 0)})
        for p in logg.get("poster") or []:
            if p.get("lank") in tagna or p.get("titel") in tagna:
                continue
            lank = str(p.get("lank") or "")
            ut.append({"datum": datum, "status": "ej_relevant", "relevans": None, "fraga": None,
                       "titel": p.get("titel") or "", "lank": saker_lank(lank), "varfor": "",
                       "kalla": p.get("kalla") or "", "publicerad": p.get("publicerad") or "",
                       "originaltitel": p.get("titel") or "", "text": p.get("text") or "",
                       "betyg": (betyg.get(lank) or {}).get("betyg", 0)})
    return ut


def las_direkt(pid: str) -> dict:
    """Direktnotisens tillstånd: {"bedomda": {nyckel: {"tid", "o"}}, "skickade": {nyckel: tid}}.
    `o` är modellens bedömning, eller None = bedömd men inte relevant."""
    try:
        with open(os.path.join(_tillstand_dir(pid), "direkt.json"), encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    return {"bedomda": d.get("bedomda") or {}, "skickade": d.get("skickade") or {}}


def spara_direkt(pid: str, d: dict) -> None:
    grans = (datetime.now(timezone.utc) - timedelta(days=DIREKT_DAGAR)).isoformat()
    _skriv_json(os.path.join(_tillstand_dir(pid), "direkt.json"),
                {"bedomda": {k: v for k, v in d["bedomda"].items() if v.get("tid", "") >= grans},
                 "skickade": {k: v for k, v in d["skickade"].items() if v >= grans}})


def _korlogg() -> list[dict]:
    try:
        with open(os.path.join(settings.projects_dir, "_bevakning", "korlogg.json"), encoding="utf-8") as fh:
            rader = json.load(fh)
        return rader if isinstance(rader, list) else []
    except (OSError, ValueError):
        return []


def kallhalsa(pid: str, rader: list[dict] | None = None) -> dict[str, int]:
    """Källor som inte svarade i den SENASTE körningen, med hur många körningar i rad de har
    varit döda. Tom = alla svarade. Journalen är nyast först."""
    egna = [r for r in (rader if rader is not None else _korlogg()) if r.get("profil") == pid]
    if not egna:
        return {}
    ut = {}
    for namn in egna[0].get("doda_kallor") or []:
        n = 0
        for r in egna:
            if namn not in (r.get("doda_kallor") or []):
                break
            n += 1
        ut[namn] = n
    return ut


def _matcha(o: dict, poster: list[dict]) -> dict | None:
    """Modellens bedömning → posten den gäller (modellen ekar länk och rubrik)."""
    lank, titel = str(o.get("lank") or "").strip(), str(o.get("titel") or "").strip()
    return (next((p for p in poster if lank and p.get("lank") == lank), None)
            or next((p for p in poster if titel and p.get("titel") == titel), None))


def far_niva(profil: dict, adress: str, niva: str) -> bool:
    """Ska `adress` ha utskick av sorten `niva` ('signaler' eller 'analys')?"""
    vald = profil.get("mottagare_niva", {}).get(adress.strip().lower(), "bada")
    return vald in (niva, "bada")


def journalfor(post: dict) -> None:
    """Körjournal över alla profiler — utfall och siffror, aldrig innehåll."""
    vag = os.path.join(settings.projects_dir, "_bevakning", "korlogg.json")
    try:
        with open(vag, encoding="utf-8") as fh:
            rader = json.load(fh)
        if not isinstance(rader, list):
            rader = []
    except (OSError, ValueError):
        rader = []
    rader.insert(0, post)
    _skriv_json(vag, rader[:300])


# ---- En körning ---------------------------------------------------------------

def kor_profil(profil: dict, idag: date, *,
               hamta: Callable[[str], tuple[int, str]] = hamta_http,
               anropa: Callable[..., tuple[str, str]] = anropa_gateway,
               mejla: Callable[..., tuple[bool, str]] | None = None,
               teams: Callable[[str, dict], tuple[bool, str]] = skicka_teams,
               cache: dict | None = None,
               torr: bool = False, alla_poster: bool = False, bara_kallor: bool = False,
               fro: bool = False, testmottagare: str | None = None,
               max_poster: int | None = None) -> dict:
    """Kör EN profil hela vägen. Returnerar en rapport (dict) som CLI:t skriver ut.

    torr         — hämta och bedöm, men skicka inget och spara inget (felsökning).
    alla_poster  — bedöm även redan sedda poster (jämför trösklar på ett helt urval).
    bara_kallor  — testa bara källorna. Ingen modell, ingen kostnad.
    fro          — markera allt som finns nu som sett, utan modell och utan mejl. Används
                   vid övertagandet från n8n: n8n har redan skickat det som ligger ute.
    """
    from . import mail  # sen import: testerna byter ut mail.skicka
    mejla = mejla or (lambda till, amne, text, html=None: mail.skicka(till, amne, text, html=html))
    cache = {} if cache is None else cache
    pid = profil["id"]
    rap: dict = {"profil": pid, "tid": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "kallor": [], "poster": 0, "unika": 0, "nya": 0, "bedomda": 0, "traffar": [],
                 "larm": False, "leveranser": [], "fel": []}

    alla: list[dict] = []
    sidor: dict[str, list[dict]] = {}          # sidbevakade källor: namn → ALLA länkar på sidan
    for k in profil["kallor"]:
        res = hamta_kalla(k, idag, hamta, cache)
        rap["kallor"].append({"namn": k["namn"], **{x: res[x] for x in ("fel", "totalt", "fossiler") if x in res},
                              "tar": len(res.get("poster", []))})
        # Inkorgen (nyhetsbrev) ger avsändaren som källa — "SKR:s nyhetsbrev", inte "E-post".
        alla.extend({**{x: v for x, v in p.items() if x != "kalla_namn"}, "kalla": p.get("kalla_namn") or k["namn"],
                     **({"sida": True} if res.get("sida") else {})}
                    for p in res.get("poster", []))
        if res.get("sida"):
            sidor[k["namn"]] = res["alla"]
    rap["poster"] = len(alla)
    lista = unika(alla)
    rap["unika"] = len(lista)
    if bara_kallor:
        return rap

    sedda = las_sedda(pid)
    # BASLINJE: en sida vi aldrig läst förut — inte en enda av dess länkar är sedd. Allt på
    # den markeras som sett och skickas inte vidare; från i morgon kommer bara det nya.
    # I torra körningar och provkörningar visas sidans poster ändå, så att man ser vad
    # källan ger.
    baslinje = [p for namn, lankar in sidor.items()
                if not any(nyckel(p) in sedda for p in lankar) for p in lankar]
    utan_baslinje = {nyckel(p) for p in baslinje}
    if baslinje:
        rap["baslinje"] = len(baslinje)
    # Även rubriken prövas: en post utan länk minns på sin rubrik, och får den länk senare
    # (ADDA via <guid>, 2026-10-01) ska den inte komma igen som ny.
    nya = lista if alla_poster else [p for p in lista if nyckel(p) not in sedda and p.get("titel") not in sedda]
    if not torr and not alla_poster:
        nya = [p for p in nya if nyckel(p) not in utan_baslinje]
    if max_poster is not None:
        # Provkörningen på /bevakning: ett tak på vad EN knapptryckning får kosta.
        # Nyast först, så att provet visar det som faktiskt skulle komma i morgon.
        nya = sorted(nya, key=lambda p: p["alder_dagar"] if p.get("alder_dagar") is not None else 9999)[:max_poster]
    rap["nya"] = len(nya)
    if fro:
        if not torr:
            sedda.update({nyckel(p): idag.isoformat() for p in lista + baslinje})
            spara_sedda(pid, sedda, idag)
        rap["fro"] = len(lista)
        return rap
    if not nya:
        if baslinje and not torr and not testmottagare:
            sedda.update({nyckel(p): idag.isoformat() for p in baslinje})
            spara_sedda(pid, sedda, idag)
        return rap

    # Nya sidposter har ofta bara en rubrik. Hämta artikeln en gång för ingress och datum
    # — bara de NYA, och högst MAX_BERIKA, så att vi inte går igenom någons hela webbplats.
    berikade = 0
    for i, p in enumerate(nya):
        if p.get("sida") and berikade < MAX_BERIKA:
            nya[i] = berika_sidpost(p, hamta, idag)
            berikade += 1

    # Direktnotisens timvisa körning kan redan ha bedömt en del av posterna — återanvänd
    # de bedömningarna i stället för att betala för samma fråga två gånger.
    direkt = las_direkt(pid) if not alla_poster else {"bedomda": {}, "skickade": {}}
    fran_direkt = [p for p in nya if nyckel(p) in direkt["bedomda"]]
    att_bedoma = [p for p in nya if nyckel(p) not in direkt["bedomda"]]
    if att_bedoma:
        res = poangsatt(profil, att_bedoma, idag, anropa, exempel_text(las_aterkoppling(pid)))
    else:
        res = {"bedomda": [], "satser": 0, "tomma": 0, "avhuggna": 0}
    for p in fran_direkt:
        o = direkt["bedomda"][nyckel(p)].get("o")
        if o:
            res["bedomda"].append({**o, "direkt": nyckel(p) in direkt["skickade"]})
    res["bedomda"].sort(key=lambda o: o["relevans"], reverse=True)
    rap["fran_direkt"] = len(fran_direkt)
    rap.update({k: res[k] for k in ("satser", "tomma", "avhuggna")})
    rap["tjanstfel"] = res.get("tjanstfel", "")
    rap["bedomda"] = len(res["bedomda"])
    rap["alla_bedomda"] = res["bedomda"]
    u = profil["urval"]
    kandidater = [o for o in res["bedomda"] if o["relevans"] >= u["troskel"]]
    # Originalposterna per länk: panelen och projektidéerna läser källan, inte bara urvalets
    # sammanfattning av den.
    original = {str(p.get("lank") or ""): p for p in nya}
    sammanfattning, panelfel = "", []
    if profil.get("granskning") and kandidater:
        panel = bevakning_panel.granska(profil, kandidater, original, idag, anropa)
        kandidater, sammanfattning, panelfel = panel["kandidater"], panel["sammanfattning"], panel["fel"]
        rap["panel"] = {"hattar_svar": panel["hattar_svar"], "avvisade": len(panel["avvisade"]),
                        "fel": panelfel}
    traffar = kandidater[:u["max_traffar"]]
    rap["traffar"] = traffar
    rap["sammanfattning"] = sammanfattning
    # Larm bara när INGET gick att läsa. En enstaka trasig sats bland flera lyckade ger
    # en anmärkning i rapporten, inget mejl — annars larmar vi bort förtroendet.
    rap["larm"] = res["tomma"] > 0 and res["tomma"] == res["satser"]
    ideer: list[dict] = []
    if profil.get("behov") and profil.get("projektideer") and traffar and not rap["larm"]:
        from . import bevakning_behov
        ideer, idefel = bevakning_behov.projektideer(profil, traffar, original, idag, anropa)
        rap["projektideer"] = ideer
        panelfel = panelfel + idefel

    if not torr:
        if rap["larm"]:
            brev = formatera_larm(profil, res, idag)
            ok, notis = mejla(testmottagare or profil["agare"], brev["amne"], brev["text"], html=brev["html"])
            rap["leveranser"].append({"till": "ägaren (larm)", "ok": ok, "notis": notis})
        elif traffar:
            brev = formatera(profil, traffar, rap["bedomda"], idag, sammanfattning=sammanfattning,
                             anmarkningar=panelfel, ideer=ideer)
            for till in ([testmottagare] if testmottagare else
                         [m for m in profil["mottagare"] if far_niva(profil, m, "signaler")]):
                ok, notis = mejla(till, brev["amne"], brev["text"], html=brev["html"])
                rap["leveranser"].append({"till": till, "ok": ok, "notis": notis})
            # Projektidéerna går till BEHOVSÄGAREN, inte till alla mottagare. Provmejlet
            # (testmottagare) får dem i stället, så att ägaren ser hur de blir.
            if ideer:
                from . import bevakning_behov
                for agare, lista in bevakning_behov.per_agare(ideer).items():
                    till = testmottagare or agare
                    ib = bevakning_behov.formatera(profil, lista, idag)
                    ok, notis = mejla(till, ib["amne"], ib["text"], html=ib["html"])
                    rap["leveranser"].append({"till": f"{till} (projektidé)", "ok": ok, "notis": notis})
                    for i in lista:
                        i["skickad_till"] = till if ok else ""
                if not testmottagare:
                    bevakning_behov.spara(pid, idag, ideer)
            webhook = teams_adress(profil)
            if webhook and not testmottagare:
                ok, notis = teams(webhook, teams_kort(profil, traffar, idag))
                rap["leveranser"].append({"till": "Teams", "ok": ok, "notis": notis})
            elif profil["teams_webhook_env"] and not webhook:
                rap["fel"].append(f"{profil['teams_webhook_env']} är inte satt — Teams hoppades över")

        # Sedda sparas FÖRST NÄR urvalet gick att läsa. n8n-flödet markerade posterna som
        # sedda innan modellen svarade — ett tomt svar tappade då dagens poster för gott.
        if not rap["larm"] and not testmottagare:
            sedda.update({nyckel(p): idag.isoformat() for p in nya + baslinje})
            spara_sedda(pid, sedda, idag)
            if fran_direkt:
                for p in fran_direkt:
                    direkt["bedomda"].pop(nyckel(p), None)
                spara_direkt(pid, direkt)
            spara_logg(pid, idag, {
                "profil": pid, "tid": rap["tid"], "troskel": u["troskel"], "modell": u["modell"],
                "poster": [{k: p.get(k) for k in ("kalla", "titel", "lank", "publicerad", "text")} for p in nya],
                "bedomda": res["bedomda"],
                **({"sammanfattning": sammanfattning} if sammanfattning else {}),
                **({"panel": rap["panel"]} if rap.get("panel") else {}),
            })
    rap["fel"] += [f"leverans till {d['till']} misslyckades: {d['notis']}"
                   for d in rap["leveranser"] if not d["ok"]]
    return rap


# ---- Direktnotis (timvis) -----------------------------------------------------------------

def kor_direkt(profil: dict, idag: date, *,
               hamta: Callable[[str], tuple[int, str]] = hamta_http,
               anropa: Callable[..., tuple[str, str]] = anropa_gateway,
               mejla: Callable[..., tuple[bool, str]] | None = None,
               teams: Callable[[str, dict], tuple[bool, str]] = skicka_teams,
               cache: dict | None = None, torr: bool = False) -> dict | None:
    """Den timvisa körningen för profiler med direktnotis. Bedömer bara det som är NYTT sedan
    förra timmen, skickar direkt det som når profilens `direkt_troskel`, och sparar alla
    bedömningar så att morgonens körning återanvänder dem.

    Rör INTE "sedda" eller dagloggen: morgonens utskick ska se ut som vanligt (det brådskande
    kommer med igen, märkt ⚡). None = profilen har ingen direktnotis."""
    if not profil.get("direkt_troskel") or not profil.get("aktiv"):
        return None
    from . import mail  # sen import, som i kor_profil
    mejla = mejla or (lambda till, amne, text, html=None: mail.skicka(till, amne, text, html=html))
    cache = {} if cache is None else cache
    pid = profil["id"]
    rap: dict = {"profil": pid, "tid": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "nya": 0, "bedomda": 0, "bradskande": [], "leveranser": [], "fel": []}
    alla, sidor = [], {}
    for k in profil["kallor"]:
        res = hamta_kalla(k, idag, hamta, cache)
        # Inkorgen (nyhetsbrev) ger avsändaren som källa — "SKR:s nyhetsbrev", inte "E-post".
        alla.extend({**{x: v for x, v in p.items() if x != "kalla_namn"}, "kalla": p.get("kalla_namn") or k["namn"],
                     **({"sida": True} if res.get("sida") else {})}
                    for p in res.get("poster", []))
        if res.get("sida"):
            sidor[k["namn"]] = res["alla"]
    sedda, d = las_sedda(pid), las_direkt(pid)
    # En sida som aldrig lästs är en baslinje i morgonkörningen — inget av den är "nytt".
    oseedda_sidor = {nyckel(p) for lankar in sidor.values()
                     if not any(nyckel(x) in sedda for x in lankar) for p in lankar}
    nya = [p for p in unika(alla) if nyckel(p) not in sedda and p.get("titel") not in sedda
           and nyckel(p) not in d["bedomda"] and nyckel(p) not in oseedda_sidor]
    rap["nya"] = len(nya)
    if not nya:
        return rap
    berikade = 0
    for i, p in enumerate(nya):
        if p.get("sida") and berikade < MAX_BERIKA:
            nya[i] = berika_sidpost(p, hamta, idag)
            berikade += 1
    res = poangsatt(profil, nya, idag, anropa, exempel_text(las_aterkoppling(pid)))
    rap["bedomda"] = len(res["bedomda"])
    if res["tomma"]:
        # En sats gick inte att läsa: spara inget — morgonens körning bedömer allt igen och larmar.
        rap["fel"].append(f"{res['tomma']} av {res['satser']} satser gick inte att läsa — morgonen tar dem")
        return rap
    nu = datetime.now(timezone.utc).isoformat(timespec="seconds")
    traffade = set()
    for o in res["bedomda"]:
        p = _matcha(o, nya)
        if p:
            d["bedomda"][nyckel(p)] = {"tid": nu, "o": o}
            traffade.add(nyckel(p))
    for p in nya:                                   # modellen tog inte med den = inte relevant
        if nyckel(p) not in traffade:
            d["bedomda"][nyckel(p)] = {"tid": nu, "o": None}
    bradskande = []
    for o in res["bedomda"]:
        p = _matcha(o, nya)
        if p and o["relevans"] >= profil["direkt_troskel"] and nyckel(p) not in d["skickade"]:
            bradskande.append((nyckel(p), o))
    rap["bradskande"] = [o for _, o in bradskande]
    if bradskande and not torr:
        traffar = [o for _, o in bradskande]
        brev = formatera(profil, traffar, len(res["bedomda"]), idag, direkt=True)
        for till in [m for m in profil["mottagare"] if far_niva(profil, m, "signaler")]:
            ok, notis = mejla(till, brev["amne"], brev["text"], html=brev["html"])
            rap["leveranser"].append({"till": till, "ok": ok, "notis": notis})
        webhook = teams_adress(profil)
        if webhook:
            ok, notis = teams(webhook, teams_kort(profil, traffar, idag,
                                                  rubrik=f"⚡ Brådskande i {profil['namn']}"))
            rap["leveranser"].append({"till": "Teams", "ok": ok, "notis": notis})
        if any(x["ok"] for x in rap["leveranser"]):
            d["skickade"].update({k: nu for k, _ in bradskande})
    if not torr:
        spara_direkt(pid, d)
    rap["fel"] += [f"leverans till {x['till']} misslyckades: {x['notis']}" for x in rap["leveranser"] if not x["ok"]]
    return rap
