"""Funktioner som kräver en adress i .env är av utan den (paketeringen fas 1b, 2026-12-03).

Förr hade intranätet Exempelbys adress som standard. Nu är INTRANET_BASE_URL tom i en ny
installation, och då ska menyn, sidan och API:t vara stängda – inte visa ett verktyg som bara
svarar med fel.
"""
from __future__ import annotations

import json

import pytest

from app import funktioner, intranat, welcome


@pytest.fixture()
def utan_intranat(monkeypatch):
    monkeypatch.delenv("INTRANET_BASE_URL", raising=False)


def test_intranatet_ar_av_utan_adress(utan_intranat):
    assert funktioner.saknar_konfig("intranat") == "INTRANET_BASE_URL"
    assert funktioner.ar_pa("intranat") is False
    rad = next(f for f in funktioner.alla() if f["id"] == "intranat")
    assert rad["pa"] is False and rad["saknar_konfig"] == "INTRANET_BASE_URL"
    svar = funktioner.satt("intranat", True)
    assert svar["ok"] is False and "INTRANET_BASE_URL" in svar["reason"]


def test_mcp_och_synk_svarar_vanligt_utan_adress(utan_intranat):
    assert intranat.aktiv() is False
    assert intranat.answer("Hur söker jag semester?")["ok"] is False
    assert intranat.sync()["ok"] is False


def test_med_adress_ar_intranatet_pa(monkeypatch):
    monkeypatch.setenv("INTRANET_BASE_URL", "https://intranat.exempelby.se/")
    assert funktioner.saknar_konfig("intranat") is None
    assert intranat.aktiv() is True


@pytest.mark.parametrize("bas,vantat", [
    ("https://intranat.exempelby.se/wp", "https://intranat.exempelby.se"),
    ("", ""),
    ("javascript:alert(1)", ""),
    ("https://x.se/</script><script>", "https://x.se"),
])
def test_kallfiltret_far_bara_ursprunget(monkeypatch, bas, vantat):
    monkeypatch.setenv("INTRANET_BASE_URL", bas)
    ut = welcome._intranat_ursprung()
    assert json.loads(ut) == vantat
    assert "<" not in ut


def test_intranatsidan_har_ingen_stadsadress_kvar():
    assert "intranat.kommun.example" not in welcome.INTRANAT_HTML
    assert "[[INTRANAT_URSPRUNG]]" not in welcome.INTRANAT_HTML
