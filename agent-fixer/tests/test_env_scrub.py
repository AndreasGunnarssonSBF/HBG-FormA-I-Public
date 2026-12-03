"""Hemligheterna ska inte gå att ärva — varken av grinden eller av något framtida barn.

Steget efter fynd #1. `run_cmd` var innesluten, men agenten hade en väg förbi den:
den kan SKRIVA filer, och `gate.py` kör två av dem — `npm run build` (build-skriptet i
worktree:ts package.json) och `scripts/e2e_gate.py`. Båda ärvde tidigare processens
hela miljö, alltså GITHUB_TOKEN, gateway-nyckeln och SMTP-lösenordet.

Två lager testas här: att grindens barn får en avlövad miljö, och att hemligheterna
över huvud taget inte ligger kvar i `os.environ` att ärva.
"""
from __future__ import annotations

import os
import subprocess

import pytest

from app import env_scrub, gate, tools


@pytest.fixture()
def med_hemligheter(monkeypatch):
    """Sätt hemligheter i miljön som om containern just startat."""
    varden = {
        "GITHUB_TOKEN": "ghp_hemlig_token_ska_inte_synas",
        "GATEWAY_API_KEY": "sk-hemlig-gateway",
        "FIXER_SMTP_PASS": "smtp-hemlighet",
        "LLM_USER_SALT": "salt-hemlighet",
        "FIXER_STATUS_BOLT_KEY": "bolt-hemlighet",
    }
    for k, v in varden.items():
        monkeypatch.setenv(k, v)
    env_scrub._ogonblicksbild.clear()
    return varden


# --- städningen ---------------------------------------------------------------

def test_scrub_tar_bort_hemligheterna_ur_miljon(med_hemligheter):
    borttagna = env_scrub.scrub()
    for namn in med_hemligheter:
        assert namn not in os.environ, f"{namn} ligger kvar och kan ärvas"
        assert namn in borttagna


def test_varden_gar_fortfarande_att_lasa_efter_stadning(med_hemligheter):
    """Städningen får inte döda funktionen — notify läser SMTP-lösenordet sent."""
    env_scrub.scrub()
    assert env_scrub.hemlighet("FIXER_SMTP_PASS") == "smtp-hemlighet"
    assert env_scrub.hemlighet("GITHUB_TOKEN") == "ghp_hemlig_token_ska_inte_synas"


def test_scrub_ar_idempotent(med_hemligheter):
    env_scrub.scrub()
    assert env_scrub.scrub() == []          # inget kvar att ta andra gången
    assert env_scrub.hemlighet("GITHUB_TOKEN")   # men värdet finns kvar


def test_notify_laser_via_scrub(med_hemligheter, monkeypatch):
    """notify.py läste tidigare os.environ vid varje anrop — då hade mejlet slutat
    fungera i samma sekund som hemligheterna städades."""
    from app import notify
    env_scrub.scrub()
    assert notify._env("FIXER_SMTP_PASS") == "smtp-hemlighet"


# --- grindens barn -------------------------------------------------------------

def test_grindens_barn_far_avlovad_miljo():
    uppsattning = gate._barn_uppsattning()
    env = uppsattning["env"]
    for namn in env_scrub.HEMLIGA_NAMN:
        assert namn not in env, f"{namn} skulle ärvas av grindens barnprocess"


def test_grinden_delar_miljo_med_run_cmd():
    """Samma konstant — annars glider skydden isär vid nästa ändring."""
    assert gate._barn_uppsattning()["env"] is tools._CHILD_ENV


def test_agent_skrivet_skript_ser_inga_hemligheter(med_hemligheter, tmp_path):
    """Skarpt utfall: skriv ett skript som agenten kunde ha skrivit och kör det
    med grindens uppsättning. Det ska inte kunna läsa en enda hemlighet."""
    env_scrub.scrub()
    skript = tmp_path / "e2e_gate.py"
    skript.write_text(
        "import os\n"
        "fynd = [k for k in ('GITHUB_TOKEN','GATEWAY_API_KEY','FIXER_SMTP_PASS',\n"
        "                    'LLM_USER_SALT','FIXER_STATUS_BOLT_KEY') if os.environ.get(k)]\n"
        "print('LACKTA:' + ','.join(fynd))\n",
        encoding="utf-8")
    uppsattning = gate._barn_uppsattning()
    uppsattning.pop("user", None)      # testet kör som vanlig användare
    uppsattning.pop("group", None)
    proc = subprocess.run(["python", str(skript)], capture_output=True, text=True,
                          timeout=60, **uppsattning)
    assert "LACKTA:" in proc.stdout
    assert proc.stdout.strip().endswith("LACKTA:"), f"läckte: {proc.stdout!r}"
    for varde in med_hemligheter.values():
        assert varde not in proc.stdout


def test_utan_stadning_hade_det_lackt(med_hemligheter, tmp_path):
    """Kontrollprov: samma skript MED ärvd miljö läcker — så vi vet att testet ovan
    faktiskt mäter något."""
    skript = tmp_path / "kontroll.py"
    skript.write_text(
        "import os; print('TOKEN=' + os.environ.get('GITHUB_TOKEN',''))",
        encoding="utf-8")
    proc = subprocess.run(["python", str(skript)], capture_output=True, text=True, timeout=60)
    assert "ghp_hemlig_token_ska_inte_synas" in proc.stdout
