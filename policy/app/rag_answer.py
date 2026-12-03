"""Delad RAG-syntes: sök i en kunskapsmapp + generera svar med källor — lokalt.

Bröts ut ur `intranat.py` (Steg 0) så att flera kunskapskällor (intranätet,
SharePoint, …) delar EXAKT samma retrieval- och synteslogik i stället för
copy-paste-drift. Svaret genereras ALLTID med den lokala modellen (formai-coder) —
frågan kan innehålla personuppgifter, så inget lämnar servern.

Källfältet (`doc`) är antingen en URL (intranät: käll-URL; SharePoint: original-
länk) eller ett filnamn (SharePoint utan angiven URL). `_build_context` numrerar
unika källor per `doc` oavsett vilket.
"""
from __future__ import annotations

import json
import os

import httpx

from .config import settings
from .gateway import guardrails_for, maska_for_strom, resonemang_for
from .llm_user import MCP, pseudonym
from .rag import GatewayEmbedder, KnowledgeBase

DEFAULT_ANSWER_MODEL = "formai-coder"
# Kapa varje käll-chunk i kontexten. Lokal 27B-generering domineras av prompt-
# och genereringstid; en mild kapning trimmar värsta fallen utan att svälta svaret.
MAX_CHUNK_CHARS = 1600

# Relevans-tröskel (#4): om BÄSTA träffens råa cosinus-likhet ligger under detta,
# svara ärligt "hittar inget" i stället för att mata svaga chunks till LLM:en —
# som ändå skulle vägra (och kosta ~16 s lokal generering på vägen). Gäller den
# absoluta cosinus-likheten (`score`), inte RRF-hybridpoängen (som saknar absolut
# skala). 0.0 = av (ingen regressionsrisk). Tunas per källa med `app.eval_recall`
# EFTER en täckningsmätning — sätt inte högt blint, då vägrar agenten oftare.
MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.0"))


def _too_weak(results: list[dict], min_score: float | None) -> bool:
    """True om det saknas träffar eller bästa cosinus-likheten är under tröskeln.
    `min_score=None` → använd modulens `MIN_SCORE` (läses vid anropstillfället så
    env-ändringar och tester slår igenom utan omimport)."""
    thr = MIN_SCORE if min_score is None else min_score
    if not results:
        return True
    return max((r.get("score", 0.0) for r in results), default=0.0) < thr


def _kb() -> KnowledgeBase:
    return KnowledgeBase(GatewayEmbedder())


def _build_context(results: list[dict]) -> tuple[str, list[dict]]:
    """Numrera unika källor (per `doc` = URL eller filnamn) och bygg kontexttext."""
    sources: list[dict] = []
    by_doc: dict[str, int] = {}
    blocks: list[str] = []
    for r in results:
        doc = r.get("doc", "")
        if doc not in by_doc:
            by_doc[doc] = len(sources) + 1
            # Behåll nyckeln 'url' för bakåtkompatibilitet med intranät-frontenden.
            sources.append({"n": by_doc[doc], "url": doc, "score": round(r.get("score", 0.0), 3)})
        n = by_doc[doc]
        text = r.get("text", "")
        if len(text) > MAX_CHUNK_CHARS:
            text = text[:MAX_CHUNK_CHARS] + " …"
        blocks.append(f"[{n}] ({doc})\n{text}")
    return "\n\n".join(blocks), sources


def _chat(messages: list[dict], model: str = DEFAULT_ANSWER_MODEL) -> str:
    """Anropa gatewayens chat-endpoint. Lokal modell → ingen PII-maskning behövs."""
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "user": pseudonym(MCP),
    }
    if resonemang_for(model):
        payload["reasoning_effort"] = resonemang_for(model)   # 5,0 → 1,3 s, citerar ändå (2026-11-29)
    gr = guardrails_for(model)
    if gr:
        payload["guardrails"] = gr
    r = httpx.post(
        f"{settings.gateway_base_url}/chat/completions",
        headers={"Authorization": f"Bearer {settings.gateway_api_key}"},
        json=payload,
        timeout=settings.request_timeout,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def answer_from_folder(
    project_id: str,
    folder: str,
    fraga: str,
    *,
    k: int = 6,
    system_prompt: str,
    answer_model: str = DEFAULT_ANSWER_MODEL,
    empty_answer: str,
    min_score: float | None = None,
) -> dict:
    """Sök i en kunskapsmapp och generera ett svar med källor. Delad motor för
    intranät- och SharePoint-agenten — allt körs lokalt (embeddings + svar).

    `min_score` (#4): under tröskeln returneras `empty_answer` direkt, utan LLM-
    anrop. None → modulens `MIN_SCORE` (env `RAG_MIN_SCORE`)."""
    results = _kb().query(project_id, folder, fraga, k=k)
    if _too_weak(results, min_score):
        return {"ok": True, "answer": empty_answer, "sources": [], "model": answer_model}
    context, sources = _build_context(results)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"KÄLLOR:\n{context}\n\nFRÅGA: {fraga}"},
    ]
    text = _chat(messages, model=answer_model)
    return {"ok": True, "answer": text, "sources": sources, "model": answer_model, "k": k}


# --- streaming ---------------------------------------------------------------
# Perceived latency-fix: den lokala 27B-modellen tar ~16 s att generera ett svar.
# Retrieval är snabb; kostnaden är genereringen. Genom att strömma tokens ser
# användaren de första orden på ~1–2 s i stället för att stirra på en spinner.

def _chat_stream(messages: list[dict], model: str = DEFAULT_ANSWER_MODEL):
    """Yield textbitar (content-delta) från gatewayen med `stream: true`.

    Gatewayen (LiteLLM) talar OpenAI-SSE: rader `data: {…choices[].delta.content…}`
    avslutade med `data: [DONE]`. Lokal modell → inga guardrails → ren genomströmning."""
    # Molnmodell: maska lokalt och skicka INGEN guardrail — en aktiv guardrail buffrar
    # hela strömmen (1 bit efter 6 s i stället för 50 bitar från 1 s). Går maskningen
    # inte att göra skickas guardrailen som förut. Se gateway.maska_for_strom / pii.py.
    messages, gr = maska_for_strom(messages, model)
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "user": pseudonym(MCP),
        "stream": True,
    }
    # Med resonemang syns inga ord förrän modellen tänkt klart – strömningen kändes som en
    # spinner. Utan resonemang kommer första orden direkt.
    if resonemang_for(model):
        payload["reasoning_effort"] = resonemang_for(model)
    if gr:
        payload["guardrails"] = gr
    with httpx.stream(
        "POST",
        f"{settings.gateway_base_url}/chat/completions",
        headers={"Authorization": f"Bearer {settings.gateway_api_key}"},
        json=payload,
        timeout=settings.request_timeout,
    ) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                delta = json.loads(data)["choices"][0].get("delta", {})
            except (ValueError, KeyError, IndexError):
                continue
            piece = delta.get("content")
            if piece:
                yield piece


def stream_answer_from_folder(
    project_id: str,
    folder: str,
    fraga: str,
    *,
    k: int = 5,
    system_prompt: str,
    answer_model: str = DEFAULT_ANSWER_MODEL,
    empty_answer: str,
    min_score: float | None = None,
):
    """Yield SSE-händelser (dict) för en fråga: retrieval först, sedan tokens
    löpande, sist källorna. Delad motor för intranät- och SharePoint-agenten.

    `min_score` (#4): under tröskeln yield:as `empty_answer` direkt, utan LLM-
    anrop. None → modulens `MIN_SCORE` (env `RAG_MIN_SCORE`).

    Händelsetyper: {'type':'token','text':…}, {'type':'sources','sources':[…]},
    {'type':'done','model':…}, {'type':'error','reason':…}."""
    results = _kb().query(project_id, folder, fraga, k=k)
    if _too_weak(results, min_score):
        yield {"type": "token", "text": empty_answer}
        yield {"type": "sources", "sources": []}
        yield {"type": "done", "model": answer_model}
        return
    context, sources = _build_context(results)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"KÄLLOR:\n{context}\n\nFRÅGA: {fraga}"},
    ]
    got_any = False
    try:
        for piece in _chat_stream(messages, model=answer_model):
            got_any = True
            yield {"type": "token", "text": piece}
    except Exception as e:  # noqa: BLE001 — vänligt fel, aldrig stacktrace mot användaren
        if not got_any:
            yield {"type": "error", "reason": f"Kunde inte söka just nu ({type(e).__name__})."}
            return
    yield {"type": "sources", "sources": sources}
    yield {"type": "done", "model": answer_model}
