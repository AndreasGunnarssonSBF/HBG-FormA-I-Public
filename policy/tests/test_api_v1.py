"""Tester för den publika /v1-ytan (S2) — vad en nyckel faktiskt kan göra.

Verifierar att scopen styr åtkomsten, att dataklassen styr modellvalet, att PII-guardrailen
följer med mot moln, och att gatewayen aldrig nås med något annat än konsumentens egen
virtuella nyckel. Gatewayen simuleras med `httpx.MockTransport`.
"""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import api_audit, api_auth, api_keys, api_proxy, needs, ratelimit
from app.config import settings
from app.routers import api_v1

#: Den äkta httpx-klassen, fångad före monkeypatcharna (se test_api_admin.py).
REAL_ASYNC_CLIENT = httpx.AsyncClient

GATEWAY_KEY = "sk-virtuell-test"


@pytest.fixture(autouse=True)
def _miljo(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "api_keys_db_path", str(tmp_path / "nycklar.db"))
    monkeypatch.setattr(settings, "needs_path", str(tmp_path / "needs.json"))
    monkeypatch.setattr(settings, "projects_dir", str(tmp_path / "projekt"))
    api_keys.init_db()
    api_audit.init_db()
    ratelimit.reset()


@pytest.fixture
def klient() -> TestClient:
    app = FastAPI()
    api_auth.install_api_layer(app)
    app.include_router(api_v1.router)
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def gateway(monkeypatch) -> list[dict]:
    """Fånga gateway-anropen. Svarar som LiteLLM, med kostnad i headern."""
    anrop: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        anrop.append({"url": str(request.url),
                      "body": json.loads(request.content) if request.content else {},
                      "auth": request.headers.get("authorization")})
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200, json={"id": "c1", "choices": [{"message": {"role": "assistant",
                                                                "content": "Hej!"}}]},
                headers={"x-litellm-response-cost": "0.0042"})
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2]}]},
                                  headers={"x-litellm-response-cost": "0.0001"})
        if request.url.path.endswith("/images/generations"):
            return httpx.Response(200, json={"data": [{"url": "https://x/bild.png"}]},
                                  headers={"x-litellm-response-cost": "0.19"})
        return httpx.Response(404, json={"error": "okänd väg"})

    monkeypatch.setattr(
        api_proxy.httpx, "AsyncClient",
        lambda *a, **kw: REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler)))
    return anrop


def _nyckel(scopes, klass="öppen", *, gateway_key: str | None = GATEWAY_KEY, **over):
    args = dict(consumer="Testappen", owner_email="anna@exempelby.se", klass=klass,
                scopes=scopes, created_by="chef@exempelby.se",
                litellm_key_alias="formai-api-test", litellm_key_secret=gateway_key)
    args.update(over)
    return api_keys.issue_key(**args)


def _auth(issued) -> dict:
    return {"Authorization": f"Bearer {issued.raw_key}"}


# ---------------------------------------------------------------------------
# ai:chat
# ---------------------------------------------------------------------------

def test_chat_proxas_med_konsumentens_egen_gateway_nyckel(klient, gateway):
    k = _nyckel(["ai:chat"])
    r = klient.post("/v1/ai/chat/completions", headers=_auth(k),
                    json={"messages": [{"role": "user", "content": "Hej"}]})

    assert r.status_code == 200
    assert r.json()["choices"][0]["message"]["content"] == "Hej!"
    assert len(gateway) == 1
    # Konsumentens virtuella nyckel — aldrig masternyckeln, aldrig en delad nyckel.
    assert gateway[0]["auth"] == f"Bearer {GATEWAY_KEY}"
    # Avsändaren är nyckelns id, inte en e-postadress.
    assert gateway[0]["body"]["user"] == f"api-{k.record['id']}"


def test_kostnaden_hamnar_i_revisionsraden(klient, gateway):
    k = _nyckel(["ai:chat"])
    klient.post("/v1/ai/chat/completions", headers=_auth(k),
                json={"messages": [{"role": "user", "content": "Hej"}]})
    assert api_audit.list_events()[0]["cost_usd"] == 0.0042


def test_tom_modell_blir_klassens_standardmodell(klient, gateway):
    k = _nyckel(["ai:chat"], klass="intern")
    klient.post("/v1/ai/chat/completions", headers=_auth(k),
                json={"messages": [{"role": "user", "content": "Hej"}]})
    assert gateway[0]["body"]["model"] == "formai-coder"


def test_lokal_modell_far_ingen_pii_guardrail_men_moln_far(klient, gateway):
    """Samma regel som resten av plattformen: allt utom lokal modell maskas."""
    lokal = _nyckel(["ai:chat"], klass="intern")
    klient.post("/v1/ai/chat/completions", headers=_auth(lokal),
                json={"model": "formai-coder", "messages": [{"role": "user", "content": "x"}]})
    assert "guardrails" not in gateway[0]["body"]

    moln = _nyckel(["ai:chat"], klass="öppen")
    klient.post("/v1/ai/chat/completions", headers=_auth(moln),
                json={"model": "formai-frontier", "messages": [{"role": "user", "content": "x"}]})
    assert gateway[1]["body"]["guardrails"] == ["forma-pii-mask"]


def test_intern_nyckel_kan_inte_valja_molnmodell(klient, gateway):
    """PLAN §4c blir konkret här: klassen slår konsumentens önskemål."""
    k = _nyckel(["ai:chat"], klass="intern")
    r = klient.post("/v1/ai/chat/completions", headers=_auth(k),
                    json={"model": "formai-frontier",
                          "messages": [{"role": "user", "content": "Hej"}]})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "model_not_allowed"
    assert "formai-coder" in r.json()["error"]["message"]
    assert gateway == []                                  # anropet nådde aldrig gatewayen
    assert api_audit.list_events()[0]["outcome"] == "forbidden"


def test_stream_skickas_vidare_som_sse(klient, monkeypatch):
    bitar = [b'data: {"choices":[{"delta":{"content":"He"}}]}\n\n',
             b'data: {"choices":[{"delta":{"content":"j"}}]}\n\n',
             b"data: [DONE]\n\n"]

    async def fejk_stream(path, payload, *, gateway_key):
        assert payload["stream"] is True and gateway_key == GATEWAY_KEY
        for b in bitar:
            yield b

    monkeypatch.setattr(api_proxy, "forward_stream", fejk_stream)
    k = _nyckel(["ai:chat"])
    r = klient.post("/v1/ai/chat/completions", headers=_auth(k),
                    json={"messages": [{"role": "user", "content": "Hej"}], "stream": True})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.content == b"".join(bitar)


def test_gateway_fel_blir_ett_begripligt_fel(klient, monkeypatch):
    monkeypatch.setattr(
        api_proxy.httpx, "AsyncClient",
        lambda *a, **kw: REAL_ASYNC_CLIENT(transport=httpx.MockTransport(
            lambda req: httpx.Response(400, text="okänd modell"))))
    k = _nyckel(["ai:chat"])
    r = klient.post("/v1/ai/chat/completions", headers=_auth(k),
                    json={"model": "formai-coder", "messages": [{"role": "user", "content": "x"}]})
    # 4xx från gatewayen är oftast konsumentens fel och skickas tillbaka som just det,
    # i plattformens felformat — inte som ett anonymt 500.
    assert r.status_code == 400
    fel = r.json()["error"]
    assert fel["code"] == "gateway_error" and "AI-gatewayen svarade 400" in fel["message"]
    assert fel["request_id"] == r.headers[api_auth.REQUEST_ID_HEADER]


def test_nyckel_utan_gateway_koppling_ger_503(klient, gateway):
    """Kan hända om nyckeln spärrats och kopplingen städats — vi lånar aldrig en annan."""
    k = _nyckel(["ai:chat"], gateway_key=None)
    r = klient.post("/v1/ai/chat/completions", headers=_auth(k),
                    json={"messages": [{"role": "user", "content": "x"}]})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "gateway_key_missing"
    assert gateway == []


# ---------------------------------------------------------------------------
# ai:embed och ai:image
# ---------------------------------------------------------------------------

def test_embeddings_anvander_lokal_modell(klient, gateway):
    k = _nyckel(["ai:embed"], klass="intern")
    r = klient.post("/v1/ai/embeddings", headers=_auth(k), json={"input": "en text"})
    assert r.status_code == 200
    assert gateway[0]["body"]["model"] == settings.embeddings_model
    assert gateway[0]["url"].endswith("/embeddings")


def test_bild_kraver_klass_som_tillater_bildmodellen(klient, gateway):
    intern = _nyckel(["ai:image"], klass="intern")
    r = klient.post("/v1/ai/images", headers=_auth(intern), json={"prompt": "en katt"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "model_not_allowed"

    oppen = _nyckel(["ai:image"], klass="öppen")
    r = klient.post("/v1/ai/images", headers=_auth(oppen), json={"prompt": "en katt"})
    assert r.status_code == 200
    assert gateway[0]["body"]["model"] == settings.image_model
    assert gateway[0]["body"]["n"] == 1


def test_flera_bilder_per_anrop_nekas(klient, gateway):
    """Rate limit räknar anrop, inte bilder — därför stoppas n>1 här."""
    k = _nyckel(["ai:image"], klass="öppen")
    r = klient.post("/v1/ai/images", headers=_auth(k), json={"prompt": "katt", "n": 5})
    assert r.status_code == 422 and gateway == []


# ---------------------------------------------------------------------------
# classify
# ---------------------------------------------------------------------------

def test_klassning_kor_lokalt_och_svarar_med_modeller(klient):
    k = _nyckel(["classify"])
    r = klient.post("/v1/klassning", headers=_auth(k),
                    json={"text": "Appen hanterar personnummer och adress för invånare."})
    assert r.status_code == 200
    d = r.json()
    assert d["klass"] in ("personuppgift", "känslig")
    assert d["allowed_models"] == ["formai-coder"]
    assert d["signaler"]["personal"]


# ---------------------------------------------------------------------------
# portfolio
# ---------------------------------------------------------------------------

def test_registret_och_behoven_kan_lasas(klient):
    k = _nyckel(["portfolio:read"])
    assert klient.get("/v1/registry", headers=_auth(k)).status_code == 200
    r = klient.get("/v1/needs", headers=_auth(k))
    assert r.status_code == 200 and r.json()["needs"] == []


def test_behov_kan_skrivas_och_far_avsandare(klient):
    k = _nyckel(["portfolio:write"])
    r = klient.post("/v1/needs", headers=_auth(k),
                    json={"titel": "Bättre medborgardialog",
                          "beskrivning": "Samla in synpunkter vid samråd"})
    assert r.status_code == 200
    assert r.json()["need"]["agare"] == "API: Testappen"
    assert len(needs.list_needs()) == 1


def test_matchning_ar_transparent(klient):
    skrivare = _nyckel(["portfolio:write"])
    klient.post("/v1/needs", headers=_auth(skrivare),
                json={"titel": "Bättre medborgardialog", "nyckelord": ["medborgardialog"]})
    r = klient.post("/v1/match", headers=_auth(skrivare),
                    json={"text": "Vinnova utlyser medel för medborgardialog"})
    assert r.status_code == 200
    d = r.json()
    assert d["matches"] and "motivering" in d["matches"][0]


def test_okant_behov_ger_404_i_plattformens_felformat(klient):
    k = _nyckel(["portfolio:read"])
    r = klient.get("/v1/needs/finns-inte", headers=_auth(k))
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# Scope-grinden gäller varje väg
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("metod, vag, kropp", [
    ("post", "/v1/ai/chat/completions", {"messages": [{"role": "user", "content": "x"}]}),
    ("post", "/v1/ai/embeddings", {"input": "x"}),
    ("post", "/v1/ai/images", {"prompt": "x"}),
    ("post", "/v1/klassning", {"text": "x"}),
    ("get", "/v1/registry", None),
    ("get", "/v1/needs", None),
    ("post", "/v1/needs", {"titel": "x"}),
    ("post", "/v1/match", {"text": "x"}),
])
def test_varje_v1_vag_kraver_sin_scope(klient, gateway, metod, vag, kropp):
    """En nyckel med EN irrelevant scope ska nekas överallt (fail-closed)."""
    k = _nyckel(["classify"] if "klassning" not in vag else ["portfolio:read"])
    kwargs = {"headers": _auth(k)}
    if kropp is not None:
        kwargs["json"] = kropp
    r = getattr(klient, metod)(vag, **kwargs)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "forbidden"


def test_utan_nyckel_slapps_inget_igenom(klient, gateway):
    r = klient.get("/v1/registry")
    assert r.status_code == 401
    assert api_audit.list_events()[0]["outcome"] == "missing"
