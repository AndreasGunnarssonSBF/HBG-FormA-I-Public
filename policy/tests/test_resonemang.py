"""Lokala modellen utan resonemang i policys egna anrop (2026-11-29).

Mätt på servern, med och utan resonemang: chatt med verktyg 3,7 → 0,8 s, RAG-svar 5,0 → 1,3 s,
mötesanteckningar 20,9 → 4,0 s, flödesbygget 159 s och OGILTIG JSON → 38 s och giltigt flöde.
Molnmodellerna har egna regler och ska inte påverkas."""
import pytest

from app import gateway
from app.config import settings


def test_lokal_modell_far_none():
    assert gateway.resonemang_for("formai-coder") == "none"


def test_molnmodell_rors_inte():
    assert gateway.resonemang_for("formai-cloud") is None
    assert gateway.resonemang_for("formai-frontier") is None


def test_uttryckligt_val_vinner():
    assert gateway.resonemang_for("formai-coder", "low") == "low"
    assert gateway.resonemang_for("formai-cloud", "medium") == "medium"


def test_tomt_standardvarde_skickar_inget(monkeypatch):
    monkeypatch.setattr(settings, "lokalt_resonemang", "")
    assert gateway.resonemang_for("formai-coder") is None


def _fanga(monkeypatch, modul):
    """Byt httpx.post i modulen mot en som sparar payloaden."""
    sparat = []

    class Svar:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "[]"}, "finish_reason": "stop"}]}

    def post(url, headers=None, json=None, timeout=None):
        sparat.append(json)
        return Svar()

    monkeypatch.setattr(modul.httpx, "post", post)
    return sparat


def test_bevakning_lokal_utan_resonemang_moln_som_forut(monkeypatch):
    from app import bevakning
    sparat = _fanga(monkeypatch, bevakning)
    bevakning.anropa_gateway("formai-coder", "s", "u", 100)
    bevakning.anropa_gateway("formai-cloud", "s", "u", 100, "low")
    bevakning.anropa_gateway("formai-cloud", "s", "u", 100)
    assert sparat[0]["reasoning_effort"] == "none"
    assert sparat[1]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in sparat[2]


def test_chatt_med_verktyg(monkeypatch):
    from app import bevakning_verktyg as bv

    class Svar:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "ok"}}]}

    sparat = []
    monkeypatch.setattr(bv.httpx, "post", lambda url, headers=None, json=None, timeout=None: sparat.append(json) or Svar())
    bv.chatta("formai-coder", [{"role": "user", "content": "x"}])
    bv.chatta("formai-cloud", [{"role": "user", "content": "x"}])
    assert sparat[0]["reasoning_effort"] == "none"
    assert sparat[1]["reasoning_effort"] == "low"


def test_rag_svar(monkeypatch):
    from app import rag_answer

    class Svar:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "svar [1]"}}]}

    sparat = []
    monkeypatch.setattr(rag_answer.httpx, "post", lambda url, headers=None, json=None, timeout=None: sparat.append(json) or Svar())
    rag_answer._chat([{"role": "user", "content": "x"}], model="formai-coder")
    assert sparat[0]["reasoning_effort"] == "none"
