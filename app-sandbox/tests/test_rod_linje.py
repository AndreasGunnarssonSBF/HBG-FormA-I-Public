"""Röda linjer stoppar bygget i servern (fix 2026-11-02).

Tidigare stod det i promptrutan att en beskrivning "får inte byggas", men både generering
och bygge körde ändå. Testerna vaktar att spärren sitter på serversidan, att inget modellanrop
görs och att den är fail-closed: går kontrollen inte att göra byggs inget.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app import generate, policy_client
from app.config import settings


# Samma namn som conftest-fixturen, så att den riktiga kontrollen körs här.
@pytest.fixture(autouse=True)
def _rod_linje_av(monkeypatch):
    monkeypatch.setattr(settings, "policy_url", "http://policy.test")


class _Svar:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("fel", request=None, response=None)


def _klient(monkeypatch, svar=None, fel=None):
    class K:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None):
            assert url.endswith("/redlines/check")
            if fel:
                raise fel
            return svar
    monkeypatch.setattr(policy_client.httpx, "AsyncClient", K)


def test_trapp_ger_skalet(monkeypatch):
    _klient(monkeypatch, _Svar({"blocked": True, "reason": "Social poängsättning."}))
    assert asyncio.run(policy_client.rod_linje("social poäng")) == "Social poängsättning."


def test_ingen_trapp_slapper_igenom(monkeypatch):
    _klient(monkeypatch, _Svar({"blocked": False}))
    assert asyncio.run(policy_client.rod_linje("en vanlig app")) is None


@pytest.mark.parametrize("kwargs", [
    {"fel": httpx.ConnectError("nere")},
    {"svar": _Svar({}, status=500)},
])
def test_fail_closed_nar_policy_inte_svarar(monkeypatch, kwargs):
    _klient(monkeypatch, **kwargs)
    assert "kunde inte kontrolleras" in asyncio.run(policy_client.rod_linje("x"))


def test_genereringen_stannar_fore_modellanropet(monkeypatch):
    """En träff ska ge ett felbesked och aldrig nå klassning eller modell."""
    async def _trapp(text, project_id=None):
        return "Förbjuden användning."

    async def _far_inte_anropas(*a, **kw):
        raise AssertionError("klassning/modell anropades trots röd linje")
    monkeypatch.setattr(policy_client, "rod_linje", _trapp)
    monkeypatch.setattr(generate, "_effective_model", _far_inte_anropas)

    async def _kor():
        return [h async for h in generate.generate_sse(prompt="rangordna medborgare", model="formai-coder",
                                                       app_id="testapp", user="a@exempelby.se")]
    handelser = asyncio.run(_kor())
    data = [json.loads(h.split("data: ", 1)[1]) for h in handelser if "data: " in h]
    assert [d["type"] for d in data] == ["error"]
    assert data[0]["message"] == "Förbjuden användning."
