"""Vad en API-nyckel kan användas till — EN källa, tre användare (S2).

Texterna här visas på tre ställen: **admin-sidan** där nycklar godkänns, **ansöknings-
formuläret** där utvecklaren begär dem, och (S4) utvecklarportalen. De ligger i kod och
inte i tre HTML-strängar av ett enda skäl: en admin som godkänner en behörighet och en
utvecklare som ansöker om den ska läsa exakt SAMMA beskrivning. Annars godkänner admin
sin egen tolkning.

Varje scope beskrivs i fyra lager, för att beslutet ska kunna fattas av någon som inte
kodar:

- `vad_det_ar` — en mening på vanlig svenska.
- `kan_byggas` — vad en utvecklare konkret kan göra med behörigheten.
- `kan_inte` — den vanligaste missuppfattningen, uttalad. Ett godkännande ska aldrig
  bygga på att admin trodde att scopen gav *mer* eller *mindre* än den gör.
- `att_kontrollera` — vad admin bör titta på innan Godkänn. Detta är sidans egentliga
  poäng: den ska bära beslutet, inte bara ta emot klicket.

Dessutom: `kostnad` (vad ett anrop drar), `personuppgifter` (vad som gäller GDPR-mässigt)
och `status` (om ytan faktiskt finns i drift ännu — se nedan).

## Status: `aktiv` eller `kommer`

Alla åtta scopes i PLAN §6 finns i katalogen, men bara de vars endpoints är byggda har
`status: "aktiv"`. En scope med `status: "kommer"` kan inte beviljas — admin-sidan visar
den som grå och `api_applications.validate_scopes_for_grant()` avvisar den. Det är
medvetet: en beviljad behörighet som inte fungerar ger en utvecklare som felsöker sitt
eget program i timmar, och en admin som tror att hen släppt igenom något hen inte släppt.

Testet `test_api_docs.py` vaktar att katalogen och `api_keys.VALID_SCOPES` är samma
mängd, så en ny scope inte kan smyga in i koden utan en förklaring här.
"""
from __future__ import annotations

from . import api_keys, classification

#: Vägar under /v1 som kräver en GILTIG NYCKEL men ingen särskild behörighet.
#: Bara schemat: en konsument som redan har en nyckel ska kunna hämta beskrivningen av vad
#: den får göra, utan att vi hittar på en scope för "läsa dokumentation". Listan är kort med
#: flit — varje post här är en väg utan behörighetskontroll och ska kunna motiveras i en mening.
SCOPE_FRIA_ENDPOINTS: frozenset[str] = frozenset({"GET /v1/openapi.json"})

#: Scope-katalogen. Ordningen är den som visas i gränssnitten (modell först, register sist).
SCOPES: dict[str, dict] = {
    "ai:chat": {
        "titel": "Chatta med organisationens AI-modeller",
        "vad_det_ar": "Appen får ställa frågor till en språkmodell och få svar i text.",
        "kan_byggas": [
            "Sammanfatta inkommande text (mejl, synpunkter, protokoll)",
            "Svara på frågor om ett eget underlag som appen skickar med i prompten",
            "Sortera och kategorisera fritext (t.ex. felanmälningar till rätt förvaltning)",
            "Skriva utkast till text som en människa sedan granskar",
        ],
        "kan_inte": [
            "Nyckeln väljer INTE modell fritt — dataklassen bestämmer vilka modeller "
            "som är tillåtna (se rutan om dataklass nedan)",
            "Ingen tillgång till organisationens dokument eller databaser. Appen måste skicka "
            "med sitt eget underlag i anropet",
            "Ingen minneslagring hos oss — vi sparar inte samtalen",
        ],
        "att_kontrollera": [
            "Stämmer dataklassen med vad appen faktiskt kommer att skicka in? Det är "
            "här ett felaktigt godkännande gör mest skada",
            "Är volymen rimlig? En chatt-widget för många användare behöver högre tak "
            "än ett nattligt batchjobb",
            "Finns appen i AI-registret, och har den en namngiven förvaltare?",
        ],
        "endpoints": ["POST /v1/ai/chat/completions"],
        "kostnad": "Per anrop. Lokal modell är gratis; molnmodell kostar per token.",
        "personuppgifter": "Molnmodeller får PII-maskade prompter automatiskt. "
                           "Lokal modell (formai-coder) lämnar aldrig servern.",
        "risk": "medel",
        "status": "aktiv",
    },
    "ai:embed": {
        "titel": "Embeddings för egen sökning",
        "vad_det_ar": "Appen får omvandla text till siffror (vektorer) som gör att "
                      "'liknande betydelse' kan sökas fram, inte bara exakta ord.",
        "kan_byggas": [
            "Egen sökfunktion som hittar rätt även när användaren formulerar sig annorlunda",
            "RAG: hitta rätt stycken i ett eget dokumentarkiv innan de skickas till chatten",
            "Gruppera liknande synpunkter eller ärenden automatiskt",
        ],
        "kan_inte": [
            "Vi lagrar inga vektorer för appens räkning — appen håller sitt eget index",
            "Ger inte tillgång till FormA(I):s egen RAG-lagring",
        ],
        "att_kontrollera": [
            "Var lagras vektorerna? De kan bära spår av originaltexten och ska "
            "hanteras som samma dataklass som källan",
            "Volym: en full omindexering av ett stort arkiv kan bli många anrop på kort tid",
        ],
        "endpoints": ["POST /v1/ai/embeddings"],
        "kostnad": "Billigt per anrop (lokal CPU-modell formai-embed).",
        "personuppgifter": "Lokal modell — texten lämnar inte servern.",
        "risk": "låg",
        "status": "aktiv",
    },
    "ai:image": {
        "titel": "Generera bilder",
        "vad_det_ar": "Appen får skapa bilder ur en textbeskrivning.",
        "kan_byggas": [
            "Illustrationer till egna sidor och material",
            "Bildförslag i ett redaktionsverktyg",
        ],
        "kan_inte": [
            "Inga bilder av verkliga personer — innehållsspärren stoppar sådant",
            "Ingen bildredigering av inskickade foton",
        ],
        "att_kontrollera": [
            "DYRAST per anrop av alla scopes — sätt ett LÄGRE tak än standard "
            "(förslag: 5 anrop/min och en låg månadsbudget)",
            "Vem publicerar bilderna, och finns rutin för att märka AI-genererat material?",
        ],
        "endpoints": ["POST /v1/ai/images"],
        "kostnad": "HÖG per anrop (molnmodell, gpt-image). Den snabbaste vägen att "
                   "bränna en budget.",
        "personuppgifter": "Bildprompter PII-maskas mot moln (gateway.guardrails_for).",
        "risk": "hög",
        "status": "aktiv",
    },
    "classify": {
        "titel": "Fråga vilken dataklass en text har",
        "vad_det_ar": "Appen får skicka en beskrivning och få tillbaka organisationens "
                      "dataklassning plus vilka modeller den klassen tillåter.",
        "kan_byggas": [
            "Egen app som varnar användaren innan hen klistrar in personuppgifter",
            "Automatisk grind i ett eget flöde: stoppa om texten klassas som känslig",
        ],
        "kan_inte": [
            "Sätter inte klass på något i FormA(I) — den svarar bara på frågan",
            "Ersätter inte ett mänskligt beslut om känsliga uppgifter",
        ],
        "att_kontrollera": [
            "Lågriskscope — kan i regel beviljas när övriga behörigheter är motiverade",
        ],
        "endpoints": ["POST /v1/klassning"],
        "kostnad": "Ingen (lokal regelmotor, ingen modell).",
        "personuppgifter": "Texten analyseras lokalt och sparas inte.",
        "risk": "låg",
        "status": "aktiv",
    },
    "portfolio:read": {
        "titel": "Läsa AI-registret och behovsregistret",
        "vad_det_ar": "Appen får läsa listorna över organisationens AI-appar och de behov som "
                      "registrerats.",
        "kan_byggas": [
            "Intranätssida som visar vilka AI-appar organisationen har",
            "Uppföljningsrapport eller dashboard per förvaltning",
            "Egen sökning i behovsregistret",
        ],
        "kan_inte": [
            "Ingen åtkomst till apparnas DATA — bara registerposterna om dem",
            "Ingen åtkomst till användares samtal, byggen eller filer",
        ],
        "att_kontrollera": [
            "Registret är internt material. Ska mottagaren kunna visa det för "
            "allmänheten, eller bara internt?",
        ],
        "endpoints": ["GET /v1/registry", "GET /v1/needs", "GET /v1/needs/{need_id}"],
        "kostnad": "Ingen.",
        "personuppgifter": "Registret innehåller förvaltarnamn — personuppgift i "
                           "tjänsten. Inga uppgifter om invånare.",
        "risk": "låg",
        "status": "aktiv",
    },
    "portfolio:write": {
        "titel": "Skriva behov och köra matchning",
        "vad_det_ar": "Appen får lägga till poster i behovsregistret och matcha en text "
                      "(trend, nyhet, utlysning) mot behov och befintliga appar.",
        "kan_byggas": [
            "n8n-flöde för omvärldsbevakning som matchar utlysningar mot organisationens behov",
            "Formulär i ett eget verktyg där verksamheten anmäler behov",
        ],
        "kan_inte": [
            "Kan inte ändra eller radera befintliga behov — bara lägga till",
            "Kan inte skriva i AI-registret (det föds ur apparnas project.md)",
        ],
        "att_kontrollera": [
            "Skrivande scope: vem städar om ett flöde spammar registret? "
            "Sätt tak lågt för automatiserade flöden",
            "Är avsändaren identifierbar i posterna (fältet 'ägare')?",
        ],
        "endpoints": ["POST /v1/needs", "POST /v1/match"],
        "kostnad": "Ingen.",
        "personuppgifter": "Skriv inte in personuppgifter i behovstexter.",
        "risk": "medel",
        "status": "aktiv",
    },
    "text:transcribe": {
        "titel": "Tal till text",
        "vad_det_ar": "Appen får skicka ljud och få tillbaka en transkribering "
                      "(KB-Whisper, helt lokalt).",
        "kan_byggas": [
            "Egen mötesanteckningstjänst",
            "Textning av inspelat material",
        ],
        "kan_inte": [
            "Ingen talaridentifiering (diarization)",
            "Ingen lagring hos oss — appen tar emot texten och ansvarar för den",
        ],
        "att_kontrollera": [
            "Inspelningar är nästan alltid personuppgifter, ofta känsliga. "
            "Klassen ska spegla det, och det ska finnas ett rättsligt stöd",
            "Var lagras ljudet och texten efteråt, och med vilken gallringstid?",
        ],
        "endpoints": ["POST /v1/transkript"],
        "kostnad": "Ingen (lokal CPU-modell), men långsam på långa filer.",
        "personuppgifter": "Ljudet lämnar aldrig servern. Höga krav på mottagarsidan.",
        "risk": "hög",
        "status": "kommer",
        "kommer_kommentar": "Byggs i S3 — filuppladdning kräver egen storleksgräns och "
                            "kötthantering. Kan inte beviljas ännu.",
    },
    "mcp": {
        "titel": "MCP-verktyg för egna AI-agenter",
        "vad_det_ar": "Appen får koppla en egen AI-agent till FormA(I):s verktygslåda "
                      "(klassning, mallar, register, behov) via MCP-standarden.",
        "kan_byggas": [
            "Egen agent i n8n eller ett eget program som använder våra verktyg",
            "Assistent som klassar, slår upp i registret och lägger in behov själv",
        ],
        "kan_inte": [
            "Verktygen är desamma som i FormA(I) — ingen agent får mer makt än en "
            "inloggad användare har",
        ],
        "att_kontrollera": [
            "En agent i loop är en annan sorts kostnad än ett människodrivet anrop — "
            "sätt tak lågt och följ upp första veckan",
            "MCP ger flera verktyg i ett svep: gå igenom vilka verktyg agenten "
            "faktiskt behöver",
        ],
        "endpoints": ["GET/POST /v1/mcp"],
        "kostnad": "Beror på verktyg; bild och chatt kostar som ovan.",
        "personuppgifter": "Samma regler som verktygen var för sig.",
        "risk": "hög",
        "status": "kommer",
        "kommer_kommentar": "MCP-servern är monterad på /mcp bakom SSO. Att sätta "
                            "nyckelauth på en monterad sub-app kräver eget arbete (S3). "
                            "Kan inte beviljas ännu.",
    },
}

#: Vad de fyra dataklasserna betyder för en API-nyckel. Modellistan hämtas ur
#: klassningspolicyn vid anrop (DS-admins kan ändra den) — aldrig hårdkodad här.
KLASS_TEXTER: dict[str, dict] = {
    "öppen": {
        "vad_det_ar": "Information som kan publiceras fritt. Ingen personuppgift.",
        "exempel": "Publik statistik, informationstexter, allmänna frågor.",
        "konsekvens": "Får använda molnmodeller — snabbast och kraftfullast.",
    },
    "intern": {
        "vad_det_ar": "Internt arbetsmaterial utan personuppgifter.",
        "exempel": "Utkast, interna rutiner, projektunderlag.",
        "konsekvens": "LÅST till lokal modell. Beslut 2026-08-31: ingen molnmodell i "
                      "gatewayen är EU-resident (formai-cloud är OpenAI/USA trots namnet).",
    },
    "personuppgift": {
        "vad_det_ar": "Uppgifter som kan knytas till en person.",
        "exempel": "Namn, adress, mejl, ärenden om enskilda.",
        "konsekvens": "Lokal modell endast. Kräver rättsligt stöd och att appen finns "
                      "i AI-registret med förvaltare.",
    },
    "känslig": {
        "vad_det_ar": "Känsliga personuppgifter enligt GDPR art. 9.",
        "exempel": "Hälsa, etnicitet, religion, sexuell läggning, fackmedlemskap.",
        "konsekvens": "Lokal modell endast. Bör ha konsekvensbedömning (DPIA) innan "
                      "nyckel beviljas.",
    },
}


def scope_info(scope: str) -> dict:
    """Katalogposten för en scope, med `key` ifylld. Okänd scope -> minimal post.

    Faller aldrig: gränssnitten ska kunna rendera även om katalogen och koden hamnat
    ur synk (testet fångar det, men en admin-sida ska inte bli vit av det).
    """
    info = SCOPES.get(scope)
    if info is None:
        return {"key": scope, "titel": scope, "status": "okänd",
                "vad_det_ar": "Odokumenterad behörighet — godkänn inte utan att fråga.",
                "kan_byggas": [], "kan_inte": [], "att_kontrollera": [],
                "endpoints": [], "risk": "okänd", "kostnad": "okänd",
                "personuppgifter": "okänd"}
    return {"key": scope, **info}


def scopes_payload() -> list[dict]:
    """Hela katalogen som lista — det admin-sidan och ansökningsformuläret hämtar."""
    return [scope_info(s) for s in SCOPES]


def grantable_scopes() -> list[str]:
    """Scopes som får beviljas i dag (status `aktiv`)."""
    return [s for s, i in SCOPES.items() if i.get("status") == "aktiv"]


def klass_payload() -> list[dict]:
    """Dataklasserna med tillåtna modeller — läses ur klassningspolicyn vid anrop."""
    out = []
    for klass in (c.value for c in classification.DataClass):
        text = dict(KLASS_TEXTER.get(klass, {}))
        text["klass"] = klass
        text["tillatna_modeller"] = api_keys.allowed_models(klass)
        out.append(text)
    return out


def docs_payload() -> dict:
    """Allt gränssnitten behöver för att förklara en nyckel — ett anrop.

    Innehåller även de standardtak och den livscykel som gäller, så att admin ser vad
    ett Godkänn faktiskt innebär utan att leta i dokumentation.
    """
    from . import litellm_admin
    from .config import settings

    gateway_klar = litellm_admin.available()
    return {
        "scopes": scopes_payload(),
        "klasser": klass_payload(),
        "beviljbara_scopes": grantable_scopes(),
        # Kan vi skapa virtuella gateway-nycklar? Är svaret nej går inga ai:-scopes att
        # bevilja, och admin ska få veta det INNAN hen klickar Godkänn — inte efteråt.
        "gateway_klar": gateway_klar,
        "gateway_kommentar": (
            "" if gateway_klar else
            "LITELLM_MASTER_KEY är inte satt i policy-tjänsten, så ingen virtuell "
            "gateway-nyckel (med budgettak) kan skapas."
        ),
        "standard": {
            "rate_limit_per_min": settings.api_default_rate_limit_per_min,
            "manadsbudget_usd": settings.api_default_monthly_budget_usd,
            "giltighet_dagar": settings.api_key_default_valid_days,
            "rotation_timmar": settings.api_rotation_grace_hours,
            "auto_sparr_oanvand_dagar": settings.api_unused_revoke_days,
        },
        "livscykel": [
            "Utvecklaren ansöker på /api/ansok (inloggad med organisationens konto).",
            "Admin granskar här och godkänner, ratar eller begär komplettering.",
            "Vid Godkänn skapas nyckeln OCH en virtuell gateway-nyckel med budgettak. "
            "Klartexten visas EN gång — kopiera och lämna över säkert.",
            "Nyckeln går ut på utgångsdatumet. Oanvänd nyckel spärras automatiskt.",
            "Spärr biter direkt. Rotation ger ny nyckel med ett övergångsfönster.",
        ],
        "sakerhet": [
            "Nyckeln lagras bara som hash — den kan aldrig visas igen.",
            "Prefixet (formai_live_…) syns i loggar och gör läckta nycklar sökbara.",
            "Varje anrop loggas: vem, vad, när, status och kostnad. Inget innehåll.",
            "Dataklassen på nyckeln styr vilka modeller den får använda.",
        ],
    }
