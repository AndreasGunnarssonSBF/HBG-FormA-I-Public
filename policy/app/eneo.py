"""Eneo-granskning av project.md (LLM-as-judge).

VIKTIGT — Eneo har INGET OpenAI-kompatibelt API. Den tidigare koden postade mot
`/api/v1/chat/completions` och läste `choices[0].message.content`; den vägen finns
inte och anropet hade alltid gett 404. Verifierat mot https://eneo.kommun.example/openapi.json
(Eneo 2.0.0, 292 endpoints, kontrollerat 2026-09-01). De två vägar som tar en prompt
och ger text tillbaka är:

    POST /api/v1/assistants/{id}/sessions/   {"question": ..., "stream": false}  -> {"answer": ...}
    POST /api/v1/services/{id}/run/          {"input": ..., "files": []}         -> {"output": ...}

Autentisering sker med headern `X-API-Key` (Bearer ger 401 — verifierat 2026-09-10).

⚠️ Ett 403 med `"code":"owner_permission_revoked"` betyder INTE att nyckeln är felskriven
eller att kontraktet ändrats. Det betyder att den som skapade nyckeln inte längre är
admin i Eneo. Nyckeln dör med ägarens BEHÖRIGHET, inte bara med kontot — och det gäller
även en tenant-scopad nyckel (uppmätt 2026-09-10). Åtgärden är en ny nyckel från en
nuvarande Eneo-admin, inte en kodändring här.

Sätt ENEO_ASSISTANT_ID *eller* ENEO_SERVICE_ID. En Service är att föredra när det
finns en: den kan tvinga fram giltig JSON via sitt `json_schema`. En assistent
fungerar överallt, men svaret kan innehålla omgivande text — därför plockar vi ut
JSON-objektet ur svaret i stället för att kräva att hela svaret är JSON.

Saknas konfiguration hoppas AI-granskningen över; strukturkontrollen gäller ändå.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from .config import settings

REVIEW_SYSTEM = (
    "Du granskar en project.md (byggdagbok) för en kommunal app. Bedöm om den är "
    "komplett och begriplig, och särskilt om avsnittet Datahantering tydligt anger "
    "dataklass och om personuppgifter förekommer. "
    'Svara ENBART med JSON: {"verdict": "pass" | "fail", "feedback": "kort motivering"}.'
)


@dataclass
class ReviewResult:
    reviewed: bool
    verdict: str          # "pass" | "fail" | "skipped"
    feedback: str


def _request() -> tuple[str, dict] | None:
    """Vilken Eneo-resurs ska granska? Returnerar (url, payload-mall) eller None."""
    base = settings.eneo_base_url.rstrip("/")
    if settings.eneo_service_id:
        # Service: prompten (inkl. ev. json_schema) ligger på resursen i Eneo.
        return f"{base}/api/v1/services/{settings.eneo_service_id}/run/", {"files": []}
    if settings.eneo_assistant_id:
        return f"{base}/api/v1/assistants/{settings.eneo_assistant_id}/sessions/", {"stream": False}
    return None


def _extract_text(data: dict) -> str:
    """Plocka ut modellsvaret ur Eneos svar (assistent: answer, service: output)."""
    for nyckel in ("answer", "output"):
        v = data.get(nyckel)
        if isinstance(v, dict):      # service med json_schema ger redan strukturerat svar
            return json.dumps(v)
        if isinstance(v, str) and v.strip():
            return v
    return ""


def _parse_verdict(text: str) -> tuple[str, str]:
    """Läs ut verdict/feedback. Assistenter kan svara med text runt JSON:en, och
    ibland med ```json-staket — därför plockar vi ut första JSON-objektet."""
    kandidat = text.strip()
    if kandidat.startswith("```"):
        kandidat = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", kandidat).strip()
    if not kandidat.startswith("{"):
        m = re.search(r"\{.*\}", kandidat, re.S)
        if m:
            kandidat = m.group(0)
    parsed = json.loads(kandidat)
    verdict = "pass" if str(parsed.get("verdict", "")).lower() == "pass" else "fail"
    return verdict, str(parsed.get("feedback", ""))


async def review_project_md(content: str) -> ReviewResult:
    """Låt Eneo granska project.md. Om Eneo inte är konfigurerat hoppas
    AI-granskningen över (strukturkontrollen gäller fortfarande)."""
    if not settings.eneo_base_url or not settings.eneo_api_key:
        return ReviewResult(False, "skipped",
                            "Eneo ej konfigurerat — endast strukturkontroll kördes.")

    mal = _request()
    if mal is None:
        return ReviewResult(False, "skipped",
                            "Eneo saknar ENEO_ASSISTANT_ID/ENEO_SERVICE_ID — "
                            "endast strukturkontroll kördes.")
    url, payload = mal

    # Instruktionen skickas med i frågan så att granskningen fungerar även mot en
    # generell assistent som inte har REVIEW_SYSTEM som sin egen systemprompt.
    fraga = f"{REVIEW_SYSTEM}\n\n---\n\n{content}"
    payload = {**payload, ("input" if "services" in url else "question"): fraga}
    headers = {"X-API-Key": settings.eneo_api_key, "Content-Type": "application/json"}

    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            r = await client.post(url, json=payload, headers=headers)
            r.raise_for_status()
            data = r.json()
        text = _extract_text(data)
        if not text:
            return ReviewResult(False, "skipped", "Eneo svarade utan innehåll.")
        verdict, feedback = _parse_verdict(text)
        return ReviewResult(True, verdict, feedback)
    except Exception as e:  # noqa: BLE001
        # Rapportera felet men blockera inte enbart pga granskningsfel i piloten.
        return ReviewResult(False, "skipped", f"Eneo-granskning kunde inte köras: {e}")
