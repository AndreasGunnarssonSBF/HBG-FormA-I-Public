"""Den publika API-ytan `/v1/*` (S2) — vad en API-nyckel faktiskt öppnar.

Varje endpoint kräver EN scope, deklarerad i dekoratorn via `require_scope`. Det gör att
"vad ger scopen?" går att läsa rakt ur koden — samma fråga som `api_docs.py` besvarar i
ord för admin och utvecklare. Håll de två i synk: `api_docs.SCOPES[...]["endpoints"]` ska
lista precis vägarna nedan (testat i `test_api_docs.py`).

Två slags endpoints:

- **AI-vägarna** (`ai:*`) proxas till gatewayen med konsumentens virtuella nyckel
  (`api_proxy`). Modellen måste rymmas i nyckelklassens `allowed_models`.
- **Verksamhetsvägarna** (register, behov, matchning, klassning) anropar samma
  affärslogik som plattformens interna endpoints. Inga kopior — bara ett annat
  auth-lager framför.

Allt utanför `/v1` är oförändrat. Revisionsloggen och headers sköts av
`ApiAuditMiddleware`, som monteras av `install_api_layer(app)` i `main.py`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import api_openapi, api_proxy, classification, api_keys, match, needs, registry
from ..api_auth import ApiCaller, ApiError, record_cost, require_key, require_scope

router = APIRouter()


# ---------------------------------------------------------------------------
# Schemat — den maskinläsbara beskrivningen (S4)
# ---------------------------------------------------------------------------

@router.get("/v1/openapi.json")
async def openapi_schema(caller: ApiCaller = Depends(require_key())) -> dict:
    """OpenAPI-schema över hela `/v1`, med vilken behörighet varje väg kräver.

    Kräver en giltig nyckel men ingen särskild behörighet: den som redan har en nyckel ska
    kunna hämta beskrivningen av vad den får göra. Tanken är att konsumentens egen AI läser
    schemat och skriver klienten — det är den snabbaste vägen från nyckel till integration.
    """
    return api_openapi.spec()


def _gateway_key(caller: ApiCaller) -> str:
    """Konsumentens virtuella gateway-nyckel, eller ett begripligt fel.

    En nyckel utan gateway-koppling kan uppstå om AI-scopes beviljats medan gatewayen var
    otillgänglig, eller om nyckeln spärrats och kopplingen städats bort. Fail-closed: vi
    lånar aldrig masternyckeln eller någon annan konsuments nyckel.
    """
    key = api_keys.gateway_key_for(caller.key_id)
    if not key:
        raise ApiError(
            503, "gateway_key_missing",
            "Nyckeln saknar koppling till AI-gatewayen. Kontakta FormA(I)-admin — "
            "nyckeln behöver utfärdas om.",
            outcome="error",
        )
    return key


async def _forward(path: str, payload: dict, *, caller: ApiCaller,
                   request: Request) -> dict:
    """Proxa till gatewayen och översätt dess fel till plattformens felformat.

    Utan denna översättning hade ett gateway-fel blivit ett 500 utan felkod — konsumenten
    hade inte kunnat se om felet var deras (okänd modell, för långt anrop) eller vårt.
    """
    try:
        data, kostnad = await api_proxy.forward(path, payload,
                                               gateway_key=_gateway_key(caller))
    except api_proxy.GatewayError as exc:
        raise ApiError(exc.status_code, "gateway_error", str(exc),
                       outcome="error") from exc
    record_cost(request, kostnad)
    return data


def _check_model(caller: ApiCaller, model: str | None) -> str:
    """Modellvalet mot nyckelns dataklass. Tom modell -> klassens standardmodell.

    Det är HÄR klassningen blir konkret för en API-konsument: en intern nyckel kan inte
    välja en molnmodell, hur gärna den än vill.
    """
    vald = (model or "").strip()
    if not vald:
        beslut = classification.decide_model(caller.klass)
        return beslut.default_model
    if vald not in caller.allowed_models:
        raise ApiError(
            403, "model_not_allowed",
            f"Modellen '{vald}' är inte tillåten för dataklass '{caller.klass}'. "
            f"Tillåtna: {', '.join(caller.allowed_models)}.",
            outcome="forbidden",
        )
    return vald


# ---------------------------------------------------------------------------
# ai:chat
# ---------------------------------------------------------------------------

class ChatIn(BaseModel):
    """Delmängd av OpenAI:s chat-format. Okända fält skickas vidare oförändrade."""
    model: str | None = None
    messages: list[dict]
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = None

    model_config = {"extra": "allow"}


@router.post("/v1/ai/chat/completions")
async def chat_completions(
    body: ChatIn,
    request: Request,
    caller: ApiCaller = Depends(require_scope("ai:chat")),
):
    """Chatt/completions mot organisationens modeller. OpenAI-kompatibelt format.

    Sätt `"stream": true` för att få svaret som SSE, precis som mot OpenAI — då kan
    befintliga klientbibliotek användas oförändrade genom att bara byta `base_url`.
    """
    model = _check_model(caller, body.model)
    payload = api_proxy.prepare_payload(
        body.model_dump(exclude_none=True), model=model, end_user=caller.key_id)

    if body.stream:
        # Kostnaden går inte att läsa ur en ström vi inte tolkar — revisionsraden får
        # kostnad NULL, och sanningen om spend ligger i gatewayen per virtuell nyckel.
        stream = api_proxy.forward_stream("/chat/completions", payload,
                                          gateway_key=_gateway_key(caller))
        return StreamingResponse(stream, media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store",
                                          "X-Accel-Buffering": "no"})

    return await _forward("/chat/completions", payload, caller=caller, request=request)


# ---------------------------------------------------------------------------
# ai:embed
# ---------------------------------------------------------------------------

class EmbedIn(BaseModel):
    input: str | list[str]
    model: str | None = None

    model_config = {"extra": "allow"}


@router.post("/v1/ai/embeddings")
async def embeddings(
    body: EmbedIn,
    request: Request,
    caller: ApiCaller = Depends(require_scope("ai:embed")),
):
    """Embeddings för egen sökning/RAG. Lokal modell (`formai-embed`) som standard."""
    from ..config import settings
    model = (body.model or settings.embeddings_model).strip()
    if model not in caller.allowed_models and model != settings.embeddings_model:
        raise ApiError(403, "model_not_allowed",
                       f"Modellen '{model}' är inte tillåten för din nyckel.",
                       outcome="forbidden")
    payload = api_proxy.prepare_payload(
        body.model_dump(exclude_none=True), model=model, end_user=caller.key_id)
    return await _forward("/embeddings", payload, caller=caller, request=request)


# ---------------------------------------------------------------------------
# ai:image
# ---------------------------------------------------------------------------

class ImageIn(BaseModel):
    prompt: str
    size: str = "1024x1024"
    n: int = 1


@router.post("/v1/ai/images")
async def images(
    body: ImageIn,
    request: Request,
    caller: ApiCaller = Depends(require_scope("ai:image")),
):
    """Bildgenerering. Dyrast per anrop av allt API:et erbjuder — håll taket lågt.

    `n` begränsas till 1 här: ett anrop som råkar begära tio bilder är tio gånger
    kostnaden, och rate limit räknar anrop, inte bilder.
    """
    from ..config import settings
    if body.n != 1:
        raise ApiError(422, "invalid_request",
                       "Bara en bild per anrop (n=1) — kostnadsskydd.", outcome="error")
    model = settings.image_model
    if model not in caller.allowed_models:
        raise ApiError(403, "model_not_allowed",
                       f"Bildmodellen är inte tillåten för dataklass '{caller.klass}'. "
                       "Bildgenerering kräver en nyckel klassad som öppen.",
                       outcome="forbidden")
    payload = api_proxy.prepare_payload(
        {"prompt": body.prompt, "size": body.size, "n": 1},
        model=model, end_user=caller.key_id)
    return await _forward("/images/generations", payload, caller=caller, request=request)


# ---------------------------------------------------------------------------
# classify
# ---------------------------------------------------------------------------

class KlassIn(BaseModel):
    text: str


@router.post("/v1/klassning")
async def klassning(
    body: KlassIn,
    caller: ApiCaller = Depends(require_scope("classify")),
) -> dict:
    """Vilken dataklass hör texten till, och vilka modeller tillåter den klassen?

    Kör helt lokalt (regler + signalord), kostar inget och sparar inget.
    """
    signaler = classification.detect_signals(body.text)
    hittad = classification.extract_classification(body.text)
    klass = (hittad.value if hittad else None) or (
        "personuppgift" if signaler.get("personal") or signaler.get("sensitive") else None)
    if signaler.get("sensitive"):
        klass = "känslig"
    beslut = classification.decide_model(klass)
    return {
        "klass": beslut.klass.value if beslut.klass else None,
        "signaler": signaler,
        "allowed_models": beslut.allowed_models,
        "default_model": beslut.default_model,
        "reason": beslut.reason,
    }


# ---------------------------------------------------------------------------
# portfolio:read
# ---------------------------------------------------------------------------

@router.get("/v1/registry")
async def v1_registry(
    klass: str | None = None,
    status: str | None = None,
    q: str | None = None,
    caller: ApiCaller = Depends(require_scope("portfolio:read")),
) -> dict:
    """AI-registret — kodkända appar. Samma innehåll som plattformens `/registry`."""
    return {"entries": registry.list_entries(klass, status, q, "kodkanda"),
            "counts": registry.counts("kodkanda")}


@router.get("/v1/needs")
async def v1_needs(
    status: str | None = None,
    q: str | None = None,
    caller: ApiCaller = Depends(require_scope("portfolio:read")),
) -> dict:
    """Behovsregistret."""
    return {"needs": needs.list_needs(status, q)}


@router.get("/v1/needs/{need_id}")
async def v1_need(
    need_id: str,
    caller: ApiCaller = Depends(require_scope("portfolio:read")),
) -> dict:
    n = needs.get(need_id)
    if not n:
        raise ApiError(404, "not_found", "Okänt behov.", outcome="error")
    return n


# ---------------------------------------------------------------------------
# portfolio:write
# ---------------------------------------------------------------------------

class NeedIn(BaseModel):
    titel: str
    beskrivning: str = ""
    omrade: str = ""
    agare: str = ""
    nyckelord: list[str] | str | None = None
    status: str = "aktiv"


@router.post("/v1/needs")
async def v1_need_add(
    body: NeedIn,
    caller: ApiCaller = Depends(require_scope("portfolio:write")),
) -> dict:
    """Lägg till ett behov. Avsändaren skrivs in som ägare om inget anges — en post
    utan avsändare går inte att följa upp."""
    try:
        rec = needs.add(body.titel, body.beskrivning, body.omrade,
                        body.agare or f"API: {caller.consumer}", body.nyckelord, body.status)
    except ValueError as e:
        raise ApiError(422, "invalid_request", str(e), outcome="error") from e
    return {"ok": True, "need": rec}


class MatchIn(BaseModel):
    text: str
    sources: list[str] | None = None
    top_k: int = 5
    min_score: float = 0.08


@router.post("/v1/match")
async def v1_match(
    body: MatchIn,
    caller: ApiCaller = Depends(require_scope("portfolio:write")),
) -> dict:
    """Matcha en signal (trend, nyhet, utlysning) mot behov och byggda appar.

    Transparent metod: varje träff motiveras med matchade termer och poäng.
    """
    return match.match(body.text, body.sources, body.top_k, body.min_score)
