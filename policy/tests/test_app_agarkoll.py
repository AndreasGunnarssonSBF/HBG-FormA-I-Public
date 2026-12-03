"""Ägarkollen på delning och publicering måste ligga i POLICY.

Bakgrund: `apps_overview._headers()` skickar alltid master-nyckeln, och app-sandbox
tolkar nyckeln som admin — dess egna ägarkontroller hoppas därför över för allt som
kommer via policy. Utan en kontroll här kunde vem som helst som var inloggad dela,
lista delningar för, eller återkalla delningar på någon annans app.

Testerna kör mot rutt-funktionerna direkt och mockar bara app-sandbox-anropet.
"""
from __future__ import annotations

import asyncio

import pytest

from app import apps_overview
from app.routers import apps as apps_router

AGARE = "agare@exempelby.se"
ANNAN = "nagon.annan@exempelby.se"
PID = "app-testad"

APPLISTA = {"apps": [{"project_id": PID, "title": "Testapp", "owner_email": AGARE}]}


@pytest.fixture(autouse=True)
def _mocka_sandbox(monkeypatch):
    """app-sandbox svarar med en app som ägs av AGARE. Alla skrivningar räknas."""
    skrivningar: list[tuple] = []

    async def fake_get(path: str):
        if path.startswith("/apps"):
            return APPLISTA
        return {"shares": [{"email": "delad@exempelby.se", "status": "approved"}]}

    async def fake_post(path, body=None, user=None):
        skrivningar.append(("POST", path, user))
        return 200, {"share": {"id": 1, "status": "pending"}, "app": {"publish_status": "pending"}}

    async def fake_delete(path, user=None):
        skrivningar.append(("DELETE", path, user))
        return 200, {}

    monkeypatch.setattr(apps_overview, "_get", fake_get)
    monkeypatch.setattr(apps_overview, "_post", fake_post)
    monkeypatch.setattr(apps_overview, "_delete", fake_delete)
    monkeypatch.setattr(apps_router, "is_admin", lambda u: False)
    return skrivningar


def _dela(user: str):
    return asyncio.run(apps_router.appar_share_add(
        PID, apps_router.ShareReq(email="ny@exempelby.se"),
        cf_access_authenticated_user_email=None, x_auth_request_email=user))


def _lista(user: str):
    return asyncio.run(apps_router.appar_shares(
        PID, cf_access_authenticated_user_email=None, x_auth_request_email=user))


def _aterkalla(user: str):
    return asyncio.run(apps_router.appar_share_remove(
        PID, "delad@exempelby.se",
        cf_access_authenticated_user_email=None, x_auth_request_email=user))


def _publicera(user: str):
    return asyncio.run(apps_router.appar_publish_request(
        PID, cf_access_authenticated_user_email=None, x_auth_request_email=user))


# --- ägaren får ---------------------------------------------------------------

@pytest.mark.parametrize("anrop", [_dela, _lista, _aterkalla, _publicera])
def test_agaren_far(anrop):
    assert anrop(AGARE) is not None


# --- någon annan får INTE (det här är luckan) ---------------------------------

@pytest.mark.parametrize("anrop", [_dela, _lista, _aterkalla, _publicera])
def test_annan_anvandare_nekas(anrop, _mocka_sandbox):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        anrop(ANNAN)
    assert e.value.status_code == 403
    # Viktigast: inget nådde app-sandbox. Ett 403 som ändå hunnit skriva är inget skydd.
    assert _mocka_sandbox == []


@pytest.mark.parametrize("anrop", [_dela, _lista, _aterkalla, _publicera])
def test_utan_inloggning_nekas(anrop):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        anrop("")
    assert e.value.status_code == 403


# --- admin får ----------------------------------------------------------------

def test_admin_far_aven_utan_agarskap(monkeypatch):
    monkeypatch.setattr(apps_router, "is_admin", lambda u: True)
    assert _dela(ANNAN) is not None


# --- fail-closed --------------------------------------------------------------

def test_nekar_nar_applistan_inte_gar_att_lasa(monkeypatch):
    """Kan vi inte verifiera ägarskap ska vi neka, inte gissa."""
    async def trasig_get(path: str):
        raise RuntimeError("app-sandbox nere")
    monkeypatch.setattr(apps_overview, "_get", trasig_get)
    assert asyncio.run(apps_overview.is_owner_or_admin(PID, AGARE, False)) is False


def test_agarkollen_skapar_inga_filer(monkeypatch):
    """Kollen använde först list_overview(), som anropar ensure_project_md och
    SKAPAR filer på disk. En behörighetskontroll ska inte ha biverkningar."""
    from app import project_md
    skapade: list = []
    monkeypatch.setattr(project_md, "ensure_project_md",
                        lambda *a, **k: skapade.append(a))
    asyncio.run(apps_overview.is_owner_or_admin(PID, AGARE, False))
    asyncio.run(apps_overview.is_owner_or_admin(PID, ANNAN, False))
    assert skapade == []


# --- systemägare krävs innan appen lämnar byggaren (styrningsmodellen) --------

def test_delning_pekar_ut_byggaren_som_systemagare():
    """Ingen app ska kunna delas vidare utan att någon står som systemägare. Den som
    delar ÄR nästan alltid byggaren — då skrivs hen in i stället för att mötas av en
    spärr. Kravet uppfylls utan att någon blir stoppad."""
    from app import registry

    registry.set_meta(PID, owner="")          # nolla ev. tidigare test
    assert _dela(AGARE) is not None
    assert (registry._load_meta().get(PID) or {}).get("owner", "").lower() == AGARE


def test_delning_blockeras_nar_ingen_byggare_ar_kand(monkeypatch):
    """Den enda situation där spärren faktiskt slår till: en app som ingen äger och
    ingen byggt (importerad eller från tiden före ägarfältet). Då ska en människa
    peka ut en ägare — inte plattformen gissa."""
    from app import registry

    registry.set_meta(PID, owner="")

    async def utan_agare(path: str):
        if path.startswith("/apps"):
            return {"apps": [{"project_id": PID, "title": "Hittebarn", "owner_email": ""}]}
        return {"shares": []}

    monkeypatch.setattr(apps_overview, "_get", utan_agare)
    svar = asyncio.run(apps_overview.add_share(PID, "ny@exempelby.se", ANNAN, True))
    assert svar["ok"] is False
    assert "systemägare" in svar["error"]


def test_publicering_kraver_systemagare(monkeypatch):
    """Publicering öppnar appen för hela internet — där krävs en utpekad ägare
    oavsett dataklass."""
    from app import registry

    registry.set_meta(PID, owner="")

    async def utan_agare(path: str):
        if path.startswith("/apps"):
            return {"apps": [{"project_id": PID, "title": "Hittebarn", "owner_email": ""}]}
        return {"shares": []}

    monkeypatch.setattr(apps_overview, "_get", utan_agare)
    svar = asyncio.run(apps_overview.request_publish(PID, ANNAN))
    assert svar["ok"] is False
    assert "systemägare" in svar["error"]
