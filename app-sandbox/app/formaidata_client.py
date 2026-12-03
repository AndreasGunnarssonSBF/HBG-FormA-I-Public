"""Klient mot formai-data (F-41).

Sandboxen provisionerar ett projekts datalager (och får dess nyckel) och proxar
appens dataanrop hit med nyckeln på serversidan — nyckeln når aldrig webbläsaren."""
from __future__ import annotations

import httpx

from .config import settings


async def provision(project_id: str) -> dict:
    """Skapa/hämta projektets datalager i formai-data. Returnerar {project_id, project_key}."""
    async with httpx.AsyncClient(timeout=15.0) as c:
        r = await c.post(
            f"{settings.formai_data_url}/v1/admin/projects/{project_id}",
            headers={"X-Admin-Key": settings.formai_data_master_key},
        )
        r.raise_for_status()
        return r.json()


async def satt_scheman(project_id: str, scheman: dict) -> tuple[int, object]:
    """Del C5: ersätt appens scheman (datamodellen från bygget). Kräver admin-nyckeln —
    appen själv kan aldrig ändra sitt schema via data-proxyn."""
    async with httpx.AsyncClient(timeout=15.0) as c:
        r = await c.put(
            f"{settings.formai_data_url}/v1/admin/projects/{project_id}/scheman",
            headers={"X-Admin-Key": settings.formai_data_master_key},
            json={"scheman": scheman},
        )
        ct = r.headers.get("content-type", "")
        return r.status_code, (r.json() if ct.startswith("application/json") else r.text)


async def scheman(project_id: str) -> dict:
    """Appens scheman (bara läsning, för fliken Behörighet). Fel → tomt."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as c:
            r = await c.get(f"{settings.formai_data_url}/v1/admin/projects/{project_id}/scheman",
                            headers={"X-Admin-Key": settings.formai_data_master_key})
            return (r.json() or {}).get("scheman") or {} if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        return {}


async def proxy(
    method: str,
    project_id: str,
    path: str,
    project_key: str,
    params: dict | None = None,
    json_body: dict | list | None = None,
    extra_headers: dict | None = None,
) -> tuple[int, object]:
    """Vidarebefordra ett dataanrop till formai-data med projektets nyckel.
    `extra_headers` bär behörighet per post (X-Forma-*), satt av sandboxen själv."""
    url = f"{settings.formai_data_url}/v1/{project_id}/{path}"
    async with httpx.AsyncClient(timeout=30.0) as c:
        r = await c.request(
            method,
            url,
            headers={**(extra_headers or {}), "X-Project-Key": project_key},
            params=params or None,
            json=json_body,
        )
        ct = r.headers.get("content-type", "")
        payload = r.json() if ct.startswith("application/json") else r.text
        return r.status_code, payload


# ---- Fas 3: binär fillagring (rå body in/ut, ej JSON) -----------------------
async def upload_file(
    project_id: str, project_key: str, body: bytes, content_type: str, filename: str,
) -> tuple[int, object]:
    """Skicka en fils RÅ bytes till formai-data. Returnerar (status, metadata-json)."""
    url = f"{settings.formai_data_url}/v1/{project_id}/_files"
    async with httpx.AsyncClient(timeout=60.0) as c:
        r = await c.post(url, content=body, headers={
            "X-Project-Key": project_key,
            "Content-Type": content_type or "application/octet-stream",
            "X-Filename": filename or "fil",
        })
    ct = r.headers.get("content-type", "")
    return r.status_code, (r.json() if ct.startswith("application/json") else r.text)


async def download_file(
    project_id: str, project_key: str, file_id: str,
) -> tuple[int, bytes, str]:
    """Hämta en fils RÅ bytes från formai-data. Returnerar (status, content, content_type)."""
    url = f"{settings.formai_data_url}/v1/{project_id}/_files/{file_id}"
    async with httpx.AsyncClient(timeout=60.0) as c:
        r = await c.get(url, headers={"X-Project-Key": project_key})
    return r.status_code, r.content, r.headers.get("content-type", "application/octet-stream")
