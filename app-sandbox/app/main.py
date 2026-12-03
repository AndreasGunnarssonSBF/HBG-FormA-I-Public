"""app-sandbox (F-40) — kör, sparar och delar de byggda apparna.

Vad den GÖR (implementerat):
- Registrerar/publicerar appar och **provisionerar deras datalager** via formai-data
  (F-41); projektnyckeln lagras serverside.
- **Serverar den byggda appen** (statisk SPA) på /app/<projekt-id>/ — appen sparas
  på 'projekt'-volymen och överlever omstart.
- **Data-proxy** /app/<id>/data/* → formai-data med nyckeln injicerad serverside
  (nyckeln når aldrig webbläsaren). En app når bara sitt eget datalager.
- **Livscykel:** arkivera inaktiva appar (TTL) och auto-återuppta vid åtkomst.

Endpoints är uppdelade i domän-routrar under `app/routers/` (ren refaktor
2026-07-01 — se PLAN_refaktor_main_routers.md):
  * manage  — publicering, bygge, generering, listning, livscykel, egress, obs.
  * sharing — delning (F-43) + Traefik forward-auth-grind.
  * runtime — allt under /app/<id>/ (peer/data/files/me/ai + statisk servering).

VIKTIGT: `runtime` inkluderas SIST — den äger catch-all-serveringen
/app/{project_id}/{path:path} som annars skulle skugga de specifika /app/-routerna.
"""
from __future__ import annotations

import os
import traceback

# F-SAK-12 (2026-11-21): policy kör inte längre som root, utan som uid 10003 med
# app-sandboxens grupp (1000). Policy skriver project.md i appkatalogerna (dataklass,
# översikt) – därför måste det app-sandbox skapar vara gruppskrivbart. Gruppen 1000 är
# bara app-sandbox själv, formai-data/byggen (samma uid) och policy.
os.umask(0o002)

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse

from . import obslog as _obslog
from . import routers
from . import ursprung, vendor

app = FastAPI(title="app-sandbox", version="0.1.0")


def _korta_ramar(exc: BaseException, antal: int = 6) -> str:
    """De innersta stackramarna som 'File "app/x.py", line N, in f' — utan källkodsrader
    och lokala värden. Det är det felfixaren behöver för att hitta felet, och inget mer."""
    ramar = traceback.extract_tb(exc.__traceback__)[-antal:]
    ut = []
    for r in ramar:
        fil = r.filename.replace("\\", "/")
        if "/site-packages/" in fil:
            fil = "site-packages/" + fil.split("/site-packages/", 1)[1]
        elif "/app/app/" in fil:
            fil = "app/" + fil.split("/app/app/", 1)[1]
        ut.append(f'File "{fil}", line {r.lineno}, in {r.name}')
    return "\n".join(ut)


@app.exception_handler(Exception)
async def _ohanterat_fel(request: Request, exc: Exception) -> JSONResponse:
    """Ohanterade undantag (500) hamnade tidigare bara som en traceback i docker-loggen,
    som roteras vid omstart. Nu loggas de i obslog som kind=server, med ett fel-id som
    användaren ser, och skickas vidare till AI-felfixaren (se obslog._till_felfixaren).

    Sammanhanget är ROUTENS MALL (/apps/{project_id}/build), inte den faktiska sökvägen —
    då följer inga id:n med, och samma fel på olika appar blir samma fel."""
    route = request.scope.get("route")
    mall = getattr(route, "path", None) or "?"
    eid = _obslog.log_event(
        "server",
        level="error",
        stage=f"{request.method} {mall}",
        message=f"{type(exc).__name__}: {exc}",
        stack=_korta_ramar(exc),
    )
    return JSONResponse(status_code=500,
                        content={"detail": "Internt fel i servern.", "error_id": eid})


class UtkastOmskrivning:
    """Utkastläget (2026-10-12): en app i förhandsvisningen ligger på /app/<id>/_utkast/,
    så dess relativa anrop blir /app/<id>/_utkast/data/…, …/_utkast/ai/chat osv. Skriv om
    dem till de VANLIGA sökvägarna innan routningen — samma data, samma behörighetskontroll,
    ingen andra uppsättning endpoints att hålla i synk. Statiska filer (js/css/bilder) rörs
    inte; de serveras ur utkastet av runtime.serve_utkast."""

    _API = ("data", "files", "me", "paminnelser", "ai", "peer", "rum", "bevakning", "extern", "fn")

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            path = scope.get("path", "")
            delar = path.split("/", 5)   # ['', 'app', '<id>', '_utkast', '<api>', ...]
            if (len(delar) >= 5 and delar[1] == "app" and delar[3] == "_utkast"
                    and delar[4] in self._API):
                ny = "/".join(delar[:3] + delar[4:])
                scope = {**scope, "path": ny, "raw_path": ny.encode("utf-8")}
                # Serverfunktioner (2026-11-22): samma väg, men UTKASTETS kod ska köras.
                # Märket sätts här, på servern; en klient kan inte sätta det själv.
                if delar[4] == "fn":
                    scope["forma_utkast"] = True
        await self.app(scope, receive, send)


class AppUrsprung:
    """Eget ursprung för appar (F-SAK-06, se ursprung.py). En app får ALDRIG serveras på
    en plattformsvärd (forma, skapa …): där skulle dess JavaScript köra som plattformen.
    GET/HEAD skickas vidare med 302 till appens egen värd, med samma sökväg. Gamla
    länkar, QR-koder och förhandsvisningen i Skapa fungerar därför oförändrade. Övriga
    metoder nekas (403), eftersom en omdirigerad POST tappar sin kropp.

    Delade bibliotek (/app/_vendor/) är inte en app och får passera. Interna anrop
    (app-sandbox:8090, testserver) rörs inte – de har ingen plattformsvärd.

    Plattformens egna knappar i Mina appar (Dela, Överlåt, delningslistan, Publik, sänk
    åtkomst, adminens beslut) bor också under /app/<id>/ men är plattforms-API:er, inte
    appens innehåll. De släpps igenom på plattformsvärden (PLATTFORMSVAGAR). Utan det fick
    alla de knapparna 403 från 2026-11-21 till 2026-11-27."""

    # (metod, sökvägen efter /app/<id>/) – exakt matchning, endpoints i routers/sharing.py.
    PLATTFORMSVAGAR = frozenset({
        ("POST", "share"), ("DELETE", "share"), ("GET", "shares"), ("GET", "share/forslag"),
        ("POST", "overlat"), ("POST", "publish"), ("POST", "publish/decide"),
        ("POST", "atkomst/sank"),
    })

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            path = scope.get("path", "")
            delar = path.split("/", 3)          # ['', 'app', '<id>', 'resten']
            if len(delar) >= 3 and delar[1] == "app" and delar[2] and delar[2] != vendor.VENDOR_ID:
                host = dict(scope.get("headers") or []).get(b"host", b"").decode("latin-1")
                resten = delar[3].rstrip("/") if len(delar) > 3 else ""
                if (scope.get("method"), resten) in self.PLATTFORMSVAGAR:
                    await self.app(scope, receive, send)
                    return
                if ursprung.ar_plattformsvard(host):
                    if scope.get("method") in ("GET", "HEAD"):
                        raw = (scope.get("raw_path") or path.encode("utf-8")).decode("latin-1")
                        qs = (scope.get("query_string") or b"").decode("latin-1")
                        mal = ursprung.bas(delar[2]) + raw + (f"?{qs}" if qs else "")
                        svar = RedirectResponse(mal, status_code=302)
                    else:
                        svar = JSONResponse(status_code=403, content={
                            "detail": "Appar nås på sin egen adress: " + ursprung.bas(delar[2]) + "/"})
                    await svar(scope, receive, send)
                    return
        await self.app(scope, receive, send)


app.add_middleware(UtkastOmskrivning)
app.add_middleware(AppUrsprung)   # sist tillagd = yttersta lagret: körs före allt annat

# Ordningen är beteende-kritisk: manage/sharing FÖRE runtime (catch-all sist).
app.include_router(routers.extern.router)  # ./extern + /apps/_extern — före /apps/{id} och catch-allen
app.include_router(routers.fn.router)      # ./fn, /_fn och /apps/_fn — före /apps/{id} och catch-allen
app.include_router(routers.github.router)  # /apps/_import/github (import från GitHub) — före /apps/{id}
app.include_router(routers.manage.router)
app.include_router(routers.sharing.router)
app.include_router(routers.rum.router)     # ./rum — före catch-allen
app.include_router(routers.behorighet.router)  # behörighet per post (/apps/{id}/behorighet)
app.include_router(routers.dataimport.router)  # CSV-import till ./data (/apps/{id}/dataimport)
app.include_router(routers.runtime.router)


# Bakåtkompat-yta: endpoints flyttades till routrarna men vissa anropare (tester,
# ev. externa) når fortfarande symboler via `app.main.<x>` — t.ex.
# `monkeypatch.setattr(app.main.hd, "provision", ...)`. Vi re-exporterar samma
# modulobjekt/registret som routrarna delar (identiskt beteende, inget nytt tillstånd).
from . import ai_client as ai  # noqa: E402,F401
from . import builder  # noqa: E402,F401
from . import codereview  # noqa: E402,F401
from . import egress  # noqa: E402,F401
from . import generate  # noqa: E402,F401
from . import formaidata_client as hd  # noqa: E402,F401
from . import obslog  # noqa: E402,F401
from . import policy_client  # noqa: E402,F401
from ._common import reg  # noqa: E402,F401
from .config import settings  # noqa: E402,F401


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8090)
