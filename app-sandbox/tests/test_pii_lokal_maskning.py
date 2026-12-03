# -*- coding: utf-8 -*-
"""Lokal PII-maskning (ersätter gateway-guardrailen på strömmande anrop).

Det som MÅSTE hålla är fail-closed: kan vi inte maska ska anroparen få `None` och
falla tillbaka på guardrailen. Ett tyst "returnera texten som den är" hade skickat
omaskad PII till molnet och sett ut som att allt fungerade.
"""
import asyncio

from app import pii


class FalskSvar:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


class FalskKlient:
    """Minimal httpx.AsyncClient-ersättare. `svar` mappar url-suffix → FalskSvar."""

    def __init__(self, svar, kastar=False):
        self._svar = svar
        self._kastar = kastar

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json=None):
        if self._kastar:
            raise RuntimeError("sidecar nere")
        for suffix, s in self._svar.items():
            if url.endswith(suffix):
                return s
        raise AssertionError("oväntad url: %s" % url)


def koppla(monkeypatch, klient):
    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: klient)


A, N = "http://analyzer:3000", "http://anonymizer:3000"
FYND = [{"entity_type": "EMAIL_ADDRESS", "start": 0, "end": 5, "score": 1.0}]


def test_maskar_text(monkeypatch):
    koppla(monkeypatch, FalskKlient({
        "/analyze": FalskSvar(200, FYND),
        "/anonymize": FalskSvar(200, {"text": "<EMAIL_ADDRESS> hej"}),
    }))
    assert asyncio.run(pii.maskera_text("a@b.c hej", A, N)) == "<EMAIL_ADDRESS> hej"


def test_ingen_pii_ger_texten_oforandrad(monkeypatch):
    """Tom fyndlista är INTE ett fel — texten går vidare, maskningen kördes."""
    koppla(monkeypatch, FalskKlient({"/analyze": FalskSvar(200, [])}))
    assert asyncio.run(pii.maskera_text("bara vanlig text", A, N)) == "bara vanlig text"


def test_analyzer_nere_ger_none(monkeypatch):
    koppla(monkeypatch, FalskKlient({}, kastar=True))
    assert asyncio.run(pii.maskera_text("a@b.c", A, N)) is None


def test_analyzer_felstatus_ger_none(monkeypatch):
    koppla(monkeypatch, FalskKlient({"/analyze": FalskSvar(500, {})}))
    assert asyncio.run(pii.maskera_text("a@b.c", A, N)) is None


def test_anonymizer_felstatus_ger_none(monkeypatch):
    koppla(monkeypatch, FalskKlient({
        "/analyze": FalskSvar(200, FYND),
        "/anonymize": FalskSvar(500, {}),
    }))
    assert asyncio.run(pii.maskera_text("a@b.c", A, N)) is None


def test_ovantat_svar_ger_none(monkeypatch):
    """Anonymizern svarar 200 men utan 'text' → vi vet inte att det maskades."""
    koppla(monkeypatch, FalskKlient({
        "/analyze": FalskSvar(200, FYND),
        "/anonymize": FalskSvar(200, {"nagot_annat": 1}),
    }))
    assert asyncio.run(pii.maskera_text("a@b.c", A, N)) is None


def test_meddelanden_maskas_allihop(monkeypatch):
    koppla(monkeypatch, FalskKlient({
        "/analyze": FalskSvar(200, FYND),
        "/anonymize": FalskSvar(200, {"text": "MASKAD"}),
    }))
    ut = asyncio.run(pii.maskera_meddelanden(
        [{"role": "system", "content": "a@b.c"}, {"role": "user", "content": "d@e.f"}], A, N))
    assert [m["content"] for m in ut] == ["MASKAD", "MASKAD"]
    assert [m["role"] for m in ut] == ["system", "user"]


def test_ett_fel_meddelande_falller_hela_listan(monkeypatch):
    """Allt-eller-inget: en delvis maskad prompt ser skyddad ut men är det inte."""
    koppla(monkeypatch, FalskKlient({}, kastar=True))
    assert asyncio.run(pii.maskera_meddelanden([{"role": "user", "content": "a@b.c"}], A, N)) is None


def test_bilddelar_slapps_igenom_okanda_delar_gar_till_guardrailen(monkeypatch):
    """Skärmdumpar (2026-10-21): bild-delar kan inte maskas och släpps igenom orörda —
    skyddet är att de bara skickas i öppna läget (generate.py). Okända delar → None."""
    koppla(monkeypatch, FalskKlient({"/analyze": FalskSvar(200, [])}))
    bild = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}]}]
    assert asyncio.run(pii.maskera_meddelanden(bild, A, N)) == bild
    okand = [{"role": "user", "content": [{"type": "input_audio", "input_audio": {}}]}]
    assert asyncio.run(pii.maskera_meddelanden(okand, A, N)) is None


def test_entitetslistan_matchar_gatewayens():
    """Guardrailen i litellm/config.yaml och den lokala listan får inte driva isär."""
    import os
    import re
    här = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = os.path.join(os.path.dirname(här), "litellm", "config.yaml")
    if not os.path.exists(cfg):
        import pytest as _p
        _p.skip("litellm/config.yaml finns inte i den här kontexten")
    with open(cfg, encoding="utf-8") as fh:
        text = fh.read()
    block = text.split("pii_entities_config:", 1)[1].split("\n\n", 1)[0]
    i_config = set(re.findall(r"^\s+([A-Z_]+):\s*\"MASK\"", block, re.M))
    assert i_config == set(pii.PII_ENTITIES), (
        "gatewayen maskar %s, lokalt maskas %s" % (sorted(i_config), sorted(pii.PII_ENTITIES)))


def test_lokal_modell_maskas_aldrig():
    """Oförändrad regel: formai-coder kör on-prem och får aldrig maskas."""
    assert pii.guardrails_for("formai-coder") == []
    assert pii.guardrails_for("formai-frontier") == ["forma-pii-mask"]
    assert pii.guardrails_for("nagon-ny-molnmodell") == ["forma-pii-mask"]
