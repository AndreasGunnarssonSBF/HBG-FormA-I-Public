"""Policy-tjänstens ingång. Endpoints är uppdelade i domän-routrar under
`app/routers/` (ren refaktor 2026-07-01 — se PLAN_refaktor_main_routers.md).
Denna fil skapar bara appen, monterar routrarna + MCP och håller inget eget
route-innehåll utöver kompositionen.

Router-ordningen påverkar inte beteendet: varje param-route (/x/{id}) ligger i
SAMMA router som sina specifika systrar, så ingen router kan skugga en annan."""
from __future__ import annotations

from fastapi import FastAPI

from . import routers
from .api_auth import install_api_layer

# MCP är ett TILLVAL (verktygsservern för bolt.diy), inte en del av plattformens kärna.
# Monteringen längre ned var redan skyddad med try/except — men importen låg utanför
# skyddet, så ett trasigt mcp-paket dödade hela policy-tjänsten innan skyddet nåddes:
# klassning, chatt, appar och allt annat föll med det.
#
# Det är inte hypotetiskt: `mcp_server.py` importerar `mcp.server.fastmcp`, som togs
# bort i mcp 2.0. Med `mcp>=1.2` utan tak hade nästa ombyggnad hämtat 2.x och tjänsten
# hade inte startat. Taket är satt i requirements.txt (genomlysningen 2026-09-08) —
# det här är andra spärren, så att ett tillval aldrig kan fälla kärnan igen.
try:
    from .mcp_server import mcp
except Exception:  # noqa: BLE001
    mcp = None

app = FastAPI(title="FORMAI Policy-tjänst", version="0.1.0")

# "Skicka till Fixa" (2026-11-20): skripttaggen sist i varje HTML-sida. Knappen syns bara
# när något går fel. Rör bara text/html — JSON och SSE passerar orört.
from .fixa_knapp import FixaKnappMiddleware  # noqa: E402

app.add_middleware(FixaKnappMiddleware)

# Publikt API (S2): felformat + revisionslogg för /v1/*. Middlewaren släpper igenom allt
# utanför prefixet orört, så plattformens övriga endpoints påverkas inte.
install_api_layer(app)

for _r in (
    routers.core.router,
    routers.classification.router,
    routers.reviews.router,
    routers.admin.router,
    routers.registry.router,
    routers.apps.router,
    routers.needs.router,
    routers.ethics.router,
    routers.gallring.router,
    routers.integrity.router,
    routers.automation.router,   # flödes-detektor + beställning av n8n-flöden
    routers.notify.router,       # notis-endpoint: n8n mejlar via plattformen
    routers.bevakning.router,    # /bevakning — omvärldsbevakning, självbetjäning (öppen del)
    routers.knowledge.router,
    routers.api_keys.router,     # ansökan + admin-godkännande (S2)
    routers.api_v1.router,       # den publika /v1-ytan (S2)
    routers.vem_ar_jag.router,   # /vem-ar-jag — testsida SSO + Graph (bara en person)
    routers.behovsprocess.router,  # /behov — behovsprocessen (AV som standard)
    routers.support.router,      # /support-api — supportportalens spärr och chattbot
    routers.profil.router,       # /profil — kommunprofilen för gränssnittet (paketeringen)
    routers.pages.router,
):
    app.include_router(_r)

# Driftlägets hälsovakt (2026-11-21): kör i bakgrunden från start, även när ingen tittar,
# så att fel syns i supportportalen innan användarna hittar dem. HALSA_VAKT=av stänger av.
# Startas vid import, inte med en startup-händelse: add_event_handler/on_event finns inte i
# alla FastAPI-versioner, och policy kör en enda uvicorn-process (ingen --workers/--reload).
from . import halsa  # noqa: E402

halsa.starta()


# Bakåtkompat-yta: endpoints flyttades till routrarna men vissa anropare
# (tester, ev. externa) når fortfarande symboler via `app.main.<x>` — t.ex.
# `monkeypatch.setattr(app.main.gateway, ...)`/`app.main.eneo...`. Vi re-exporterar därför samma
# modulobjekt som routrarna delar (identiskt beteende, inget nytt tillstånd).
from . import (  # noqa: E402,F401
    apps_overview,
    bias,
    classification,
    consent,
    eneo,
    gateway,
    ingest,
    match,
    needs,
    project_md,
    rag,
    redlines,
    registry,
    reviews,
    safety,
    sustainability,
    templates,
    transparency,
)


# MCP (SSE) monteras så bolt.diy kan nå verktygen som MCP-klient på /mcp.
# `mcp is None` = paketet gick inte att importera (se kommentaren vid importen).
# Tjänsten startar då ändå, utan /mcp.
if mcp is not None:
    try:
        app.mount("/mcp", mcp.sse_app())
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000)
