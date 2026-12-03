from __future__ import annotations

import copy
import json
import os
import re
import threading
from dataclasses import dataclass
from enum import Enum

import yaml

from . import project_md
from .config import settings


class DataClass(str, Enum):
    """Dataklasser i stigande känslighet."""
    OPEN = "öppen"
    INTERNAL = "intern"
    PERSONAL = "personuppgift"
    SENSITIVE = "känslig"


# Känslighetsordning (mest känslig först) — används vid tvetydig text.
SEVERITY_DESC: list[DataClass] = [
    DataClass.SENSITIVE,
    DataClass.PERSONAL,
    DataClass.INTERNAL,
    DataClass.OPEN,
]

# Nyckelord som mappar fri text -> dataklass (åäö + ascii-varianter).
_KEYWORDS: dict[DataClass, tuple[str, ...]] = {
    DataClass.SENSITIVE: ("känslig", "kanslig"),
    DataClass.PERSONAL: ("personuppgift",),  # täcker även "personuppgifter"
    DataClass.INTERNAL: ("intern",),
    DataClass.OPEN: ("öppen", "oppen"),
}

# Inbyggda default-regler (används om config/klassning.yaml saknas).
_DEFAULT_POLICY: dict = {
    "standard_klass": "intern",
    "standard_modell": "formai-coder",
    "klasser": {
        # Pilotbeslut 2026-09-30: öppet → GPT-5.5 (formai-cloud). Speglar klassning.yaml.
        "öppen": {"standard_modell": "formai-cloud",
                  "tillåtna_modeller": ["formai-coder", "formai-cloud", "formai-frontier", "formai-image"]},
        # Beslut 2026-08-31: 'intern' ska behandlas av EU-resident modell. Ingen molnmodell
        # i gatewayen är EU-resident i dag (formai-cloud = OpenAI/USA trots namnet), därför
        # endast den lokala. Speglar config/klassning.yaml — håll dem i synk.
        "intern": {"standard_modell": "formai-coder",
                   "tillåtna_modeller": ["formai-coder"]},
        "personuppgift": {"standard_modell": "formai-coder",
                          "tillåtna_modeller": ["formai-coder"]},
        "känslig": {"standard_modell": "formai-coder",
                    "tillåtna_modeller": ["formai-coder"]},
    },
    # Purview-etiketter: avstängda tills organisationen infört dem (se etikettklass nedan).
    "etiketter": {"aktiv": False, "tenant": None, "okand_etikett_klass": None, "koppling": []},
}


@dataclass
class ModelDecision:
    klass: DataClass | None          # None = klassning saknas/ej entydig
    allowed_models: list[str]
    default_model: str
    reason: str


# Effektiv policy = _DEFAULT_POLICY <- config/klassning.yaml (versionshanterad baseline)
#                                    <- _klassning.yaml (DS-Admin-redigerbart override).
# Override ligger i den SKRIVBARA projekt-volymen (baseline-mappen är read-only).
_POLICY_CACHE: dict = {"key": None, "data": None}


def _baseline_path() -> str:
    return os.path.join(settings.config_dir, "klassning.yaml")


def _override_path() -> str:
    return settings.classification_override_path or os.path.join(settings.projects_dir, "_klassning.yaml")


def _read_yaml(path: str) -> dict | None:
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
            return data if isinstance(data, dict) else None
        except Exception:  # noqa: BLE001
            return None
    return None


def _deep_merge(base: dict, over: dict | None) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)   # listor (t.ex. signalord) ERSÄTTS, slås ej ihop
    return out


def load_policy() -> dict:
    """Effektiv policy (baseline + override). Cachas på filernas mtime så DS-Admins
    ändringar slår igenom utan omstart; trasigt override faller tillbaka på baseline."""
    bp, op = _baseline_path(), _override_path()
    key = (
        os.path.getmtime(bp) if os.path.exists(bp) else 0,
        os.path.getmtime(op) if os.path.exists(op) else 0,
    )
    if _POLICY_CACHE["data"] is not None and _POLICY_CACHE["key"] == key:
        return _POLICY_CACHE["data"]
    merged = _deep_merge(_DEFAULT_POLICY, _read_yaml(bp) or {})
    merged = _deep_merge(merged, _read_yaml(op) or {})
    if not merged.get("klasser"):
        merged = copy.deepcopy(_DEFAULT_POLICY)
    _POLICY_CACHE["key"] = key
    _POLICY_CACHE["data"] = merged
    return merged


def _coerce_class(value: str | DataClass | None) -> DataClass | None:
    if value is None:
        return None
    if isinstance(value, DataClass):
        return value
    val = str(value).strip().lower()
    for cls in SEVERITY_DESC:
        if any(kw in val for kw in _KEYWORDS[cls]):
            return cls
    return None


def extract_classification(content: str) -> DataClass | None:
    """Plocka ut dataklassen ur 'Datahantering' i en project.md.

    Letar specifikt efter en 'Dataklass: <värde>'-rad så att brödtext som
    'inga personuppgifter' inte felaktigt klassas. Returnerar None om raden
    saknas eller fortfarande är en platshållare (innehåller '/')."""
    secs = {k.strip().lower(): v for k, v in project_md._sections(content).items()}
    body = secs.get("datahantering")
    if not body:
        return None
    m = re.search(r"(?im)dataklass\s*[:：]\s*([^\n<]+)", body)
    if not m:
        return None
    val = m.group(1).strip()
    if "/" in val:  # kvarvarande menyplatshållare, ej ifylld
        return None
    return _coerce_class(val)


def decide_model(klass: str | DataClass | None) -> ModelDecision:
    """Avgör tillåtna modeller utifrån PROJEKTETS klassning (F-12)."""
    policy = load_policy()
    default_model = policy.get("standard_modell", "formai-coder")
    resolved = _coerce_class(klass)

    if resolved is None:
        # Okänd klassning -> mest återhållsamt: endast default-modellen.
        return ModelDecision(
            klass=None,
            allowed_models=[default_model],
            default_model=default_model,
            reason="Ingen entydig dataklass angiven — endast lokal modell tillåts tills klassning satts.",
        )

    rules = policy.get("klasser", {}).get(resolved.value, {})
    allowed = list(rules.get("tillåtna_modeller", [default_model]))
    # A1: per-klass förvald modell (faller tillbaka på global standard_modell). SÄKERHET:
    # defaulten MÅSTE vara tillåten för klassen — en felkonfigurerad per-klass-default får
    # ALDRIG peka på en bredare (t.ex. moln) modell än klassen tillåter. Då väljs i stället
    # den säkraste tillåtna (global standard_modell om tillåten, annars första i listan).
    class_default = rules.get("standard_modell") or default_model
    if class_default not in allowed:
        class_default = default_model if default_model in allowed else (allowed[0] if allowed else default_model)
    if class_default not in allowed:
        allowed.insert(0, class_default)
    return ModelDecision(
        klass=resolved,
        allowed_models=allowed,
        default_model=class_default,
        reason=f"Klassning '{resolved.value}' → förvald '{class_default}', {len(allowed)} tillåtna modeller.",
    )


def is_model_allowed(klass: str | DataClass | None, model_name: str) -> bool:
    return model_name in decide_model(klass).allowed_models


# --- Auto-klassning (F-11): signal-detektion + asymmetrisk grind --------------
# Se Kravspec_Byggare.md 3.2.1. AI:n/anroparen ger en app-beskrivning; vi föreslår
# dataklass och flaggar de fall en människa bör titta på. Användaren klassar aldrig
# manuellt.

# Ord som indikerar personuppgifter i en app-beskrivning.
_PERSONAL_SIGNALS: tuple[str, ...] = (
    "personnummer", "personuppgift", "namn", "adress", "e-post", "epost", "mejl",
    "telefon", "födelsedatum", "fodelsedatum", "födelsenummer", "fodelsenummer",
    "födelseort", "fodelseort", "medborgare", "elev", "medlem", "anställd", "anstalld",
    "kund", "kontaktuppgift", "personal", "samordningsnum", "folkbokför", "folkbokfor",
    "passnum", "körkortsnum", "korkortsnum", "id-handling", "legitimationshandling",
    "registreringsnum", "regnummer", "kontonum", "bankkonto", "clearingnum", "löneuppgift",
    "loneuppgift", "lönespec", "lonespec", "användaruppgift", "anvandaruppgift",
    "användarkonto", "anvandarkonto", "inloggningsuppgift", "personakt", "underskrift",
    "namnteckning", "mobilnum", "kontaktperson", "anhörig", "anhorig", "närstående",
    "narstaende", "brukare", "hyresgäst", "hyresgast", "sakägare", "sakagare",
    "fastighetsägare", "fastighetsagare", "granne", "grannar", "frånvaroanmäl",
    "franvaroanmal", "frånvarorapport", "franvarorapport", "frånvarolist", "franvarolist",
)
# Ord som indikerar KÄNSLIGA personuppgifter (GDPR art. 9).
_SENSITIVE_SIGNALS: tuple[str, ...] = (
    "hälsa", "halsa", "sjuk", "diagnos", "patient", "journal", "vård", "vard", "etnisk",
    "religion", "facklig", "sexuell", "läggning", "laggning", "biometri", "brott",
    "straff", "funktionsnedsättning", "funktionsnedsattning", "etnicitet", "rasursprung",
    "politisk åsikt", "politiska åsikter", "politisk tillhörighet", "partitillhörighet",
    "partitillhorighet", "partisympati", "religiös tillhörighet", "religiösa tillhörighet",
    "religiös övertygelse", "religiösa övertygelse", "religios tillhorighet",
    "trosuppfattning", "livsåskådning", "livsaskadning", "filosofisk övertygelse",
    "fackförening", "fackforening", "fackmedlem", "genetiska uppgifter",
    "genetisk information", "gentest", "dna-test", "arvsanlag", "fingeravtryck",
    "ansiktsigenkänning", "ansiktsigenkanning", "läkemedel", "lakemedel", "medicinering",
    "psykisk", "psykiatri", "skolpsykolog", "psykologkontakt", "skolkurator",
    "kuratorskontakt", "missbruk", "graviditet", "gravid", "allergi", "rehabilitering",
    "handikappersättning", "socialtjänst", "socialtjanst", "ekonomiskt bistånd",
    "ekonomiska bistånd", "ekonomiskt bistand", "försörjningsstöd", "forsorjningsstod",
    "orosanmäl", "orosanmal", "hvb", "familjehem", "skyddsboende", "hemtjänst",
    "hemtjanst", "skyddad identitet", "skyddade identitet", "skyddade personuppgifter",
    "sekretessmarker", "belastningsregist", "lagöverträd", "lagovertrad", "våld",
)
# Ord som indikerar att appen SAMLAR IN data (då kan personuppgifter uppstå i drift).
_COLLECTION_SIGNALS: tuple[str, ...] = (
    "formulär", "formular", "samla in", "samlar in", "registrera", "anmäl", "anmal",
    "ansök", "ansok", "enkät", "enkat", "boka", "ladda upp", "skicka in", "fyll i",
    "inlämning", "inlamning", "spara", "registrering", "lämna in", "lamna in", "mata in",
    "skriv in", "uppladdning",
)


# Signalorden matchas som SUBSTRÄNGAR — nödvändigt för svenska böjningar och
# sammansättningar ("elever", "efternamn", "vårdnadshavare", "gymnasieelev"). Priset är
# att ett signalord fastnar inuti ord som betyder något helt annat. Uppmätt 2026-09-09:
# 11 falska positiva bland 25 träffande förvaltningsord — och de värsta fällde till
# KÄNSLIG (art. 9), det hårdaste låset: "handläggningstid" innehåller "läggning".
#
# Därför maskas kända falska vänner ur texten innan signalen söks. Listan tar bara bort
# fel — ett ord som inte står här matchar precis som förut, så en glömd sammansättning
# gör klassningen strängare, aldrig slappare.
_FALSKA_VANNER: dict[str, tuple[str, ...]] = {
    # "läggning" = sexuell läggning. Kommunens vanligaste ord innehåller det.
    "läggning": ("handläggning", "handläggare", "handlägg", "anläggning", "planläggning",
                 "uppläggning", "omläggning", "beläggning", "utläggning", "tilläggning",
                 "föreläggande", "läggningsarbete"),
    "laggning": ("handlaggning", "handlaggare", "handlagg", "anlaggning", "planlaggning",
                 "upplaggning", "omlaggning", "belaggning", "utlaggning"),
    # "brott" = brottslighet. Inte avbrott i en tidsserie.
    # Ett brott i en ledning, en sten eller på en rad är inget brott (ordlistan 2026-11-11).
    "brott": ("avbrott", "genombrott", "brottstycke", "brottsjö", "uppbrott", "utbrott",
              "stenbrott", "kabelbrott", "rörbrott", "ledningsbrott", "dammbrott", "radbrott",
              "sidbrott", "brottning", "brottar", "brottas", "brottkärr", "brottby",
              "brottgräns", "brottmekanik", "brottseghet"),
    # "elev" fastnar mitt i "relevant" — ett av de vanligaste orden i en kravtext.
    # "elevation" är en designterm (skugga och djup), och ord på -e möter "leverans":
    # tjänsteLEVerantör.
    "elev": ("relevant", "irrelevant", "elevator", "relevans", "elevation", "elevat",
             "eleverans", "eleverant", "eleverer", "televi", "televerk", "belevad",
             "belevenhet", "mendelevium", "spelevink", "seven-eleven"),
    # "e-post" som KANAL är inte "e-post" som UPPGIFT. Uppmätt 2026-09-10: en app som
    # skulle skicka "notisutskick via e-post (SMTP)" om konferenser klassades som
    # personuppgift och tvingades till lokal modell. Att skicka något *via* e-post säger
    # ingenting om vilka uppgifter appen hanterar.
    #
    # ⚠️ Bara fraser där e-post entydigt är ett transportsätt maskas. "med e-post" står
    # med FLIT inte här — "en lista med e-post" är data, inte kanal. Och maskningen tar
    # bara bort just frasen: "spara e-postadresser" innehåller ingen av dem, så det
    # matchar precis som förut (dessutom via "adress").
    # ⚠️ BÖJNINGSFÄLLAN. Listan nedan hade bara grundformerna ("mejla ", "skicka mejl").
    # Uppmätt 2026-09-16: "systemet mejlar mig en sammanfattning" klassades som
    # PERSONUPPGIFT — verbet var böjt, frasen matchade inte, och ordet "mejl" slog
    # igenom. Följden blev att i stort sett varje flödesbeskrivning ("mejlar mig när…")
    # tvingades till den lokala modellen. Samma fälla som signalorden i automation.py
    # gick i, och av samma skäl: svenska verb slutar inte där ordlistan tror.
    #
    # Formerna -r, -de, -s och -t täcker presens, preteritum, passiv och supinum.
    # Att MEJLA något är alltid ett transportsätt; e-post som UPPGIFT heter
    # "mejladress", "e-postadress" eller "lista med mejl" och matchar ingen av
    # fraserna här — de fortsätter klassas som personuppgift precis som förut.
    "e-post": ("via e-post", "per e-post", "över e-post", "e-postutskick", "e-postnotis",
               "e-postavisering", "e-postpåminnelse", "skicka e-post", "skickar e-post",
               "skickas e-post", "e-posta ", "e-postar ", "e-postade ", "e-postas "),
    "epost": ("via epost", "per epost", "över epost", "epostutskick", "epostnotis",
              "skicka epost", "skickar epost", "eposta ", "epostar ",
              "aktiepost", "förtroendepost", "ordförandepost", "styrelsepost", "linjepost"),
    "mejl": ("via mejl", "per mejl", "över mejl", "mejlutskick", "mejlnotis",
             "skicka mejl", "skickar mejl", "skickas mejl", "mejla ", "mejlar ",
             "mejlade ", "mejlas ", "mejlat "),
    # "hälsa" = hälsotillstånd (GDPR art. 9). Men svenskan använder samma ord för att
    # HÄLSA på någon. Uppmätt 2026-09-10: "En app som hälsar användaren välkommen"
    # klassades som KÄNSLIG — det hårdaste låset — på grund av ordet "hälsar". En
    # välkomsthälsning är inte en journal.
    "hälsa": ("hälsar", "hälsning", "hälsningar", "hälsningsfras", "välkomsthälsning",
              "hälsa välkommen", "hälsas välkommen", "hälsa på"),
    "halsa": ("halsar", "halsning", "halsningar", "valkomsthalsning", "halsa valkommen", "halsad"),
    "personal": ("personalisera", "personalisering", "personaliserad", "personalise", "personalism"),
    "boka": ("bokashi", "bokary"),
    # "kund" uppstår i varje svensk fog där ett ord på -k möter under-: matematiK+UNDervisning,
    # sjuK+UNDersökning, boK+UNDerlag. Upptäckt när Matematikverkstaden klassades som
    # personuppgift trots att översikten sa "utan insamling av persondata".
    # Ordleden nedan täcker fogen i stället för varje enskilt sammansatt ord. Äkta kundord
    # påverkas inte: "kundundersökning" innehåller inte "kundersökning", så "kund" hittas ändå.
    # 2026-11-11 (en pilotanvändare): en designfil flaggades på "sekundärfärg" — se-KUND-är. Sekunder
    # och begrepp om kunder i allmänhet (kundnytta, kundresa) är inga uppgifter om någon.
    # Kundregister, kundnummer, kundlista, kunder och kunden träffar som förut. Verbet
    # "kunde" står i _FALSKA_VANNER_MONSTER, eftersom "kunden" inte får maskas.
    "kund": ("kundervisning", "kundervis", "kundersökning", "kundersokning",
             "kunderlag", "kunderhåll", "kunderhall", "kundgrävning",
             "sekund", "urkund", "kundalini", "kundera", "misskund", "kundnytta", "kundresa", "kundbehov",
             "kundnöjd", "kundnojd", "kundupplevels", "kundvagn", "kundanpass", "kundorienter",
             "kundinriktad", "kundnära", "kundnara", "kundfokus", "kundsegment"),
    # Föremål, platser och yrken, inte uppgifter om den det gäller (ordlistan 2026-11-11).
    "namn": ("filnamn", "kolumnnamn", "fältnamn", "faltnamn", "domännamn", "domannamn",
             "artikelnamn", "kategorinamn", "gatunamn", "kvartersnamn", "företagsnamn",
             "foretagsnamn", "bolagsnamn", "firmanamn", "märkesnamn", "markesnamn", "kodnamn",
             "arbetsnamn", "appnamn", "artnamn", "låtnamn", "klassnamn", "färgnamn", "fargnamn",
             "tokennamn", "variabelnamn", "mappnamn", "projektnamn", "produktnamn", "sidnamn",
             "namnge", "namngiv", "namnrymd", "namnstandard", "namnkonvention", "benamning"),
    "telefon": ("mobiltelefon", "smarttelefon", "via telefon", "per telefon", "telefoni",
                "telefonväxel", "telefonvaxel", "telefontid", "telefonkö", "telefonko",
                "telefonapp"),
    "medlem": ("medlemsland", "medlemsländer", "medlemsstat", "medlemskommun"),
    # Medborgare som MÅLGRUPP är samma sak som invånare, som medvetet inte är ett signalord.
    "medborgare": (" för medborgare", " till medborgare", " våra medborgare",
                   " organisationens medborgare", " kommunens medborgare"),
    "brukare": ("jordbrukare", "lantbrukare", "skogsbrukare", "småbrukare", "åkerbrukare",
                "förbrukare", "språkbrukare"),
    "granne": ("julgran",),
    "sjuk": ("avundsjuk", "svartsjuk", "behagsjuk", "grälsjuk"),
    "diagnos": ("diagnostic", "diagnostikverktyg", "feldiagnos", "systemdiagnos", "nätdiagnos"),
    "journal": ("journalist", "journalism", "journalfilm"),
    # Vård av saker. Vård av människor (hemvård, tandvård, vårdcentral) träffar som förut.
    "vård": ("bilvård", "fordonsvård", "byggnadsvård", "fiskevård", "hembygdsvård", "naturvård",
             "skogsvård", "viltvård", "kulturvård", "kulturmiljövård", "landskapsvård",
             "miljövård", "vattenvård", "parkvård", "trädvård", "gravvård", "hudvård",
             "vårdag", "vårdslös", "vårdträd"),
    # "vard" är "vård" utan prickar, och fastnar i vardag, boulevard och namn.
    "vard": ("vardag", "boulevard", "edvard", "sigvard", "halvard", "harvard", "howard",
             "nattvard", "aftonvard", "kvällsvard", "kvardr", "naturvard", "miljovard",
             "skogsvard", "byggnadsvard", "kulturvard", "fiskevard", "vattenvard", "parkvard"),
    "facklig": ("tvärfacklig",),
    "religion": ("religionskunskap", "religionshistoria", "religionsvetenskap", "religionslärare",
                 "världsreligion"),
    "missbruk": ("maktmissbruk", "myndighetsmissbruk"),
    "straff": ("straffspark", "straffområde", "straffkast", "straffmiss", "straffslag"),
    # Utökningen 2026-10-05 (se klassning.yaml). Myndigheten är inte medicinen, ett
    # våldsamt regn är inte våld, och ledningsrehabilitering är VA, inte hälsa.
    "läkemedel": ("läkemedelsverket",),
    "lakemedel": ("lakemedelsverket",),
    "våld": ("våldsam", "självsvåld", "allsvåldig", "våldgäst"),
    "rehabilitering": ("ledningsrehabilitering", "rehabilitering av ledning", "rörrehabilitering",
                       "va-rehabilitering", "rehabilitering av va"),
    # "adress" som PLATS är inte "adress" som UPPGIFT OM NÅGON. Beslut 2026-10-15:
    # felanmälningar, kartpunkter och gatuadresser är allmänna. Uppmätt samma dag: en karta
    # över Lime-felanmälningar ("Justerbara adresspunkter") klassades som personuppgift på
    # ordet "adress" ensamt, hamnade i säkert läge och fick inga kartplattor.
    #
    # Två slags undantag:
    #  - SAMMANSÄTTNINGAR där adressen är en plats eller en länk. De kan inte stå inuti
    #    "hemadress" eller "folkbokföringsadress", så de är säkra som delsträngar.
    #    Medvetet UTELÄMNADE: ip-adress och mac-adress (identifierar en enhet och därmed
    #    ofta en person — EU-domstolen C-582/14), postadress, leveransadress och
    #    fakturaadress (oftast en persons), adressregister (oftast över personer).
    #  - FRASER där adressen är en plats ("ärenden på adressen", "adresser på kartan").
    #    De börjar med ett blanksteg, så de bara maskar ett helt ord: "hemadresser på
    #    kartan" får inte tappa "adresser" och bli kvar som ett ofarligt "hem".
    # Vem som BOR på adressen är fortfarande en personuppgift — se _FALSKA_VANNER_SPARR.
    "adress": ("webbadress", "webadress", "länkadress", "lankadress", "url-adress",
               "internetadress", "serveradress", "besöksadress", "besoksadress",
               "gatuadress", "belägenhetsadress", "belagenhetsadress", "adresspunkt",
               "adressplats", "adressområde", "adressomrade",
               " på adressen", " på adresser", " på adress ",
               " adress på kartan", " adressen på kartan", " adresser på kartan",
               " adresserna på kartan", " adresser i kartan", " adresserna i kartan",
               " adresser på en karta", " adresser i en karta"),
}

# Falska vänner som inte går att beskriva som delsträng.
#  - "läggning" (sexuell läggning) är ett helt ord. Som efterled betyder det något annat i
#    nästan varje fall: kartläggning, schemaläggning, stenläggning. Listan ovan hann aldrig
#    ifatt (ordlistan 2026-11-11: 182 sammansättningar), och varje miss gav klassen KÄNSLIG.
#  - "kunde" är ett verb, medan "kunden" är en person. Bara ett helt ord går att skilja åt.
_FALSKA_VANNER_MONSTER: dict[str, "re.Pattern[str]"] = {
    "läggning": re.compile(r"\b(?!tvångs)\w+läggning\w*"),
    "laggning": re.compile(r"\w+laggning\w*"),
    "kund": re.compile(r"\bkunde\b"),
}

# Spärrord: står något av dem NÅGONSTANS i texten gäller inga undantag för signalordet.
# Undantagen ovan kan bara se frasen, inte vem den handlar om — "ärenden på adressen" och
# "barnen som bor på adressen" ser likadana ut för " på adressen". Spärren vänder därför
# tillbaka till den strängare klassningen så fort texten talar om personer i anslutning
# till adresser: boende, hushåll, en genitiv ("invånarnas adresser på kartan").
# Elever, kunder, anställda m.fl. behöver inte stå här — de är egna signalord.
_FALSKA_VANNER_SPARR: dict[str, tuple[str, ...]] = {
    "adress": (" bor ", " bor.", " bor,", " bodde", " bott ", "boende", "bosatt", "bosätt",
               "person", "invånar", "invanar", "barn", "familj", "hushåll", "hushall",
               "föräld", "forald", "vårdnadshavar", "vardnadshavar", "deltagar",
               "besökar", "besokar", "sökande", "sokande", "medarbetar", "patient",
               "användares", "användarnas", "användarens", "anvandares", "anvandarnas",
               "anvandarens", " deras ", " hans ", " hennes ", "vem som", "vilka som"),
}


# ---- Negationer: "utan personuppgifter" ska inte betyda personuppgifter -----
# Pilotanvändarna är tillsagda att INTE mata in personuppgifter, så de skriver det —
# och blev straffade för det: "Ett formulär för att ansöka om bygglov, utan
# personuppgifter" klassades som personuppgift (uppmätt 2026-09-10).
#
# ⚠️ Negationshantering är lätt att göra fel ÅT FEL HÅLL. Släpper vi signalen så fort
# ordet "utan" finns någonstans i texten öppnar vi en dörr: "register över elever utan
# vårdnadshavare" skulle bli ofarligt. Därför är negationen LOKAL — den upphäver bara
# det signalord som står omedelbart efter den, med högst två ord emellan. Står samma
# signalord någon annanstans i texten träffar det som vanligt.
#
# 2026-11-22: "Appen ska inte samla in namn eller andra personuppgifter" klassades som
# personuppgift och byggdes på den lokala modellen. Två luckor:
#   1. Bara presens med "inte" EFTER verbet ("samlar inte in") kändes igen, inte
#      "ska inte samla in" / "inte spara" / "sparar aldrig".
#   2. Uppräkningar med "eller" ("namn eller andra personuppgifter") räckte längre än två
#      mellanord. Efter en negation omfattar "eller" alla leden ("inte X eller Y" = varken
#      X eller Y), så upp till två "eller"-led får ligga emellan. "och" räknas INTE: "utan
#      vårdnadshavare och med elevernas personnummer" ska fortfarande fällas.
# Spärr åt fel håll: "inte bara namn utan även personnummer" är ingen negation. Följs
# negationen av bara/endast/även/också … gäller den inte alls.
_VERB_INF = (r"(?:samla\s+in|samla|spara|lagra|hantera|registrera|innehålla|innehalla"
             r"|be\s+om|fråga\s+efter|fraga\s+efter|efterfråga|efterfraga)")
_VERB_PRES = (r"(?:samlar\s+(?:inte|aldrig)\s+in|(?:samlar|sparar|lagrar|hanterar|registrerar"
              r"|innehåller|innehaller|efterfrågar|efterfragar)\s+(?:inte|aldrig)"
              r"|ber\s+(?:inte|aldrig)\s+om|frågar\s+(?:inte|aldrig)\s+efter"
              r"|fragar\s+(?:inte|aldrig)\s+efter)")
_NEGATION = (r"\b(?:utan|inga|inget|ingen|(?:inte|aldrig)\s+" + _VERB_INF + "|" + _VERB_PRES + r")"
             r"(?!\s+(?:bara|endast|enbart|blott|även|aven|också|ocksa|dessutom)\b)")
_ELLER_LED = r"(?:(?:\s+\w+){1,2},?\s+eller){0,2}"
_MELLANORD = r"(?:\s+\w+){0,2}\s+"


def _maska_negerade(text: str, ord_: str) -> str:
    """Ta bort de förekomster av `ord_` som står direkt efter en negation."""
    monster = re.compile("(" + _NEGATION + _ELLER_LED + _MELLANORD + ")" + re.escape(ord_)
                         + r"\w*", re.IGNORECASE)
    # Negationen och mellanorden står kvar, bara signalordet tas bort. Då kan nästa ord i
    # samma uppräkning ("namn eller andra personuppgifter") fortfarande se negationen.
    return monster.sub(lambda m: m.group(1) + " ", text)


def _rensa_negerade_klassord(text: str) -> str:
    """Ta bort negerade KLASSNAMN ('utan personuppgifter') ur en fri beskrivning."""
    ut = text or ""
    for alias in (kw for kws in _KEYWORDS.values() for kw in kws):
        ut = _maska_negerade(ut, alias)
    return ut


def _matches(text: str, words: tuple[str, ...], hantera_negation: bool = False) -> list[str]:
    # Ledande blanksteg: en undantagsfras som börjar med " " ska kunna träffa första ordet.
    low = " " + (text or "").lower()
    out: list[str] = []
    for w in words:
        hay = low
        sparrad = any(s in low for s in _FALSKA_VANNER_SPARR.get(w, ()))
        for falsk in () if sparrad else _FALSKA_VANNER.get(w, ()):
            if falsk in hay:
                hay = hay.replace(falsk, " ")   # maska bort, sök sedan i det som blir kvar
        if w in _FALSKA_VANNER_MONSTER:
            hay = _FALSKA_VANNER_MONSTER[w].sub(" ", hay)
        if hantera_negation:
            hay = _maska_negerade(hay, w)
        if w in hay:
            out.append(w)
    return out


def _signals_cfg() -> dict[str, tuple[str, ...]]:
    """Signalord från policyn ('signaler:'-blocket) — DS-Admins kan lägga till/ta bort.
    Faller tillbaka på de inbyggda listorna ovan om blocket saknas."""
    s = (load_policy().get("signaler") or {}) if isinstance(load_policy().get("signaler"), dict) else {}
    def pick(cat: str, default: tuple[str, ...]) -> tuple[str, ...]:
        v = s.get(cat)
        return tuple(str(w).lower() for w in v) if isinstance(v, list) and v else default
    return {
        "personal": pick("personal", _PERSONAL_SIGNALS),
        "sensitive": pick("sensitive", _SENSITIVE_SIGNALS),
        "collection": pick("collection", _COLLECTION_SIGNALS),
    }


# --- Iteration på en REDAN KLASSAD app (2026-09-25) --------------------------
#
# Bakgrund, uppmätt i drift: en app som ÄR en presentation om dataskydd ("DPIA-assistent",
# "dataskyddskonsekvensbedömning") klassades om till personuppgift vid varje liten ändring,
# eftersom signalorden står i appens egen text. Nedgraderingen till lokal modell gjorde att
# appens 304 000 tecken inte rymdes — modellen såg inte appen och skrev om den.
#
# Att SKRIVA OM personuppgifter är inte att HANTERA dem. Vid en iteration på en app som
# redan har en klass väger därför appens egen klass tyngre än ämnesord i ändringen — men
# bara så länge ändringen inte innehåller något som ser ut som FAKTISKA uppgifter.
#
# ⚠️ Gäller ENDAST iterationer på en app som redan klassats. Ett förstabygge klassas som
# förut, på hela beskrivningen.

# Mönster som inte är ämnesord utan data: dyker ett personnummer eller en e-postadress upp
# i ändringen är det inte längre en diskussion om personuppgifter.
_HARDA_MONSTER: tuple[tuple[str, "re.Pattern[str]"], ...] = (
    ("personnummer", re.compile(r"\b(19|20)?\d{6}[-+]?\d{4}\b")),
    ("e-postadress", re.compile(r"\b[\w.+-]+@[\w-]+\.[a-z]{2,}\b", re.IGNORECASE)),
)


def harda_traffar(text: str) -> list[str]:
    """Vad i texten ser ut som FAKTISKA personuppgifter (inte ord om dem)?

    Sedan 2026-11-06 med samma uppdelning som auto_classify (se _ordunderlag): bifogad
    löptext och testdatabeskrivningar bedöms på faktiska uppgifter, inte på ord."""
    ord_text, faktisk_text, _testdata, _beskr = _ordunderlag(text or "")
    ut = [namn for namn, monster in _HARDA_MONSTER if monster.search(ord_text)]
    ut += faktiska_uppgifter(faktisk_text)
    # Känsliga uppgifter (GDPR art. 9) räknas som hårda även som ord: felet åt fel håll
    # är för dyrt. En app om hälsa får alltså fortsätta byggas lokalt.
    ut += [f"känsligt: {t}" for t in _matches(ord_text, _signals_cfg()["sensitive"],
                                              hantera_negation=True)]
    # I löptext räknas art. 9-ord bara när det också finns faktiska uppgifter om någon.
    if faktiska_uppgifter(faktisk_text):
        ut += [f"känsligt: {t}" for t in _matches(faktisk_text, _signals_cfg()["sensitive"],
                                                  hantera_negation=True)]
    return list(dict.fromkeys(ut))


def iterationsklass(app_klass: str | None, text: str) -> dict:
    """Vilken klass gäller för en ÄNDRING i en redan klassad app?

    Returnerar {klass, orsak, harda, amnesord}. Strängast av (appens klass, hårda
    träffar i ändringen) vinner — ämnesord ensamma flyttar ingenting.
    """
    app = _coerce_class(app_klass)
    harda = harda_traffar(text)
    amnesord = _matches(text or "", _signals_cfg()["personal"], hantera_negation=True)

    if app in (DataClass.PERSONAL, DataClass.SENSITIVE):
        return {"klass": app.value, "orsak": f"Appen är klassad {app.value} — det är ett golv.",
                "harda": harda, "amnesord": amnesord}
    if harda:
        klass = (DataClass.SENSITIVE if any(h.startswith("känsligt") for h in harda)
                 else DataClass.PERSONAL)
        return {"klass": klass.value,
                "orsak": "Ändringen innehåller " + ", ".join(harda) + ".",
                "harda": harda, "amnesord": amnesord}
    if app is None:
        # Appen saknar klass (gammal app) → falla tillbaka på vanlig klassning av texten.
        return {"klass": auto_classify(text or "").klass.value if text else None,
                "orsak": "Appen saknar klass — ändringen klassas som ett förstabygge.",
                "harda": harda, "amnesord": amnesord}
    return {"klass": app.value,
            "orsak": (f"Appen är klassad {app.value}, och ändringen innehåller inga "
                      "faktiska personuppgifter"
                      + (f" (bara ämnesord: {', '.join(amnesord)})" if amnesord else "") + "."),
            "harda": harda, "amnesord": amnesord}


def detect_signals(text: str) -> dict[str, list[str]]:
    """Hitta person-/känslighets-/insamlingssignaler i en app-beskrivning."""
    cfg = _signals_cfg()
    return {
        # Negationer gäller de ESKALERANDE signalerna. Insamlings-signalerna lämnas
        # utanför med flit: "utan formulär" ändrar inte om appen kan samla in data i
        # drift, och de leder ändå bara till en fråga, inte till ett lås.
        "personal": _matches(text, cfg["personal"], hantera_negation=True),
        "sensitive": _matches(text, cfg["sensitive"], hantera_negation=True),
        "collection": _matches(text, cfg["collection"]),
    }


# --- Sammanhang: underlag i löptext och testdata (beslut 2026-11-06) ----------
#
# Bakgrund, uppmätt: två helt öppna sidor på kommun.example klassades KÄNSLIG — "vård och
# omsorg för alla", "Hälso- och sjukvård i särskilt boende", "Socialtjänst". Ett styrdokument
# som underlag tvingade hela bygget till den lokala modellen för att det BESKREV vad organisationen
# gör. Ett ord räckte; sammanhanget vägdes aldrig in. (FORSLAG_klassning_sammanhang_2026-11-06.md)
#
# Regeln (alternativ B):
#   * BESKRIVNINGEN — det användaren skriver om appen — klassas på ord som förut. Den säger
#     vad appen ska hantera.
#   * TABELLUNDERLAG (Excel, CSV, JSON …) klassas på ord som förut. Rubriken "Namn" i en
#     tabell är data, inte ett ämne.
#   * UNDERLAG I LÖPTEXT (PDF, Word, text, webbsidor) bedöms på FAKTISKA uppgifter:
#     personnummer, personliga e-postadresser och namn i anslutning till ett personord.
#     Finns sådana gäller personuppgift, eller känslig med ett art. 9-ord i samma text.
#
# Testdata (alternativ C): skriver beskrivningen TESTDATA_MENING bedöms också beskrivningen
# på faktiska uppgifter. Användaren har då uttryckligen sagt att inga riktiga uppgifter finns,
# och AI:n instrueras att hitta på exempeldata. Tabeller räknas fortfarande på ord.
#
# ⚠️ Uppdelningen läser markören som forma-ui:s buildAttachmentBlock skriver. Den som SJÄLV
# skriver markören i beskrivningen flyttar text till "underlag" — samma sak som att utelämna
# orden, och lika avsiktligt. Faktiska uppgifter fångas ändå.

_UNDERLAG_RUBRIK = re.compile(r"=== BIFOGADE FILER \(underlag från användaren\) ===")
_FIL_RAD = re.compile(r"^--- fil: (.+?)(?: \(kapad\))? ---[ \t]*$", re.MULTILINE)
# Kod och stilmallar är inte data: en designfil (.css) ska inte läsas ord för ord (2026-11-11).
PROSA_EXT = (".pdf", ".docx", ".txt", ".md", ".markdown", ".html", ".htm", ".rtf", ".svg",
             ".css", ".scss", ".less", ".js", ".jsx", ".ts", ".tsx", ".vue", ".py")
TESTDATA_MENING = "Bygg med påhittade testdata – inga riktiga personuppgifter."
_TESTDATA_RE = re.compile(r"bygg\s+med\s+påhittade\s+testdata", re.IGNORECASE)

# Giltig månad och dag (dag + 60 = samordningsnummer). Organisationsnummer har "månad" >= 20,
# så organisationens eget 212000-1157 i en sidfot räknas inte.
_PNR = re.compile(r"\b(?:19|20)?\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]|6[1-9]|[78]\d|9[01])"
                  r"[-+]?\d{4}\b")
_EPOST = re.compile(r"\b([\w.+-]+)@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", re.IGNORECASE)
# Funktionsbrevlådor är inte personer. Allt annat räknas — hellre en för många.
_ROLLADRESS = ("kontakt", "info", "registrator", "servicecenter", "kontaktcenter", "support",
               "no-reply", "noreply", "webmaster", "press", "funktionsbrevlada", "kundtjanst")
_PERSONORD = ("elev", "vårdnadshavar", "vardnadshavar", "patient", "brukare", "klient",
              "sökande", "sokande", "anställd", "anstalld", "medarbetar", "kund", "anhörig",
              "anhorig", "barnet", "barnen", "pojken", "flickan", "mamma", "pappa", "förälder",
              "foralder", "hyresgäst", "hyresgast", "invånar", "invanar", "deltagar", "personen")
_NAMN_PAR = re.compile(r"\b[A-ZÅÄÖ][a-zåäöéü]+(?:-[A-ZÅÄÖ][a-zåäöéü]+)?\s+[A-ZÅÄÖ][a-zåäöéü]+\b")
# "eleven Kalle", "brukaren Ove": ett personord direkt följt av ett ord med versal. Fångar
# förnamn utan efternamn, som tvåordsmönstret ovan missar (mätt: "eleven Kalle. Han har
# ADHD" hade annars kunnat bli öppen).
_PERSONORD_NAMN = re.compile(
    # Personordet får stå först i en mening ("Eleven Kalle"); namnet ska ha versal. Bara
    # böjningsändelser efter personordet: "Elevhälsa Alla" är en rubrik, inte en elev.
    r"\b(?i:(?:" + "|".join(re.escape(p) for p in _PERSONORD) + r")\w{0,4}\s+(?:som\s+heter\s+)?)([A-ZÅÄÖ][a-zåäöéü]+)")

# Två ord med versal är ofta ett ortnamn eller ett bolag: "Familjen Exempelby ... 366 000
# invånare" klassades som ett personnamn (en pilotanvändare, 2026-11-11, "Så styrs Exempelby").
# Därför räknas ordparet som ett namn bara om det första ordet är ett förnamn som minst tio
# personer i Sverige bär. Saknas listan gäller den gamla, bredare regeln.
_FORNAMN_FIL = os.path.join(os.path.dirname(__file__), "fornamn.txt")
_fornamn_cache: tuple[frozenset[str], frozenset[str]] | None = None


def _fornamn() -> tuple[frozenset[str], frozenset[str]]:
    """(alla förnamn, förnamn som också är vanliga ord). De senare står med = i filen."""
    global _fornamn_cache
    if _fornamn_cache is None:
        try:
            with open(_FORNAMN_FIL, encoding="utf-8") as fh:
                rader = [r.strip() for r in fh if r.strip() and not r.startswith("#")]
            _fornamn_cache = (frozenset(r.lstrip("=") for r in rader),
                              frozenset(r[1:] for r in rader if r.startswith("=")))
        except OSError:
            _fornamn_cache = (frozenset(), frozenset())
    return _fornamn_cache


def _ar_fornamn(ord_: str, ensamt: bool = False) -> bool:
    """`ensamt`: namnet står utan efternamn. Då räknas inte ord som Alla, Per och Ros."""
    namn, ocksa_ord = _fornamn()
    forsta = ord_.split("-")[0]
    if not namn:
        return True
    return forsta in namn and not (ensamt and forsta in ocksa_ord)


# Webbmejl är alltid privatpersoner. På andra domäner är en adress utan punkt eller understreck
# en funktionsbrevlåda (dataskyddsombud@, ros@, gymnasieantagningen@), medan förnamn.efternamn@
# är en person. Mätt 2026-11-11: tre av fyra öppna kommun.example-sidor som fortfarande föll gjorde
# det på en funktionsbrevlåda. E-postadresser maskas dessutom före varje molnanrop.
_WEBBMEJL = ("gmail.", "hotmail.", "outlook.", "live.", "yahoo.", "icloud.", "me.com", "msn.",
             "telia.com", "spray.se", "bredband.net", "protonmail.", "proton.me")


def _ar_personlig_adress(adress: str) -> bool:
    lokal, _, doman = adress.lower().partition("@")
    if lokal.startswith(_ROLLADRESS):
        return False
    if doman.startswith(_WEBBMEJL) or any(d in doman for d in _WEBBMEJL):
        return True
    return "." in lokal or "_" in lokal


def dela_underlag(text: str) -> tuple[str, list[tuple[str, str]]]:
    """(beskrivning, [(filnamn, innehåll), …]) ur en prompt med bifogade filer."""
    m = _UNDERLAG_RUBRIK.search(text or "")
    if not m:
        return text or "", []
    delar = _FIL_RAD.split(text[m.end():])
    return text[:m.start()], list(zip(delar[1::2], delar[2::2]))


def ar_testdata(beskrivning: str) -> bool:
    return bool(_TESTDATA_RE.search(beskrivning or ""))


_TESTDATA_RAD = "Testdata: ja (byggd med påhittade uppgifter, inte granskad för riktiga personuppgifter)"
_TESTDATA_RAD_RE = re.compile(r"(?im)^[ \t>*_-]*testdata\s*:\s*ja\b")


def ar_testdata_app(project_md: str) -> bool:
    """Är appen byggd med 'Bygg med testdata'? Läses ur raden i project.md."""
    return bool(_TESTDATA_RAD_RE.search(project_md or ""))


def markera_testdata(content: str) -> str:
    """Lägg raden 'Testdata: ja' direkt efter Dataklass-raden (eller rubriken Datahantering)."""
    if ar_testdata_app(content):
        return content
    for monster in (re.compile(r"(?im)^([ \t>*_-]*<?\s*dataklass\s*[:：][^\n]*)$"),
                    re.compile(r"(?im)^(##\s+Datahantering[^\n]*)$")):
        if monster.search(content):
            return monster.sub(lambda mm: mm.group(1) + "\n" + _TESTDATA_RAD, content, count=1)
    return content.rstrip("\n") + "\n\n## Datahantering\n" + _TESTDATA_RAD + "\n"


def _ar_prosa(filnamn: str) -> bool:
    return (filnamn or "").strip().lower().endswith(PROSA_EXT)


def faktiska_uppgifter(text: str) -> list[str]:
    """Vad i texten ÄR uppgifter om en enskild person — inte ord om personuppgifter?"""
    if not text:
        return []
    ut: list[str] = []
    if _PNR.search(text):
        ut.append("personnummer")
    if any(_ar_personlig_adress(m.group(0)) for m in _EPOST.finditer(text)):
        ut.append("e-postadress")
    if any(_ar_fornamn(m.group(1), ensamt=True) for m in _PERSONORD_NAMN.finditer(text)):
        ut.append("namn på en person")
    else:
        low = text.lower()
        for m in _NAMN_PAR.finditer(text):
            if not _ar_fornamn(m.group(0).split()[0]):
                continue
            omrade = low[max(0, m.start() - 80): m.end() + 80]
            if any(p in omrade for p in _PERSONORD):
                ut.append("namn på en person")
                break
    return ut


def _ordunderlag(text: str) -> tuple[str, str, bool, str]:
    """Dela texten i det som klassas på ORD och det som bedöms på FAKTISKA uppgifter.

    Returnerar (ord_text, faktisk_text, testdata, beskrivning)."""
    beskr, filer = dela_underlag(text)
    testdata = ar_testdata(beskr)
    tabeller = [inneh for namn, inneh in filer if not _ar_prosa(namn)]
    prosa = [inneh for namn, inneh in filer if _ar_prosa(namn)]
    ord_text = "\n".join(([] if testdata else [beskr]) + tabeller)
    faktisk_text = "\n".join(prosa + ([beskr] if testdata else []))
    return ord_text, faktisk_text, testdata, beskr


@dataclass
class AutoClassResult:
    klass: DataClass
    needs_review: bool                 # ska upp på admin-granskningssidan
    needs_confirmation: bool           # AI:n bör ställa EN klarspråksfråga
    confirmation_question: str | None
    signals: dict
    rationale: str

    def as_dict(self) -> dict:
        return {
            "klass": self.klass.value,
            "needs_review": self.needs_review,
            "needs_confirmation": self.needs_confirmation,
            "confirmation_question": self.confirmation_question,
            "signals": self.signals,
            "rationale": self.rationale,
        }


def _standard_class() -> DataClass:
    return _coerce_class(load_policy().get("standard_klass", "intern")) or DataClass.INTERNAL


def auto_classify(
    description: str,
    template_class: str | DataClass | None = None,
    collects_data: bool | None = None,
) -> AutoClassResult:
    """Auto-klassning (F-11) enligt den asymmetriska riktningsregeln:

    - Känsliga/personuppgifts-signaler -> eskalera autonomt till känslig/personuppgift
      (alltid säkert), och flagga för granskning.
    - Vill öppna moln (öppen/intern) men appen samlar in data -> bekräfta + flagga.
    - Inga signaler och ingen insamling -> trygg öppen/intern, ingen flagga.
    - Osäkert -> säker default (standard_klass).

    Sedan 2026-11-06: bifogad löptext och testdatabeskrivningar bedöms på faktiska
    uppgifter, inte på ord (se _ordunderlag)."""
    ord_text, faktisk_text, testdata, beskr = _ordunderlag(description or "")
    sig = detect_signals(ord_text)
    fakta = faktiska_uppgifter(faktisk_text)
    sig["faktiska"] = fakta
    personal, sensitive, collection = sig["personal"], sig["sensitive"], sig["collection"]
    if collects_data is None:
        collects_data = bool(collection) or bool(personal)

    if fakta:
        kanslig = sensitive or _matches(faktisk_text, _signals_cfg()["sensitive"], hantera_negation=True)
        if kanslig:
            return AutoClassResult(
                DataClass.SENSITIVE, True, False, None, sig,
                f"Underlaget innehåller uppgifter om en person ({', '.join(fakta)}) och känsliga "
                f"uppgifter ({', '.join(kanslig)}) → 'känslig', endast lokal modell.",
            )
        return AutoClassResult(
            DataClass.PERSONAL, True, False, None, sig,
            f"Underlaget innehåller uppgifter om en person ({', '.join(fakta)}) → 'personuppgift', "
            "endast lokal modell.",
        )

    if sensitive:
        return AutoClassResult(
            DataClass.SENSITIVE, True, False, None, sig,
            f"Signaler om känsliga personuppgifter ({', '.join(sensitive)}) → 'känslig', endast lokal modell.",
        )
    if personal:
        return AutoClassResult(
            DataClass.PERSONAL, True, False, None, sig,
            f"Signaler om personuppgifter ({', '.join(personal)}) → 'personuppgift', endast lokal modell.",
        )

    # ⚠️ Klassen läses också ur SJÄLVA TEXTEN (_coerce_class letar efter klassnamnen).
    # Det gör att "utan personuppgifter" föreslår klassen 'personuppgift' — ordet står ju
    # där. `extract_classification` skyddar sig mot exakt det genom att bara läsa raden
    # "Dataklass:", men den här vägen tar fri text. Negationsrensa därför först, annars
    # blir den som skriver ut att appen är ofarlig straffad för att ha skrivit det.
    # Bara BESKRIVNINGEN får föreslå en klass med klassnamnet. Ett underlag nämner gärna
    # "personuppgifter" i sidfoten ("så hanterar organisationen personuppgifter") — det är inte ett
    # önskemål om klass. Före 2026-11-06 lästes hela texten.
    proposed = (_coerce_class(template_class) if template_class
                else _coerce_class(_rensa_negerade_klassord(beskr)))
    if proposed is None:
        proposed = _standard_class()

    if proposed in (DataClass.OPEN, DataClass.INTERNAL) and collects_data:
        return AutoClassResult(
            proposed, True, True,
            "Kommer appen att hantera personuppgifter, t.ex. namn, personnummer eller e-post?",
            sig,
            "Appen verkar samla in data men inga tydliga personuppgifts-signaler — bekräfta innan moln tillåts.",
        )

    return AutoClassResult(
        proposed, False, False, None, sig,
        f"Inga personuppgifts-signaler; klass '{proposed.value}'.",
    )


def set_classification(content: str, klass: str | DataClass) -> str:
    """Sätt/uppdatera 'Dataklass:'-raden i Datahantering-avsnittet.

    Ersätter en befintlig dataklass-rad (även platshållaren), annars infogas
    raden direkt efter '## Datahantering'."""
    resolved = _coerce_class(klass)
    if resolved is None:
        raise ValueError(f"Okänd dataklass: {klass!r}")
    label = f"Dataklass: {resolved.value}"

    existing = re.compile(r"(?im)^[ \t>*_-]*<?\s*dataklass\s*[:：][^\n]*$")
    if existing.search(content):
        return existing.sub(label, content, count=1)

    heading = re.compile(r"(?im)^(##\s+Datahantering[^\n]*)$")
    if heading.search(content):
        return heading.sub(lambda mm: mm.group(1) + "\n" + label, content, count=1)

    return content


# --- Purview-känslighetsetiketter (PLAN_Purview_etiketter.md) ----------------
# FAS 1 = BEREDSKAP. Organisationen har inte infört etiketter ännu. Webbläsaren läser av
# etiketten på en bilaga och den följer med hit — men den påverkar INTE klassen förrän
# dataskydd har fyllt i kopplingen och slagit på `etiketter.aktiv`. Då räknas
# strängast(textklass, etikettklass, appklass); en etikett kan bara höja, aldrig sänka.
#
# Etiketten läses i webbläsaren och kan alltså utelämnas av den som manipulerar anropet.
# Den är ett extra golv, aldrig det enda skyddet — textklassningen gäller oavsett.

_GUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MAX_ETIKETTER = 20          # fler bilagor än så har ingen; skydd mot uppblåsta anrop
_ETIKETT_FALT_MAX = 120     # filnamn/etikettnamn kapas — de hamnar i project.md


def _guid(value) -> str:
    """'{ABCD…}' → 'abcd…'. Tom sträng om värdet inte är ett GUID."""
    s = str(value or "").strip().strip("{}").lower()
    return s if _GUID_RE.match(s) else ""


def _ren_text(value) -> str:
    """En rad utan radbrytningar och styrtecken — den skrivs rakt in i project.md.

    Kolon byts också ut: extract_classification letar efter första 'dataklass:' i hela
    Datahantering-avsnittet, och ett etikettnamn som "Dataklass: öppen" får aldrig kunna
    se ut som klassraden."""
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    s = re.sub(r"\s*[:：]\s*", " - ", s).strip()
    return s[:_ETIKETT_FALT_MAX]


def rensa_etiketter(etiketter) -> list[dict]:
    """Klientens lista → trygg form. Bara kända fält, korta strängar, högst
    MAX_ETIKETTER poster. En post utan giltigt GUID-id kastas: det är id:t, inte
    namnet, som kopplingen går på."""
    ut: list[dict] = []
    for e in (etiketter if isinstance(etiketter, list) else [])[:MAX_ETIKETTER]:
        if not isinstance(e, dict):
            continue
        eid = _guid(e.get("id"))
        if not eid:
            continue
        ut.append({
            # Parenteser byts ut: filnamnet står inom parentes i project.md-raden, och
            # set_etiketter känner igen samma fil på det. "budget (2).xlsx" → "budget [2].xlsx".
            "fil": _ren_text(e.get("fil")).replace("(", "[").replace(")", "]") or "okänd fil",
            "id": eid,
            "namn": _ren_text(e.get("namn")),
            "siteId": _guid(e.get("siteId")),
        })
    return ut


def etiketter_cfg() -> dict:
    cfg = load_policy().get("etiketter")
    return cfg if isinstance(cfg, dict) else {}


def etiketter_aktiva(cfg: dict | None = None) -> bool:
    """Påverkar etiketter klassen? Kräver BÅDE `aktiv: true` och ett uttryckligt beslut om
    okända etiketter. Utan det beslutet vore alternativet att falla tillbaka på
    standard_klass — som är `öppen` under piloten. Då hellre avstängt."""
    cfg = etiketter_cfg() if cfg is None else cfg
    return bool(cfg.get("aktiv")) and _coerce_class(cfg.get("okand_etikett_klass")) is not None


def strangast(*klasser) -> DataClass | None:
    """Den mest känsliga av klasserna. None-värden räknas inte."""
    funna = {_coerce_class(k) for k in klasser} - {None}
    return next((c for c in SEVERITY_DESC if c in funna), None)


def etikettklass(etiketter) -> tuple[DataClass | None, list[str]]:
    """Strängaste klass bland bilagornas etiketter + skäl att granska.

    Returnerar (None, []) så länge etiketterna inte är aktiverade — då räknar
    klassningen exakt som förut. Aktiverade: en etikett som saknas i kopplingen, eller
    kommer från en annan organisation, ger `okand_etikett_klass` och ett skäl att granska.
    """
    cfg = etiketter_cfg()
    if not etiketter_aktiva(cfg):
        return None, []
    tenant = _guid(cfg.get("tenant"))
    okand = _coerce_class(cfg.get("okand_etikett_klass"))
    koppling: dict[str, DataClass] = {}
    for k in cfg.get("koppling") or []:
        if isinstance(k, dict) and _guid(k.get("id")) and _coerce_class(k.get("klass")):
            koppling[_guid(k.get("id"))] = _coerce_class(k.get("klass"))
    klasser: list[DataClass | None] = []
    skal: list[str] = []
    for e in rensa_etiketter(etiketter):
        namn = e["namn"] or e["id"]
        if tenant and e["siteId"] and e["siteId"] != tenant:
            klasser.append(okand)
            skal.append(f"{e['fil']}: etiketten {namn} kommer från en annan organisation")
        elif e["id"] in koppling:
            klasser.append(koppling[e["id"]])
        else:
            klasser.append(okand)
            skal.append(f"{e['fil']}: etiketten {namn} finns inte i kopplingen")
    return strangast(*klasser), skal


_ETIKETT_RAD = "- Etikett i underlag:"


def etikettrader(etiketter, aktiv: bool | None = None) -> list[str]:
    """En rad per fil för project.md. Samma format i båda faserna, men i fas 1 står det
    uttryckligen att etiketten inte påverkar klassen — så att ingen läser in ett skydd
    som inte finns."""
    cfg = etiketter_cfg()
    aktiv = etiketter_aktiva(cfg) if aktiv is None else aktiv
    rader: list[str] = []
    for e in rensa_etiketter(etiketter):
        namn = e["namn"] or f"okänd etikett {e['id']}"
        if aktiv:
            klass, _ = etikettklass([e])
            foljd = f"→ {klass.value}" if klass else "→ ingen klass"
        else:
            foljd = "– påverkar inte klassen ännu"
        rader.append(f"{_ETIKETT_RAD} {namn} ({e['fil']}) {foljd}")
    return rader


def set_etiketter(content: str, rader: list[str]) -> str:
    """Lägg etikettraderna i '## Datahantering'. En rad per fil: finns filen redan
    ersätts raden (nytt bygge med samma bilaga), annars läggs den till. Raderna hamnar
    efter Dataklass-raden, som klassningen fortsätter att äga ensam."""
    if not rader:
        return content
    lines = content.split("\n")
    fil_re = re.compile(r"\(([^()]*)\) (?:→|–)[^()]*$")
    befintliga = {m.group(1): i for i, l in enumerate(lines)
                  if l.startswith(_ETIKETT_RAD) and (m := fil_re.search(l))}
    nya: list[str] = []
    for rad in rader:
        m = fil_re.search(rad)
        fil = m.group(1) if m else None
        if fil is not None and fil in befintliga:
            lines[befintliga[fil]] = rad
        else:
            nya.append(rad)
    if nya:
        etikett_idx = [i for i, l in enumerate(lines) if l.startswith(_ETIKETT_RAD)]
        rubrik = next((i for i, l in enumerate(lines) if re.match(r"(?i)^##\s+Datahantering", l)), None)
        if etikett_idx:
            pos = etikett_idx[-1] + 1
        elif rubrik is not None:
            pos = rubrik + 1
            if pos < len(lines) and re.match(r"(?i)^[ \t>*_-]*<?\s*dataklass\s*[:：]", lines[pos]):
                pos += 1
        else:
            return content
        lines[pos:pos] = nya
    return "\n".join(lines)


_GOLV_RE = re.compile(r"→\s*(\S+)\s*$")


def etikettgolv_ur_md(content: str) -> DataClass | None:
    """Strängaste klass som etikettraderna i project.md redan har gett ("… → personuppgift").

    project.md är sanningen, precis som för appens klass: klassningen vid publicering
    (classify-app) vet inget om bilagorna och får inte sänka det en etikett har höjt.
    Rader från fas 1 ("– påverkar inte klassen ännu") ger inget golv."""
    klasser = []
    for rad in (content or "").split("\n"):
        if rad.startswith(_ETIKETT_RAD) and (m := _GOLV_RE.search(rad)):
            klasser.append(_coerce_class(m.group(1)))
    return strangast(*klasser)


def hoj_dataklass(content: str, klass: DataClass | None) -> str:
    """Höj 'Dataklass:' till minst `klass`. Sänker aldrig. Oförändrat innehåll om inget ändras."""
    if klass is None:
        return content
    nu = extract_classification(content)
    ny = strangast(nu, klass)
    if ny is None or ny == nu:
        return content
    return set_classification(content, ny)


# --- Vilka etiketter förekommer? (underlag till dataskydds beslut) ------------
# Varje etikett som dyker upp på en bilaga räknas här, även i fas 1. När organisationen inför
# etiketterna ser dataskydd vilka GUID som faktiskt används och kan koppla dem på
# klassningssidan. Bara id, namn, organisation, antal och datum sparas — inga filnamn
# (de kan innehålla personnamn) och inga användare.

_OBS_MAX = 500
_obs_las = threading.Lock()


def _obs_path() -> str:
    return os.path.join(settings.projects_dir, "_etiketter_observerade.json")


def observerade_etiketter() -> list[dict]:
    """Senast sedda först."""
    try:
        with open(_obs_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    rader = [v for v in (data.values() if isinstance(data, dict) else []) if isinstance(v, dict)]
    return sorted(rader, key=lambda r: str(r.get("senast_sedd", "")), reverse=True)


def registrera_observation(etiketter) -> None:
    """Räkna upp etiketterna i registret. Best-effort: ett fel här får aldrig stoppa något."""
    from datetime import date
    rena = rensa_etiketter(etiketter)
    if not rena:
        return
    idag = date.today().isoformat()
    try:
        with _obs_las:
            data = {r["id"]: r for r in observerade_etiketter() if r.get("id")}
            for e in rena:
                r = data.get(e["id"]) or {"id": e["id"], "antal": 0, "forst_sedd": idag}
                r["antal"] = int(r.get("antal", 0)) + 1
                r["senast_sedd"] = idag
                if e["namn"]:
                    r["namn"] = e["namn"]
                if e["siteId"]:
                    r["siteId"] = e["siteId"]
                data[e["id"]] = r
            if len(data) > _OBS_MAX:   # äldst sedda faller bort först
                behall = sorted(data.values(), key=lambda r: str(r.get("senast_sedd", "")),
                                reverse=True)[:_OBS_MAX]
                data = {r["id"]: r for r in behall}
            path = _obs_path()
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
    except OSError as e:
        print(f"[klassning] etikettregistret kunde inte sparas: {e}", flush=True)


# --- DS-Admin: redigera klassningsreglerna (B) -------------------------------
# Override sparas i den skrivbara projekt-volymen (_klassning.yaml). Baseline i
# config/ förblir read-only & versionshanterad. load_policy() mergar dem.

# Kända modeller (för validering). Håll i synk med litellm/config.yaml.
ALLOWED_MODELS: list[str] = ["formai-coder", "formai-cloud", "formai-frontier", "formai-image", "formai-embed"]
VALID_CLASSES: list[str] = [c.value for c in DataClass]   # öppen, intern, personuppgift, känslig


def effective_policy() -> dict:
    """Effektiv (sammanslagen) policy + metadata för DS-Admin-UI:t."""
    over = _read_yaml(_override_path()) or {}
    return {
        "policy": load_policy(),
        "has_override": bool(over),
        "override_updated_by": over.get("_updated_by"),
        "override_updated_at": over.get("_updated_at"),
        "allowed_models": ALLOWED_MODELS,
        "valid_classes": VALID_CLASSES,
    }


def validate_override(data: dict) -> list[str]:
    """Returnerar en lista fel (tom = giltig). Skydd mot att spara trasig policy."""
    errs: list[str] = []
    if not isinstance(data, dict):
        return ["Ogiltig struktur — måste vara ett objekt."]
    sk = data.get("standard_klass")
    if sk is not None and str(sk).lower() not in VALID_CLASSES:
        errs.append(f"standard_klass '{sk}' är okänd (giltiga: {', '.join(VALID_CLASSES)}).")
    sm = data.get("standard_modell")
    if sm is not None and sm not in ALLOWED_MODELS:
        errs.append(f"standard_modell '{sm}' är okänd.")
    klasser = data.get("klasser")
    if klasser is not None:
        if not isinstance(klasser, dict):
            errs.append("'klasser' måste vara ett objekt.")
        else:
            for kname, kdef in klasser.items():
                if str(kname).lower() not in VALID_CLASSES:
                    errs.append(f"Okänd klass '{kname}'.")
                models = (kdef or {}).get("tillåtna_modeller")
                if models is not None:
                    if not isinstance(models, list):
                        errs.append(f"{kname}.tillåtna_modeller måste vara en lista.")
                    else:
                        bad = [m for m in models if m not in ALLOWED_MODELS]
                        if bad:
                            errs.append(f"{kname}: okända modeller {bad}.")
                sm_cls = (kdef or {}).get("standard_modell")
                if sm_cls is not None:
                    if sm_cls not in ALLOWED_MODELS:
                        errs.append(f"{kname}.standard_modell '{sm_cls}' är okänd.")
                    elif isinstance(models, list) and sm_cls not in models:
                        errs.append(
                            f"{kname}.standard_modell '{sm_cls}' måste finnas i {kname}.tillåtna_modeller "
                            "(default får aldrig vara bredare än klassen tillåter)."
                        )
    sig = data.get("signaler")
    if sig is not None:
        if not isinstance(sig, dict):
            errs.append("'signaler' måste vara ett objekt.")
        else:
            for cat in ("personal", "sensitive", "collection"):
                v = sig.get(cat)
                if v is not None and not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
                    errs.append(f"signaler.{cat} måste vara en lista av ord (strängar).")
    ett = data.get("etiketter")
    if ett is not None:
        errs.extend(_validera_etiketter(ett))
    return errs


def _validera_etiketter(ett) -> list[str]:
    if not isinstance(ett, dict):
        return ["'etiketter' måste vara ett objekt."]
    errs: list[str] = []
    okand = ett.get("okand_etikett_klass")
    if okand is not None and str(okand).lower() not in VALID_CLASSES:
        errs.append(f"etiketter.okand_etikett_klass '{okand}' är okänd.")
    elif okand is not None and str(okand).lower() == DataClass.OPEN.value:
        errs.append("etiketter.okand_etikett_klass får inte vara 'öppen' — en okänd "
                    "etikett är inte öppen.")
    if ett.get("aktiv") and okand is None:
        errs.append("etiketter.aktiv kräver att okand_etikett_klass är satt — besluta först "
                    "hur okända etiketter ska behandlas.")
    tenant = ett.get("tenant")
    if tenant is not None and not _guid(tenant):
        errs.append(f"etiketter.tenant '{tenant}' är inget GUID.")
    koppling = ett.get("koppling")
    if koppling is not None:
        if not isinstance(koppling, list):
            errs.append("etiketter.koppling måste vara en lista.")
        else:
            sedda: set[str] = set()
            for i, k in enumerate(koppling, 1):
                if not isinstance(k, dict):
                    errs.append(f"etiketter.koppling rad {i} måste vara ett objekt.")
                    continue
                eid = _guid(k.get("id"))
                if not eid:
                    errs.append(f"etiketter.koppling rad {i}: id '{k.get('id')}' är inget GUID.")
                elif eid in sedda:
                    errs.append(f"etiketter.koppling rad {i}: id {eid} finns redan.")
                sedda.add(eid)
                if str(k.get("klass") or "").lower() not in VALID_CLASSES:
                    errs.append(f"etiketter.koppling rad {i}: klass '{k.get('klass')}' är okänd.")
    return errs


def save_override(data: dict, updated_by: str | None = None) -> dict:
    """Validera och spara DS-Admin-override (atomiskt). Lägger till audit-fält."""
    errs = validate_override(data)
    if errs:
        return {"ok": False, "errors": errs}
    from datetime import datetime, timezone
    payload = {k: v for k, v in data.items() if not str(k).startswith("_")}
    payload["_updated_by"] = (updated_by or "okänd").strip().lower()
    payload["_updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    path = _override_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, allow_unicode=True, sort_keys=False)
    os.replace(tmp, path)
    return {"ok": True}


def clear_override() -> dict:
    """Ta bort override → återgå till versionshanterad baseline."""
    path = _override_path()
    if os.path.exists(path):
        os.remove(path)
    return {"ok": True}


def preview(description: str) -> dict:
    """Torrkörning: vilken klass + signaler ger en beskrivning? (skriver inget)."""
    r = auto_classify(description or "")
    d = decide_model(r.klass)
    return {**r.as_dict(), "allowed_models": d.allowed_models, "default_model": d.default_model}
