"""Budgeten får aldrig ta slut utan att användaren får ett svar.

Bakgrund 2026-11-20: en riktig anmälan nådde token-budgeten (600k) efter 12 steg och
användaren fick bara "Agenten nådde token-budgeten". Orsak: varje steg skickar om hela
historiken, inklusive stora filutdrag.
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("FIXER_DATA", tempfile.mkdtemp(prefix="fixer-test-"))
os.environ.setdefault("FIXER_WORKTREES_DIR", tempfile.mkdtemp(prefix="fixer-wt-"))

from app import runner, tools  # noqa: E402
from app.gateway import GatewayError  # noqa: E402


def _verktygsanrop(n):
    return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": f"t{n}", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]}}],
        "usage": {"total_tokens": 1000}}


def _svar(text, tokens=10):
    return {"choices": [{"message": {"role": "assistant", "content": text}}],
            "usage": {"total_tokens": tokens}}


def test_gamla_verktygssvar_kortas_men_inte_de_senaste():
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    for i in range(10):
        msgs.append({"role": "tool", "tool_call_id": str(i), "content": "x" * 5000})
    runner._korta_gamla_verktygssvar(msgs)
    verktyg = [m["content"] for m in msgs if m["role"] == "tool"]
    assert all(c.endswith(runner.KORTAT_MARKE) for c in verktyg[:-runner.BEHALL_HELA])
    assert all(len(c) == 5000 for c in verktyg[-runner.BEHALL_HELA:])
    # Idempotent: att korta igen ändrar inget.
    fore = [m["content"] for m in msgs]
    runner._korta_gamla_verktygssvar(msgs)
    assert [m["content"] for m in msgs] == fore


def _kor(monkeypatch, slut, budget=None, max_iters=None):
    anrop = []

    def chat(messages, tools=None, user_email=None, tool_choice="auto", max_tokens=4096):
        anrop.append({"tool_choice": tool_choice, "messages": list(messages)})
        if tool_choice == "none":
            return slut(messages)
        return _verktygsanrop(len(anrop))

    monkeypatch.setattr(runner, "chat", chat)
    monkeypatch.setattr(tools, "dispatch", lambda wt, fn, args: "INNEHÅLL " * 2000)
    if budget is not None:
        monkeypatch.setattr(runner, "TOKEN_BUDGET", budget)
    if max_iters is not None:
        monkeypatch.setattr(runner, "MAX_ITERS", max_iters)
    logg = []
    ut = runner._agent_loop(tempfile.mkdtemp(), "Felet", None, lambda **k: logg.append(k))
    return ut, anrop, logg


def test_slut_pa_budget_ger_ett_slutsvar(monkeypatch):
    ut, anrop, _ = _kor(monkeypatch, lambda m: _svar("VERDIKT: BUGG_EJ_FIXAD\nFÖRKLARING: Orsaken är X."),
                        budget=3500)
    assert ut.startswith("VERDIKT: BUGG_EJ_FIXAD")
    assert anrop[-1]["tool_choice"] == "none"
    assert "STOPP" in anrop[-1]["messages"][-1]["content"]
    assert runner._parse_verdict(ut)[0] == "BUGG_EJ_FIXAD"


def test_maxsteg_ger_ett_slutsvar(monkeypatch):
    ut, anrop, _ = _kor(monkeypatch, lambda m: _svar("VERDIKT: INTE_ETT_FEL\nFÖRKLARING: ok"), max_iters=4)
    assert ut.startswith("VERDIKT: INTE_ETT_FEL") and anrop[-1]["tool_choice"] == "none"


def test_avbrutet_arbete_autodeployas_aldrig(monkeypatch):
    ut, _, _ = _kor(monkeypatch, lambda m: _svar("VERDIKT: BUGG_FIXAD\nFÖRKLARING: klart"), budget=3500)
    verdikt = runner._parse_verdict(ut)[0]
    assert verdikt == "BUGG_EJ_FIXAD" and not runner.far_autodeployas(verdikt)


def test_varning_innan_budgeten_tar_slut(monkeypatch):
    _, anrop, _ = _kor(monkeypatch, lambda m: _svar("VERDIKT: INTE_ETT_FEL\nFÖRKLARING: ok"), budget=3500)
    skickat = [m.get("content") or "" for m in anrop[-1]["messages"] if m.get("role") == "tool"]
    assert sum("det mesta av budgeten" in c for c in skickat) == 1


def test_historiken_kortas_under_korningen(monkeypatch):
    _, anrop, _ = _kor(monkeypatch, lambda m: _svar("VERDIKT: INTE_ETT_FEL\nFÖRKLARING: ok"), max_iters=12)
    sista = [m for m in anrop[-1]["messages"] if m.get("role") == "tool"]
    assert len(sista) == 12
    assert sum(1 for m in sista if m["content"].endswith(runner.KORTAT_MARKE)) == 12 - runner.BEHALL_HELA


def test_om_slutsvaret_misslyckas_kommer_gamla_beskedet(monkeypatch):
    def slut(m):
        raise GatewayError("gateway 500")
    ut, _, logg = _kor(monkeypatch, slut, budget=3500)
    assert "token-budgeten" in ut
    assert any("Kunde inte hämta slutsvar" in (k.get("log_line") or "") for k in logg)
