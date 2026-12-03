"""Låsfiler som pekar på ett annat register än npm (Replits paketbrandvägg, 2026-11-24).
buildbox/laga_package_json.mjs körs med node; testet hoppas över där node saknas."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SKRIPT = Path(__file__).resolve().parents[1] / "buildbox" / "laga_package_json.mjs"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node saknas")


def _kor(tmp_path: Path, lock: dict) -> tuple[str, dict | None]:
    (tmp_path / "package.json").write_text('{"name": "x"}')
    (tmp_path / "package-lock.json").write_text(json.dumps(lock))
    ut = subprocess.run(["node", str(SKRIPT)], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert ut.returncode == 0, ut.stderr
    p = tmp_path / "package-lock.json"
    return ut.stdout, (json.loads(p.read_text()) if p.exists() else None)


def test_replits_brandvagg_skrivs_om_till_npm(tmp_path):
    lock = {"lockfileVersion": 3, "packages": {
        "": {"name": "x"},
        "node_modules/@types/passport": {"resolved": "http://package-firewall.replit.local/npm/@types/passport/-/passport-1.0.17.tgz",
                                         "integrity": "sha512-abc"},
        "node_modules/a/node_modules/zod": {"resolved": "http://package-firewall.replit.local/npm/zod/-/zod-3.24.0.tgz"},
        "node_modules/react": {"resolved": "https://registry.npmjs.org/react/-/react-18.3.1.tgz"},
    }}
    ut, ny = _kor(tmp_path, lock)
    assert "2 adresser till package-firewall.replit.local" in ut
    pk = ny["packages"]
    assert pk["node_modules/@types/passport"]["resolved"] == "https://registry.npmjs.org/@types/passport/-/passport-1.0.17.tgz"
    assert pk["node_modules/@types/passport"]["integrity"] == "sha512-abc"
    assert pk["node_modules/a/node_modules/zod"]["resolved"] == "https://registry.npmjs.org/zod/-/zod-3.24.0.tgz"


def test_okand_adress_tar_bort_lasfilen(tmp_path):
    lock = {"lockfileVersion": 3, "packages": {
        "node_modules/x": {"resolved": "https://npm.foretag.example/artifactory/x-1.0.0.tgz"}}}
    ut, ny = _kor(tmp_path, lock)
    assert ny is None and "inte i kopian" in ut


def test_lasfil_mot_npm_rors_inte(tmp_path):
    lock = {"lockfileVersion": 3, "packages": {
        "node_modules/react": {"resolved": "https://registry.npmjs.org/react/-/react-18.3.1.tgz"}}}
    ut, ny = _kor(tmp_path, lock)
    assert ut == "" and ny == lock
