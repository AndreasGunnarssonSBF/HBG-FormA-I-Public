"""Pseudonym per användare för kostnadsuppföljning i gatewayen (LiteLLM `end_user`).

VARFÖR INTE E-POSTEN: `user`-fältet i ett OpenAI-kompatibelt anrop vidarebefordras till
moln-leverantören (OpenAI/Anthropic). En kommun-e-post är personuppgift, och hela
klassningsarkitekturen finns just för att sådant inte ska lämna boxen. Vi skickar därför
ett stabilt HMAC-pseudonym — `formai-<12 hex>` — som LiteLLM loggar som `end_user` per
request. Då går kostnad per person att summera i VÅR databas utan att leverantören kan
se vem det är.

Vägen tillbaka (pseudonym → person) görs i rapporten genom att räkna ut samma HMAC för
kända e-postadresser. Deterministiskt så länge LLM_USER_SALT är oförändrat — BYT DEN
ALDRIG i efterhand, då bryts kopplingen till all historik.

Samma fil finns i policy/ och agent-fixer/ (separata images, inget delat paket).
LLM_USER_SALT måste ha SAMMA värde i alla tre, annars får samma person olika pseudonym
i olika spår.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os

# Okänd/oinloggad avsändare — ingen identitet fanns i kedjan. Egen bucket i stället för
# att tyst försvinna ur rapporten: en växande "formai-okand"-post betyder att någon väg
# glömt skicka vidare identiteten.
ANONYMOUS = "formai-okand"
# Systemjobb utan mänsklig avsändare (byggdagbok, klassning, städjobb). Skickas som
# `user` rakt igenom av pseudonym() — se genomsläppet nedan.
SYSTEM = "formai-system"
# Anrop via MCP-servern (agenter, n8n) — maskin, men egen bucket: en agent i loop är en
# annan sorts kostnad än ett systemjobb och ska kunna pekas ut separat.
MCP = "formai-mcp"

_SALT = (os.environ.get("LLM_USER_SALT") or "").strip()
if not _SALT:
    logging.getLogger(__name__).warning(
        "LLM_USER_SALT saknas — pseudonymerna blir gissningsbara ur en e-postadress "
        "(kommunens adressmönster är känt). Sätt LLM_USER_SALT i .env, samma värde i "
        "app-sandbox, policy och agent-fixer."
    )


def pseudonym(email: str | None) -> str:
    """Stabil pseudonym för en e-postadress. Tom/okänd adress → ANONYMOUS.

    Idempotent: ett värde som redan är en pseudonym (`formai-...`, t.ex. SYSTEM) skickas
    rakt igenom, så systemjobb kan skicka sin etikett i samma parameter.
    """
    e = (email or "").strip().lower()
    if not e:
        return ANONYMOUS
    if e.startswith("formai-"):
        return e
    return "formai-" + hmac.new(_SALT.encode("utf-8"), e.encode("utf-8"), hashlib.sha256).hexdigest()[:12]
