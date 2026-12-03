"""/vem-ar-jag — testsidan för SSO + Graph (chef). Bara en person, token visas aldrig."""
from __future__ import annotations

import base64
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import vem_ar_jag as v

ADMIN_ADRESS = "permanent.admin@exempelby.se"


def jwt(**claims) -> str:
    kod = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{kod({'alg': 'none'})}.{kod(claims)}.HEMLIGSIGNATUR"


TOKEN = jwt(aud="00000003-0000-0000-c000-000000000000", scp="openid profile email User.Read", exp=1790000000)


class Svar:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


@pytest.fixture()
def klient(monkeypatch):
    monkeypatch.setattr(v.settings, "vem_ar_jag_tillatna", ADMIN_ADRESS)
    app = FastAPI()
    app.include_router(v.router)
    return TestClient(app)


def graf(monkeypatch, svar: dict):
    anrop = []

    def hamta(url, headers):
        anrop.append((url, headers["Authorization"]))
        return next(s for nyckel, s in svar.items() if nyckel in url)

    monkeypatch.setattr(v.httpx, "get", lambda url, headers, timeout: hamta(url, headers))
    return anrop


def som(e, token=TOKEN):
    h = {"X-Auth-Request-Email": e}
    if token:
        h["X-Auth-Request-Access-Token"] = token
    return h


def test_andra_far_404_och_graph_anropas_inte(klient, monkeypatch):
    anrop = graf(monkeypatch, {})
    assert klient.get("/vem-ar-jag", headers=som("admin.annan@exempelby.se")).status_code == 404
    assert klient.get("/vem-ar-jag").status_code == 404                     # ingen identitet alls
    assert anrop == []


def test_chef_hittas(klient, monkeypatch):
    anrop = graf(monkeypatch, {
        "/me/manager": Svar(200, {"displayName": "Chef <b>Chefsson</b>", "mail": "chef@exempelby.se",
                                  "jobTitle": "Avdelningschef"}),
        "/me?": Svar(200, {"displayName": "Alva E", "mail": ADMIN_ADRESS, "department": "Stadsbyggnad"}),
    })
    r = klient.get("/vem-ar-jag", headers=som(ADMIN_ADRESS.upper()))
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert "chef@exempelby.se" in r.text and "Det går" in r.text
    assert "&lt;b&gt;Chefsson" in r.text and "<b>Chefsson" not in r.text      # escapat
    assert "User.Read" in r.text                                              # scp visas…
    assert "HEMLIGSIGNATUR" not in r.text and TOKEN not in r.text             # …token aldrig
    assert all(auth == f"Bearer {TOKEN}" for _, auth in anrop)                # användarens egen token


@pytest.mark.parametrize("status, tolkning", [
    (404, "INGEN chef är registrerad"),
    (403, "saknar behörighet att läsa chefen"),
    (401, "gäller inte för Graph"),
])
def test_felen_forklaras(klient, monkeypatch, status, tolkning):
    graf(monkeypatch, {"/me/manager": Svar(status, {"error": {"code": "X"}}), "/me?": Svar(200, {})})
    r = klient.get("/vem-ar-jag", headers=som(ADMIN_ADRESS))
    assert tolkning in r.text and "Det går" not in r.text


def test_utan_token_sags_det_rakt_ut(klient, monkeypatch):
    anrop = graf(monkeypatch, {})
    r = klient.get("/vem-ar-jag", headers=som(ADMIN_ADRESS, token=""))
    assert "Ingen Graph-token" in r.text and anrop == []


def test_token_info_tal_skrap():
    assert v.token_info("inte.en-token") == {"lasbar": False}
    assert v.token_info(TOKEN)["scp"] == "openid profile email User.Read"
