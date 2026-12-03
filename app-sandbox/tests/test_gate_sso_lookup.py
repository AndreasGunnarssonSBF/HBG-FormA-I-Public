"""Grinden måste kunna se en inloggad användare på /app/-routern.

`apps`-routern har bara app-access@docker — ingen sso/sso-headers — så Traefik sätter
aldrig X-Auth-Request-Email på appsökvägar. Utan uppslag mot SSO-sessionen ser grinden
varje inloggad användare som anonym och skickar den till /oauth2/start, som skickar
tillbaka den till samma sökväg: en evig loop (skarpt fel 2026-09-09). Testerna nedan
vaktar båda halvorna: att uppslaget används, och att det är fail-closed.
"""
import pytest
from fastapi.testclient import TestClient

from app import main as m
from app import _common
from app.routers import sharing

ADMIN = {"X-Admin-Key": "test-admin"}
ANNA = {"X-Auth-Request-Email": "anna@exempelby.se"}

client = TestClient(m.app)


def _sso_svarar(monkeypatch, email):
    """Låt SSO-uppslaget svara med en e-post (eller tom = utloggad). Riktiga _identitet
    körs — det är den kopplingen testet ska bevisa."""
    async def _fn(cookie):
        _fn.sedd_cookie = cookie
        return email
    monkeypatch.setattr(_common, "_email_ur_sso_session", _fn)
    return _fn


async def _fake_provision(project_id):
    return {"project_id": project_id, "project_key": f"pk_{project_id}"}


def _deploy(pid, monkeypatch):
    monkeypatch.setattr(m.hd, "provision", _fake_provision)
    r = client.post(f"/apps/{pid}", json={"title": pid}, headers={**ADMIN, **ANNA})
    assert r.status_code == 200, r.text


def _gate(pid, headers=None):
    return client.get(
        "/access/gate",
        headers={"X-Forwarded-Uri": f"/app/{pid}/", "X-Forwarded-Host": "forma.formai.example",
                 **(headers or {})},
        follow_redirects=False,
    )


def test_inloggad_agare_utan_header_slipper_in(monkeypatch):
    """Ägaren har en giltig sessionscookie men ingen identitets-header → 204, ingen loop."""
    _deploy("annas-app-sso", monkeypatch)

    sso = _sso_svarar(monkeypatch, "anna@exempelby.se")
    assert _gate("annas-app-sso", {"Cookie": "_oauth2_proxy=abc"}).status_code == 204
    assert sso.sedd_cookie == "_oauth2_proxy=abc"  # användarens egen cookie skickas vidare


def test_utloggad_skickas_till_inloggningen(monkeypatch):
    """Ingen giltig session → fortsatt 303 till /oauth2/start (fail-closed)."""
    _deploy("annas-app-utloggad", monkeypatch)

    _sso_svarar(monkeypatch, "")
    svar = _gate("annas-app-utloggad", {"Cookie": "nagot=annat"})
    assert svar.status_code == 303
    assert "/oauth2/start" in svar.headers["location"]


def test_agaren_kan_dela_sin_app_med_bara_cookie(monkeypatch):
    """Skarpt fel 2026-09-09: POST /app/<id>/share gav 403 for agaren. Samma orsak —
    /app/-routern satter ingen identitets-header, sa agaren sags som nagon annan."""
    _deploy("annas-app-dela", monkeypatch)
    _sso_svarar(monkeypatch, "anna@exempelby.se")
    r = client.post("/app/annas-app-dela/share", json={"email": "bjorn@exempelby.se"},
                    headers={"Cookie": "_oauth2_proxy=abc"})
    assert r.status_code == 200, r.text
    assert r.json()["share"]["status"] == "pending"


def test_utloggad_far_inte_dela(monkeypatch):
    """Fail-closed: ingen giltig session → 403, inte en delning i nagons namn."""
    _deploy("annas-app-dela-utloggad", monkeypatch)
    _sso_svarar(monkeypatch, "")
    r = client.post("/app/annas-app-dela-utloggad/share", json={"email": "bjorn@exempelby.se"},
                    headers={"Cookie": "nagot=annat"})
    assert r.status_code == 403


@pytest.mark.parametrize(
    "status,headers,vantat",
    [
        (202, {"X-Auth-Request-Email": "anna@exempelby.se"}, "anna@exempelby.se"),
        (202, {}, ""),          # 202 utan e-post → ingen identitet
        (401, {}, ""),          # ingen giltig session
        (500, {"X-Auth-Request-Email": "anna@exempelby.se"}, ""),  # bara 202 räknas
    ],
)
@pytest.mark.anyio
async def test_sso_uppslaget_ar_fail_closed(monkeypatch, status, headers, vantat):
    class _Svar:
        def __init__(self):
            self.status_code = status
            self.headers = headers

    class _Klient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, headers=None):
            return _Svar()

    monkeypatch.setattr(_common.httpx, "AsyncClient", lambda **kw: _Klient())
    assert await _common._email_ur_sso_session("_oauth2_proxy=abc") == vantat


@pytest.mark.anyio
async def test_utan_cookie_ingen_forfragan(monkeypatch):
    """Ingen cookie → vi ska inte ens fråga oauth2-proxy."""
    def _explodera(**kw):
        raise AssertionError("skulle inte anropas")

    monkeypatch.setattr(_common.httpx, "AsyncClient", _explodera)
    assert await _common._email_ur_sso_session(None) == ""


@pytest.fixture
def anyio_backend():
    return "asyncio"
