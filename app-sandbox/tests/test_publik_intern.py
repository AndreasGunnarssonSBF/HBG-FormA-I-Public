"""F-45: appsidor är interna som default, publika bara efter admin-godkännande.

Bakgrund — det här är ett regressionstest för ett skarpt hål. `/access/gate` hade en
"degraderad öppning": saknades identitet svarade den 204. Antagandet var att Cloudflare
Access alltid satte e-posten. Access kopplades bort vid SSO-cutovern 2026-09-04, och
därefter serverades VARJE appsida till vem som helst på internet (bevisat med en
oinloggad begäran 2026-09-07: HTTP 200 + hela appen).

Det viktigaste testet i filen är `test_intern_app_utan_identitet_slapps_INTE_igenom`.
Går det sönder är hålet tillbaka.
"""
from __future__ import annotations

import asyncio

import pytest

from app._common import reg, settings
from app.routers.sharing import access_gate, decide_publish, request_publish


def _gate(uri: str, email: str | None = None, host: str | None = None, proto: str = "http"):
    # proto="http" som default I TESTET med flit: så skickar Cloudflare/Traefik det
    # internt, och vi vill fånga om koden skulle råka lita på headern.
    return asyncio.run(access_gate(x_forwarded_uri=uri, x_forwarded_host=host,
                                   x_forwarded_proto=proto, x_auth_request_email=email,
                                   cf_access_authenticated_user_email=None))


def _status(svar) -> int:
    return getattr(svar, "status_code", None)


@pytest.fixture()
def app_med_agare():
    pid = "test-publik-intern"
    reg.upsert(pid, "Testapp", "nyckel", owner_email="agare@exempelby.se")
    yield pid


# --- default -----------------------------------------------------------------

def test_ny_app_ar_intern_som_default(app_med_agare):
    """Ingen app blir publik av sig själv — publicering kräver ett beslut."""
    assert reg.is_public(app_med_agare) is False
    assert (reg.get(app_med_agare).get("visibility") or "intern") == "intern"


def test_okand_app_raknas_som_intern():
    """Fail-closed: kan vi inte slå upp appen är den inte publik."""
    assert reg.is_public("finns-inte-alls") is False


# --- grinden: kärnan ---------------------------------------------------------

def test_intern_app_utan_identitet_slapps_INTE_igenom(app_med_agare):
    """⚠️ REGRESSIONSTEST FÖR HÅLET. Tidigare: 204 (öppet). Nu: 303 till inloggning."""
    svar = _gate(f"/app/{app_med_agare}/")
    assert _status(svar) == 303
    assert "/oauth2/start" in svar.headers["location"]
    assert app_med_agare in svar.headers["location"]      # returadressen bevaras


def test_omdirigeringen_pekar_pa_den_PUBLIKA_varden(app_med_agare):
    """En relativ Location löstes upp mot app-sandbox egen adress → webbläsaren fick
    `http://app-sandbox:8090/...` (onåbar, och läckte det interna namnet). Location
    ska byggas ur X-Forwarded-* och peka på den värd användaren faktiskt besökte."""
    svar = _gate(f"/app/{app_med_agare}/", host="forma.formai.example")
    loc = svar.headers["location"]
    assert loc.startswith("https://forma.formai.example/oauth2/start")
    assert "app-sandbox" not in loc

    # skapa-värden ska ge skapa-värden tillbaka, inte forma
    svar2 = _gate(f"/app/{app_med_agare}/", host="skapa.formai.example")
    assert svar2.headers["location"].startswith("https://skapa.formai.example/oauth2/start")


def test_alltid_https_aven_nar_headern_sager_http(app_med_agare):
    """Cloudflare terminerar TLS och skickar http vidare, så X-Forwarded-Proto ljuger
    om vad användaren faktiskt använde. En http-Location gav en extra rundtur."""
    svar = _gate(f"/app/{app_med_agare}/", host="forma.formai.example", proto="http")
    assert svar.headers["location"].startswith("https://")


def test_intern_app_med_agarens_identitet_slapps_igenom(app_med_agare):
    assert _status(_gate(f"/app/{app_med_agare}/", "agare@exempelby.se")) == 204


def test_intern_app_med_fel_identitet_ger_403(app_med_agare):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        _gate(f"/app/{app_med_agare}/", "nagon.annan@exempelby.se")
    assert e.value.status_code == 403


def test_okand_app_ger_404_inte_204():
    """Tidigare 204 — det läckte att sökvägen fanns och serverade vidare."""
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        _gate("/app/finns-inte-alls/")
    assert e.value.status_code == 404


def test_icke_app_sokvag_ror_vi_inte():
    assert _status(_gate("/welcome")) == 204


# --- publiceringsflödet ------------------------------------------------------

def test_begaran_gor_inte_appen_publik(app_med_agare):
    """Att be om publicering får inte i sig öppna appen."""
    asyncio.run(request_publish(app_med_agare, x_auth_request_email="agare@exempelby.se",
                                cf_access_authenticated_user_email=None, x_admin_key=None))
    assert reg.is_public(app_med_agare) is False
    assert reg.get(app_med_agare)["publish_status"] == "pending"
    assert _status(_gate(f"/app/{app_med_agare}/")) == 303   # fortfarande stängd


def test_annan_an_agaren_far_inte_begara(app_med_agare):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        asyncio.run(request_publish(app_med_agare, x_auth_request_email="fel@exempelby.se",
                                    cf_access_authenticated_user_email=None, x_admin_key=None))
    assert e.value.status_code == 403


def test_godkand_publicering_oppnar_utan_inloggning(app_med_agare):
    """Hela poängen med öppna lanen: en publik sida får inte kräva stadskonto."""
    asyncio.run(decide_publish(app_med_agare, approve=True,
                               x_admin_key=settings.master_key, x_auth_request_email=None))
    assert reg.is_public(app_med_agare) is True
    assert _status(_gate(f"/app/{app_med_agare}/")) == 204          # ingen identitet behövs


def test_aterkallad_publicering_stanger_igen(app_med_agare):
    """Samma väg används för att ta tillbaka en publicering — och den måste bita."""
    asyncio.run(decide_publish(app_med_agare, approve=True,
                               x_admin_key=settings.master_key, x_auth_request_email=None))
    assert _status(_gate(f"/app/{app_med_agare}/")) == 204
    asyncio.run(decide_publish(app_med_agare, approve=False,
                               x_admin_key=settings.master_key, x_auth_request_email=None))
    assert reg.is_public(app_med_agare) is False
    assert _status(_gate(f"/app/{app_med_agare}/")) == 303


def test_bara_admin_far_besluta(app_med_agare):
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        asyncio.run(decide_publish(app_med_agare, approve=True,
                                   x_admin_key="fel-nyckel", x_auth_request_email="agare@exempelby.se"))
    assert reg.is_public(app_med_agare) is False
