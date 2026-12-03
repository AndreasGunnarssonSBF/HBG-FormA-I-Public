"""Granskningsflaggor: bara admins beslutar, och spåret går inte att förfalska.

Genomlysningen 2026-09-08, fynd #2: `POST /reviews/{id}/decision` saknade helt
behörighetskontroll, och `reviewer` togs ur anropets KROPP. Vem som helst inloggad
kunde godkänna en klassningsflagga och skriva vem som helst som beslutsfattare.

Flaggorna är det som fångar när auto-klassningen misstänker personuppgifter eller
känsligt innehåll (F-11). Kan beslutet fattas av vem som helst — och signeras med
någon annans namn — är hela granskningskedjan utan värde.
"""
from __future__ import annotations

import asyncio

import pytest

from app import reviews as reviews_modul
from app.routers import reviews as rutt

ADMIN = "admin@exempelby.se"
VANLIG = "medarbetare@exempelby.se"


@pytest.fixture(autouse=True)
def _admins(monkeypatch):
    """Bara ADMIN är admin. `_require_admin` läser via _common.is_admin."""
    from app import _common
    monkeypatch.setattr(_common, "is_admin", lambda e: (e or "").lower() == ADMIN)


@pytest.fixture()
def flagga():
    r = reviews_modul.create_review(
        project_id="p-test", klass="personuppgift", kind="klassning",
        rationale="Signaler om personuppgifter", signals={"personal": ["personnummer"]},
    )
    return r["id"]


def _besluta(rid: str, user: str, beslut: str = "approved", reviewer_i_kroppen: str = ""):
    return asyncio.run(rutt.decide_review_ep(
        rid, rutt.Decision(decision=beslut, comment="ok", reviewer=reviewer_i_kroppen),
        cf_access_authenticated_user_email=None, x_auth_request_email=user))


# --- behörighet ---------------------------------------------------------------

def test_vanlig_anvandare_far_inte_besluta(flagga):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        _besluta(flagga, VANLIG)
    assert e.value.status_code == 403
    assert reviews_modul.get_review(flagga)["status"] == "pending"   # oförändrad


def test_utan_inloggning_far_inte_besluta(flagga):
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        _besluta(flagga, "")
    assert reviews_modul.get_review(flagga)["status"] == "pending"


def test_admin_far_besluta(flagga):
    svar = _besluta(flagga, ADMIN)
    assert svar["ok"] is True
    assert reviews_modul.get_review(flagga)["status"] == "approved"


# --- spåret går inte att förfalska --------------------------------------------

def test_reviewer_i_kroppen_ignoreras(flagga):
    """⚠️ KÄRNAN. Skickar man med en annan granskare ska den inte hamna i spåret."""
    _besluta(flagga, ADMIN, reviewer_i_kroppen="Nagon Annan <chef@exempelby.se>")
    r = reviews_modul.get_review(flagga)
    assert r["decision_by"] == ADMIN   # fältet heter decision_by i posten
    assert "Nagon Annan" not in str(r)


def test_beslutsfattaren_loggas_fran_inloggningen(flagga):
    _besluta(flagga, ADMIN)
    assert reviews_modul.get_review(flagga)["decision_by"] == ADMIN


# --- listningarna läcker inte till alla ---------------------------------------

@pytest.mark.parametrize("anrop", ["get_reviews", "review_counts"])
def test_listningar_kraver_admin(anrop):
    from fastapi import HTTPException
    fn = getattr(rutt, anrop)
    with pytest.raises(HTTPException) as e:
        asyncio.run(fn(cf_access_authenticated_user_email=None, x_auth_request_email=VANLIG))
    assert e.value.status_code == 403


def test_enskild_flagga_kraver_admin(flagga):
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        asyncio.run(rutt.get_one_review(
            flagga, cf_access_authenticated_user_email=None, x_auth_request_email=VANLIG))


def test_admin_ser_listorna(flagga):
    d = asyncio.run(rutt.get_reviews(
        cf_access_authenticated_user_email=None, x_auth_request_email=ADMIN))
    assert any(r["id"] == flagga for r in d["reviews"])


# --- oförändrat beteende i övrigt ---------------------------------------------

def test_ogiltigt_beslut_ger_fel_inte_krasch(flagga):
    svar = _besluta(flagga, ADMIN, beslut="kanske")
    assert svar["ok"] is False and "approved" in svar["error"]


def test_okand_flagga_ger_vanligt_fel():
    svar = _besluta("finns-inte", ADMIN)
    assert svar["ok"] is False
