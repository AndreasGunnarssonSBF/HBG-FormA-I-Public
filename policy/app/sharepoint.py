"""SharePoint-kunskapskälla — RAG över organisationens dokument.

Två lägen, samma yttre API (`answer`/`stream`/`documents`), så router och
MCP-verktyg är oförändrade:

- **Direktläsning (väg B), `SHAREPOINT_LIVE=1`** — läser dokument DIREKT från
  SharePoint via Graph (app-only) mot ett efemärt minnesindex; ingen uppladdning,
  ingen lagring. Motor: `sharepoint_live`. Detta är målbilden (beslut 2026-09-04).
- **Uppladdning (väg A), default** — dokument laddas upp av en DS-admin via
  /kunskap/sharepoint (drag-släpp) och indexeras lokalt (SQLite). Behålls som
  fallback tills IT `Sites.Selected`-grant:at pilotsajten. Motor:
  `rag_answer.answer_from_folder`.

Flippa väg B genom att sätta `SHAREPOINT_LIVE=1` + SP_GRAPH_*-env på servern.
Delar synteslogik med intranät-agenten via `rag_answer` (Steg 0-refaktorn).

⚠️ KLASSNING (obligatoriskt): en kunskapsmapp har ingen project.md, så
`route_backend` skulle annars få klass=None. Vi sätter därför `KLASS='känslig'`
HÅRT vid ingest — annars kan innehåll enligt route_backend gå till moln (Eneo)
när det API:t kopplas in. Med känslig-klass stannar allt garanterat LOKALT.

Källan (`doc`) är dokumentets original-URL i SharePoint (klickbar länk) om den
angavs vid uppladdning, annars filnamnet.

CLI (inuti policy-containern):
    python -m app.sharepoint ask "din fråga"
    python -m app.sharepoint docs
"""
from __future__ import annotations

import os
import sys

from . import adresser
from .ingest import extract_text
from .rag import _safe
from .rag_answer import _kb, answer_from_folder, stream_answer_from_folder

# --- konfiguration ----------------------------------------------------------

PROJECT_ID = os.getenv("SHAREPOINT_PROJECT_ID", "sharepoint")
FOLDER = os.getenv("SHAREPOINT_FOLDER", "sharepoint")
# ⚠️ Kunskapsmapp utan project.md → sätt klassen HÅRT så allt stannar lokalt.
KLASS = os.getenv("SHAREPOINT_KLASS", "känslig")
ANSWER_MODEL = os.getenv("SHAREPOINT_ANSWER_MODEL", "formai-coder")


def _live() -> bool:
    """True när direktläsning (väg B) är påslagen. Läses per anrop så att läget kan
    flippas utan omstart av modulen (och togglas i tester)."""
    return os.getenv("SHAREPOINT_LIVE", "0") == "1"

SYSTEM_PROMPT = (
    adresser.fyll("Du är en hjälpsam assistent för medarbetare i [[ORG_NAMN]]. "
    "Svara ENBART utifrån KÄLLORNA nedan (organisationens uppladdade SharePoint-dokument). "
    "Om svaret inte finns i källorna, säg tydligt att du inte hittar det i de "
    "uppladdade dokumenten och föreslå vem/vad de kan söka vidare på. Svara kort "
    "och konkret på svenska. Hänvisa till källorna med [n] och lista alltid de "
    "använda källorna sist.")
)


# --- fråga/svar -------------------------------------------------------------

def answer(fraga: str, k: int = 6, user_token: str = "") -> dict:
    """Sök i SharePoint-dokumenten och generera svar med källor. Väg B (direktläsning
    via Graph) om `SHAREPOINT_LIVE=1`, annars väg A (uppladdade dokument). Körs helt
    lokalt (embeddings + svar på organisationens server) i båda lägena.

    `user_token` (delegerat Graph-token) används bara i väg B, där träffarna
    behörighetstrimmas per användare. Väg A läser kurerade dokument som redan är
    godkända för hela målgruppen och tar därför inget token."""
    if _live():
        from . import sharepoint_live
        return sharepoint_live.answer(fraga, k=k, user_token=user_token)
    return answer_from_folder(
        PROJECT_ID,
        FOLDER,
        fraga,
        k=k,
        system_prompt=SYSTEM_PROMPT,
        answer_model=ANSWER_MODEL,
        empty_answer="Jag hittar inget om detta i de uppladdade dokumenten ännu.",
    )


def stream(fraga: str, k: int = 5, user_token: str = ""):
    """Strömmande variant av `answer` — yield:ar SSE-händelser (retrieval → tokens
    → källor). Väg B om `SHAREPOINT_LIVE=1`, annars väg A. Körs helt lokalt."""
    if _live():
        from . import sharepoint_live
        return sharepoint_live.stream_answer(fraga, k=k, user_token=user_token)
    return stream_answer_from_folder(
        PROJECT_ID,
        FOLDER,
        fraga,
        k=k,
        system_prompt=SYSTEM_PROMPT,
        answer_model=ANSWER_MODEL,
        empty_answer="Jag hittar inget om detta i de uppladdade dokumenten ännu.",
    )


# --- indexering (admin-uppladdning) -----------------------------------------

def ingest_doc(data: bytes, filename: str, url: str = "") -> dict:
    """Läs ett uppladdat dokument (PDF/Word/text/bild via OCR) och indexera det
    LOKALT med känslig-klass. `url` = dokumentets SharePoint-adress → källan blir
    en klickbar länk; saknas den används filnamnet som källa.

    Returnerar antal chunks + extraktionsmetadata (metod, sidor, OCR-sidor) så
    admin-sidan kan visa att uppladdningen lyckades."""
    extraction = extract_text(data, filename)
    text = (extraction.get("text") or "").strip()
    if not text:
        return {"ok": False, "reason": "Ingen läsbar text hittades i filen.",
                "filename": filename}
    doc = (url or "").strip() or filename
    # Lägg filnamnet överst så titeln finns i kontexten även när källan är en URL.
    body = f"{filename}\n\n{text}"
    res = _kb().ingest(PROJECT_ID, FOLDER, doc, body, KLASS)
    return {
        "ok": bool(res.get("ok")),
        "reason": res.get("reason"),
        "filename": filename,
        "doc": doc,
        "chunks": int(res.get("chunks", 0)),
        "backend": res.get("backend"),          # ska ALLTID vara 'local' (känslig-klass)
        "method": extraction.get("method"),
        "pages": extraction.get("pages"),
        "ocr_pages": extraction.get("ocr_pages"),
        "skipped_pages": extraction.get("skipped_pages"),
    }


def documents() -> dict:
    """Statistik över indexerade dokument (antal dokument + chunks) för admin-sidan.
    Väg B: efemärt minnesindex-status (bygger inte om indexet vid en statuskoll)."""
    if _live():
        from . import sharepoint_live
        return {"ok": True, "project": PROJECT_ID, **sharepoint_live.status()}
    stats = next(
        (f for f in _kb().folders(PROJECT_ID) if f["folder"] == _safe(FOLDER)),
        {"folder": _safe(FOLDER), "chunks": 0, "docs": 0},
    )
    return {"ok": True, "project": PROJECT_ID, **stats}


# --- CLI --------------------------------------------------------------------

def _main(argv: list[str]) -> int:
    if not argv:
        print("Användning: python -m app.sharepoint [ask <fråga>|docs]")
        return 1
    cmd = argv[0]
    if cmd == "ask":
        print(answer(" ".join(argv[1:])))
        return 0
    if cmd == "docs":
        print(documents())
        return 0
    print(f"Okänt kommando: {cmd}")
    return 1


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
