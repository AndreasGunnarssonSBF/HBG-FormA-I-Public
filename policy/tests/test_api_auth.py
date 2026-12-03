"""Tester för auth-lagret + revisionsloggen (S1, PLAN_Publikt_API_FormAI.md).

Monterar lagret på en egen FastAPI-app — precis som S2 kommer att göra — och kör riktiga
HTTP-anrop genom hela kedjan: middleware -> beroende -> endpoint -> felhanterare.
Det som verifieras är grindens löften: fail-closed i varje led, rätt felformat, rätt
headers, och en revisionsrad per anrop (även för nekade).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request as StarletteRequest

from app import api_audit, api_auth, api_keys, ratelimit
from app.api_auth import ApiCaller
from app.config import settings


@pytest.fixture(autouse=True)
def _isolerad_miljo(tmp_path, monkeypatch):
    """Egen databas + nollad rate limit per test."""
    monkeypatch.setattr(settings, "api_keys_db_path", str(tmp_path / "nycklar.db"))
    api_keys.init_db()
    api_audit.init_db()
    ratelimit.reset()
    yield
    ratelimit.reset()


@pytest.fixture
def klient() -> TestClient:
    """En liten app med två skyddade endpoints och en oskyddad utanför prefixet."""
    app = FastAPI()
    api_auth.install_api_layer(app)

    @app.get("/v1/chat")
    async def chat(caller: ApiCaller = Depends(api_auth.require_scope("ai:chat"))) -> dict:
        return {"konsument": caller.consumer, "modeller": caller.allowed_models,
                "request_id": caller.request_id}

    @app.get("/v1/bilder")
    async def bilder(caller: ApiCaller = Depends(api_auth.require_scope("ai:image"))) -> dict:
        return {"ok": True}

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    # raise_server_exceptions=False: vi vill se 500-svaret som en konsument ser det.
    return TestClient(app, raise_server_exceptions=False)


def _issue(**over):
    args = dict(
        consumer="Intranätets AI-widget",
        owner_email="anna@exempelby.se",
        klass="öppen",
        scopes=["ai:chat"],
        created_by="admin@exempelby.se",
    )
    args.update(over)
    return api_keys.issue_key(**args)


def _auth(raw_key: str) -> dict:
    return {"Authorization": f"Bearer {raw_key}"}


# ---------------------------------------------------------------------------
# Godkänd väg
# ---------------------------------------------------------------------------

def test_giltig_nyckel_slapps_igenom_med_headers(klient):
    issued = _issue()
    r = klient.get("/v1/chat", headers=_auth(issued.raw_key))

    assert r.status_code == 200
    assert r.json()["konsument"] == "Intranätets AI-widget"
    assert r.json()["modeller"] == api_keys.allowed_models("öppen")
    assert r.headers[api_auth.REQUEST_ID_HEADER]
    assert r.headers[api_auth.RATE_LIMIT_HEADER] == str(settings.api_default_rate_limit_per_min)
    assert r.headers[api_auth.RATE_REMAINING_HEADER] == str(
        settings.api_default_rate_limit_per_min - 1
    )
    # request_id i kroppen och i headern är samma anrop.
    assert r.json()["request_id"] == r.headers[api_auth.REQUEST_ID_HEADER]


def test_klassen_bestammer_modellerna_anroparen_far_se(klient):
    """PLAN §4c: en intern nyckel ser bara den lokala modellen."""
    issued = _issue(klass="intern")
    r = klient.get("/v1/chat", headers=_auth(issued.raw_key))
    assert r.json()["modeller"] == ["formai-coder"]


def test_vagar_utanfor_prefixet_ror_vi_inte(klient):
    """Befintliga endpoints ska inte märka att API-lagret finns."""
    r = klient.get("/health")
    assert r.status_code == 200
    assert api_auth.REQUEST_ID_HEADER not in r.headers
    assert api_audit.list_events() == []      # ingen rad för intern trafik


# ---------------------------------------------------------------------------
# Nekade vägar — en per orsak
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("headers, kod", [
    ({}, "unauthorized"),                                        # ingen header
    ({"Authorization": ""}, "unauthorized"),                     # tom header
    ({"Authorization": "formai_live_abc123def"}, "unauthorized"),  # utan Bearer
    ({"Authorization": "Basic abc123"}, "unauthorized"),         # fel schema
    ({"Authorization": "Bearer "}, "unauthorized"),              # Bearer utan nyckel
    ({"Authorization": "Bearer sk-ant-nagot"}, "unauthorized"),  # annat nyckelformat
])
def test_saknad_eller_trasig_header_ger_401(klient, headers, kod):
    r = klient.get("/v1/chat", headers=headers)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == kod


def test_okand_nyckel_ger_401_invalid_key(klient):
    r = klient.get("/v1/chat", headers=_auth(api_keys.KEY_PREFIX + "x" * 40))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_key"


def test_sparrad_nyckel_ger_eget_felmeddelande(klient):
    issued = _issue()
    api_keys.revoke_key(issued.record["id"], by="admin@exempelby.se", reason="läckt")
    r = klient.get("/v1/chat", headers=_auth(issued.raw_key))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "key_revoked"


def test_utgangen_nyckel_ger_eget_felmeddelande(klient, monkeypatch):
    issued = _issue(valid_days=1)
    # Snabba fram tiden i lagret i stället för att vänta ett dygn.
    api_keys.verify(issued.raw_key, touch=False,
                    now=datetime.now(timezone.utc) + timedelta(days=2))
    r = klient.get("/v1/chat", headers=_auth(issued.raw_key))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "key_expired"


def test_saknad_scope_ger_403_med_beviljade_scopes_i_meddelandet(klient):
    issued = _issue(scopes=["ai:chat"])
    r = klient.get("/v1/bilder", headers=_auth(issued.raw_key))
    assert r.status_code == 403
    fel = r.json()["error"]
    assert fel["code"] == "forbidden"
    assert "ai:image" in fel["message"] and "ai:chat" in fel["message"]


def test_rate_limit_ger_429_med_retry_after(klient):
    issued = _issue(rate_limit_per_min=2)
    assert klient.get("/v1/chat", headers=_auth(issued.raw_key)).status_code == 200
    assert klient.get("/v1/chat", headers=_auth(issued.raw_key)).status_code == 200

    r = klient.get("/v1/chat", headers=_auth(issued.raw_key))
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["Retry-After"]) >= 1


def test_rate_limit_slar_fore_scope_kollen(klient):
    """Den som hamrar med fel scope ska mötas av taket, inte av en gratis 403-loop."""
    issued = _issue(scopes=["ai:chat"], rate_limit_per_min=1)
    assert klient.get("/v1/bilder", headers=_auth(issued.raw_key)).status_code == 403
    r = klient.get("/v1/bilder", headers=_auth(issued.raw_key))
    assert r.status_code == 429


def test_felformatet_ar_samma_overallt(klient):
    """PLAN §6: {"error": {code, message, request_id}} — och request_id matchar headern."""
    r = klient.get("/v1/chat")
    kropp = r.json()
    assert set(kropp) == {"error"}
    assert set(kropp["error"]) == {"code", "message", "request_id"}
    assert kropp["error"]["request_id"] == r.headers[api_auth.REQUEST_ID_HEADER]


def test_nyckeln_läcker_aldrig_tillbaka_i_ett_felsvar(klient):
    issued = _issue(scopes=["ai:chat"])
    r = klient.get("/v1/bilder", headers=_auth(issued.raw_key))
    assert issued.raw_key not in r.text


# ---------------------------------------------------------------------------
# Revisionsloggen
# ---------------------------------------------------------------------------

def test_godkant_anrop_loggas_med_nyckel_och_scope(klient):
    issued = _issue()
    r = klient.get("/v1/chat", headers=_auth(issued.raw_key))

    rader = api_audit.list_events()
    assert len(rader) == 1
    rad = rader[0]
    assert rad["request_id"] == r.headers[api_auth.REQUEST_ID_HEADER]
    assert rad["key_id"] == issued.record["id"]
    assert rad["prefix"] == issued.record["prefix"]
    assert rad["consumer"] == "Intranätets AI-widget"
    assert rad["klass"] == "öppen"
    assert rad["scope"] == "ai:chat"
    assert rad["method"] == "GET" and rad["path"] == "/v1/chat"
    assert rad["status"] == 200 and rad["outcome"] == "ok"
    assert rad["duration_ms"] is not None


@pytest.mark.parametrize("scenario, forvantat_utfall, forvantad_status", [
    ("ingen_header", "missing", 401),
    ("okand", "unknown", 401),
    ("sparrad", "revoked", 401),
    ("fel_scope", "forbidden", 403),
])
def test_nekade_anrop_loggas_med_orsak(klient, scenario, forvantat_utfall, forvantad_status):
    """Det är i de nekade anropen ett missbruksmönster syns först."""
    if scenario == "ingen_header":
        klient.get("/v1/chat")
    elif scenario == "okand":
        klient.get("/v1/chat", headers=_auth(api_keys.KEY_PREFIX + "x" * 40))
    elif scenario == "sparrad":
        issued = _issue()
        api_keys.revoke_key(issued.record["id"], by="admin@exempelby.se")
        klient.get("/v1/chat", headers=_auth(issued.raw_key))
    else:
        issued = _issue(scopes=["ai:chat"])
        klient.get("/v1/bilder", headers=_auth(issued.raw_key))

    rad = api_audit.list_events()[0]
    assert rad["outcome"] == forvantat_utfall
    assert rad["status"] == forvantad_status


def test_loggen_bar_prefixet_men_aldrig_nyckeln_eller_hashen(klient):
    issued = _issue()
    klient.get("/v1/chat", headers=_auth(issued.raw_key))
    rad = api_audit.list_events()[0]
    text = str(dict(rad))
    assert issued.record["prefix"] in text          # spårbart
    assert issued.raw_key not in text               # men inte hemligheten
    assert api_keys.hash_key(issued.raw_key) not in text


def test_query_strang_loggas_inte(klient):
    """En query-sträng kan bära innehåll — bara vägen får loggas."""
    issued = _issue()
    klient.get("/v1/chat?fraga=personnummer%20191212121212",
               headers=_auth(issued.raw_key))
    rad = api_audit.list_events()[0]
    assert rad["path"] == "/v1/chat"
    assert "personnummer" not in str(dict(rad))


def test_okand_v1_vag_loggas_ocksa(klient):
    """404 på /v1 är signaturen för någon som skannar ytan."""
    klient.get("/v1/finns-inte")
    rad = api_audit.list_events()[0]
    assert rad["status"] == 404 and rad["key_id"] is None


def test_ip_loggning_kan_stangas_av(klient, monkeypatch):
    issued = _issue()
    klient.get("/v1/chat", headers={**_auth(issued.raw_key), "CF-Connecting-IP": "203.0.113.7"})
    assert api_audit.list_events()[0]["ip"] == "203.0.113.7"

    monkeypatch.setattr(settings, "api_audit_log_ip", False)
    klient.get("/v1/chat", headers={**_auth(issued.raw_key), "CF-Connecting-IP": "203.0.113.7"})
    assert api_audit.list_events()[0]["ip"] is None


def test_trasig_logg_falls_inte_over_api_et(klient, monkeypatch):
    """Loggen får larma, aldrig ta ner API:et för konsumenterna."""
    def _spräng(*a, **kw):
        raise RuntimeError("disken är full")

    monkeypatch.setattr(api_audit, "init_db", _spräng)
    issued = _issue()
    assert klient.get("/v1/chat", headers=_auth(issued.raw_key)).status_code == 200


def test_sammanfattning_per_nyckel(klient):
    issued = _issue(scopes=["ai:chat"])
    klient.get("/v1/chat", headers=_auth(issued.raw_key))
    klient.get("/v1/bilder", headers=_auth(issued.raw_key))     # 403

    s = api_audit.summary_for_key(issued.record["id"])
    assert s["anrop"] == 2 and s["fel"] == 1
    assert s["kostnad_usd"] == 0.0 and s["senast"] is not None


def test_utfallsrakning_for_admin_oversikten(klient):
    issued = _issue()
    klient.get("/v1/chat", headers=_auth(issued.raw_key))
    klient.get("/v1/chat")                                       # 401
    c = api_audit.counts(days=7)
    assert c["ok"] == 1 and c["missing"] == 1 and c["total"] == 2


def test_gallring_raderar_gamla_rader_men_sparar_nya(klient, monkeypatch):
    issued = _issue()
    klient.get("/v1/chat", headers=_auth(issued.raw_key))

    # En rad daterad 400 dagar bakåt, skriven direkt i lagret.
    gammal = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat(timespec="seconds")
    with api_keys.connect() as conn:
        conn.execute(
            "INSERT INTO api_audit (ts, request_id, method, path, status, outcome) "
            "VALUES (?, 'gammal', 'GET', '/v1/chat', 200, 'ok')", (gammal,)
        )

    assert api_audit.purge_older_than(365) == 1
    assert len(api_audit.list_events()) == 1


def test_gallring_med_noll_dagar_raderar_inget(klient, monkeypatch):
    """0 = spara. Ett nollställt konfigvärde ska inte tömma revisionsloggen."""
    issued = _issue()
    klient.get("/v1/chat", headers=_auth(issued.raw_key))
    monkeypatch.setattr(settings, "api_audit_retention_days", 0)
    assert api_audit.purge_older_than() == 0
    assert len(api_audit.list_events()) == 1


# ---------------------------------------------------------------------------
# Programmeringsfel ska fångas tidigt
# ---------------------------------------------------------------------------

def test_okand_scope_i_en_endpoint_definition_kastar_direkt():
    """Ett stavfel i en dekorator ska stoppa tjänsten från att starta."""
    with pytest.raises(api_keys.ApiKeyError):
        api_auth.require_scope("ai:chattt")


def test_kostnad_kan_registreras_pa_anropet():
    """S2:s gateway-proxy fyller i kostnaden — den ska hamna i revisionsraden.

    Fel eller saknad kostnad får aldrig fälla anropet: hellre en rad utan kostnad än
    ett 500-svar på ett i övrigt korrekt API-anrop.
    """
    req = StarletteRequest({"type": "http", "method": "GET", "path": "/v1/chat", "headers": []})

    api_auth.record_cost(req, 0.0123)
    assert req.state.api_cost_usd == 0.0123
    api_auth.record_cost(req, None)
    assert req.state.api_cost_usd == 0.0123          # None rör inte ett satt värde
    api_auth.record_cost(req, "inte ett tal")
    assert req.state.api_cost_usd == 0.0123          # skräp ignoreras tyst
