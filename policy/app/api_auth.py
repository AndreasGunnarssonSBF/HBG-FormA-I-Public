"""Auth-lager för det publika API:et — S1 i PLAN_Publikt_API_FormAI.md.

Grinden mellan `formaapi.formai.example` och tjänsterna bakom. Tre saker händer här, i denna
ordning, på varje anrop mot `/v1/*`:

1. **Vem?** Bearer-nyckeln slås upp i `api_keys.verify()`.
2. **Hur mycket?** Nyckelns rate limit räknas i `ratelimit.check()`.
3. **Vad?** Endpointens scope kontrolleras mot nyckelns scopes.

Ordningen är medveten. Rate limit ligger FÖRE scope-kollen: den som hamrar med fel scope
ska mötas av taket, inte av en gratis 403-loop. Nyckeluppslaget ligger först, eftersom
taket är per nyckel och därför inte kan mätas innan vi vet vilken nyckel det är.

## Varför en egen nyckelkontroll och inte Cloudflare Access (PLAN §4a)

Access kräver en *mänsklig* inloggning — ett program får en HTML-inloggningssida i stället
för JSON. Access service tokens fungerar tekniskt, men måste skapas manuellt i Zero Trust
(vår Cloudflare-token får DNS + tunnel-ingress, inte Access), vilket hade flyttat
admin-godkännandet ut ur FormA(I). Därför: `/v1/*` går utanför Access, och DENNA fil är
enda grinden. Den är skriven fail-closed genom hela kedjan — saknad header, okänd nyckel,
trasig nyckel, spärrad, utgången, fel scope och för många anrop leder alla till avslag,
och inget fall faller igenom till "tillåt".

## Felformat

Alla avslag ser likadana ut (PLAN §6), så en konsument kan felsöka utan att gissa:

    {"error": {"code": "forbidden", "message": "…", "request_id": "…"}}

`request_id` går igen i `X-Formai-Request-Id`-headern och i revisionsloggen — det är det
enda konsumenten behöver skicka med i en supportfråga för att vi ska hitta anropet.

## Mounting

`install_api_layer(app)` sätter både felhanteraren och revisionslogg-middlewaren.
Den anropas **inte** från `main.py` i S1: S1 lägger till lagret utan att röra en enda
befintlig kodväg, så driftsatt beteende är oförändrat tills S2 monterar `/v1`-routrarna.
Testerna monterar lagret på en egen FastAPI-app, precis som S2 kommer att göra.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from fastapi import Header, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from . import api_audit, api_keys, ratelimit
from .config import settings

#: Svarsheader med anropets id — nämn den i utvecklarportalen (S4).
REQUEST_ID_HEADER = "X-Formai-Request-Id"
RATE_LIMIT_HEADER = "X-RateLimit-Limit"
RATE_REMAINING_HEADER = "X-RateLimit-Remaining"

#: Hink i `ratelimit` — separerar API-trafik från framtida hinkar (t.ex. hårdare bildtak).
RATE_BUCKET = "api"

#: Avslagsorsak (`api_keys.VerifyResult.reason`) -> (HTTP-status, felkod, meddelande).
#: `unknown`, `revoked` och `expired` får medvetet OLIKA meddelanden: det avslöjar inget
#: för en angripare (som ändå inte har en giltig nyckel), men sparar timmar för den
#: utvecklare vars nyckel bara gått ut.
_VERIFY_ERRORS: dict[str, tuple[int, str, str]] = {
    "missing": (401, "unauthorized",
                "Ingen API-nyckel. Skicka 'Authorization: Bearer formai_live_…'."),
    "malformed": (401, "unauthorized",
                  "Felaktigt nyckelformat. Nyckeln börjar med 'formai_live_'."),
    "unknown": (401, "invalid_key", "Okänd API-nyckel."),
    "revoked": (401, "key_revoked",
                "Nyckeln är spärrad. Kontakta FormA(I)-admin."),
    "expired": (401, "key_expired",
                "Nyckeln har gått ut. Ansök om förnyelse i FormA(I)."),
}


class ApiError(Exception):
    """Ett avslag som ska bli ett strukturerat JSON-fel.

    Egen exception-typ i stället för `HTTPException` med flit: felhanteraren nedan
    registreras bara för DENNA typ, så inget befintligt endpoint i policy-tjänsten byter
    svarsformat när lagret monteras.
    """

    def __init__(self, status_code: int, code: str, message: str,
                 *, outcome: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.outcome = outcome          # hamnar i revisionsloggen
        self.headers = headers or {}


@dataclass
class ApiCaller:
    """Den verifierade anroparen — det endpoints i S2 får in som beroende.

    Bär bara det ett endpoint behöver för att fatta rätt beslut: vem det är, vilka
    modeller klassen tillåter (`allowed_models`) och vilken scope som just godkändes.
    Nyckeln i klartext finns aldrig här.
    """
    key_id: str
    prefix: str
    consumer: str
    owner_email: str
    klass: str
    scopes: list[str]
    allowed_models: list[str]
    scope: str
    request_id: str
    rate_limit: int
    rate_remaining: int
    monthly_budget_usd: float
    litellm_key_alias: str | None = None
    record: dict = field(default_factory=dict, repr=False)


def request_id(request: Request) -> str:
    """Anropets id — skapas en gång per request och återanvänds.

    Ligger på `request.state` så att middleware, beroende och felhanterare alla pratar om
    samma anrop. Vi genererar det själva i stället för att lita på en inkommande header:
    en konsument ska inte kunna sätta (eller kollidera med) våra id:n i revisionsloggen.
    """
    rid = getattr(request.state, "formai_request_id", None)
    if not rid:
        rid = uuid.uuid4().hex[:16]
        request.state.formai_request_id = rid
    return rid


def _client_ip(request: Request) -> str | None:
    """Konsumentens IP genom kedjan cloudflared -> traefik.

    `CF-Connecting-IP` sätts av Cloudflare och är den enda vi litar på; annars första
    hoppet i `X-Forwarded-For`. Notera att en IP är en **personuppgift** — därför är
    loggningen avstängbar (`API_AUDIT_LOG_IP=false`) och rader gallras enligt
    `api_audit_retention_days`.
    """
    if not settings.api_audit_log_ip:
        return None
    cf = request.headers.get("CF-Connecting-IP")
    if cf:
        return cf.strip()
    xff = request.headers.get("X-Forwarded-For")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else None


def _bearer(authorization: str | None) -> tuple[str | None, str | None]:
    """Plocka ut nyckeln ur Authorization-headern. Returnerar (nyckel, felorsak).

    Bara `Bearer` accepteras (skiftlägesokänsligt schema). Vi stödjer medvetet INTE
    `X-Api-Key` eller nyckel i query-strängen: en nyckel i en URL hamnar i webbläsar-
    historik, proxy-loggar och Referer-headers, och då är den läckt.
    """
    raw = (authorization or "").strip()
    if not raw:
        return None, "missing"
    parts = raw.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        return None, "malformed"
    return parts[1].strip(), None


def _fail(request: Request, status: int, code: str, message: str, outcome: str,
          headers: dict[str, str] | None = None) -> ApiError:
    """Bygg ett avslag och lämna spår för revisionsloggen.

    Utfallet läggs på `request.state` innan felet kastas — middlewaren ser bara det
    färdiga svaret (401/403/429) och behöver denna markering för att kunna logga VARFÖR.
    """
    request.state.api_outcome = outcome
    return ApiError(status, code, message, outcome=outcome, headers=headers)


def require_scope(scope: str) -> Callable[..., Awaitable[ApiCaller]]:
    """Beroende-fabrik: kräver en giltig nyckel MED denna scope.

    Används i S2 som::

        @router.post("/v1/ai/chat/completions")
        async def chat(body: ChatIn, caller: ApiCaller = Depends(require_scope("ai:chat"))):
            ...

    Scopen valideras vid import-tid (inte vid första anropet): ett stavfel i en
    endpoint-dekorator ska stoppa tjänsten från att starta, inte tysta bort en behörighet
    i drift.
    """
    if scope not in api_keys.VALID_SCOPES:
        raise api_keys.ApiKeyError(
            f"Okänd scope i endpoint-definitionen: {scope!r}. "
            f"Tillåtna: {', '.join(sorted(api_keys.VALID_SCOPES))}"
        )

    async def dependency(request: Request,
                         authorization: str | None = Header(default=None)) -> ApiCaller:
        return await _authenticate(request, authorization, scope)

    return dependency


def require_key() -> Callable[..., Awaitable[ApiCaller]]:
    """Beroende som kräver en **giltig nyckel men ingen särskild behörighet**.

    Används av `/v1/openapi.json`: en konsument som redan har en nyckel ska kunna hämta
    schemat över vad den får göra, utan att vi hittar på en scope för "läsa dokumentation".
    Allt annat är identiskt — samma uppslag, samma rate limit, samma revisionsrad.
    """
    async def dependency(request: Request,
                         authorization: str | None = Header(default=None)) -> ApiCaller:
        return await _authenticate(request, authorization, None)

    return dependency


async def _authenticate(request: Request, authorization: str | None,
                        scope: str | None) -> ApiCaller:
    """Kedjan bakom både `require_scope` och `require_key`.

    `scope=None` hoppar över behörighetskontrollen — men INTE över något annat led. Att de
    två beroendena delar exakt denna kropp är avsiktligt: en säkerhetskontroll som finns i
    två kopior blir förr eller senare två olika kontroller.
    """
    rid = request_id(request)
    request.state.api_scope = scope

    raw_key, header_problem = _bearer(authorization)
    if header_problem:
        status, code, msg = _VERIFY_ERRORS[header_problem]
        raise _fail(request, status, code, msg, header_problem)

    result = api_keys.verify(raw_key)
    if not result.ok:
        request.state.api_key_prefix = result.prefix
        if result.record:
            request.state.api_key_id = result.record.get("id")
            request.state.api_consumer = result.record.get("consumer")
            request.state.api_klass = result.record.get("klass")
        status, code, msg = _VERIFY_ERRORS.get(
            result.reason or "unknown", _VERIFY_ERRORS["unknown"]
        )
        raise _fail(request, status, code, msg, result.reason or "unknown")

    rec = result.record or {}
    request.state.api_key_id = rec.get("id")
    request.state.api_key_prefix = rec.get("prefix")
    request.state.api_consumer = rec.get("consumer")
    request.state.api_klass = rec.get("klass")

    limit = int(rec.get("rate_limit_per_min") or 0)
    rate = ratelimit.check(RATE_BUCKET, rec.get("id"), limit)
    request.state.api_rate = rate
    if not rate.allowed:
        raise _fail(
            request, 429, "rate_limited",
            f"För många anrop ({limit}/min). Försök igen om {rate.retry_after} s.",
            "rate_limited",
            headers={"Retry-After": str(rate.retry_after)},
        )

    if scope is not None and not api_keys.has_scope(rec, scope):
        raise _fail(
            request, 403, "forbidden",
            f"Nyckeln saknar behörigheten '{scope}'. "
            f"Beviljade: {', '.join(rec.get('scopes') or []) or '(inga)'}.",
            "forbidden",
        )

    request.state.api_outcome = "ok"
    return ApiCaller(
        key_id=rec.get("id", ""),
        prefix=rec.get("prefix", ""),
        consumer=rec.get("consumer", ""),
        owner_email=rec.get("owner_email", ""),
        klass=rec.get("klass", ""),
        scopes=list(rec.get("scopes") or []),
        allowed_models=api_keys.allowed_models(rec.get("klass", "")),
        scope=scope or "",
        request_id=rid,
        rate_limit=rate.limit,
        rate_remaining=rate.remaining,
        monthly_budget_usd=float(rec.get("monthly_budget_usd") or 0.0),
        litellm_key_alias=rec.get("litellm_key_alias"),
        record=rec,
    )


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Gör ett `ApiError` till plattformens felformat (PLAN §6).

    Sätter också utfallet för revisionsraden. Det är viktigt att det görs HÄR och inte
    bara i `_fail()`: ett endpoint som nekar något efter en godkänd auth (t.ex. fel modell
    för dataklassen) hade annars loggats som `ok` med status 403 — och då blir loggen
    obrukbar just för de fall man vill följa upp.
    """
    assert isinstance(exc, ApiError)          # registreras bara för ApiError
    request.state.api_outcome = exc.outcome
    rid = request_id(request)
    headers = dict(exc.headers)
    headers[REQUEST_ID_HEADER] = rid
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message, "request_id": rid}},
        headers=headers,
    )


class ApiAuditMiddleware(BaseHTTPMiddleware):
    """Sätter svarsheaders och skriver EN revisionsrad per anrop mot prefixet.

    Ligger som middleware och inte i beroendet, av två skäl: den ser svarets status (som
    beroendet inte kan veta), och den fångar även anrop som aldrig nådde ett beroende —
    t.ex. 404 på en okänd `/v1`-väg, vilket är precis det mönster man vill se när någon
    skannar ytan.

    Allt utanför `prefix` passerar orört (inga headers, ingen rad, ingen overhead) — den
    befintliga plattformen ska inte märka att lagret finns.
    """

    def __init__(self, app, prefix: str | None = None):
        super().__init__(app)
        self.prefix = prefix or settings.api_path_prefix

    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith(self.prefix):
            return await call_next(request)

        rid = request_id(request)
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            # Oväntat fel i ett endpoint: logga att anropet skedde och låt felet gå
            # vidare till FastAPI:s vanliga 500-hantering. En saknad rad här hade
            # betytt att just de intressanta anropen försvann ur loggen.
            api_audit.log(
                request_id=rid, method=request.method, path=request.url.path,
                status=500, outcome="error",
                key_id=getattr(request.state, "api_key_id", None),
                prefix=getattr(request.state, "api_key_prefix", None),
                consumer=getattr(request.state, "api_consumer", None),
                klass=getattr(request.state, "api_klass", None),
                scope=getattr(request.state, "api_scope", None),
                duration_ms=int((time.monotonic() - started) * 1000),
                ip=_client_ip(request), user_agent=request.headers.get("user-agent"),
                detail="obehandlat undantag",
            )
            raise

        rate = getattr(request.state, "api_rate", None)
        response.headers[REQUEST_ID_HEADER] = rid
        if rate is not None and rate.limit > 0:
            response.headers[RATE_LIMIT_HEADER] = str(rate.limit)
            response.headers[RATE_REMAINING_HEADER] = str(max(0, rate.remaining))

        outcome = getattr(request.state, "api_outcome", None)
        if outcome is None:
            outcome = "ok" if response.status_code < 400 else "error"
        api_audit.log(
            request_id=rid, method=request.method, path=request.url.path,
            status=response.status_code, outcome=outcome,
            key_id=getattr(request.state, "api_key_id", None),
            prefix=getattr(request.state, "api_key_prefix", None),
            consumer=getattr(request.state, "api_consumer", None),
            klass=getattr(request.state, "api_klass", None),
            scope=getattr(request.state, "api_scope", None),
            duration_ms=int((time.monotonic() - started) * 1000),
            cost_usd=getattr(request.state, "api_cost_usd", None),
            ip=_client_ip(request), user_agent=request.headers.get("user-agent"),
        )
        return response


def install_api_layer(app, prefix: str | None = None) -> None:
    """Montera felhanterare + revisionslogg på en FastAPI-app.

    Anropas av S2 (och av testerna) — inte av `main.py` i S1. Se modulens docstring.
    """
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_middleware(ApiAuditMiddleware, prefix=prefix or settings.api_path_prefix)


def record_cost(request: Request, cost_usd: float | None) -> None:
    """Låt ett endpoint fylla i vad anropet kostade, så det hamnar i revisionsraden.

    Anropas av S2:s gateway-proxy när LiteLLM svarat med sin kostnad. Frivilligt: en
    endpoint utan kostnad (t.ex. `portfolio:read`) lämnar fältet tomt.
    """
    if cost_usd is None:
        return
    try:
        request.state.api_cost_usd = float(cost_usd)
    except (TypeError, ValueError):
        pass
