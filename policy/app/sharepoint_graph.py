"""App-only Microsoft Graph-klient för SharePoint direktläsning (väg B).

FormA(I) läser dokument DIREKT från en SharePoint-sajt via Graph med **appens**
identitet (client credentials) — ingen användarinloggning, ingen uppladdning,
ingen durabel lagring. Bytesen som laddas ned skickas till `ingest.extract_text`
och indexeras i ett efemärt minnesindex (se `sharepoint_live`); ingenting skrivs
till disk.

⚠️ App-only = läsning sker med appens behörighet, inte den frågande användarens.
Svaren är därför INTE per-användar-behörighetsfiltrerade. OK på en pilotsajt där
alla har åtkomst; dokumenteras i konsekvensbedömningen inför bredare utrullning.

Behörighet krävs: `Sites.Selected` (application) + per-sajt `read`-grant från IT.
Kan inte testas skarpt förrän IT grant:at sajten → enhetstesta mot FakeGraphClient.

Env:
  SP_GRAPH_TENANT_ID, SP_GRAPH_CLIENT_ID, SP_GRAPH_CLIENT_SECRET
  SP_SITE_HOST (t.ex. kommun.sharepoint.com)
  SP_SITE_PATH (t.ex. /sites/Digitalutveckling)
"""
from __future__ import annotations

import os
import time

import httpx

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
_TOKEN_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
_SCOPE = "https://graph.microsoft.com/.default"


class GraphError(RuntimeError):
    """Fel mot Microsoft Graph (token, sajt-uppslag eller nedladdning)."""


class GraphClient:
    """App-only Graph-klient (client credentials). Cachar access-token tills strax
    före utgång. Alla metoder är synkrona (körs i FastAPI:s trådpool via `answer`)."""

    def __init__(
        self,
        tenant_id: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        site_host: str | None = None,
        site_path: str | None = None,
        timeout: float = 60.0,
    ):
        self.tenant_id = tenant_id or os.getenv("SP_GRAPH_TENANT_ID", "")
        self.client_id = client_id or os.getenv("SP_GRAPH_CLIENT_ID", "")
        self.client_secret = client_secret or os.getenv("SP_GRAPH_CLIENT_SECRET", "")
        self.site_host = site_host or os.getenv("SP_SITE_HOST", "")
        self.site_path = site_path or os.getenv("SP_SITE_PATH", "")
        self.timeout = timeout
        self._token: str | None = None
        self._token_exp: float = 0.0

    # -- token ---------------------------------------------------------------

    def _get_token(self) -> str:
        if self._token and time.time() < self._token_exp:
            return self._token
        if not (self.tenant_id and self.client_id and self.client_secret):
            raise GraphError(
                "SharePoint-Graph saknar konfiguration "
                "(SP_GRAPH_TENANT_ID/CLIENT_ID/CLIENT_SECRET)."
            )
        r = httpx.post(
            _TOKEN_URL.format(tenant=self.tenant_id),
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "client_credentials",
                "scope": _SCOPE,
            },
            timeout=self.timeout,
        )
        if r.status_code != 200:
            raise GraphError(f"Token-fel {r.status_code} mot Entra.")
        body = r.json()
        self._token = body["access_token"]
        # Förnya 60 s före faktisk utgång för att undvika race vid gränsen.
        self._token_exp = time.time() + int(body.get("expires_in", 3600)) - 60
        return self._token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._get_token()}"}

    def _get_json(self, url: str, params: dict | None = None) -> dict:
        r = httpx.get(url, headers=self._headers(), params=params, timeout=self.timeout)
        if r.status_code != 200:
            raise GraphError(f"Graph {r.status_code}: {url.split('graph.microsoft.com')[-1]}")
        return r.json()

    # -- sajt + dokument -----------------------------------------------------

    def get_site_id(self, host: str | None = None, path: str | None = None) -> str:
        """Slå upp sajtens Graph-id via host + serverrelativ path.

        Graph-syntax: GET /sites/{host}:{server-relative-path}. Path normaliseras
        till att börja med `/` utan avslutande slash."""
        host = (host or self.site_host).strip()
        path = (path or self.site_path).strip()
        if not host or not path:
            raise GraphError("SharePoint-sajt saknas (SP_SITE_HOST/SP_SITE_PATH).")
        if not path.startswith("/"):
            path = "/" + path
        path = path.rstrip("/")
        data = self._get_json(f"{GRAPH_BASE}/sites/{host}:{path}")
        site_id = data.get("id")
        if not site_id:
            raise GraphError("Fick inget sajt-id från Graph.")
        return site_id

    def list_documents(self, site_id: str | None = None) -> list[dict]:
        """Lista alla FILER i sajtens standard-dokumentbibliotek (rekursivt genom
        mappar, paginerat via `@odata.nextLink`). Returnerar normaliserade poster:
        `{id, name, url, size, download_url}`. Mappar hoppas över."""
        if site_id is None:
            site_id = self.get_site_id()
        out: list[dict] = []
        # BFS över mappar med start i drivens rot.
        stack = [f"{GRAPH_BASE}/sites/{site_id}/drive/root/children"]
        while stack:
            url: str | None = stack.pop()
            while url:
                page = self._get_json(url)
                for item in page.get("value", []):
                    if "folder" in item:
                        child_id = item.get("id")
                        if child_id:
                            stack.append(
                                f"{GRAPH_BASE}/sites/{site_id}/drive/items/{child_id}/children"
                            )
                        continue
                    if "file" not in item:
                        continue  # varken fil eller mapp (t.ex. paket) → hoppa
                    out.append(
                        {
                            "id": item.get("id", ""),
                            "name": item.get("name", ""),
                            "url": item.get("webUrl", ""),
                            "size": int(item.get("size", 0) or 0),
                            "download_url": item.get("@microsoft.graph.downloadUrl", ""),
                            "site_id": site_id,
                        }
                    )
                url = page.get("@odata.nextLink")
        return out

    def item_ref(self, item: dict) -> tuple[str, str]:
        """(site_id, item_id) för ett dokument — nycklarna som behörighetskollen
        (`UserGraphClient.can_access`) behöver."""
        return (item.get("site_id") or "", item.get("id") or "")

    def download_bytes(self, item: dict) -> bytes:
        """Ladda ned filens innehåll. Använder Graphs förautentiserade
        `@microsoft.graph.downloadUrl` när den finns (ingen auth-header), annars
        `/drive/items/{id}/content` med token."""
        dl = item.get("download_url")
        if dl:
            r = httpx.get(dl, timeout=self.timeout, follow_redirects=True)
        else:
            site_id = item.get("site_id") or self.get_site_id()
            r = httpx.get(
                f"{GRAPH_BASE}/sites/{site_id}/drive/items/{item['id']}/content",
                headers=self._headers(),
                timeout=self.timeout,
                follow_redirects=True,
            )
        if r.status_code != 200:
            raise GraphError(f"Nedladdning {r.status_code}: {item.get('name', '')}")
        return r.content


class UserGraphClient:
    """Delegerad Graph-klient — anropar Graph med ANVÄNDARENS access-token
    (från oauth2-proxy via `X-Auth-Request-Access-Token`), inte appens.

    Används enbart för att avgöra om en viss användare får se ett dokument.
    Läsningen av innehållet sker fortfarande app-only (delat index), men
    träffarna behörighetstrimmas mot den här klienten innan de når modellen —
    så SharePoint förblir auktoritet för vem som ser vad.

    **Fail-closed:** allt utom `200` räknas som "ingen åtkomst". En nätverksstörning
    ger alltså färre träffar, aldrig fler.
    """

    def __init__(self, token: str, timeout: float = 15.0):
        self.token = (token or "").strip()
        self.timeout = timeout

    def can_access(self, site_id: str, item_id: str) -> bool:
        if not (self.token and site_id and item_id):
            return False
        try:
            r = httpx.get(
                f"{GRAPH_BASE}/sites/{site_id}/drive/items/{item_id}",
                headers={"Authorization": f"Bearer {self.token}"},
                params={"$select": "id"},
                timeout=self.timeout,
            )
        except Exception:  # noqa: BLE001 — nätfel = ingen åtkomst (fail-closed)
            return False
        return r.status_code == 200
