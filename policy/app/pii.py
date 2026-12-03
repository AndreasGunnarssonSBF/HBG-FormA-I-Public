"""Lokal PII-maskning före moln — så att strömningen överlever (policy-sidan).

⚠️ MÄTT, INTE GISSAT (2026-09-30, samma fynd som app-sandbox 2026-09-09): en AKTIV
Presidio-guardrail i LiteLLM buffrar hela svaret. Från policy, samma prompt:

    formai-frontier  guardrail på:  1 bit, första tecknet 6,2 s
    formai-frontier  guardrail av: 50 bitar, första tecknet 1,1 s
    formai-cloud  guardrail på:  1 bit, första tecknet 3,4 s
    formai-cloud  guardrail av: 63 bitar, första tecknet 1,4 s

Totaltiden är ungefär densamma — det är tystnaden som blir lång, och i chatten ser den
ut som att AI:n hängt sig. Orsaken är att guardrailen är aktiv, inte hur den slås på
(se DRIFTSATTNING_LOGG, "Strömningen i öppna lanen", commit 79bc146).

Därför maskar vi här, före anropet, och skickar då ingen guardrail. Samma Presidio-
sidecars och samma entiteter som guardrailen → samma utdata (<EMAIL_ADDRESS>,
<SE_PERSONNUMMER>, …). Skyddet är detsamma, bara ett steg tidigare.

FAIL-CLOSED: går maskningen inte att göra (sidecar nere, timeout, oväntat svar) skickar
anroparen guardrailen som förut. Då buffras strömmen igen — långsamt, men aldrig omaskat.

Systerfil: app-sandbox/app/pii.py (egen image, inget delat paket). Den är asynkron; den
här är synkron, eftersom policys gateway-anrop (rag_answer) är synkrona.
"""
from __future__ import annotations

import httpx

# Samma entiteter som guardrailen i litellm/config.yaml, PLUS de i ENDAST_CHATT. Håll
# listorna i takt: en entitet som står där men inte här skulle sluta maskas på den här
# vägen. tests/test_pii_strom.py jämför med guardrailen, och tests/test_pii_listor.py
# (2026-11-22) jämför dessutom med app-sandbox och med recognizers.yml.
PII_ENTITIES: tuple[str, ...] = (
    "SE_PERSONNUMMER", "EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD", "IBAN_CODE",
    "SE_TELEFONNUMMER",
    # P-1 (2026-11-22): gatuadresser, bara på chattvägen — inte i byggen eller apparnas
    # PII-larm (se presidio/recognizers.yml). policy/pii.py används av chattens gateway.
    "SE_ADRESS",
)
# Entiteter som bara chattvägen maskar, och som därför INTE står i guardrailen.
ENDAST_CHATT: tuple[str, ...] = ("SE_ADRESS",)


def maskera_text(text: str, analyzer_url: str, anonymizer_url: str, timeout: float = 8.0) -> str | None:
    """Maska PII i `text`. None = maskningen gick INTE att göra.

    None betyder aldrig "ingen PII hittades" — hittas inget returneras texten oförändrad.
    Skillnaden är hela poängen: anroparen måste kunna skilja "maskad" från "kunde inte
    maska" för att kunna falla tillbaka på gateway-guardrailen."""
    if not text or not text.strip():
        return text
    try:
        r = httpx.post(analyzer_url.rstrip("/") + "/analyze", timeout=timeout,
                       json={"text": text, "language": "en", "entities": list(PII_ENTITIES)})
        if r.status_code != 200:
            return None
        fynd = r.json()
        if not isinstance(fynd, list):
            return None
        if not fynd:
            return text              # ingen PII → oförändrad text, men maskningen KÖRDES
        r = httpx.post(anonymizer_url.rstrip("/") + "/anonymize", timeout=timeout,
                       json={"text": text, "analyzer_results": fynd})
        if r.status_code != 200:
            return None
        ut = r.json().get("text")
        return ut if isinstance(ut, str) else None
    except Exception:  # noqa: BLE001 — sidecar nere/långsam → anroparen faller tillbaka
        return None


def maskera_meddelanden(msgs: list, analyzer_url: str, anonymizer_url: str,
                        timeout: float = 8.0) -> list | None:
    """Maska alla textinnehåll i en messages-lista. None om NÅGOT led misslyckades.

    Allt-eller-inget med flit: en delvis maskad prompt ser skyddad ut men är det inte."""
    ut: list = []
    for m in msgs:
        innehall = m.get("content")
        if not isinstance(innehall, str):
            return None              # multimodalt innehåll maskas inte här → guardrailen
        maskad = maskera_text(innehall, analyzer_url, anonymizer_url, timeout)
        if maskad is None:
            return None
        ut.append({**m, "content": maskad})
    return ut
