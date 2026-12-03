"""Tester för utvecklarportalen och OpenAPI-schemat (S4).

Två löften vaktas här:

1. **Schemat beskriver bara det publika API:et** — aldrig plattformens interna endpoints —
   och det säger vilken behörighet varje väg kräver.
2. **Portalen är läsbar utan javascript** och innehåller det en utvecklare behöver för att
   komma i gång: nyckelhantering, kodexempel, behörigheter, gränser och felkoder.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import api_audit, api_auth, api_docs, api_keys, api_openapi, ratelimit
from app.config import settings
from app.routers import api_keys as api_keys_router
from app.routers import api_v1

ADMIN = "chef@exempelby.se"
UTVECKLARE = "anna@exempelby.se"


@pytest.fixture(autouse=True)
def _miljo(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "api_keys_db_path", str(tmp_path / "nycklar.db"))
    monkeypatch.setattr(settings, "admin_emails", ADMIN)
    monkeypatch.setattr(settings, "admins_path", str(tmp_path / "admins.json"))
    api_keys.init_db()
    api_audit.init_db()
    ratelimit.reset()


@pytest.fixture
def klient() -> TestClient:
    app = FastAPI()
    api_auth.install_api_layer(app)
    app.include_router(api_keys_router.router)
    app.include_router(api_v1.router)
    return TestClient(app, raise_server_exceptions=False)


def _h(email: str) -> dict:
    return {"X-Auth-Request-Email": email}


def _nyckel(scopes=("classify",), klass="intern"):
    return api_keys.issue_key(consumer="Portaltest", owner_email="anna@exempelby.se",
                              klass=klass, scopes=list(scopes), created_by=ADMIN)


# ---------------------------------------------------------------------------
# Schemat
# ---------------------------------------------------------------------------

def test_schemat_beskriver_bara_den_publika_ytan():
    """Plattformens interna endpoints (admin, gallring, samtycke) får inte läcka in."""
    sp = api_openapi.spec()
    assert sp["paths"], "schemat är tomt"
    for vag in sp["paths"]:
        assert vag.startswith("/v1"), f"intern väg i schemat: {vag}"
    assert "/admin/api-nycklar" not in sp["paths"]
    assert "/gallring" not in sp["paths"]


def test_schemat_pekar_pa_maskinvagen_och_kraver_nyckel():
    sp = api_openapi.spec()
    assert sp["servers"] == [{"url": "https://formaapi.formai.example",
                              "description": "Produktion (maskinvägen)"}]
    assert sp["security"] == [{"bearerAuth": []}]
    schema = sp["components"]["securitySchemes"]["bearerAuth"]
    assert schema["type"] == "http" and schema["scheme"] == "bearer"
    assert "formai_live_" in schema["description"]


def test_varje_vag_i_schemat_sager_vilken_behorighet_den_kraver():
    sp = api_openapi.spec()
    for vag, metoder in sp["paths"].items():
        for metod, op in metoder.items():
            nyckel = f"{metod.upper()} {vag}"
            if nyckel in api_docs.SCOPE_FRIA_ENDPOINTS:
                assert "giltig nyckel" in op["description"]
                assert "x-formai-scope" not in op
                continue
            assert op.get("x-formai-scope"), f"{nyckel} saknar scope-annotering"
            assert op["x-formai-scope"] in api_docs.SCOPES
            assert "Kräver behörighet" in op["description"]
            assert "Kostnad" in op["description"]


def test_info_texten_forklarar_nyckel_klass_tak_och_felkoder():
    beskrivning = api_openapi.spec()["info"]["description"]
    for text in ("Authorization: Bearer", "/api/ansok", "dataklass", "X-RateLimit-Remaining",
                 "request_id", "X-Formai-Request-Id", "OpenAI-kompatibel"):
        assert text in beskrivning, text
    for kod in ("unauthorized", "invalid_key", "key_revoked", "key_expired", "forbidden",
                "model_not_allowed", "rate_limited", "gateway_error"):
        assert kod in beskrivning, kod
    # Löftet om att innehåll inte loggas ska stå i kontraktet, inte bara i vår dokumentation.
    assert "aldrig innehållet" in beskrivning


# ---------------------------------------------------------------------------
# Schemat över HTTP
# ---------------------------------------------------------------------------

def test_schemat_kraver_giltig_nyckel_men_ingen_scope(klient):
    """En nyckel med EN irrelevant behörighet ska ändå kunna läsa schemat."""
    k = _nyckel(["classify"])
    r = klient.get("/v1/openapi.json", headers={"Authorization": f"Bearer {k.raw_key}"})
    assert r.status_code == 200
    assert r.json()["info"]["title"] == "FormA(I) publikt API"
    # Anropet loggas som vanligt, utan scope.
    rad = api_audit.list_events()[0]
    assert rad["outcome"] == "ok" and rad["path"] == "/v1/openapi.json"
    assert rad["scope"] is None


def test_schemat_ar_stangt_utan_nyckel_och_for_sparrad_nyckel(klient):
    r = klient.get("/v1/openapi.json")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"

    k = _nyckel()
    api_keys.revoke_key(k.record["id"], by=ADMIN, reason="test")
    r = klient.get("/v1/openapi.json", headers={"Authorization": f"Bearer {k.raw_key}"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "key_revoked"


def test_schemat_raknas_mot_taket_som_alla_andra_anrop(klient):
    k = _nyckel()
    api_keys.set_gateway_key(k.record["id"], alias=None, secret=None)
    with_key = {"Authorization": f"Bearer {k.raw_key}"}
    r = klient.get("/v1/openapi.json", headers=with_key)
    assert r.headers[api_auth.RATE_REMAINING_HEADER] == str(
        settings.api_default_rate_limit_per_min - 1)


def test_medarbetare_kan_lasa_schemat_utan_nyckel_bakom_sso(klient):
    """Man ska kunna generera en klient INNAN ansökan är godkänd."""
    r = klient.get("/api/openapi.json", headers=_h(UTVECKLARE))
    assert r.status_code == 200 and r.json()["info"]["title"] == "FormA(I) publikt API"
    assert klient.get("/api/openapi.json").status_code == 401       # utan inloggning


# ---------------------------------------------------------------------------
# Portalen
# ---------------------------------------------------------------------------

def test_portalen_kraver_inloggning(klient):
    assert klient.get("/api/portal").status_code == 401
    assert klient.get("/api/portal", headers=_h(UTVECKLARE)).status_code == 200


def test_portalen_gar_att_lasa_utan_javascript(klient):
    html = klient.get("/api/portal", headers=_h(UTVECKLARE)).text

    for text in ("Kom igång på fem minuter", "Ansök om en nyckel",
                 "Lägg nyckeln i en miljövariabel", "Gör ett anrop",
                 "Kodexempel", "Behörigheter", "Gränser och regler"):
        assert text in html, text

    # Kodexempel för de vanligaste konsumenttyperna.
    for exempel in ("curl", "openai", "urllib", "fetch(", "n8n"):
        assert exempel in html, exempel

    # Behörighetsdokumentationen är samma text som admin och ansökan visar.
    assert "Det här ger den INTE" in html
    for scope in api_docs.SCOPES:
        assert scope in html

    assert "<!--DOKUMENTATION-->" not in html
    assert "<!--EXEMPEL-->" not in html
    assert "<!--TAK-->" not in html


def test_portalen_visar_de_gallande_taken(klient, monkeypatch):
    monkeypatch.setattr(settings, "api_default_rate_limit_per_min", 42)
    html = klient.get("/api/portal", headers=_h(UTVECKLARE)).text
    assert "42 anrop/minut" in html


def test_portalen_visar_aldrig_en_nyckel_i_kodexemplen(klient):
    """Exempel kopieras rakt in — de får aldrig lära ut att hårdkoda nyckeln."""
    html = klient.get("/api/portal", headers=_h(UTVECKLARE)).text
    assert api_keys.KEY_PREFIX + "abc" not in html
    assert "FORMAI_API_KEY" in html
    assert "aldrig i koden" in html


def test_portalen_pekar_pa_ansokan_och_schemat(klient):
    html = klient.get("/api/portal", headers=_h(UTVECKLARE)).text
    assert "/api/ansok" in html
    assert "/api/openapi.json" in html
    assert "/v1/openapi.json" in html
    assert "https://formaapi.formai.example" in html


def test_ansokan_och_admin_lankar_till_portalen(klient):
    assert "/api/portal" in klient.get("/api/ansok", headers=_h(UTVECKLARE)).text
    assert "/api/portal" in klient.get("/admin/api-nycklar", headers=_h(ADMIN)).text
