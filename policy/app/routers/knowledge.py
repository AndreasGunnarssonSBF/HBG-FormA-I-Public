"""Kunskapsmapp / RAG (F-42 + F-33) + lokal PDF/bild-extraktion (F-46).

BEHÖRIGHET (skärpt 2026-09-08, genomlysningens fynd #3): samtliga endpoints kräver
**admin**. Tidigare fanns ingen kontroll alls — `project_id` kom från sökvägen, så
vilken inloggad medarbetare som helst kunde:

  • läsa innehållet i en annan avdelnings kunskapsbas (`/query`, `/folders`), och
  • **skriva** i den (`/ingest`, `/ingest-file`).

Det andra är det värre. En kunskapsbas är indata till AI-svar — den som kan skriva i
någon annans bas kan påverka vad deras AI säger. Klassningen skyddar inte här: den
styr vilken modell som får användas, inte vem som får läsa eller skriva.

OANVÄND HTTP-YTA: vid genomlysningen hade dessa endpoints **ingen konsument alls** i
produkten. SharePoint-uppladdningen går via `/sharepoint/upload`, och intranäts- och
SharePoint-svaren använder `rag.py`/`ingest.py` som MODULER, inte över HTTP. Enda
anroparen är `policy/tests/test_ingest.py`. Admin-kravet bryter alltså ingenting —
och yta utan konsument är en kandidat för borttagning, se GENOMLYSNING_kod_2026-09-08.md.
"""
from __future__ import annotations

import asyncio
from urllib.parse import unquote

from fastapi import APIRouter, File, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel

from .. import classification, ingest, project_md, rag
from .._common import _require_admin

router = APIRouter()

_kb = rag.KnowledgeBase(rag.GatewayEmbedder())  # självbetjänad kunskapsmapp (F-42/F-33)


class IngestReq(BaseModel):
    doc: str
    text: str


class QueryReq(BaseModel):
    question: str
    k: int = 5


@router.post("/rag/{project_id}/{folder}/ingest")
async def rag_ingest(
    project_id: str,
    folder: str,
    body: IngestReq,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Indexera ett dokument i projektets kunskapsmapp. Klassningen läses ur
    project.md och styr lagringen: känslig → lokalt; öppen/intern → Eneo (när dess
    API bekräftats; lokalt tills dess)."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    content = project_md.read_project_md(project_id)
    klass = classification.extract_classification(content) if content else None
    return _kb.ingest(project_id, folder, body.doc, body.text, klass)


@router.post("/rag/{project_id}/{folder}/query")
async def rag_query(
    project_id: str,
    folder: str,
    body: QueryReq,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Hämta de mest relevanta avsnitten ur en kunskapsmapp (lokal vektorsökning)."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"results": _kb.query(project_id, folder, body.question, body.k)}


@router.get("/rag/{project_id}/folders")
async def rag_folders(
    project_id: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lista projektets kunskapsmappar + antal dokument/chunkar."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"folders": _kb.folders(project_id)}


# --- F-46: PDF/bild-läsning (lokal extraktion + OCR) --------------------------

@router.post("/extract")
async def extract(
    file: UploadFile = File(...),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Extrahera text ur PDF/bild/textfil — helt lokalt (pypdfium2 + Tesseract)."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    data = await file.read()
    try:
        result = ingest.extract_text(data, file.filename or "")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {"filename": file.filename, **result, "ocr_available": ingest.ocr_available()}


# Byggda appars ./dokument/text (app-sandbox) skickar hit. INTERN väg: /intern finns inte i
# Traefiks allowlist för policy, så den nås bara inifrån nätet (samma mönster som
# /classification/classify-app). Åtkomstkontrollen – vem som får använda appen – görs i
# app-sandbox före anropet. Inget sparas: bytes in, text ut.
MAX_DOKUMENT_BYTES = 25 * 1024 * 1024


@router.post("/intern/las-dokument")
async def intern_las_dokument(request: Request,
                              x_filename: str | None = Header(default=None)) -> dict:
    """Text ur PDF/bild/Word/textfil, med OCR på inskannade sidor – helt lokalt."""
    data = await request.body()
    if not data:
        raise HTTPException(status_code=422, detail="Ingen fil skickades.")
    if len(data) > MAX_DOKUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Filen är större än 25 MB.")
    namn = unquote(x_filename or "")
    # Innehållet avgör, inte bara namnet: en PDF utan rätt ändelse lästes annars som text.
    if data[:5] == b"%PDF-" and not namn.lower().endswith(".pdf"):
        namn = (namn or "dokument") + ".pdf"
    try:
        result = await asyncio.to_thread(ingest.extract_text, data, namn)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {**result, "ocr_available": ingest.ocr_available()}


@router.post("/rag/{project_id}/{folder}/ingest-file")
async def rag_ingest_file(
    project_id: str,
    folder: str,
    file: UploadFile = File(...),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Ladda upp en FIL (PDF/bild/text) till kunskapsmappen: texten extraheras
    lokalt (inkl. OCR av inskannade sidor) och indexeras enligt projektets
    dataklassning — känsligt material stannar alltid på servern."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    data = await file.read()
    try:
        extracted = ingest.extract_text(data, file.filename or "")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    if not extracted["text"].strip():
        raise HTTPException(status_code=422, detail="Ingen läsbar text hittades i filen.")
    content = project_md.read_project_md(project_id)
    klass = classification.extract_classification(content) if content else None
    result = _kb.ingest(project_id, folder, file.filename or "dokument", extracted["text"], klass)
    return {**result, "extraction": {k: extracted[k] for k in ("pages", "ocr_pages", "skipped_pages", "method")}}
