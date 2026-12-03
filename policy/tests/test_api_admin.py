"""Tester för ansökan → admin-godkännande → utfärdad nyckel (S2), över HTTP.

Här verifieras de löften som gör att ytan alls får släppas ut:

- **Bara admin kan skapa en nyckel.** Ingen annan väg finns.
- **Admins värden gäller** — inte ansökans önskemål.
- **Klartexten visas en gång**, i svaret på godkännandet, och aldrig igen.
- **Ingen nyckel utan tak:** saknas gatewayen kan AI-behörigheter inte beviljas, och
  misslyckas utfärdandet städas gateway-nyckeln bort.

Gatewayen simuleras med `httpx.MockTransport` — inget nätverk, ingen GPU.
"""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import (api_applications, api_audit, api_docs, api_keys, litellm_admin,
                 ratelimit)
from app.config import settings
from app.routers import api_keys as api_keys_router

#: Den ÄKTA httpx-klassen, fångad före alla monkeypatchar. Patcharna nedan sätter
#: `litellm_admin.httpx.AsyncClient`, vilket är samma objekt som globala `httpx` — läser
#: man klassen efter en patch får man en tidigare fixtures fejk och testet mäter fel.
REAL_ASYNC_CLIENT = httpx.AsyncClient


def _mock_gateway(monkeypatch, handler):
    """Byt AsyncClient mot en som svarar via `handler` (httpx.MockTransport)."""
    monkeypatch.setattr(
        litellm_admin.httpx, "AsyncClient",
        lambda *a, **kw: REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler)))


ADMIN = "chef@exempelby.se"
UTVECKLARE = "anna@exempelby.se"


@pytest.fixture(autouse=True)
def _miljo(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "api_keys_db_path", str(tmp_path / "nycklar.db"))
    monkeypatch.setattr(settings, "api_applications_path", str(tmp_path / "ansok.json"))
    monkeypatch.setattr(settings, "admins_path", str(tmp_path / "admins.json"))
    monkeypatch.setattr(settings, "admin_emails", ADMIN)
    monkeypatch.setattr(settings, "litellm_master_key", "sk-test-master")
    api_keys.init_db()
    api_audit.init_db()
    ratelimit.reset()


@pytest.fixture
def gateway_anrop(monkeypatch) -> list[dict]:
    """Fånga anropen till LiteLLM och svara som gatewayen gör."""
    anrop: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        kropp = json.loads(request.content) if request.content else {}
        anrop.append({"url": str(request.url), "body": kropp,
                      "auth": request.headers.get("authorization")})
        if request.url.path.endswith("/key/generate"):
            return httpx.Response(200, json={"key": "sk-virtuell-" + kropp["key_alias"],
                                             "key_alias": kropp["key_alias"]})
        if request.url.path.endswith("/key/delete"):
            return httpx.Response(200, json={"deleted_keys": kropp.get("keys", [])})
        return httpx.Response(404, json={"error": "okänd väg"})

    _mock_gateway(monkeypatch, handler)
    return anrop


@pytest.fixture
def klient() -> TestClient:
    app = FastAPI()
    app.include_router(api_keys_router.router)
    return TestClient(app, raise_server_exceptions=False)


def _h(email: str) -> dict:
    return {"X-Auth-Request-Email": email}


def _ansok(klient, **over) -> dict:
    body = {
        "consumer": "Intranätets synpunktsanalys",
        "syfte": "Sammanfatta inkomna synpunkter inför samråd i medborgardialogen.",
        "klass_uppgiven": "öppen",
        "scopes_onskade": ["ai:chat", "portfolio:read"],
        "volym": "ca 200 anrop/dag",
    }
    body.update(over)
    r = klient.post("/api/ansok", json=body, headers=_h(UTVECKLARE))
    assert r.status_code == 200, r.text
    return r.json()["ansokan"]


def _godkann(klient, app_id, **over):
    body = {"beslut": "godkann"}
    body.update(over)
    return klient.post(f"/api/ansokningar/{app_id}/beslut", json=body, headers=_h(ADMIN))


# ---------------------------------------------------------------------------
# Grindarna
# ---------------------------------------------------------------------------

def test_bara_admin_ser_admin_sidan(klient):
    assert klient.get("/admin/api-nycklar", headers=_h(ADMIN)).status_code == 200
    r = klient.get("/admin/api-nycklar", headers=_h(UTVECKLARE))
    assert r.status_code == 403 and "endast för administratörer" in r.text.lower()


@pytest.mark.parametrize("metod, vag", [
    ("get", "/api/ansokningar"),
    ("get", "/api/ansokningar/_counts"),
    ("get", "/api/nycklar"),
    ("post", "/api/nycklar/svep"),
])
def test_admin_endpoints_ar_stangda_for_vanliga_anvandare(klient, metod, vag):
    r = getattr(klient, metod)(vag, headers=_h(UTVECKLARE))
    assert r.status_code == 403


def test_ingen_kan_godkanna_sin_egen_ansokan(klient, gateway_anrop):
    a = _ansok(klient)
    r = klient.post(f"/api/ansokningar/{a['id']}/beslut",
                    json={"beslut": "godkann"}, headers=_h(UTVECKLARE))
    assert r.status_code == 403
    assert api_keys.list_keys() == []          # ingen nyckel skapades


def test_ansokan_kraver_inloggning(klient):
    r = klient.post("/api/ansok", json={"consumer": "x", "syfte": "y" * 30,
                                        "klass_uppgiven": "öppen",
                                        "scopes_onskade": ["ai:chat"]})
    assert r.status_code == 401


def test_sokanden_ar_den_inloggade_inte_ett_falt(klient):
    """En ansökan kan inte skickas in i någon annans namn."""
    a = _ansok(klient)
    assert a["applicant_email"] == UTVECKLARE


# ---------------------------------------------------------------------------
# Godkännandet
# ---------------------------------------------------------------------------

def test_godkannande_ger_nyckel_en_gang_med_gateway_nyckel(klient, gateway_anrop):
    a = _ansok(klient)
    r = _godkann(klient, a["id"])
    assert r.status_code == 200, r.text
    d = r.json()

    assert d["key"].startswith(api_keys.KEY_PREFIX)
    assert d["scopes"] == ["ai:chat", "portfolio:read"]
    assert d["klass"] == "öppen"
    assert d["owner_email"] == UTVECKLARE
    assert d["gateway_alias"] == f"formai-api-{a['id']}"

    # Gatewayen anropades med rätt modeller och budget, och med MASTERnyckeln.
    gen = [x for x in gateway_anrop if x["url"].endswith("/key/generate")]
    assert len(gen) == 1
    assert gen[0]["body"]["models"] == api_keys.allowed_models("öppen")
    assert gen[0]["body"]["max_budget"] == settings.api_default_monthly_budget_usd
    assert gen[0]["auth"] == "Bearer sk-test-master"
    assert "/v1/" not in gen[0]["url"]          # admin-vägen ligger i roten

    # Nyckeln fungerar, och gateway-nyckeln är kopplad serverside.
    verifierad = api_keys.verify(d["key"])
    assert verifierad.ok
    assert api_keys.gateway_key_for(d["key_id"]) == f"sk-virtuell-formai-api-{a['id']}"

    # Ansökan är godkänd och pekar på nyckeln.
    ans = api_applications.get_application(a["id"])
    assert ans["status"] == "approved" and ans["key_id"] == d["key_id"]
    assert ans["decided_by"] == ADMIN


def test_nyckeln_kan_inte_hamtas_igen(klient, gateway_anrop):
    a = _ansok(klient)
    nyckel = _godkann(klient, a["id"]).json()["key"]

    lista = klient.get("/api/nycklar", headers=_h(ADMIN)).json()["nycklar"]
    assert nyckel not in json.dumps(lista)
    mina = klient.get("/api/mina", headers=_h(UTVECKLARE)).json()
    assert nyckel not in json.dumps(mina)
    # Inte heller den virtuella gateway-nyckeln läcker ut.
    assert "sk-virtuell" not in json.dumps(lista) + json.dumps(mina)


def test_admins_varden_slar_ansokans_onskemal(klient, gateway_anrop):
    """Ansökan önskar öppen klass och två scopes; admin ger intern och en scope."""
    a = _ansok(klient, klass_uppgiven="öppen", scopes_onskade=["ai:chat", "portfolio:read"])
    d = _godkann(klient, a["id"], klass="intern", scopes=["portfolio:read"],
                 rate_limit_per_min=10, monthly_budget_usd=5, valid_days=30).json()

    rec = api_keys.get_key(d["key_id"])
    assert rec["klass"] == "intern"
    assert rec["scopes"] == ["portfolio:read"]
    assert rec["rate_limit_per_min"] == 10 and rec["monthly_budget_usd"] == 5.0
    assert d["allowed_models"] == ["formai-coder"]
    # Inga ai:-scopes -> ingen gateway-nyckel behövdes.
    assert d["gateway_alias"] is None
    assert not [x for x in gateway_anrop if x["url"].endswith("/key/generate")]


def test_scope_som_inte_ar_byggd_kan_inte_beviljas(klient, gateway_anrop):
    a = _ansok(klient, scopes_onskade=["ai:chat", "mcp"])
    r = _godkann(klient, a["id"], scopes=["mcp"])
    assert r.status_code == 422 and "mcp" in r.json()["detail"]
    assert api_keys.list_keys() == []


def test_ai_scope_nekas_nar_gatewayen_inte_ar_konfigurerad(klient, monkeypatch):
    monkeypatch.setattr(settings, "litellm_master_key", "")
    a = _ansok(klient)
    r = _godkann(klient, a["id"], scopes=["ai:chat"])
    assert r.status_code == 503 and "LITELLM_MASTER_KEY" in r.json()["detail"]
    assert api_keys.list_keys() == []

    # Men registerscopes går att bevilja — de rör aldrig gatewayen.
    r2 = _godkann(klient, a["id"], scopes=["portfolio:read"])
    assert r2.status_code == 200


def test_gateway_fel_ger_ingen_nyckel(klient, monkeypatch):
    _mock_gateway(monkeypatch, lambda req: httpx.Response(500, text="budget-tjänsten nere"))
    a = _ansok(klient)
    r = _godkann(klient, a["id"])
    assert r.status_code == 502
    assert api_keys.list_keys() == []
    assert api_applications.get_application(a["id"])["status"] == "pending"


def test_trasigt_beslut_rullar_tillbaka_gateway_nyckeln(klient, gateway_anrop):
    """Steg 3 misslyckas -> gateway-nyckeln får inte ligga kvar och skräpa i LiteLLM."""
    a = _ansok(klient)
    r = _godkann(klient, a["id"], valid_days=9999)       # ogiltigt -> ApiKeyError
    assert r.status_code == 422

    assert api_keys.list_keys() == []
    borttagna = [x for x in gateway_anrop if x["url"].endswith("/key/delete")]
    assert len(borttagna) == 1
    assert borttagna[0]["body"]["keys"] == [f"sk-virtuell-formai-api-{a['id']}"]


def test_dubbelklick_ger_inte_tva_nycklar(klient, gateway_anrop):
    a = _ansok(klient)
    assert _godkann(klient, a["id"]).status_code == 200
    r = _godkann(klient, a["id"])
    assert r.status_code == 409 and "redan godkänd" in r.json()["detail"]
    assert len(api_keys.list_keys()) == 1


def test_beslut_pa_okand_ansokan_ger_404(klient):
    r = _godkann(klient, "finns-inte")
    assert r.status_code == 404


def test_rata_och_komplettera_kraver_kommentar(klient):
    a = _ansok(klient)
    assert klient.post(f"/api/ansokningar/{a['id']}/beslut",
                       json={"beslut": "rata"}, headers=_h(ADMIN)).status_code == 422
    assert klient.post(f"/api/ansokningar/{a['id']}/beslut",
                       json={"beslut": "komplettera"}, headers=_h(ADMIN)).status_code == 422

    r = klient.post(f"/api/ansokningar/{a['id']}/beslut",
                    json={"beslut": "rata", "comment": "Saknar rättsligt stöd."},
                    headers=_h(ADMIN))
    assert r.status_code == 200 and r.json()["ansokan"]["status"] == "rejected"


def test_okant_beslut_avvisas(klient):
    a = _ansok(klient)
    r = klient.post(f"/api/ansokningar/{a['id']}/beslut",
                    json={"beslut": "kanske"}, headers=_h(ADMIN))
    assert r.status_code == 422


def test_komplettering_kan_bara_goras_av_sokanden(klient):
    a = _ansok(klient)
    klient.post(f"/api/ansokningar/{a['id']}/beslut",
                json={"beslut": "komplettera", "comment": "Vilken data?"}, headers=_h(ADMIN))

    r = klient.post(f"/api/ansok/{a['id']}/komplettera", json={"text": "Bara publik data."},
                    headers=_h("nagon.annan@exempelby.se"))
    assert r.status_code == 403

    r = klient.post(f"/api/ansok/{a['id']}/komplettera", json={"text": "Bara publik data."},
                    headers=_h(UTVECKLARE))
    assert r.status_code == 200 and r.json()["ansokan"]["status"] == "pending"


# ---------------------------------------------------------------------------
# Förvaltning
# ---------------------------------------------------------------------------

def test_sparr_tar_bort_gateway_nyckeln_och_biter_direkt(klient, gateway_anrop):
    a = _ansok(klient)
    d = _godkann(klient, a["id"]).json()

    r = klient.post(f"/api/nycklar/{d['key_id']}/sparra",
                    json={"reason": "läckt i en publik commit"}, headers=_h(ADMIN))
    assert r.status_code == 200 and r.json()["gateway_borttagen"] is True

    assert api_keys.verify(d["key"]).reason == "revoked"
    assert api_keys.gateway_key_for(d["key_id"]) is None
    rec = api_keys.get_key(d["key_id"])
    assert rec["revoked_by"] == ADMIN and "läckt" in rec["revoke_reason"]


def test_sparr_biter_aven_nar_gatewayen_inte_svarar(klient, gateway_anrop, monkeypatch):
    """Vår spärr får aldrig blockeras av att LiteLLM är nere."""
    a = _ansok(klient)
    d = _godkann(klient, a["id"]).json()

    _mock_gateway(monkeypatch, lambda req: httpx.Response(500))
    r = klient.post(f"/api/nycklar/{d['key_id']}/sparra",
                    json={"reason": "läckt"}, headers=_h(ADMIN))
    assert r.status_code == 200 and r.json()["gateway_borttagen"] is False
    assert api_keys.verify(d["key"]).reason == "revoked"


def test_sparr_av_okand_nyckel_ger_404(klient):
    r = klient.post("/api/nycklar/finns-inte/sparra", json={"reason": "x"}, headers=_h(ADMIN))
    assert r.status_code == 404


def test_rotation_ger_ny_klartext_och_behaller_gateway_nyckeln(klient, gateway_anrop):
    a = _ansok(klient)
    gammal = _godkann(klient, a["id"]).json()

    r = klient.post(f"/api/nycklar/{gammal['key_id']}/rotera", headers=_h(ADMIN))
    assert r.status_code == 200
    ny = r.json()
    assert ny["key"] != gammal["key"]
    assert api_keys.verify(ny["key"]).ok
    assert api_keys.verify(gammal["key"]).ok            # under övergångsfönstret
    # Budgeten ska inte nollas av ett nyckelbyte.
    assert api_keys.gateway_key_for(ny["key_id"]) == api_keys.gateway_key_for(gammal["key_id"])


def test_nyckellistan_visar_anvandning_och_counts(klient, gateway_anrop):
    a = _ansok(klient)
    d = _godkann(klient, a["id"]).json()
    api_audit.log(request_id="r1", method="POST", path="/v1/ai/chat/completions",
                  status=200, outcome="ok", key_id=d["key_id"], cost_usd=0.02)

    svar = klient.get("/api/nycklar", headers=_h(ADMIN)).json()
    rad = svar["nycklar"][0]
    assert rad["anvandning"]["anrop"] == 1
    assert rad["anvandning"]["kostnad_usd"] == 0.02
    assert svar["counts"]["active"] == 1


def test_handelser_per_nyckel(klient, gateway_anrop):
    a = _ansok(klient)
    d = _godkann(klient, a["id"]).json()
    api_audit.log(request_id="r1", method="GET", path="/v1/registry", status=200,
                  outcome="ok", key_id=d["key_id"])

    svar = klient.get(f"/api/nycklar/{d['key_id']}/handelser", headers=_h(ADMIN)).json()
    assert len(svar["handelser"]) == 1
    assert svar["handelser"][0]["path"] == "/v1/registry"
    assert svar["sammanfattning"]["anrop"] == 1


def test_svep_stadar_och_varnar_for_utgang(klient, gateway_anrop, monkeypatch):
    a = _ansok(klient)
    d = _godkann(klient, a["id"], valid_days=10, scopes=["portfolio:read"]).json()

    r = klient.post("/api/nycklar/svep", headers=_h(ADMIN))
    assert r.status_code == 200
    svar = r.json()
    assert svar["expired_antal"] == 0
    assert [k["id"] for k in svar["gar_ut_snart"]] == [d["key_id"]]
    assert "gallrade_loggrader" in svar


# ---------------------------------------------------------------------------
# Dokumentationen som sidan bygger på
# ---------------------------------------------------------------------------

def test_dokumentationen_ar_lasbar_for_utvecklaren(klient):
    r = klient.get("/api/dokumentation", headers=_h(UTVECKLARE))
    assert r.status_code == 200
    d = r.json()
    assert len(d["scopes"]) == len(api_keys.VALID_SCOPES)
    assert d["gateway_klar"] is True


def test_admin_sidan_bar_hela_dokumentationen_utan_javascript(klient):
    """Beslutsunderlaget är SERVER-renderat — det får inte bero på ett extra anrop.

    Regressionsskydd: i drift saknades `/api/*` i Traefik-allowlisten, så sidans
    fetch('/api/dokumentation') fick forma-ui:s index.html. JSON-parsningen dog och
    sidan visade rubriker utan innehåll — beslutsunderlaget försvann tyst.
    """
    html = klient.get("/admin/api-nycklar", headers=_h(ADMIN)).text

    for text in ("Vad en API-nyckel ger", "Det här ger den INTE",
                 "Kontrollera innan du godkänner", "Dataklassen på nyckeln styr modellvalet",
                 "Standardtak och livscykel", "Så här går det till",
                 "Godkänn och skapa nyckel", "Nyckeln visas bara en gång"):
        assert text in html, text

    # Varje behörighet, med sin egen text — inte bara rubriken.
    for scope, info in api_docs.SCOPES.items():
        assert scope in html and info["titel"] in html
        for rad in info["kan_inte"]:
            assert rad[:40] in html, f"{scope}: 'kan_inte' saknas i sidan"

    # Klasserna med sina FAKTISKA modeller (ur klassningspolicyn, ej hårdkodat).
    assert "formai-coder" in html
    for klass in ("öppen", "intern", "personuppgift", "känslig"):
        assert klass in html

    # Taken som gäller vid ett godkännande.
    assert str(settings.api_default_rate_limit_per_min) in html
    assert "EJ AKTIVERAD" in html          # transkript/MCP kan inte beviljas
    assert "<!--DOKUMENTATION-->" not in html


def test_admin_sidan_varnar_nar_gatewayen_saknas(klient, monkeypatch):
    monkeypatch.setattr(settings, "litellm_master_key", "")
    html = klient.get("/admin/api-nycklar", headers=_h(ADMIN)).text
    assert "Gatewayen är inte kopplad" in html and "LITELLM_MASTER_KEY" in html


def test_ansokningssidan_forklarar_behorigheterna(klient):
    html = klient.get("/api/ansok", headers=_h(UTVECKLARE)).text
    assert "Vad en API-nyckel ger" in html
    assert "Det här ger den INTE" in html          # samma text som admin ser
    assert "nycklar skapas" in html.lower()
    # Utvecklaren behöver inte admins beslutsrutor.
    assert "Standardtak och livscykel" not in html
    assert "<!--DOKUMENTATION-->" not in html
