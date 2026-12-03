"""formai-data (F-41) — internt CRUD-API över per-app SQLite-datalager.

AI-byggda appar lagrar/läser data här (formulärsvar, dashboard-data) i stället för
att koppla egna databaser. Varje projekt har ett eget, isolerat datalager.

Säkerhet (pilot):
- Admin-endpoints (provisionera/radera projekt) skyddas av X-Admin-Key om
  MASTER_KEY är satt.
- Dataåtkomst kräver X-Project-Key (projektets nyckel) när REQUIRE_PROJECT_KEY=true.
  Sandboxen (F-40) injicerar projektets nyckel så en app bara når sitt eget data.
- Internt på :8080, exponeras inte ut mot nätet.
"""
from __future__ import annotations

from fastapi import Body, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from .config import settings
from .store import Fragefel, Schemafel, Store, coerce, tolka_villkor

# Bakåtkompatibla namn (tester och äldre anropare).
_coerce = coerce


def _schemafel(e: Schemafel) -> JSONResponse:
    """422 med ett begripligt fel som appen kan visa, och alla fel som lista."""
    return JSONResponse({"detail": "Posten kunde inte sparas: " + "; ".join(e.fel), "fel": e.fel},
                        status_code=422)


def _villkor(request: Request) -> list:
    try:
        return tolka_villkor(dict(request.query_params))
    except Fragefel as e:
        raise HTTPException(status_code=400, detail=str(e)) from None

app = FastAPI(title="formai-data", version="0.1.0")
store = Store(settings.data_dir)


def _check_admin(x_admin_key: str | None) -> None:
    if settings.master_key and x_admin_key != settings.master_key:
        raise HTTPException(status_code=401, detail="Ogiltig admin-nyckel.")


def _check_project(project_id: str, x_project_key: str | None) -> None:
    if settings.require_project_key and not store.verify(project_id, x_project_key):
        raise HTTPException(status_code=401, detail="Ogiltig eller saknad projektnyckel.")


def _behorighet(request: Request) -> tuple[str | None, str | None, str | None]:
    """Behörighet per post (2026-11-20). Headrarna sätts BARA av app-sandbox, som har
    projektnyckeln; webbläsaren når aldrig formai-data. Returnerar (skapare, filter, vem):
    - skapare: vem som anropar — sparas på nya poster.
    - filter: bara poster med den skaparen får läsas/ändras (annars finns de inte).
    - vem: satt när samlingen har en regel; då får varje post `egen: true/false`."""
    h = request.headers
    skapare = (h.get("x-forma-skapare") or "").strip().lower() or None
    filt = h.get("x-forma-filter-skapare")
    filt = filt.strip().lower() if filt is not None else None
    vem = (skapare or "") if h.get("x-forma-egen-vy") == "1" else None
    return skapare, filt, vem


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


# ---- Admin: provisionering & radering -------------------------------------

@app.post("/v1/admin/projects/{project_id}")
async def provision_project(project_id: str, x_admin_key: str | None = Header(default=None)) -> dict:
    """Skapa (eller hämta) ett projekts datalager + nyckel. Idempotent.
    Anropas av app-sandboxen (F-40) när en app skapas; nyckeln injiceras i appen."""
    _check_admin(x_admin_key)
    return store.provision(project_id)


@app.delete("/v1/admin/projects/{project_id}")
async def delete_project(project_id: str, x_admin_key: str | None = Header(default=None)) -> dict:
    """Radera ett projekts hela datalager + nyckel (per-app radering)."""
    _check_admin(x_admin_key)
    return {"deleted": store.delete_project(project_id)}


# ---- Del C5: schema per samling (sätts av app-sandbox vid bygget, admin-nyckel) ----
@app.get("/v1/admin/projects/{project_id}/scheman")
async def visa_scheman(project_id: str, x_admin_key: str | None = Header(default=None)) -> dict:
    _check_admin(x_admin_key)
    return {"scheman": store.scheman(project_id)}


@app.put("/v1/admin/projects/{project_id}/scheman")
async def satt_scheman(project_id: str, body: dict = Body(default={}),
                       x_admin_key: str | None = Header(default=None)) -> dict:
    """Ersätt appens scheman. Kräver admin-nyckeln: appen själv (via data-proxyn) kan
    aldrig ändra sitt schema, bara bygget."""
    _check_admin(x_admin_key)
    try:
        return {"scheman": store.satt_scheman(project_id, body.get("scheman") or {})}
    except Fragefel as e:
        raise HTTPException(status_code=400, detail=str(e)) from None


# ---- Filer: binär lagring per app (Fas 3) ---------------------------------
# OBS: dessa _files-routes MÅSTE registreras FÖRE den generiska /{collection}-routen
# nedan, annars fångas "_files" som ett collection-namn.
MAX_FILE_BYTES = 15 * 1024 * 1024  # 15 MB/fil (BLOB i per-app SQLite)


@app.post("/v1/{project_id}/_files")
async def upload_file(
    project_id: str,
    request: Request,
    x_filename: str | None = Header(default=None),
    x_project_key: str | None = Header(default=None),
) -> dict:
    """Ta emot en fil (RÅ body, ej multipart). Filnamn i X-Filename, typ i Content-Type."""
    _check_project(project_id, x_project_key)
    body = await request.body()
    if len(body) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="Filen är för stor (max 15 MB).")
    ct = request.headers.get("content-type") or "application/octet-stream"
    return store.save_file(project_id, x_filename or "fil", ct, body)


@app.get("/v1/{project_id}/_files")
async def list_files_ep(project_id: str, x_project_key: str | None = Header(default=None)) -> dict:
    _check_project(project_id, x_project_key)
    return {"files": store.list_files(project_id)}


@app.get("/v1/{project_id}/_files/{file_id}")
async def download_file(project_id: str, file_id: str, x_project_key: str | None = Header(default=None)):
    _check_project(project_id, x_project_key)
    rec = store.get_file(project_id, file_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Filen finns inte.")
    return Response(
        content=rec["blob"], media_type=rec["content_type"],
        headers={"Content-Disposition": f'inline; filename="{rec["name"]}"',
                 "Cache-Control": "private, max-age=300"},
    )


@app.delete("/v1/{project_id}/_files/{file_id}")
async def delete_file_ep(project_id: str, file_id: str, x_project_key: str | None = Header(default=None)) -> dict:
    _check_project(project_id, x_project_key)
    if not store.delete_file(project_id, file_id):
        raise HTTPException(status_code=404, detail="Filen finns inte.")
    return {"deleted": True}


# ---- Data: CRUD över collections (JSON-dokument) --------------------------

@app.post("/v1/{project_id}/_batch")
async def batch(project_id: str, request: Request, body: dict = Body(default={}),
                x_project_key: str | None = Header(default=None)):
    """Del C6: flera ändringar i en transaktion. Före den generiska /{collection}-routen.
    app-sandbox bygger om operationerna med samlingarnas regler innan de når hit."""
    _check_project(project_id, x_project_key)
    skapare, _, _ = _behorighet(request)
    try:
        return {"resultat": store.batch(project_id, body.get("operationer"), skapad_av=skapare)}
    except Schemafel as e:
        return _schemafel(e)
    except Fragefel as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


@app.post("/v1/{project_id}/{collection}")
async def create_record(
    project_id: str,
    collection: str,
    request: Request,
    body: dict = Body(default={}),
    x_project_key: str | None = Header(default=None),
):
    _check_project(project_id, x_project_key)
    skapare, _, vem = _behorighet(request)
    try:
        return store.create(project_id, collection, body, skapad_av=skapare, vem=vem)
    except Schemafel as e:
        return _schemafel(e)


@app.get("/v1/{project_id}/_collections")
async def list_collections(project_id: str, x_project_key: str | None = Header(default=None)) -> dict:
    """Lista collections + antal poster (bra för dashboards)."""
    _check_project(project_id, x_project_key)
    return {"collections": store.collections(project_id)}


@app.get("/v1/{project_id}/{collection}")
async def list_records(
    project_id: str,
    collection: str,
    request: Request,
    limit: int = 100,
    offset: int = 0,
    x_project_key: str | None = Header(default=None),
) -> dict:
    """Lista poster. Extra query-parametrar tolkas som filter på data-fält: likhet
    (?status=klar), jämförelser (?belopp__gt=100, __gte, __lt, __lte, __ne, __in=a,b,
    __contains=text) och fritext (?q=bygglov). order=<fält>&order_dir=asc|desc."""
    _check_project(project_id, x_project_key)
    qp = request.query_params
    _, filt, vem = _behorighet(request)
    return {"records": store.list(
        project_id, collection, limit, offset,
        order_by=qp.get("order"), order_dir=qp.get("order_dir", "desc"),
        bara_skapad_av=filt, vem=vem, villkor=_villkor(request), sok=qp.get("q"),
    )}


@app.get("/v1/{project_id}/{collection}/_sammanstall")
async def sammanstall(project_id: str, collection: str, request: Request,
                      x_project_key: str | None = Header(default=None)) -> dict:
    """Del C3: ?grupp=status (eller datum:manad) &summa=belopp&medel=…&min=…&max=…, med
    samma filter som listan. Före /{record_id}-routen."""
    _check_project(project_id, x_project_key)
    qp = request.query_params
    _, filt, _ = _behorighet(request)
    matt = {fn: [f for f in qp[fn].split(",") if f] for fn in ("summa", "medel", "min", "max") if qp.get(fn)}
    try:
        return store.sammanstall(project_id, collection, grupp=qp.get("grupp"), matt=matt,
                                 bara_skapad_av=filt, villkor=_villkor(request), sok=qp.get("q"))
    except Fragefel as e:
        raise HTTPException(status_code=400, detail=str(e)) from None


@app.get("/v1/{project_id}/{collection}/{record_id}")
async def get_record(
    project_id: str,
    collection: str,
    record_id: str,
    request: Request,
    x_project_key: str | None = Header(default=None),
) -> dict:
    _check_project(project_id, x_project_key)
    _, filt, vem = _behorighet(request)
    rec = store.get(project_id, collection, record_id, kraver_skapad_av=filt, vem=vem)
    if rec is None:
        raise HTTPException(status_code=404, detail="Posten finns inte.")
    return rec


@app.put("/v1/{project_id}/{collection}/{record_id}")
async def update_record(
    project_id: str,
    collection: str,
    record_id: str,
    request: Request,
    body: dict = Body(default={}),
    x_project_key: str | None = Header(default=None),
):
    _check_project(project_id, x_project_key)
    _, filt, vem = _behorighet(request)
    try:
        rec = store.update(project_id, collection, record_id, body, kraver_skapad_av=filt, vem=vem)
    except Schemafel as e:
        return _schemafel(e)
    if rec is None:
        raise HTTPException(status_code=404, detail="Posten finns inte.")
    return rec


@app.delete("/v1/{project_id}/{collection}/{record_id}")
async def delete_record(
    project_id: str,
    collection: str,
    record_id: str,
    request: Request,
    x_project_key: str | None = Header(default=None),
) -> dict:
    _check_project(project_id, x_project_key)
    _, filt, _ = _behorighet(request)
    if not store.delete(project_id, collection, record_id, kraver_skapad_av=filt):
        raise HTTPException(status_code=404, detail="Posten finns inte.")
    return {"deleted": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8080)
