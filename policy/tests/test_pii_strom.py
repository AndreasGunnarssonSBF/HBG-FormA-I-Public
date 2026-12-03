"""Lokal PII-maskning före strömmande molnanrop — strömningen överlever, skyddet står kvar.

Bakgrund (uppmätt 2026-09-30): en aktiv gateway-guardrail buffrar hela svaret, så öppna
chatten kom som ett enda stycke efter 3–6 s. Nu maskar policy själv före anropet och
skickar ingen guardrail. Testerna låser att skyddet är fail-closed: går maskningen inte
att göra skickas guardrailen som förut — aldrig en omaskad prompt utan guardrail.
"""
from __future__ import annotations

import os

import pytest

from app import gateway, pii, rag_answer

A, B = "http://analyzer", "http://anonymizer"


class Svar:
    def __init__(self, status: int, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


def sidecars(monkeypatch, analyze=None, anonymize=None, krasch=False):
    """Fejkade Presidio-sidecars. Standard: hittar ett personnummer och maskar det."""
    def post(url, json=None, timeout=None):
        if krasch:
            raise ConnectionError("sidecar nere")
        if url.endswith("/analyze"):
            return analyze or Svar(200, [{"entity_type": "SE_PERSONNUMMER", "start": 0, "end": 13, "score": 1.0}]
                                   if "19800101-1234" in json["text"] else [])
        return anonymize or Svar(200, {"text": json["text"].replace("19800101-1234", "<SE_PERSONNUMMER>")})
    monkeypatch.setattr(pii.httpx, "post", post)


def test_maskar_text(monkeypatch):
    sidecars(monkeypatch)
    assert pii.maskera_text("19800101-1234 ringde", A, B) == "<SE_PERSONNUMMER> ringde"


def test_ingen_pii_ger_texten_oforandrad(monkeypatch):
    sidecars(monkeypatch)
    assert pii.maskera_text("Skriv en dikt om hösten", A, B) == "Skriv en dikt om hösten"


@pytest.mark.parametrize("fall", ["krasch", "analyzer", "anonymizer", "konstigt"])
def test_fel_ger_none_aldrig_omaskat(monkeypatch, fall):
    if fall == "krasch":
        sidecars(monkeypatch, krasch=True)
    elif fall == "analyzer":
        sidecars(monkeypatch, analyze=Svar(500, {}))
    elif fall == "anonymizer":
        sidecars(monkeypatch, anonymize=Svar(503, {}))
    else:
        sidecars(monkeypatch, analyze=Svar(200, {"inte": "en lista"}))
    assert pii.maskera_text("19800101-1234", A, B) is None


def test_allt_eller_inget(monkeypatch):
    sidecars(monkeypatch)
    ut = pii.maskera_meddelanden([{"role": "system", "content": "S"}, {"role": "user", "content": "19800101-1234"}], A, B)
    assert ut[1]["content"] == "<SE_PERSONNUMMER>" and ut[0]["content"] == "S"
    assert pii.maskera_meddelanden([{"role": "user", "content": [{"type": "image_url"}]}], A, B) is None


def test_entitetslistan_matchar_gatewayens():
    """Guardrailen i litellm/config.yaml och den lokala listan får inte driva isär."""
    import yaml
    cfg = os.path.join(os.path.dirname(__file__), "..", "..", "litellm", "config.yaml")
    if not os.path.exists(cfg):
        pytest.skip("litellm/config.yaml finns inte i den här kontexten")
    with open(cfg, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    gr = next(g for g in data["guardrails"] if g["guardrail_name"] == gateway.PII_GUARDRAIL)
    # Chatten maskar dessutom ENDAST_CHATT (P-1, gatuadresser), som guardrailen inte ska ha.
    assert set(gr["litellm_params"]["pii_entities_config"]) == set(pii.PII_ENTITIES) - set(pii.ENDAST_CHATT)


def test_systerfilen_i_app_sandbox_har_samma_entiteter():
    syster = os.path.join(os.path.dirname(__file__), "..", "..", "app-sandbox", "app", "pii.py")
    if not os.path.exists(syster):
        pytest.skip("app-sandbox finns inte i den här kontexten")
    text = open(syster, encoding="utf-8").read()
    for e in set(pii.PII_ENTITIES) - set(pii.ENDAST_CHATT):   # byggen maskar inte adresser (P-1)
        assert f'"{e}"' in text


# ---- Strömmen ------------------------------------------------------------------------

MSGS = [{"role": "user", "content": "Mitt personnummer är 19800101-1234"}]


def test_molnmodell_maskas_lokalt_och_utan_guardrail(monkeypatch):
    sidecars(monkeypatch)
    msgs, gr = gateway.maska_for_strom(MSGS, "formai-frontier")
    assert gr == [] and "<SE_PERSONNUMMER>" in msgs[0]["content"]
    assert "19800101-1234" in MSGS[0]["content"]                      # originalet orört


def test_fail_closed_guardrailen_skickas_som_forut(monkeypatch):
    sidecars(monkeypatch, krasch=True)
    msgs, gr = gateway.maska_for_strom(MSGS, "formai-frontier")
    assert gr == [gateway.PII_GUARDRAIL] and msgs is MSGS


def test_lokal_modell_maskas_aldrig(monkeypatch):
    monkeypatch.setattr(pii.httpx, "post", lambda *a, **k: pytest.fail("lokal modell ska inte maskas"))
    msgs, gr = gateway.maska_for_strom(MSGS, "formai-coder")
    assert gr == [] and msgs is MSGS


def test_chat_stream_skickar_maskat_och_ingen_guardrail(monkeypatch):
    sidecars(monkeypatch)
    skickat = {}

    class Strom:
        def __init__(self, *a, json=None, **k):
            skickat.update(json)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"Hej"}}]}'
            yield "data: [DONE]"

    monkeypatch.setattr(rag_answer.httpx, "stream", Strom)
    assert list(rag_answer._chat_stream(list(MSGS), model="formai-frontier")) == ["Hej"]
    assert "guardrails" not in skickat
    assert "19800101-1234" not in skickat["messages"][0]["content"]
