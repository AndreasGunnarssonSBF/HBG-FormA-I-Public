"""Åtkomstnivåer med tidsgräns (2026-10-13).

Privat (intern) → Hela organisationen (organisationen) → Publik. Att höja kräver begäran + admin-
godkännande och gäller 3, 6 eller 12 månader; därefter faller appen tillbaka till
privat av sig själv. Att sänka får ägaren/admin göra direkt. Appar som blev publika
före tidsgränsen (atkomst_till = NULL) behåller sin nivå (beslut 2026-10-13).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app import policy_client
from app._common import reg
from app.routers.sharing import access_gate

AGARE = "agare@exempelby.se"
KOLLEGA = "kollega@exempelby.se"
EXTERN = "nagon@gmail.com"


@pytest.fixture(autouse=True)
def _inga_admins(monkeypatch):
    async def nej(e):
        return False
    monkeypatch.setattr(policy_client, "is_admin", nej)


@pytest.fixture()
def pid():
    p = "test-atkomstnivaer"
    reg.upsert(p, "Testapp", "nyckel", owner_email=AGARE)
    reg.decide_publish(p, False, "test")          # nollställ till intern
    return p


def _gate(pid, email):
    try:
        return asyncio.run(access_gate(x_forwarded_uri=f"/app/{pid}/", x_forwarded_host=None,
                                       x_forwarded_proto="http", x_auth_request_email=email,
                                       cf_access_authenticated_user_email=None)).status_code
    except HTTPException as e:
        return e.status_code


def test_privat_som_forut(pid):
    assert reg.atkomstniva(pid) == "intern"
    assert _gate(pid, AGARE) == 204 and _gate(pid, KOLLEGA) == 403 and _gate(pid, None) == 303


def test_hela_staden_slapper_in_stadskonton_men_kraver_inloggning(pid):
    reg.request_publish(pid, AGARE, "organisationen", 6)
    assert reg.atkomstniva(pid) == "intern"                       # inget händer före godkännande
    reg.decide_publish(pid, True, "admin@exempelby.se")
    assert reg.atkomstniva(pid) == "organisationen"
    assert _gate(pid, KOLLEGA) == 204                             # vilken stadsanställd som helst
    assert _gate(pid, None) == 303                                # men inloggning krävs
    assert not reg.has_access(pid, EXTERN)                        # och bara stadskonton
    till = datetime.fromisoformat(reg.get(pid)["atkomst_till"])
    assert 170 <= (till - datetime.now(timezone.utc)).days <= 185  # ≈ 6 månader


def test_publik_kraver_ingen_inloggning(pid):
    reg.request_publish(pid, AGARE, "publik", 3)
    reg.decide_publish(pid, True, "admin@exempelby.se")
    assert reg.is_public(pid) and _gate(pid, None) == 204


def test_perioden_gar_ut_och_appen_blir_privat_igen(pid):
    reg.request_publish(pid, AGARE, "publik", 3)
    reg.decide_publish(pid, True, "admin@exempelby.se")
    om_fyra_manader = datetime.now(timezone.utc) + timedelta(days=125)
    assert reg.atkomstniva(pid, nu=om_fyra_manader) == "intern"
    # Simulera att perioden passerat på riktigt:
    con = reg._conn()
    with con:
        con.execute("UPDATE apps SET atkomst_till=? WHERE project_id=?",
                    ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(), pid))
    con.close()
    assert not reg.is_public(pid) and _gate(pid, None) == 303 and _gate(pid, KOLLEGA) == 403


def test_publik_utan_tidsgrans_behaller_nivan(pid):
    """De två appar som var publika före 2026-10-13 har atkomst_till = NULL."""
    con = reg._conn()
    with con:
        con.execute("UPDATE apps SET visibility='publik', atkomst_till=NULL WHERE project_id=?", (pid,))
    con.close()
    assert reg.atkomstniva(pid, nu=datetime.now(timezone.utc) + timedelta(days=3650)) == "publik"


def test_otolkbart_slutdatum_ar_privat(pid):
    con = reg._conn()
    with con:
        con.execute("UPDATE apps SET visibility='publik', atkomst_till='snart' WHERE project_id=?", (pid,))
    con.close()
    assert reg.atkomstniva(pid) == "intern"


def test_sanka_direkt_men_inte_hoja(pid):
    reg.request_publish(pid, AGARE, "publik", 12)
    reg.decide_publish(pid, True, "admin@exempelby.se")
    reg.sank_atkomst(pid, "organisationen", AGARE)
    assert reg.atkomstniva(pid) == "organisationen"
    reg.sank_atkomst(pid, "intern", AGARE)
    assert reg.atkomstniva(pid) == "intern" and reg.get(pid)["atkomst_till"] is None
    with pytest.raises(ValueError):
        reg.sank_atkomst(pid, "publik", AGARE)                    # höjning går inte den vägen


def test_ogiltig_niva_eller_period_avvisas(pid):
    with pytest.raises(ValueError):
        reg.request_publish(pid, AGARE, "alla", 12)
    with pytest.raises(ValueError):
        reg.request_publish(pid, AGARE, "publik", 24)


def test_gammal_begaran_utan_niva_blir_publik_12_manader(pid):
    con = reg._conn()
    with con:
        con.execute("UPDATE apps SET publish_status='pending', publish_level=NULL, publish_months=NULL "
                    "WHERE project_id=?", (pid,))
    con.close()
    reg.decide_publish(pid, True, "admin@exempelby.se")
    till = datetime.fromisoformat(reg.get(pid)["atkomst_till"])
    assert reg.atkomstniva(pid) == "publik" and 360 <= (till - datetime.now(timezone.utc)).days <= 370
