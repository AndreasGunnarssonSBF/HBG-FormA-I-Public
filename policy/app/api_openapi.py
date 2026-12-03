"""OpenAPI-schema för det publika API:et (S4).

Det här är vad PLAN §3 pekade ut som den egentliga poängen med "snabb setup" 2026: när
API:et beskrivs **maskinläsbart** kan konsumentens egen AI läsa schemat och skriva
integrationen på minuter. Portalen (`api_portal_page.py`) är för människan; den här filen
är för maskinen.

## Varför inte tjänstens vanliga `/openapi.json`

FastAPI genererar automatiskt ett schema över **alla** endpoints i policy-tjänsten —
admin-sidor, samtyckesgrindar, klassningsadministration, gallring. Det är internt och ska
inte beskrivas för externa konsumenter. Vi bygger därför ett eget schema ur **bara
`api_v1`-routerns rutter**, med:

- `servers` satt till den publika hosten, så ett genererat klientbibliotek pekar rätt direkt.
- `bearerAuth` som säkerhetsschema (samma nyckel överallt).
- **vilken behörighet varje väg kräver**, både som text i beskrivningen och som
  `x-formai-scope`. Scopen hämtas ur `api_docs.SCOPES` — samma källa som admin-sidan och
  ansökningsformuläret, och den som testet redan vaktar mot de faktiska rutterna.
- felkoderna beskrivna en gång, i info-texten, i stället för per endpoint.

Schemat serveras på två ställen (samma innehåll):

- `GET /api/openapi.json` — bakom SSO, för en medarbetare som utvecklar.
- `GET /v1/openapi.json` — med API-nyckel, så en konsuments agent kan hämta det själv.
"""
from __future__ import annotations

from fastapi.openapi.utils import get_openapi

from . import api_docs
from . import adresser

#: Publik bas-URL. Konstant med flit: schemat ska peka på maskinvägen, inte på den
#: SSO-skyddade hosten som en klient aldrig kommer förbi.
PUBLIC_BASE_URL = adresser.FORMAAPI

API_VERSION = "1.0.0"

_BESKRIVNING = adresser.fyll(f"""
FormA(I):s publika API — [[ORG_GENITIV]] styrda AI-lager.

**Nyckel:** varje anrop kräver `Authorization: Bearer formai_live_…`. Nycklar beviljas av en
FormA(I)-admin efter ansökan på `https://forma.formai.example/api/ansok` (organisationens inloggning).
Nyckeln visas en enda gång vid godkännandet.

**Vad nyckeln får göra** styrs av två saker:

1. **Behörigheter (scopes)** — vilka vägar som är öppna. Står per väg nedan.
2. **Dataklass** — vilka modeller som är tillåtna. `öppen` får molnmodeller; `intern`,
   `personuppgift` och `känslig` är låsta till den lokala modellen. Klassen sätts av admin
   vid godkännandet, inte av anroparen. Fel modell för klassen ger `403 model_not_allowed`.

**Tak:** anrop per minut (`X-RateLimit-Limit` / `X-RateLimit-Remaining` i svaret) och en
månadsbudget i gatewayen. Över taket: `429` med `Retry-After`.

**Fel** har alltid samma form:

```json
{{"error": {{"code": "forbidden", "message": "…", "request_id": "…"}}}}
```

| Status | `code` | Betyder |
|---|---|---|
| 401 | `unauthorized` | Ingen nyckel, eller fel format |
| 401 | `invalid_key` | Okänd nyckel |
| 401 | `key_revoked` | Nyckeln är spärrad — kontakta admin |
| 401 | `key_expired` | Nyckeln har gått ut — ansök om förnyelse |
| 403 | `forbidden` | Nyckeln saknar behörigheten för vägen |
| 403 | `model_not_allowed` | Modellen är inte tillåten för nyckelns dataklass |
| 422 | `invalid_request` | Felaktig indata |
| 429 | `rate_limited` | För många anrop, eller kvot slut |
| 502 | `gateway_error` | AI-gatewayen svarade fel |

`request_id` går igen i svarsheadern `X-Formai-Request-Id`. Skicka det vid en supportfråga —
det är det enda vi behöver för att hitta anropet i revisionsloggen.

**Loggning:** vi loggar metadata om varje anrop (vem, vilken väg, status, kostnad) men
**aldrig innehållet** — ingen prompt, inget svar, ingen request-body.

**Chatten är OpenAI-kompatibel.** Ett befintligt program kan peka om `base_url` till
`{PUBLIC_BASE_URL}/v1/ai` och byta nyckel, utan andra ändringar.
""").strip()


def _scope_by_endpoint() -> dict[str, str]:
    """`"POST /v1/ai/chat/completions" -> "ai:chat"`, byggt ur scope-katalogen.

    Vändningen är avsiktligt härledd i stället för skriven för hand: `test_api_docs.py`
    vaktar redan att katalogens endpoints är exakt de rutter som finns i koden, så den här
    tabellen kan inte glida iväg utan att ett test faller.
    """
    ut: dict[str, str] = {}
    for scope, info in api_docs.SCOPES.items():
        for ep in info.get("endpoints") or []:
            ut[ep] = scope
    return ut


def spec() -> dict:
    """Bygg schemat. Anropas per request — billigt, och alltid i synk med koden."""
    from .routers import api_v1

    schema = get_openapi(
        title="FormA(I) publikt API",
        version=API_VERSION,
        description=_BESKRIVNING,
        routes=api_v1.router.routes,
        servers=[{"url": PUBLIC_BASE_URL, "description": "Produktion (maskinvägen)"}],
    )

    # Nyckeln: ett säkerhetsschema, globalt påslaget. Ingen väg är öppen utan nyckel.
    schema.setdefault("components", {}).setdefault("securitySchemes", {})["bearerAuth"] = {
        "type": "http",
        "scheme": "bearer",
        "description": "API-nyckel från FormA(I): `Authorization: Bearer formai_live_…`",
    }
    schema["security"] = [{"bearerAuth": []}]

    # Vilken behörighet varje väg kräver — i klartext OCH maskinläsbart.
    scopes = _scope_by_endpoint()
    for vag, metoder in schema.get("paths", {}).items():
        for metod, op in metoder.items():
            if metod.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue
            nyckel = f"{metod.upper()} {vag}"
            if nyckel in api_docs.SCOPE_FRIA_ENDPOINTS:
                befintlig = (op.get("description") or "").strip()
                op["description"] = (
                    befintlig
                    + "\n\n**Kräver:** giltig nyckel, ingen särskild behörighet."
                ).strip()
                continue
            scope = scopes.get(nyckel)
            if not scope:
                continue
            info = api_docs.scope_info(scope)
            op["x-formai-scope"] = scope
            rader = [
                (op.get("description") or "").strip(),
                f"**Kräver behörighet:** `{scope}` — {info['titel']}.",
                f"**Kostnad:** {info['kostnad']}",
            ]
            op["description"] = "\n\n".join(r for r in rader if r)
    return schema
