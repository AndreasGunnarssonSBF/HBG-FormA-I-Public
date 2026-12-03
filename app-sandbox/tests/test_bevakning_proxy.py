"""./bevakning i en byggd app: proxyn till policy (/bevakning/api/app/...).

Proxyn ska: kräva åtkomst till appen, skicka BESÖKARENS identitet (inte appägarens),
bara släppa igenom kända sökvägar och parametrar, och föra vidare policys status
(403 = inte din bevakning). Reglerna om vems bevakning som syns ligger i policy och
testas där (policy/tests/test_bevakning_app.py).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

AGARE = "agare@exempelby.se"


class _Svar:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


@pytest.fixture()
def anrop(monkeypatch):
    from app.routers import runtime
    sett: list[dict] = []
    svar = {"status": 200, "data": {"bevakningar": []}}

    class Klient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, headers=None):
            sett.append({"url": url, "params": params, "headers": headers})
            return _Svar(svar["status"], svar["data"])

    monkeypatch.setattr(runtime.httpx, "AsyncClient", Klient)
    monkeypatch.setattr(runtime.settings, "policy_url", "http://policy:8000", raising=False)
    runtime.ratelimit.reset()
    return sett, svar


@pytest.fixture()
def klient(tmp_path, monkeypatch, anrop):
    from app import main, policy_client
    from app._common import reg, settings
    monkeypatch.setattr(settings, "apps_dir", str(tmp_path))
    monkeypatch.setattr(reg, "get", lambda pid: {"project_id": pid, "owner_email": AGARE} if pid == "app-1" else None)
    monkeypatch.setattr(reg, "touch", lambda pid: None)

    async def _admin(e):
        return False
    monkeypatch.setattr(policy_client, "is_admin", _admin)
    return TestClient(main.app)


def H(e):
    return {"X-Auth-Request-Email": e}


def test_lista_gar_till_policy_med_besokarens_identitet(klient, anrop):
    sett, _ = anrop
    r = klient.get("/app/app-1/bevakning", headers=H(AGARE))
    assert r.status_code == 200 and r.json() == {"bevakningar": []}
    assert sett[-1]["url"] == "http://policy:8000/bevakning/api/app"
    assert sett[-1]["headers"] == {"X-Auth-Request-Email": AGARE}


def test_trender_med_bara_kanda_parametrar(klient, anrop):
    sett, _ = anrop
    klient.get("/app/app-1/bevakning/u-abc/trender?dagar=365&per=manad&hack=1", headers=H(AGARE))
    assert sett[-1]["url"].endswith("/bevakning/api/app/u-abc/trender")
    assert sett[-1]["params"] == {"dagar": "365", "per": "manad"}


def test_utkastet_nar_samma_endpoint(klient, anrop):
    sett, _ = anrop
    assert klient.get("/app/app-1/_utkast/bevakning/u-abc/analyser/2026-W40", headers=H(AGARE)).status_code == 200
    assert sett[-1]["url"].endswith("/bevakning/api/app/u-abc/analyser/2026-W40")


@pytest.mark.parametrize("vag", ["u-abc/profil", "u-abc/traffar/extra", "u.abc/traffar", "u-abc/analyser/x"])
def test_okanda_sokvagar_nar_aldrig_policy(klient, anrop, vag):
    sett, _ = anrop
    assert klient.get(f"/app/app-1/bevakning/{vag}", headers=H(AGARE)).status_code == 404
    assert sett == []


def test_utan_atkomst_till_appen_403(klient, anrop):
    sett, _ = anrop
    assert klient.get("/app/app-1/bevakning", headers=H("annan@exempelby.se")).status_code == 403
    assert sett == []


def test_policys_nej_fors_vidare(klient, anrop):
    _, svar = anrop
    svar.update(status=403, data={"detail": "Den här bevakningen är inte din."})
    r = klient.get("/app/app-1/bevakning/u-abc/traffar", headers=H(AGARE))
    assert r.status_code == 403 and "inte din" in r.json()["detail"]


def test_bara_get(klient):
    assert klient.post("/app/app-1/bevakning", headers=H(AGARE), json={}).status_code == 405
