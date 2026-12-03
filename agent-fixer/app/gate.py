"""Statisk test-grind — körs i worktree efter agentens försök. Ingen deploy om rött.

Kontrollerar (best-effort, hoppar över steg vars verktyg saknas i containern):
  1. `py_compile` på alla ändrade .py-filer.
  2. YAML-syntax på ändrade *.yml/*.yaml (inkl. docker-compose-filer).
  3. `tsc --noEmit`/`vite build` om något under forma-ui/ ändrats (bara om node finns).
  4. `scripts/e2e_gate.py`, om den filen finns i worktreet (projektspecifikt e2e-svep).
"""
from __future__ import annotations

import os
import py_compile
import shutil
import subprocess

from .git_ops import changed_files
from .tools import _CHILD_ENV, _kan_slappa_rattigheter, CHILD_GID, CHILD_UID


def _barn_uppsattning() -> dict:
    """Miljö och rättigheter för processer grinden startar ur worktree:t.

    Grinden kör två saker som ligger i worktree:t och som agenten kan ha redigerat:
    `npm run build` (build-skriptet i package.json) och `scripts/e2e_gate.py`. De ska
    därför omslutas exakt som `run_cmd`: avlövad miljö utan hemligheter och nedsläppta
    rättigheter. Delar konstanter med tools.py så att det inte kan glida isär.

    Skillnad mot run_cmd: här är fail-closed FEL. Kan rättigheterna inte släppas ska
    grinden ändå kunna köra sina kontroller (den är ett skydd, inte en risk i sig) —
    miljön är avlövad oavsett, och det är den som bär hemligheterna."""
    uppsattning: dict = {"env": _CHILD_ENV}
    if _kan_slappa_rattigheter():
        uppsattning["user"] = CHILD_UID
        uppsattning["group"] = CHILD_GID
    return uppsattning


class GateResult:
    def __init__(self) -> None:
        self.ok = True
        self.lines: list[str] = []

    def fail(self, msg: str) -> None:
        self.ok = False
        self.lines.append(f"[RÖTT] {msg}")

    def note(self, msg: str) -> None:
        self.lines.append(msg)

    def log(self) -> str:
        return "\n".join(self.lines)


def _check_python(wt: str, files: list[str], result: GateResult) -> None:
    py_files = [f for f in files if f.endswith(".py") and os.path.isfile(os.path.join(wt, f))]
    if not py_files:
        return
    for f in py_files:
        try:
            py_compile.compile(os.path.join(wt, f), doraise=True)
        except py_compile.PyCompileError as e:
            result.fail(f"py_compile fel i {f}: {e.msg}")
    if result.ok:
        result.note(f"py_compile OK ({len(py_files)} filer)")


def _check_yaml(wt: str, files: list[str], result: GateResult) -> None:
    yaml_files = [f for f in files if f.endswith((".yml", ".yaml")) and os.path.isfile(os.path.join(wt, f))]
    if not yaml_files:
        return
    try:
        import yaml  # type: ignore
    except ImportError:
        result.note("YAML-kontroll hoppad över (pyyaml saknas i containern)")
        return
    for f in yaml_files:
        try:
            with open(os.path.join(wt, f), "r", encoding="utf-8") as fh:
                yaml.safe_load(fh)
        except yaml.YAMLError as e:
            result.fail(f"ogiltig YAML i {f}: {e}")
    if result.ok:
        result.note(f"YAML-syntax OK ({len(yaml_files)} filer)")


def _check_forma_ui_build(wt: str, files: list[str], result: GateResult) -> None:
    if not any(f.startswith("forma-ui/") for f in files):
        return
    if shutil.which("npm") is None:
        result.note("forma-ui build hoppad över (npm saknas i containern — verifieras vid riktig deploy-build)")
        return
    ui_dir = os.path.join(wt, "forma-ui")
    try:
        # ⚠️ `npm run build` kör build-skriptet ur worktree:ts package.json — en fil
        # AGENTEN just kan ha redigerat. Utan egen miljö och nedsläppta rättigheter
        # vore det en väg till kodkörning som helt förbigår run_cmd:s inneslutning.
        subprocess.run(["npm", "run", "build"], cwd=ui_dir, capture_output=True,
                        text=True, timeout=600, check=True, **_barn_uppsattning())
        result.note("forma-ui `npm run build` OK")
    except subprocess.CalledProcessError as e:
        result.fail(f"forma-ui build misslyckades:\n{(e.stdout or '')[-2000:]}\n{(e.stderr or '')[-2000:]}")
    except subprocess.TimeoutExpired:
        result.fail("forma-ui build timeout (600s)")


def _check_e2e_gate(wt: str, result: GateResult) -> None:
    gate_script = os.path.join(wt, "scripts", "e2e_gate.py")
    if not os.path.isfile(gate_script):
        return
    try:
        # Samma sak här: `scripts/e2e_gate.py` ligger i worktree:t och kan ha skrivits
        # av agenten. Kör den avlövad och oprivilegierad.
        proc = subprocess.run(["python3", gate_script], cwd=wt, capture_output=True,
                               text=True, timeout=300, **_barn_uppsattning())
        result.note(f"scripts/e2e_gate.py exit={proc.returncode}\n{(proc.stdout or '')[-2000:]}")
        if proc.returncode != 0:
            result.fail("scripts/e2e_gate.py gav rött")
    except subprocess.TimeoutExpired:
        result.fail("scripts/e2e_gate.py timeout (300s)")


def static_gate(wt: str) -> GateResult:
    result = GateResult()
    files = changed_files(wt)
    if not files:
        result.note("inga ändrade filer — inget att grinda")
        return result
    result.note(f"ändrade filer: {', '.join(files[:30])}" + (" ..." if len(files) > 30 else ""))
    _check_python(wt, files, result)
    _check_yaml(wt, files, result)
    _check_forma_ui_build(wt, files, result)
    _check_e2e_gate(wt, result)
    return result
