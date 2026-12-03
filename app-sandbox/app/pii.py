"""Delad regel för PII-maskning före moln (Spår C / C2) — EN sanningskälla.

Både `ai_client.py` (byggda appars data-anrop) och `generate.py` (kod-generering) bifogar
guardrailen 'forma-pii-mask' på moln-anrop. Regeln bodde tidigare inlinead på två ställen och
kunde driva isär; här är den centraliserad, auditbar och testbar.

FAIL-SAFE: allt som INTE är en lokal on-prem-modell maskas — så en NY molnmodell maskas per
default (måste aktivt undantas). Lokal formai-coder maskas aldrig: den körs on-prem (maskning vore
meningslös) OCH maskning skulle korrumpera kod-genereringen (jfr den borttagna PERSON-NER som
skrev '<PERSON>' rakt in i genererad kod, DRIFTSATTNING_LOGG #67).

Guardrailen maskar regex-precisa entiteter (personnummer, mejl, telefon, kort, IBAN — se
presidio/recognizers.yml). Maskning är ett BACKSTOP; klassnings-grinden (personuppgift/känslig
→ endast lokal modell) är den bärande kontrollen.
"""
from __future__ import annotations

# Modeller som körs on-prem och därför ALDRIG maskas.
# formai-coder och formai-coder-l4 är L4:an på servern; formai-coder-mac är Mac Studio (organisationens interna nät), bara för prov.
LOCAL_MODELS: frozenset[str] = frozenset({"formai-coder", "formai-coder-l4", "formai-coder-mac"})
PII_GUARDRAIL = "forma-pii-mask"


def guardrails_for(model: str | None) -> list[str]:
    """Guardrail-lista för ett gateway-anrop. Tom för lokal modell; annars PII-maskning."""
    return [] if (model or "") in LOCAL_MODELS else [PII_GUARDRAIL]


def masks_cloud(model: str | None) -> bool:
    """True om anropet till `model` maskas före moln."""
    return bool(guardrails_for(model))


# ---------------------------------------------------------------------------
# Lokal maskning — samma skydd, men strömningen överlever
# ---------------------------------------------------------------------------
#
# ⚠️ MÄTT, INTE GISSAT (2026-09-09): en AKTIV Presidio-guardrail i LiteLLM gör att
# hela svaret buffras. Gatewayen skickar 1 chunk i stället för 12–100, och första
# tecknet kommer först när allt är klart (~7 s i stället för ~1,2 s). Totaltiden är
# oförändrad — det är bara tystnaden som blir längre, och det är den som får en
# användare att tro att verktyget hängt sig.
#
# Tre saker uteslöts i en isolerad testcontainer (utan DATABASE_URL, så produktionens
# LiteLLM-databas aldrig kunde påverkas):
#   * `default_on: true` i configen i stället för per request  → buffrar likadant
#   * nyare litellm-image (main-stable, annan digest)          → buffrar likadant
#   * guardrailen HELT borttagen                               → strömmar normalt igen
# Slutsats: orsaken är att guardrailen är aktiv, inte HUR den slås på. Ingen
# konfiguration eller version löser det.
#
# Därför maskar vi här i stället, före anropet, och skickar ingen guardrail vidare.
# Presidio-sidecarsen är samma tjänster som gatewayen använde, med samma entiteter,
# och ger BYTE-IDENTISK utdata (<EMAIL_ADDRESS>, <SE_PERSONNUMMER>, …) — verifierat
# mot de riktiga sidecarsen. Skyddet är alltså detsamma, bara flyttat ett steg.
#
# FAIL-CLOSED: går maskningen inte att göra (sidecar nere, timeout, oväntat svar)
# skickar anroparen guardrailen som förut. Då buffras strömmen igen — långsamt, men
# aldrig omaskat. En omaskad prompt mot molnet är inte ett alternativ.

# Samma entiteter som guardrailen i litellm/config.yaml. Håll listorna i takt:
# en entitet som står där men inte här skulle sluta maskas på den här vägen.
PII_ENTITIES: tuple[str, ...] = (
    "SE_PERSONNUMMER", "EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD", "IBAN_CODE",
    # PHONE_NUMBER (Presidios inbyggda) missar svenska nummer skrivna som vi skriver dem:
    # `070-123 45 67` gick rakt igenom. Egen recognizer i presidio/recognizers.yml.
    "SE_TELEFONNUMMER",
)


async def maskera_text(text: str, analyzer_url: str, anonymizer_url: str,
                       timeout: float = 8.0) -> str | None:
    """Maska PII i `text` via Presidio-sidecarsen. None = maskningen gick INTE att göra.

    None betyder aldrig "ingen PII hittades" — hittas inget returneras texten oförändrad.
    Skillnaden är hela poängen: anroparen måste kunna skilja "maskad" från "kunde inte
    maska" för att kunna falla tillbaka på gateway-guardrailen.
    """
    if not text or not text.strip():
        return text
    try:
        import httpx
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.post(analyzer_url.rstrip("/") + "/analyze",
                             json={"text": text, "language": "en",
                                   "entities": list(PII_ENTITIES)})
            if r.status_code != 200:
                return None
            fynd = r.json()
            if not isinstance(fynd, list):
                return None
            if not fynd:
                return text          # ingen PII → oförändrad text, men maskningen KÖRDES
            r = await c.post(anonymizer_url.rstrip("/") + "/anonymize",
                             json={"text": text, "analyzer_results": fynd})
            if r.status_code != 200:
                return None
            ut = r.json().get("text")
            return ut if isinstance(ut, str) else None
    except Exception:  # noqa: BLE001 — sidecar nere/långsam → anroparen faller tillbaka
        return None


async def upptack_entiteter(text: str, analyzer_url: str,
                            timeout: float = 5.0) -> dict[str, int] | None:
    """Vilka PII-TYPER finns i texten? {typ: antal}, eller None om det inte gick.

    Bara analysen — ingen maskning. Används för att LARMA när en app som säger sig vara
    öppen ändå skickar personuppgifter (larm.py). Det är en motsägelse mellan vad appen
    påstår och vad den gör, och den är värd att någon får veta.

    ⚠️ Returnerar bara TYPER och ANTAL, aldrig de träffade värdena. Ett larm om
    personuppgifter får inte självt bli ett register över personuppgifter.

    ⚠️ FAIL-OPEN, med flit. Går analysen inte att göra får vi inget larm — men
    MASKNINGEN är en annan väg och är fortsatt fail-closed. Ett larm som blockerar
    trafik när en sidovagn hickar vore ett sämre byte.
    """
    if not text or not text.strip():
        return {}
    try:
        import httpx
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.post(analyzer_url.rstrip("/") + "/analyze",
                             json={"text": text, "language": "en",
                                   "entities": list(PII_ENTITIES)})
            if r.status_code != 200:
                return None
            fynd = r.json()
            if not isinstance(fynd, list):
                return None
            ut: dict[str, int] = {}
            for f in fynd:
                typ = str((f or {}).get("entity_type") or "?")
                ut[typ] = ut.get(typ, 0) + 1
            return ut
    except Exception:  # noqa: BLE001
        return None


async def maskera_meddelanden(msgs: list, analyzer_url: str, anonymizer_url: str,
                              timeout: float = 8.0) -> list | None:
    """Maska alla textinnehåll i en chat-messages-lista. None om NÅGOT led misslyckades.

    Allt-eller-inget med flit: en delvis maskad prompt ser skyddad ut men är det inte.
    """
    ut: list = []
    for m in msgs:
        innehall = m.get("content")
        ny = dict(m)
        if isinstance(innehall, str):
            maskad = await maskera_text(innehall, analyzer_url, anonymizer_url, timeout)
            if maskad is None:
                return None
            ny["content"] = maskad
        elif isinstance(innehall, list):
            # Skärmdumpar (2026-10-21): text-delarna maskas som vanligt, bild-delarna går
            # igenom orörda — en bild kan inte maskas här. Skyddet för bilden är att den bara
            # skickas i öppna läget, med en påminnelse till användaren (generate.py).
            delar = []
            for d in innehall:
                if isinstance(d, dict) and d.get("type") == "text":
                    maskad = await maskera_text(str(d.get("text") or ""), analyzer_url, anonymizer_url, timeout)
                    if maskad is None:
                        return None
                    delar.append({**d, "text": maskad})
                elif isinstance(d, dict) and d.get("type") == "image_url":
                    delar.append(d)
                else:
                    return None      # okänd del → guardrailen
            ny["content"] = delar
        else:
            return None
        ut.append(ny)
    return ut
