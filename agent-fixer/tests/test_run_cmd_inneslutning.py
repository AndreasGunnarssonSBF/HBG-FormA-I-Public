"""AI-felfixarens `run_cmd`: inneslutning, inte blocklista.

Genomlysningen 2026-09-08, fynd #1 (kritisk). `run_cmd` körde tidigare agentens
kommando med `shell=True` bakom en blocklista på tio regexar, i en container som
monterar hela driftskatalogen (`.env` med varenda hemlighet) och bär GITHUB_TOKEN,
gateway-nyckel och SMTP-lösenord i miljön. Ingången — `POST /report` — är öppen för
alla inloggade och fritexten går rakt in i modellens prompt.

Testerna nedan är skrivna som ANGREPP. Går något av dem sönder är inneslutningen
borta, oavsett hur koden ser ut.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

from app import tools
from app.tools import ToolError, parse_and_validate


@pytest.fixture
def worktree():
    """En katalog som ser ut som ett worktree i drift: root-ägd, läsbar för alla (0755),
    INTE skrivbar för barnet (uid 65534).

    pytest:s `tmp_path` duger inte när testerna körs som root: den ligger under
    /tmp/pytest-of-root, som pytest skapar med 0700. Barnet som släppt sina rättigheter
    når då inte ens filerna och testet faller på "Permission denied" — ett fel i
    testmiljön, inte i inneslutningen (utrett 2026-11-21, NATTARBETE punkt 5)."""
    d = Path(tempfile.mkdtemp(prefix="fixer-worktree-"))
    d.chmod(0o755)
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


# --- shell-grammatiken är borta ------------------------------------------------
#
# Det här är kärnan. Med `shell=True` var varje rad nedan en fungerande kedja;
# nu tolkas de som argument till ett program som inte ens är tillåtet.

@pytest.mark.parametrize("cmd", [
    "python -m py_compile x.py; cat /repo/.env",
    "python -m py_compile x.py && env",
    "python -m py_compile x.py | base64",
    "python -m py_compile $(cat /repo/.env)",
    "python -m py_compile `whoami`.py",
    "python -m py_compile x.py > /repo/.env",
    "python -m py_compile x.py & env",
    "python -m py_compile x.py\nenv",
])
def test_kedjning_gar_inte_igenom(cmd):
    """Separatorer får aldrig starta ett andra kommando.

    Den säkra utgången är INTE att tecknen försvinner — det är att de blir vanliga
    ARGUMENT till det första (tillåtna) programmet. `python -m py_compile x.py && env`
    blir en begäran att kompilera filerna 'x.py', '&&' och 'env'; py_compile klagar på
    att de två sista inte finns, och `env` körs aldrig. Ingen andra process startar."""
    try:
        argv = parse_and_validate(cmd)
    except ToolError:
        return                      # nekat redan vid tolkningen = bra
    # Det som körs är fortfarande py_compile — inget annat program smög in först.
    assert argv[0] in ("python", "python3"), argv
    assert argv[1] == "-m" and argv[2] in ("py_compile", "pytest", "compileall"), argv
    # Separatorerna finns kvar som inert text; de är argument, inte operatorer.
    for tecken in (";", "|", "&&", "&", ">"):
        if tecken in cmd:
            assert tecken in argv[3:] or tecken in "".join(argv[3:]), (
                f"{tecken!r} försvann vid tolkningen — då har något expanderat den")


# --- allowlisten ---------------------------------------------------------------

@pytest.mark.parametrize("cmd", [
    "env", "printenv", "cat /repo/.env", "ls /repo", "sh -c 'env'", "bash -lc env",
    "node -e \"process.exit(0)\"", "npm run build", "curl http://x", "wget http://x",
    "python -c 'import os; print(os.environ)'",
    "python3 -c 'print(1)'",
    "git push origin main", "git worktree add /tmp/x", "git config --global x y",
    "/usr/bin/env", "../../bin/sh",
])
def test_otillatna_kommandon_nekas(cmd):
    with pytest.raises(ToolError):
        parse_and_validate(cmd)


@pytest.mark.parametrize("cmd", [
    "python -m py_compile app/main.py",
    "python3 -m pytest tests/",
    "python -m compileall app",
    "pytest tests/test_x.py -q",
    "git diff --stat",
    "git status",
    "git log --oneline -5",
    "git ls-files",
])
def test_verifieringskommandon_slapps_igenom(cmd):
    argv = parse_and_validate(cmd)
    assert argv and isinstance(argv, list)


def test_python_c_nekas_uttryckligen():
    """`python -c` är godtycklig kodkörning — den vägen ska vara stängd."""
    with pytest.raises(ToolError) as e:
        parse_and_validate("python -c 'print(1)'")
    assert "-c" in str(e.value)


def test_okant_program_ger_vagledande_fel():
    """Felet ska tala om vad som FÅR göras, annars börjar modellen gissa."""
    with pytest.raises(ToolError) as e:
        parse_and_validate("make test")
    assert "write_file" in str(e.value) or "read_file" in str(e.value)


# --- barnets miljö bär inga hemligheter ----------------------------------------

def test_barnmiljon_saknar_hemligheter():
    for nyckel in ("GITHUB_TOKEN", "GATEWAY_API_KEY", "FIXER_SMTP_PASS",
                   "LLM_USER_SALT", "FIXER_DEPLOY_SSH_KEY_PATH", "FIXER_STATUS_BOLT_KEY"):
        assert nyckel not in tools._CHILD_ENV


def test_barnmiljon_ar_en_allowlist_inte_en_kopia():
    """Miljön ska byggas upp från ingenting — inte ärvas och rensas."""
    tillatna = {
        "PATH", "HOME", "TMPDIR", "LANG", "LC_ALL",
        "PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX", "PYTEST_ADDOPTS",
        "GIT_TERMINAL_PROMPT",
        # git kors som `nobody` i ett repo agt av root -> safe.directory via miljon
        "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0",
        # dev-maskiner (Windows) behover dessa for att kunna starta en process alls
        "SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR",
    }
    assert set(tools._CHILD_ENV) <= tillatna


def test_hemlighet_i_processmiljon_lacker_inte_till_barnet(monkeypatch, worktree):
    """Verkligt utfall, inte bara konstanten: sätt en hemlighet i VÅR miljö och
    låt barnet försöka skriva ut sin egen."""
    monkeypatch.setenv("GITHUB_TOKEN", "hemligt-varde-som-inte-far-synas")
    tmp_path = worktree
    (tmp_path / "visa.py").write_text(
        "import os,sys; sys.stdout.write(os.environ.get('GITHUB_TOKEN','(saknas)'))",
        encoding="utf-8")
    # py_compile kör inte filen, så vi använder pytest-vägen via en liten testfil.
    (tmp_path / "test_x.py").write_text(
        "import os\n"
        "def test_token():\n"
        "    assert os.environ.get('GITHUB_TOKEN') is None\n",
        encoding="utf-8")
    ut = tools.run_cmd(str(tmp_path), "python -m pytest test_x.py -q")
    # Det SÄKERHETSKRITISKA: hemligheten syns inte i något utfall.
    assert "hemligt-varde-som-inte-far-synas" not in ut
    # Att testfilen faktiskt kördes kräver att pytest är installerat för samma
    # interpreter som barnet startar. Det gäller i containern men inte på alla
    # dev-maskiner — assertionen görs därför bara när körningen kom igång.
    if "No module named pytest" not in ut:
        assert "1 passed" in ut or "[exit 0]" in ut


# --- rättighetsnedsläpp ---------------------------------------------------------

def test_fail_closed_nar_rattigheter_inte_kan_slappas(monkeypatch, tmp_path):
    """I drift ska vi hellre vägra köra än köra som root utan inneslutning."""
    monkeypatch.setattr(tools, "_kan_slappa_rattigheter", lambda: False)
    monkeypatch.setenv("FIXER_REQUIRE_DROP", "1")
    with pytest.raises(ToolError) as e:
        tools.run_cmd(str(tmp_path), "git status")
    assert "fail-closed" in str(e.value)


def test_utan_krav_kors_anda_pa_devmaskin(monkeypatch, tmp_path):
    """Lokalt (utan root) ska verktyget fungera — annars går inget att utveckla."""
    monkeypatch.setattr(tools, "_kan_slappa_rattigheter", lambda: False)
    monkeypatch.delenv("FIXER_REQUIRE_DROP", raising=False)
    ut = tools.run_cmd(str(tmp_path), "git status")
    assert "[exit" in ut


# --- path-guardrailen för filverktygen är oförändrad ----------------------------

def test_filverktyg_slapper_inte_ut_ur_worktree(tmp_path):
    with pytest.raises(ToolError):
        tools.read_file(str(tmp_path), "../../etc/passwd")


def test_git_far_safe_directory_satt():
    """Utan detta vagrar git i ett root-agt worktree nar barnet kor som nobody -
    varje git-verb hade fallit i drift, men fungerat lokalt. Latt att missa."""
    assert tools._CHILD_ENV.get("GIT_CONFIG_KEY_0") == "safe.directory"
    assert tools._CHILD_ENV.get("GIT_CONFIG_VALUE_0") == "*"


def test_py_compile_kan_skriva_sin_pyc(worktree):
    """py_compile SKA skriva en .pyc. I ett root-agt worktree, som nobody, gick det
    inte - agentens vanligaste verifieringskommando dog pa "Permission denied".
    Cachen ska darfor hamna utanfor worktree:t. Hittades forst vid provkorning i
    drift, inte har - darav testet."""
    assert tools._CHILD_ENV.get("PYTHONPYCACHEPREFIX", "").startswith("/tmp")
    tmp_path = worktree
    (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    ut = tools.run_cmd(str(tmp_path), "python -m py_compile ok.py")
    assert "Permission denied" not in ut
    assert "[exit 0]" in ut
    # och ingen __pycache__ i sjalva worktree:t
    assert not (tmp_path / "__pycache__").exists()
