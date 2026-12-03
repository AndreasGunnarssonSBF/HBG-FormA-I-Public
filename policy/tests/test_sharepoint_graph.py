"""Enhetstester för app-only Graph-klienten (SharePoint direktläsning, väg B).

Ingen nätverkstrafik: httpx mockas. Verifierar token-flöde (client credentials +
cache), sajt-uppslag, paginering + mapp-rekursion i list_documents, och att
download_bytes använder den förautentiserade download-URL:en när den finns.
"""
from __future__ import annotations

from app import sharepoint_graph
from app.sharepoint_graph import GRAPH_BASE, GraphClient


class _Resp:
    def __init__(self, status_code=200, json_data=None, content=b""):
        self.status_code = status_code
        self._json = json_data or {}
        self.content = content

    def json(self):
        return self._json


class _FakeHttp:
    """Minimal httpx-ersättare som ruttar på URL och räknar anrop."""

    def __init__(self):
        self.token_posts = 0
        self.get_calls: list[str] = []

    def post(self, url, data=None, timeout=None):
        if "oauth2/v2.0/token" in url:
            self.token_posts += 1
            assert data["grant_type"] == "client_credentials"
            assert data["scope"].endswith("/.default")
            return _Resp(200, {"access_token": "tok-123", "expires_in": 3600})
        raise AssertionError(f"oväntad POST {url}")

    def get(self, url, headers=None, params=None, timeout=None, follow_redirects=False):
        self.get_calls.append(url)
        site = "SITE1"
        if url.endswith(":/sites/Stadsbyggnad") or ":/sites/" in url:
            return _Resp(200, {"id": site})
        if url == f"{GRAPH_BASE}/sites/{site}/drive/root/children":
            return _Resp(200, {
                "value": [
                    {"id": "f1", "name": "rutin.pdf", "file": {}, "size": 10,
                     "webUrl": "https://sp/rutin.pdf",
                     "@microsoft.graph.downloadUrl": "https://dl/rutin"},
                    {"id": "d1", "name": "Undermapp", "folder": {"childCount": 1}},
                ],
                "@odata.nextLink": f"{GRAPH_BASE}/PAGE2",
            })
        if url == f"{GRAPH_BASE}/PAGE2":
            return _Resp(200, {"value": [
                {"id": "f2", "name": "policy.docx", "file": {}, "size": 20,
                 "webUrl": "https://sp/policy.docx"},
            ]})
        if url == f"{GRAPH_BASE}/sites/{site}/drive/items/d1/children":
            return _Resp(200, {"value": [
                {"id": "f3", "name": "djup.txt", "file": {}, "size": 5,
                 "webUrl": "https://sp/djup.txt",
                 "@microsoft.graph.downloadUrl": "https://dl/djup"},
            ]})
        if url == "https://dl/rutin":
            return _Resp(200, content=b"RUTIN-INNEHALL")
        raise AssertionError(f"oväntad GET {url}")


def _client(fake) -> GraphClient:
    return GraphClient(
        tenant_id="t", client_id="c", client_secret="s",
        site_host="kommun.sharepoint.com", site_path="/sites/Stadsbyggnad",
    )


def test_token_is_fetched_once_and_cached(monkeypatch):
    fake = _FakeHttp()
    monkeypatch.setattr(sharepoint_graph, "httpx", fake)
    c = _client(fake)
    assert c.get_site_id() == "SITE1"
    c.get_site_id()  # andra uppslaget ska återanvända token
    assert fake.token_posts == 1


def test_list_documents_paginates_and_recurses_folders(monkeypatch):
    fake = _FakeHttp()
    monkeypatch.setattr(sharepoint_graph, "httpx", fake)
    c = _client(fake)
    docs = c.list_documents("SITE1")
    names = sorted(d["name"] for d in docs)
    assert names == ["djup.txt", "policy.docx", "rutin.pdf"]  # mapp exkluderad, båda sidorna med
    rutin = next(d for d in docs if d["name"] == "rutin.pdf")
    assert rutin["url"] == "https://sp/rutin.pdf" and rutin["size"] == 10
    assert rutin["download_url"] == "https://dl/rutin"


def test_download_uses_preauth_url(monkeypatch):
    fake = _FakeHttp()
    monkeypatch.setattr(sharepoint_graph, "httpx", fake)
    c = _client(fake)
    data = c.download_bytes({"id": "f1", "name": "rutin.pdf", "download_url": "https://dl/rutin"})
    assert data == b"RUTIN-INNEHALL"


def test_missing_config_raises(monkeypatch):
    monkeypatch.setattr(sharepoint_graph, "httpx", _FakeHttp())
    c = GraphClient(tenant_id="", client_id="", client_secret="")
    try:
        c.get_site_id(host="h", path="/sites/x")
    except sharepoint_graph.GraphError as e:
        assert "konfiguration" in str(e)
    else:
        raise AssertionError("förväntade GraphError vid saknad konfiguration")
