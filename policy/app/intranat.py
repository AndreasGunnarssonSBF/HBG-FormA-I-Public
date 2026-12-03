"""Intranät-agent — RAG-källa och fråga/svar över WordPress-innehåll.

Placeras i `policy/app/intranat.py`. Bygger på befintlig RAG (`rag.py`):

- Hämtar publika sidor från intranätets **WordPress REST API** (`/wp-json/wp/v2/pages`).
- Rensar HTML → ren text, chunkar och indexerar via `KnowledgeBase` med den **lokala**
  embeddings-modellen (`formai-embed`). Inget innehåll lämnar servern.
- Besvarar frågor med den **lokala** modellen (`formai-coder`) och återger alltid käll-URL:er.

PoC-avgränsning: endast **publikt** innehåll. Behörighetsstyrd sökning (security trimming)
och egen DPIA hör till nästa fas.

CLI (inuti policy-containern):
    python -m app.intranat sync            # indexera om alla sidor
    python -m app.intranat ask "din fråga"
    python -m app.intranat inspect 1       # skriv ut en exempelsida (verifiera Modularity)
"""
from __future__ import annotations

import html
import os
import sys
from html.parser import HTMLParser

import httpx

from . import adresser
from .config import settings
from .rag import _safe
from .rag_answer import _kb, answer_from_folder, stream_answer_from_folder

# --- konfiguration ----------------------------------------------------------

# Intranätets adress (WordPress med REST-API). Tom = funktionen är av: menyn, sidan och
# API:t stängs via funktioner.py (paketeringen 2026-12-03 – ingen stadsadress som standard).
BASE_URL = os.getenv("INTRANET_BASE_URL", "").strip().rstrip("/")


def aktiv() -> bool:
    """Är intranätet kopplat? Läser miljön varje gång, som funktioner.py gör."""
    return bool(os.getenv("INTRANET_BASE_URL", "").strip())


PROJECT_ID = os.getenv("INTRANET_PROJECT_ID", "portalen")
FOLDER = os.getenv("INTRANET_FOLDER", "portalen")
# Publikt intranätsinnehåll klassas som 'öppen'; svaret genereras ändå LOKALT (formai-coder)
# eftersom frågan kan innehålla personuppgifter.
KLASS = os.getenv("INTRANET_KLASS", "öppen")
ANSWER_MODEL = os.getenv("INTRANET_ANSWER_MODEL", "formai-coder")
PER_PAGE = 100
# Vilka WP-innehållstyper som indexeras. `pages` var den enda i PoC:n → allt som
# bor i egna post-typer (CPT:er) blev osynligt och gav "hittar inte". Standarden
# nedan är EMPIRISKT satt via `coverage` mot organisationens intranät (2026-09-04):
# nyheterna ligger i CPT:n `nyheter` (587 st), INTE i kärn-`posts` (1 st). Alla
# listade typer extraherar ren text bra (snitt 400–3800 tkn, ~0 tomma).
# `utmarkelser` (730 st) utelämnas medvetet — sällan svar på process-/HR-frågor,
# lägg till via env om ni vill ha med det. Kommaseparerade REST-baser; en CPT
# anges med sin egen rest_base (kör `coverage` för att se vad som finns).
CONTENT_TYPES = [t.strip() for t in os.getenv(
    "INTRANET_CONTENT_TYPES",
    "pages,posts,nyheter,driftstorningar,uppdragsbanken,it-forandringar",
).split(",") if t.strip()]

# Behörighetsstyrd hämtning (#3): valfritt servicekonto (WP Application Password)
# → Basic auth mot REST-API:t. Sätt BÅDA env-variablerna för att slå på; tomt =
# enbart publikt innehåll (som förr). Med auth returnerar API:t även inloggat
# innehåll (t.ex. semesterrutiner) → den stora täckningshävstången.
#
# ⚠ DATASKYDD — scope "bara personal-öppet": kontot MÅSTE vara ett VANLIGT
# personalkonto UTAN extra roller/grupper. Scopet upprätthålls av kontots egen
# behörighet: innehåll som är begränsat till enhet/roll returneras inte av API:t
# för ett baslinjekonto och indexeras därför aldrig. Höj ALDRIG kontots behörighet
# utan att först bygga security trimming (per-chunk-ACL + filtrering per användare),
# annars läcker begränsat innehåll till alla som använder agenten. Kräver även en
# notering i konsekvensbedömningen (se DOC_intranat_inloggat_innehall.md).
_AUTH_USER = os.getenv("INTRANET_AUTH_USER", "").strip()
_AUTH_APP_PASSWORD = os.getenv("INTRANET_AUTH_APP_PASSWORD", "").strip()
AUTH: tuple[str, str] | None = (_AUTH_USER, _AUTH_APP_PASSWORD) if _AUTH_USER and _AUTH_APP_PASSWORD else None


# --- HTML → text ------------------------------------------------------------

class _TextExtractor(HTMLParser):
    """Minimal HTML-stripper (standardbiblioteket, inga nya beroenden)."""

    _SKIP = {"script", "style", "noscript"}

    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self._SKIP:
            self._skip += 1
        if tag in ("p", "br", "li", "tr", "div", "h1", "h2", "h3", "h4", "section"):
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip and data.strip():
            self._parts.append(data)

    def text(self) -> str:
        out = html.unescape("".join(self._parts))
        # normalisera whitespace, behåll enkla radbrytningar
        lines = [ln.strip() for ln in out.splitlines()]
        return "\n".join(ln for ln in lines if ln).strip()


def html_to_text(raw: str) -> str:
    p = _TextExtractor()
    try:
        p.feed(raw or "")
    except Exception:  # noqa: BLE001 — trasig HTML ska inte fälla synken
        pass
    return p.text()


# --- hämtning från WordPress REST API ---------------------------------------

def _fetch_type(rest_base: str, base_url: str = BASE_URL, per_page: int = PER_PAGE) -> list[dict]:
    """Hämta alla publika poster av EN innehållstyp via WP REST API. Returnerar
    [{id, url, title, text, modified, type}]. Paginerar tills sista sidan."""
    items: list[dict] = []
    page = 1
    with httpx.Client(timeout=settings.request_timeout, auth=AUTH) as client:
        while True:
            r = client.get(
                f"{base_url}/wp-json/wp/v2/{rest_base}",
                # status=publish: även med servicekonto hämtas bara publicerat (aldrig
                # utkast/privat som kontot råkar äga). Auth (#3) styr enbart om inloggat
                # publicerat innehåll blir synligt.
                params={"per_page": per_page, "page": page, "status": "publish",
                        "_fields": "id,link,title,content,modified"},
            )
            if r.status_code == 400:  # WP svarar 400 när man passerat sista sidan
                break
            r.raise_for_status()
            batch = r.json()
            if not batch:
                break
            for it in batch:
                text = html_to_text((it.get("content") or {}).get("rendered", ""))
                title = html.unescape((it.get("title") or {}).get("rendered", "")).strip()
                items.append({
                    "id": it.get("id"),
                    "url": it.get("link", ""),
                    "title": title,
                    "text": text,
                    "modified": it.get("modified", ""),
                    "type": rest_base,
                })
            total_pages = int(r.headers.get("X-WP-TotalPages", "0") or 0)
            if page >= total_pages:
                break
            page += 1
    return items


def fetch_pages(base_url: str = BASE_URL, per_page: int = PER_PAGE) -> list[dict]:
    """Bakåtkompatibel: hämta enbart `pages`. Ny kod bör använda `fetch_content`."""
    return _fetch_type("pages", base_url, per_page)


def fetch_content(types: list[str] | None = None, base_url: str = BASE_URL,
                  per_page: int = PER_PAGE) -> list[dict]:
    """Hämta alla publika poster för flera innehållstyper (standard `CONTENT_TYPES`).
    En saknad/otillåten typ (fel rest_base, kräver auth) hoppas tyst över så att
    resten av synken går igenom."""
    out: list[dict] = []
    for t in (types or CONTENT_TYPES):
        try:
            out.extend(_fetch_type(t, base_url, per_page))
        except Exception:  # noqa: BLE001 — en trasig typ ska inte fälla hela synken
            continue
    return out


# --- indexering -------------------------------------------------------------

def _clear_project() -> None:
    """Töm projektets kunskapsmapp (full re-sync). SQLite-filen per projekt."""
    path = os.path.join(settings.rag_dir, _safe(PROJECT_ID) + ".db")
    if os.path.exists(path):
        os.remove(path)


def sync(full: bool = True) -> dict:
    """Indexera om intranätet. `full=True` gör en ren omindexering (undviker dubbletter).

    Anropas schemalagt av n8n via MCP-verktyget `synka_intranat`."""
    if not aktiv():
        return {"ok": False, "reason": "Intranätet är inte kopplat (INTRANET_BASE_URL saknas)."}
    if full:
        _clear_project()
    kb = _kb()
    pages = fetch_content()
    docs = 0
    chunks = 0
    empty = 0
    by_type: dict[str, dict[str, int]] = {}
    for pg in pages:
        t = pg.get("type", "?")
        bucket = by_type.setdefault(t, {"fetched": 0, "indexed": 0, "empty": 0})
        bucket["fetched"] += 1
        body = pg["text"]
        if not body:
            empty += 1
            bucket["empty"] += 1
            continue
        # Lägg titeln överst så den finns i kontexten; doc = käll-URL (det vi hänvisar till).
        text = f"{pg['title']}\n\n{body}" if pg["title"] else body
        res = kb.ingest(PROJECT_ID, FOLDER, pg["url"], text, KLASS)
        if res.get("ok"):
            docs += 1
            chunks += int(res.get("chunks", 0))
            bucket["indexed"] += 1
    return {
        "ok": True,
        "base_url": BASE_URL,
        "authenticated": AUTH is not None,
        "content_types": CONTENT_TYPES,
        "pages_fetched": len(pages),
        "docs_indexed": docs,
        "chunks": chunks,
        "empty_pages": empty,
        "by_type": by_type,
        "project": PROJECT_ID,
        "folder": _safe(FOLDER),
    }


# --- fråga/svar -------------------------------------------------------------

SYSTEM_PROMPT = (
    adresser.fyll("Du är en hjälpsam assistent för medarbetare i [[ORG_NAMN]]. "
    "Svara ENBART utifrån KÄLLORNA nedan. Om svaret inte finns i källorna, säg tydligt "
    "att du inte hittar det på intranätet och föreslå vem/vad de kan söka vidare på. "
    "Svara kort och konkret på svenska. Hänvisa till källorna med [n] och lista alltid "
    "de använda käll-URL:erna sist.")
)


def answer(fraga: str, k: int = 6) -> dict:
    """Sök i intranätet och generera ett svar med käll-URL:er. Tunn wrapper kring
    den delade motorn `rag_answer.answer_from_folder` (Steg 0-refaktor — beteende
    oförändrat: samma retrieval, samma prompt, samma svarsstruktur)."""
    if not aktiv():
        return {"ok": False, "reason": "Intranätet är inte kopplat (INTRANET_BASE_URL saknas)."}
    return answer_from_folder(
        PROJECT_ID,
        FOLDER,
        fraga,
        k=k,
        system_prompt=SYSTEM_PROMPT,
        answer_model=ANSWER_MODEL,
        empty_answer="Jag hittar inget om detta på intranätet ännu.",
    )


def stream(fraga: str, k: int = 5):
    """Strömmande variant av `answer` — yield:ar SSE-händelser (retrieval → tokens
    → källor). Samma motor, snabbare upplevelse."""
    return stream_answer_from_folder(
        PROJECT_ID,
        FOLDER,
        fraga,
        k=k,
        system_prompt=SYSTEM_PROMPT,
        answer_model=ANSWER_MODEL,
        empty_answer="Jag hittar inget om detta på intranätet ännu.",
    )


# --- täckningsmätning (utan indexering) -------------------------------------

def coverage(base_url: str = BASE_URL, sample: int = 15) -> dict:
    """Mät VAD som finns att indexera, utan att röra vektor-DB:n. För varje publik
    innehållstyp: totalt antal poster (X-WP-Total) och — för ett stickprov —
    hur mycket ren text som faktiskt går att extrahera (fångar tunn Modularity-
    rendering där `content.rendered` är nästan tomt). Kör i containern:

        docker exec -i formai-policy-1 python -m app.intranat coverage
    """
    out: dict = {"base_url": base_url, "authenticated": AUTH is not None, "types": []}
    with httpx.Client(timeout=settings.request_timeout, auth=AUTH) as client:
        try:
            types = client.get(f"{base_url}/wp-json/wp/v2/types").json()
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "reason": f"kunde inte lista typer: {type(e).__name__}", "base_url": base_url}
        for slug, meta in (types.items() if isinstance(types, dict) else []):
            rest_base = (meta or {}).get("rest_base") or slug
            row: dict = {"slug": slug, "rest_base": rest_base, "name": (meta or {}).get("name", slug)}
            try:
                head = client.get(
                    f"{base_url}/wp-json/wp/v2/{rest_base}",
                    params={"per_page": 1, "_fields": "id"},
                )
                row["total"] = int(head.headers.get("X-WP-Total", "0") or 0)
                row["reachable"] = head.status_code < 400
            except Exception:  # noqa: BLE001
                row["total"] = None
                row["reachable"] = False
            # Textextraktions-stickprov (bara typer vi faktiskt tänker indexera).
            if rest_base in CONTENT_TYPES and row.get("total"):
                try:
                    batch = client.get(
                        f"{base_url}/wp-json/wp/v2/{rest_base}",
                        params={"per_page": sample, "_fields": "content"},
                    ).json()
                    lengths = [len(html_to_text((it.get("content") or {}).get("rendered", ""))) for it in batch]
                    row["sample"] = len(lengths)
                    row["empty_in_sample"] = sum(1 for n in lengths if n == 0)
                    row["avg_chars"] = round(sum(lengths) / len(lengths)) if lengths else 0
                except Exception:  # noqa: BLE001
                    pass
            out["types"].append(row)
    out["ok"] = True
    out["content_types"] = CONTENT_TYPES
    return out


def _print_coverage(cov: dict) -> None:
    if not cov.get("ok"):
        print("Täckningsmätning misslyckades:", cov.get("reason"))
        return
    auth_s = "inloggad (servicekonto)" if cov.get("authenticated") else "publikt"
    print(f"Täckning mot {cov['base_url']}  [{auth_s}]  (indexeras nu: {', '.join(cov['content_types'])})")
    print("-" * 78)
    print(f"{'rest_base':<22}{'namn':<22}{'antal':>7}{'stickprov':>11}{'tomma':>7}{'snitt tkn':>10}")
    for r in sorted(cov["types"], key=lambda x: (x.get("total") or 0), reverse=True):
        total = r.get("total")
        total_s = str(total) if total is not None else ("—" if r.get("reachable") else "auth?")
        smp = r.get("sample", "")
        empt = r.get("empty_in_sample", "")
        avg = r.get("avg_chars", "")
        mark = "  ←indexeras" if r["rest_base"] in cov["content_types"] else ""
        print(f"{r['rest_base']:<22}{str(r['name'])[:20]:<22}{total_s:>7}{str(smp):>11}{str(empt):>7}{str(avg):>10}{mark}")
    print("-" * 78)
    print("Tips: hög 'tomma'/låg 'snitt tkn' = Modularity renderar inte innehållet i "
          "REST → tunn extraktion. Typer utan ←indexeras når du med INTRANET_CONTENT_TYPES.")


# --- CLI --------------------------------------------------------------------

def _main(argv: list[str]) -> int:
    if not argv:
        print("Användning: python -m app.intranat [sync|coverage|ask <fråga>|inspect <n>]")
        return 1
    cmd = argv[0]
    if cmd == "sync":
        print(sync())
        return 0
    if cmd == "coverage":
        _print_coverage(coverage())
        return 0
    if cmd == "ask":
        print(answer(" ".join(argv[1:])))
        return 0
    if cmd == "inspect":
        n = int(argv[1]) if len(argv) > 1 else 1
        pages = fetch_pages()
        for pg in pages[:n]:
            print("URL:", pg["url"])
            print("TITEL:", pg["title"])
            print("TEXT (första 500 tecken):", pg["text"][:500])
            print("-" * 60)
        print(f"Totalt {len(pages)} sidor hämtade.")
        return 0
    print(f"Okänt kommando: {cmd}")
    return 1


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
