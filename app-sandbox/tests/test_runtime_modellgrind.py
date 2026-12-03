"""Klassen styr modellen på KÖRVÄGEN (2026-09-23).

Grinden fanns på byggvägen men inte i ./ai/chat — och det är körvägen som ser de
riktiga uppgifterna. En app klassad personuppgift/känslig fick fram till nu skicka
uppladdade underlag till en molnmodell bara genom att be om den i koden.
"""
import pytest

from app.routers import runtime


@pytest.fixture()
def klass(monkeypatch):
    def satt(varde):
        monkeypatch.setattr(runtime, "_dataklass", lambda pid: varde)
    return satt


def _policy(monkeypatch, svar):
    async def fake(k):
        return svar
    monkeypatch.setattr(runtime.policy_client, "tillatna_modeller", fake)


@pytest.mark.anyio
async def test_kanslig_app_far_inte_molnmodell(monkeypatch, klass):
    klass("känslig")
    _policy(monkeypatch, (["formai-coder"], "formai-coder"))
    assert await runtime._modell_for_klassen("app-x", "formai-frontier") == "formai-coder"


@pytest.mark.anyio
async def test_oppen_app_behaller_sin_modell(monkeypatch, klass):
    klass("öppen")
    _policy(monkeypatch, (["formai-coder", "formai-frontier"], "formai-coder"))
    assert await runtime._modell_for_klassen("app-x", "formai-frontier") == "formai-frontier"


@pytest.mark.anyio
async def test_policy_nere_ger_lokal_modell(monkeypatch, klass):
    """Fail-closed: 'vet inte' är samma sak som 'får inte lämna huset'."""
    klass("personuppgift")
    _policy(monkeypatch, None)
    assert await runtime._modell_for_klassen("app-x", "formai-frontier") == runtime.settings.ai_chat_model


@pytest.mark.anyio
async def test_oklassad_app_ger_lokal_modell(monkeypatch, klass):
    klass(None)
    assert await runtime._modell_for_klassen("app-x", "formai-frontier") == runtime.settings.ai_chat_model
