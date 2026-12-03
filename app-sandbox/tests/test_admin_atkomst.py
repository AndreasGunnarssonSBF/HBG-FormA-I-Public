"""Admins kommer alltid in (beslut 2026-10-13).

Tidigare kontrollerade både grinden och handlarna (data/filer/AI) bara ägare och
godkända delningar — en admin som skulle granska eller hjälpa till med en app fick
403 tills någon delat den. Nu kommer admin in överallt; alla andra som förut.
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from app import policy_client
from app._common import reg
from app.routers import runtime
from app.routers.sharing import access_gate

ADMIN = "admin@exempelby.se"
AGARE = "agare@exempelby.se"
ANNAN = "annan@exempelby.se"


@pytest.fixture(autouse=True)
def _admins(monkeypatch):
    async def is_admin(e):
        return (e or "").lower() == ADMIN
    monkeypatch.setattr(policy_client, "is_admin", is_admin)


@pytest.fixture()
def app_id():
    pid = "test-admin-atkomst"
    reg.upsert(pid, "Testapp", "nyckel", owner_email=AGARE)
    return pid


def _gate(pid, email):
    svar = asyncio.run(access_gate(x_forwarded_uri=f"/app/{pid}/", x_forwarded_host=None,
                                   x_forwarded_proto="http", x_auth_request_email=email,
                                   cf_access_authenticated_user_email=None))
    return svar.status_code


def test_admin_slapps_in_genom_grinden(app_id):
    assert _gate(app_id, ADMIN) == 204


def test_agaren_slapps_in_som_forut(app_id):
    assert _gate(app_id, AGARE) == 204


def test_annan_nekas_fortfarande(app_id):
    with pytest.raises(HTTPException) as e:
        _gate(app_id, ANNAN)
    assert e.value.status_code == 403


def test_admin_far_anvanda_appens_data_och_ai(app_id):
    asyncio.run(runtime._require_access(app_id, ADMIN))           # kastar inte
    with pytest.raises(HTTPException):
        asyncio.run(runtime._require_access(app_id, ANNAN))
    with pytest.raises(HTTPException):
        asyncio.run(runtime._require_access(app_id, None))         # ingen identitet: nej
