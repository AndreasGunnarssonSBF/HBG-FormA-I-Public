"""Bygg ett n8n-flöde ur en beskrivning i vanlig svenska.

Motsvarigheten till app-bygget, fast för automation: användaren beskriver vad som ska
hända, en modell skriver flödes-JSON, och flödet importeras till n8n — ALLTID
AVAKTIVERAT. En människa läser igenom och slår på.

⚠️ VARFÖR AVAKTIVERAT ÄR EN HÅRD REGEL, INTE EN INSTÄLLNING.
n8n är den enda delen av plattformen som både når internet OCH kan skicka e-post, och
den håller autentiseringsuppgifter till flödena. En AI-genererad app hamnar i en
sandlåda utan utgående nätverk; ett AI-genererat flöde gör inte det. Konsekvens-
bedömningen pekar ut n8n på just den punkten (risk 10, 2026-09-11). Därför är
granskningen före aktivering inte en formalitet utan skyddet självt.

Vad som stoppas här, före import:
  * nodtyper utanför allowlisten (ingen exec, ingen SSH, ingen godtycklig kod-nod
    som når nätet),
  * inbäddade autentiseringsuppgifter,
  * e-post på annan väg än plattformens (policy /notify/mejl), som redan låser
    mottagardomänen,
  * `active: true` — sätts alltid om till false.

Nyckeln till n8n:s API läses ur N8N_API_KEY. Den skapas EN gång i n8n:s eget
gränssnitt (Inställningar → n8n API) och läggs i serverns .env. Saknas den går allt
utom importen att göra: flödet byggs, valideras och kan laddas ner som fil.
"""
from __future__ import annotations

import json
import logging
import os
import re

import httpx

from . import adresser
from . import classification, n8nnycklar
from .config import settings
from .gateway import guardrails_for, resonemang_for
from .llm_user import pseudonym

log = logging.getLogger(__name__)

N8N_BASE = os.environ.get("N8N_BASE_URL", "http://n8n:5678").rstrip("/")
NAMN_PREFIX = "FormA(I) – "
# Hur länge vi väntar på att modellen skriver ett helt flöde.
#
# UPPMÄTT 2026-09-16 på samma beskrivning, båda gav giltiga flöden:
#   formai-frontier (moln, öppet material):  27 s
#   formai-coder    (lokal, allt annat):    183 s
# Plattformens vanliga 60 s räckte inte ens till hälften, och 240 s var för snävt när
# GPU:n har annat att göra. Den lokala modellen är inte långsam av fel — den skriver
# 5 000 tokens JSON på ett grafikkort som också bygger appar.
BYGG_TIMEOUT = float(os.environ.get("FLODESBYGGE_TIMEOUT", "600"))

# Nodtyper ett genererat flöde får använda. Medvetet kort: varje post är något vi kan
# förklara för en dataskyddssamordnare. Saknas något som visar sig behövas läggs det
# till här, efter ett beslut — inte av modellen i förbifarten.
TILLATNA_NODER: frozenset[str] = frozenset({
    "n8n-nodes-base.scheduleTrigger",
    "n8n-nodes-base.manualTrigger",
    "n8n-nodes-base.code",
    "n8n-nodes-base.httpRequest",
    "n8n-nodes-base.if",
    "n8n-nodes-base.switch",
    "n8n-nodes-base.set",
    "n8n-nodes-base.limit",
    "n8n-nodes-base.splitInBatches",
    "n8n-nodes-base.merge",
    "n8n-nodes-base.noOp",
    "n8n-nodes-base.rssFeedRead",
    "n8n-nodes-base.html",
    "n8n-nodes-base.dateTime",
})

# Utgående e-post: bara plattformens egen väg. Den låser mottagardomänen till
# kommun.example och journalför utfallet (policy/app/mail.py). En emailSend-nod med
# egna SMTP-uppgifter skulle gå förbi båda.
MEJL_URL = "policy:8000/notify/mejl"
FORBJUDNA_MEJLNODER = ("emailSend", "sendGrid", "mailgun", "gmail", "microsoftOutlook")

SYSTEM = adresser.fyll(f"""Du skriver flöden för n8n åt [[ORG_GENITIV]] plattform FormA(I).

Svara ENBART med ett JSON-objekt som är ett n8n-arbetsflöde. Ingen text före eller efter,
ingen markdown-inramning.

Formen:
{{"name": "...", "nodes": [...], "connections": {{...}}, "settings": {{"executionOrder": "v1"}}}}

Varje nod: {{"id": "n1", "name": "Svensk beskrivande text", "type": "...", "typeVersion": 1,
"position": [x, y], "parameters": {{...}}}}

TILLÅTNA NODTYPER (inga andra):
{chr(10).join('  ' + n for n in sorted(TILLATNA_NODER))}

HÅRDA REGLER:
1. Sätt aldrig "active": true. Flödet granskas av en människa innan det slås på.
2. Skriv aldrig in lösenord, API-nycklar eller "credentials" i flödet. Behövs en nyckel
   hänvisar du till en miljövariabel med uttrycket {{{{ $env.NAMN }}}}.
3. Ska flödet skicka e-post görs det med en httpRequest-nod mot
   http://{MEJL_URL} med headern X-Notify-Token: {{{{ $env.FORMAI_NOTIFY_KEY }}}} och
   kroppen {{"till": "...@[[MEJLDOMAN]]", "amne": "...", "text": "...", "kalla": "..."}}.
   Använd ALDRIG en e-postnod med egna SMTP-uppgifter.
4. Ska flödet fråga en språkmodell görs det med en httpRequest-nod mot
   http://litellm:4000/v1/chat/completions med headern
   Authorization: Bearer {{{{ $env.FORMAI_GATEWAY_KEY }}}}. Modellen "formai-cloud" är en
   RESONERANDE modell: dela upp stora underlag i satser om ~25 poster, sätt
   "reasoning_effort": "low" och "max_tokens": 6000, och skicka ingen temperature.
   Innehåller materialet personuppgifter ska du i stället använda "formai-coder", som körs
   lokalt på organisationens server.
5. Hämtar flödet något externt: ta med publiceringsdatum där det finns, och skriv i
   prompten vilket datum det är i dag — en modell vet inte vad klockan är.
6. Ett flöde som kör på schema och skickar ut något måste minnas vad det redan skickat.
   Använd $getWorkflowStaticData('global') och spara bara länkar/id, aldrig persondata.
7. Skriv nodnamn och kommentarer på svenska.

Sätt "name" till en kort beskrivande rubrik utan prefix — plattformen lägger till sitt eget.
""")


class Flodesfel(Exception):
    """Byggt flöde som inte får importeras. Meddelandet går till användaren."""


# ---------------------------------------------------------------------------
# 1. Generera
# ---------------------------------------------------------------------------

def _valj_modell(prompt: str) -> str:
    """Samma grind som allt annat: klassningen avgör vilken modell som får se texten."""
    klass = classification.auto_classify(prompt)
    beslut = classification.decide_model(getattr(klass, "klass", None) or klass)
    return beslut.default_model


def generera(prompt: str, av: str | None = None) -> dict:
    """Beskrivning → flödes-JSON. Kastar Flodesfel om modellen inte ger läsbar JSON."""
    modell = _valj_modell(prompt)
    payload = {
        "model": modell,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 8000,
        "user": pseudonym(av),
    }
    # Resonerande molnmodell: håll tänkandet kort så svaret får plats (se
    # reference_gpt55_tomt_svar — ett tomt svar såg ut som "hittade inget").
    if modell == "formai-cloud":
        payload["reasoning_effort"] = "low"
    elif resonemang_for(modell):
        # Lokal modell: med resonemang 159 s och ogiltig JSON, utan 38 s och giltigt flöde
        # (mätt 2026-11-29). Resonemanget åt upp utrymmet som JSON:en behövde.
        payload["reasoning_effort"] = resonemang_for(modell)
    gr = guardrails_for(modell)
    if gr:
        payload["guardrails"] = gr

    # Egen, generös timeout. `settings.request_timeout` (60 s) är satt för korta svar;
    # ett helt n8n-flöde är hundratals rader JSON och tar längre tid än så — uppmätt
    # 2026-09-16 genom att första skarpa provet föll på ReadTimeout mitt i genereringen.
    r = httpx.post(
        f"{settings.gateway_base_url}/chat/completions",
        headers={"Authorization": f"Bearer {settings.gateway_api_key}"},
        json=payload,
        timeout=BYGG_TIMEOUT,
    )
    r.raise_for_status()
    data = r.json()
    val = (data.get("choices") or [{}])[0]
    svar = (val.get("message") or {}).get("content") or ""
    if not svar.strip():
        raise Flodesfel(
            "Modellen svarade tomt. Det betyder inte att flödet är omöjligt — "
            "korta ner beskrivningen och försök igen."
        )
    return _plocka_json(svar)


def _plocka_json(svar: str) -> dict:
    """Modellen ombeds svara med ren JSON, men kan lägga text omkring."""
    text = svar.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, slut = text.find("{"), text.rfind("}")
    if start >= 0 and slut > start:
        try:
            return json.loads(text[start:slut + 1])
        except json.JSONDecodeError:
            pass
    raise Flodesfel("Modellen svarade inte med läsbar JSON. Försök igen.")


# ---------------------------------------------------------------------------
# 2. Validera — det här är skyddet, inte prompten
# ---------------------------------------------------------------------------

def _alla_strangar(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _alla_strangar(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _alla_strangar(v)]
    return []


def _har_nyckel(obj, namn: str) -> bool:
    if isinstance(obj, dict):
        return namn in obj or any(_har_nyckel(v, namn) for v in obj.values())
    if isinstance(obj, list):
        return any(_har_nyckel(v, namn) for v in obj)
    return False


def validera(flode: dict) -> list[str]:
    """Returnerar en lista fel. Tom lista = flödet får importeras (avaktiverat)."""
    fel: list[str] = []
    if not isinstance(flode, dict):
        return ["Flödet är inte ett JSON-objekt."]

    noder = flode.get("nodes")
    if not isinstance(noder, list) or not noder:
        return ["Flödet saknar noder."]

    for nod in noder:
        if not isinstance(nod, dict):
            fel.append("En nod är inte ett objekt.")
            continue
        typ = nod.get("type") or ""
        namn = nod.get("name") or typ
        if typ not in TILLATNA_NODER:
            fel.append(f"Noden '{namn}' använder typen {typ}, som inte är tillåten.")
        if any(f.lower() in typ.lower() for f in FORBJUDNA_MEJLNODER):
            fel.append(f"Noden '{namn}' skickar e-post utanför plattformens mejlväg.")

    if _har_nyckel(flode, "credentials"):
        fel.append("Flödet innehåller inbäddade autentiseringsuppgifter.")

    strangar = _alla_strangar(flode)

    # Hittade hemligheter: långa nycklar som råkat följa med i klartext.
    for s in strangar:
        if re.search(r"\b(sk-[A-Za-z0-9]{16,}|xox[baprs]-[A-Za-z0-9-]{10,})", s):
            fel.append("Flödet innehåller vad som ser ut som en API-nyckel i klartext.")
            break

    # E-post: bara plattformens väg, och bara till organisationen.
    mejlanrop = [s for s in strangar if "/notify/mejl" in s]
    for s in strangar:
        if "notify/mejl" in s and MEJL_URL not in s and "policy:8000" not in s:
            fel.append("E-postanropet går inte till plattformens mejlväg.")
            break
    if mejlanrop:
        mottagare = {a.lower() for s in strangar
                    for a in re.findall(r'"till"\s*:\s*"([^"]+)"', s)}
        for a in mottagare:
            if not adresser.ar_org_mejl(a) and "{{" not in a:
                fel.append(f"Mottagaren {a} ligger utanför {', '.join(adresser.MEJLDOMANER)}.")

    return fel


def sanera(flode: dict, av: str | None = None) -> dict:
    """Det som ska vara sant oavsett vad modellen skrev."""
    ut = dict(flode)
    ut["active"] = False                      # hård regel, aldrig förhandlingsbar
    namn = str(ut.get("name") or "Namnlöst flöde").strip()
    if not namn.startswith(NAMN_PREFIX):
        ut["name"] = NAMN_PREFIX + namn
    ut.setdefault("settings", {"executionOrder": "v1"})
    # Spårbarhet: vem bad om det, och att det är maskinskrivet.
    ut["settings"] = dict(ut["settings"])
    ut["settings"]["saveManualExecutions"] = True
    for nyckel in ("id", "versionId", "tags", "pinData", "staticData", "meta"):
        ut.pop(nyckel, None)
    return ut


# ---------------------------------------------------------------------------
# 3. Importera till n8n
# ---------------------------------------------------------------------------

def api_nyckel(av: str | None = None) -> str | None:
    """Nyckeln som ska användas för ETT bygge.

    Personlig nyckel först, plattformens som reserv. Skälet är inte behörighet utan
    ÄGARSKAP: n8n lägger ett API-skapat flöde i det projekt som nyckelns ägare har.
    Med en gemensam nyckel hamnade allas flöden i samma persons vy — byggaren såg inte
    sitt eget flöde och kunde inte aktivera det (upptäckt 2026-09-16). Se n8nnycklar.py.
    """
    egen = n8nnycklar.hamta(av)
    if egen:
        return egen
    return (os.environ.get("N8N_API_KEY") or "").strip() or None


def importera(flode: dict, av: str | None = None) -> dict:
    """Skapar flödet i n8n, avaktiverat. Använder byggarens egen nyckel om den finns."""
    nyckel = api_nyckel(av)
    if not nyckel:
        raise Flodesfel(
            "Det finns ingen n8n-nyckel att importera med. Lägg in din egen under "
            "Admin → Flödesbeställningar, eller be om att plattformens N8N_API_KEY sätts "
            "i .env. Till dess kan du ladda ner flödet och importera det för hand."
        )
    kropp = {k: flode[k] for k in ("name", "nodes", "connections", "settings") if k in flode}
    try:
        r = httpx.post(
            f"{N8N_BASE}/api/v1/workflows",
            headers={"X-N8N-API-KEY": nyckel, "Content-Type": "application/json"},
            json=kropp,
            timeout=30.0,
        )
    except httpx.HTTPError as e:
        # n8n är avstängt sedan 2026-11-21 (compose-profilen "n8n"). Flödet går fortfarande
        # att bygga och ladda ner; bara importen kräver att n8n körs.
        raise Flodesfel(
            "n8n är avstängt i FormA(I) just nu, så flödet kunde inte läggas in där. "
            "Ladda ner flödet och importera det för hand, eller be en admin starta n8n."
        ) from e
    if r.status_code >= 400:
        raise Flodesfel(f"n8n avvisade flödet ({r.status_code}): {r.text[:300]}")
    svar = r.json()
    log.info("flodesbygge: importerade %s (%s), aktivt=%s",
             svar.get("name"), svar.get("id"), svar.get("active"))
    return svar


def bygg(prompt: str, av: str | None = None, importera_direkt: bool = True) -> dict:
    """Hela vägen: beskrivning → flöde → validering → (import). Aldrig aktiverat."""
    rått = generera(prompt, av)
    flode = sanera(rått, av)
    fel = validera(flode)
    if fel:
        return {"ok": False, "fel": fel, "flode": flode}
    resultat = {"ok": True, "fel": [], "flode": flode, "importerat": False,
                # Säger gränssnittet VEMS n8n flödet hamnade i, så "det ligger i n8n"
                # inte blir osant för den som byggde med plattformens nyckel.
                "egen_nyckel": bool(n8nnycklar.hamta(av))}
    if importera_direkt and api_nyckel(av):
        svar = importera(flode, av)
        resultat["importerat"] = True
        resultat["n8n_id"] = svar.get("id")
        resultat["n8n_namn"] = svar.get("name")
    return resultat
