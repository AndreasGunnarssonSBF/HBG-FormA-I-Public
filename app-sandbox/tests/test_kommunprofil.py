"""Kommunprofilen styr vem som räknas som "hela organisationen" (paketeringen fas 1, 2026-12-03).

Förr stod `@kommun.example` hårdkodat i registry.has_access. Nu avgör FORMAI_MEJLDOMANER
det, och Exempelbys värde gäller när variabeln saknas.
"""
from __future__ import annotations

import importlib

import pytest

from app import adresser
from app._common import reg


@pytest.fixture()
def pid():
    p = "test-kommunprofil"
    reg.upsert(p, "Testapp", "nyckel", owner_email="agare@exempelby.se")
    reg.decide_publish(p, False, "test")
    reg.request_publish(p, "agare@exempelby.se", "organisationen", 6)
    reg.decide_publish(p, True, "admin@exempelby.se")
    assert reg.atkomstniva(p) == "organisationen"
    return p


@pytest.fixture()
def profil(monkeypatch):
    def satt(doman: str | None):
        if doman is None:
            monkeypatch.delenv("FORMAI_MEJLDOMANER", raising=False)
        else:
            monkeypatch.setenv("FORMAI_MEJLDOMANER", doman)
        importlib.reload(adresser)
    yield satt
    monkeypatch.undo()
    importlib.reload(adresser)


def test_annan_kommuns_konton_slapps_in_och_inte_exempelbys(pid, profil):
    profil("exempelby.se,skola.exempelby.se")
    assert reg.has_access(pid, "kollega@exempelby.se")
    assert reg.has_access(pid, "elev@skola.exempelby.se")
    assert not reg.has_access(pid, "kollega@kommun.example")
    assert not reg.has_access(pid, "x@exempelby.se.evil.com")


def test_utan_profil_galler_exempelby(pid, profil):
    profil(None)
    assert reg.has_access(pid, "kollega@kommun.example")
    assert not reg.has_access(pid, "kollega@exempelby.se")
