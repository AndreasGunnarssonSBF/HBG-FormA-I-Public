"""Mockad OpenAI-kompatibel modell-server.

Ersätter vLLM vid LOKAL körning utan GPU. Implementerar precis tillräckligt av
OpenAI-API:t för att LiteLLM-gatewayen ska kunna prata med den:

  GET  /v1/models               -> listar den serverade modellen
  POST /v1/chat/completions     -> ekar tillbaka sista user-meddelandet
  POST /v1/images/generations   -> returnerar en 1x1 PNG (b64)
  GET  /health

Detta är ENDAST för lokal utveckling/test — aldrig för drift.
"""
from __future__ import annotations

import time
import uuid

from fastapi import FastAPI
from pydantic import BaseModel

# Måste matcha --served-model-name i docker-compose.yml och 'model' i gatewayen.
MODEL_NAME = "Qwen3.6-27B-Instruct"

# 1x1 transparent PNG (base64) — placeholder för bildgenerering.
ONE_PX_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

app = FastAPI(title="Mock OpenAI-modell", version="0.1.0")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "model": MODEL_NAME}


@app.get("/v1/models")
async def models() -> dict:
    return {"object": "list", "data": [{"id": MODEL_NAME, "object": "model"}]}


class ChatMessage(BaseModel):
    role: str
    content: str = ""


class ChatRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessage] = []


@app.post("/v1/chat/completions")
async def chat_completions(body: ChatRequest) -> dict:
    last_user = next(
        (m.content for m in reversed(body.messages) if m.role == "user"), ""
    )
    reply = f"[mock-svar] Tog emot: {last_user}".strip()
    now = int(time.time())
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": now,
        "model": body.model or MODEL_NAME,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": reply},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


class ImageRequest(BaseModel):
    model: str | None = None
    prompt: str = ""
    n: int = 1
    size: str = "1024x1024"


@app.post("/v1/images/generations")
async def images_generations(body: ImageRequest) -> dict:
    return {
        "created": int(time.time()),
        "data": [{"b64_json": ONE_PX_PNG} for _ in range(max(1, body.n))],
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server:app", host="0.0.0.0", port=8000)
