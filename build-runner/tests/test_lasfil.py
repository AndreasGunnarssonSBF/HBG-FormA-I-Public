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
        "node_modules/@types/passport": {"version": "1.0.17",
                                         "resolved": "http://package-firewall.replit.local/npm/@types/passport/-/passport-1.0.17.tgz",
                                         "integrity": "sha512-abc"},
        "node_modules/a/node_modules/zod": {"version": "3.24.0",
                                            "resolved": "http://package-firewall.replit.local/npm/zod/-/zod-3.24.0.tgz"},
        "node_modules/react": {"version": "18.3.1", "resolved": "https://registry.npmjs.org/react/-/react-18.3.1.tgz"},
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
        "": {"name": "x", "version": "0.0.0"},
        "node_modules/react": {"version": "18.3.1", "resolved": "https://registry.npmjs.org/react/-/react-18.3.1.tgz"},
        "node_modules/@types/node": {"version": "20.11.5",
                                     "resolved": "https://registry.npmjs.org/@types/node/-/node-20.11.5.tgz"},
        "node_modules/fsevents": {"version": "2.3.3", "optional": True},
        "node_modules/mitt-paket": {"resolved": "packages/mitt-paket", "link": True},
        "packages/mitt-paket": {"name": "mitt-paket", "version": "1.0.0"}}}
    ut, ny = _kor(tmp_path, lock)
    assert ut == "" and ny == lock


# ---- Rätt paket bakom adressen (skanning 2026-12-11) ------------------------------------
# En post under ett tillåtet namn fick peka på ett ANNAT pakets tarboll på registry.npmjs.org.
# npm-proxy släppte igenom den och integrity stämde med den tarbollen. Låsfilen används då
# inte i kopian (npm löser ur package.json, som förkontrollen granskat); bygget går vidare.

def _kor_fil(tmp_path: Path, filnamn: str, lock) -> tuple[str, bool]:
    (tmp_path / "package.json").write_text('{"name": "x"}')
    (tmp_path / filnamn).write_text(lock if isinstance(lock, str) else json.dumps(lock))
    ut = subprocess.run(["node", str(SKRIPT)], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert ut.returncode == 0, ut.stderr
    return ut.stdout, (tmp_path / filnamn).exists()


@pytest.mark.parametrize("filnamn", ["package-lock.json", "npm-shrinkwrap.json"])
@pytest.mark.parametrize("post", [
    {"version": "18.3.1", "resolved": "https://registry.npmjs.org/ond-modul/-/ond-modul-1.0.0.tgz"},   # annat paket
    {"version": "18.3.1", "resolved": "https://registry.npmjs.org/react/-/ond-modul-1.0.0.tgz"},       # annat basnamn
    {"version": "18.3.1", "resolved": "https://registry.npmjs.org/react/-/react-0.0.1.tgz"},           # annan version
    {"resolved": "https://registry.npmjs.org/react/-/react-18.3.1.tgz"},                             # version saknas
    {"version": "npm:ond-modul@1.0.0", "resolved": "https://registry.npmjs.org/ond-modul/-/ond-modul-1.0.0.tgz"},
    {"version": "https://registry.npmjs.org/ond-modul/-/ond-modul-1.0.0.tgz"},                       # URL i version
    {"version": "18.3.1", "resolved": "../utanfor", "link": True},                                    # länk ut ur projektet
])
def test_post_som_pekar_pa_annat_paket_tar_bort_lasfilen(tmp_path, filnamn, post):
    lock = {"lockfileVersion": 3, "packages": {
        "": {"name": "x"},
        "node_modules/vite": {"version": "6.0.1", "resolved": "https://registry.npmjs.org/vite/-/vite-6.0.1.tgz"},
        "node_modules/react": post}}
    ut, finns = _kor_fil(tmp_path, filnamn, lock)
    assert not finns, ut
    assert f"VARNING {filnamn}" in ut and "react" in ut and "inte i kopian" in ut


def test_scopat_paket_med_annat_scope_tar_bort_lasfilen(tmp_path):
    lock = {"lockfileVersion": 3, "packages": {
        "node_modules/@types/node": {"version": "20.11.5",
                                     "resolved": "https://registry.npmjs.org/@ond/node/-/node-20.11.5.tgz"}}}
    ut, finns = _kor_fil(tmp_path, "package-lock.json", lock)
    assert not finns and "@types/node" in ut


def test_v1_dependencies_kontrolleras_aven_nastlade(tmp_path):
    lock = {"lockfileVersion": 1, "dependencies": {
        "react": {"version": "18.3.1", "resolved": "https://registry.npmjs.org/react/-/react-18.3.1.tgz",
                  "dependencies": {
                      "loose-envify": {"version": "1.4.0",
                                       "resolved": "https://registry.npmjs.org/ond-modul/-/ond-modul-1.4.0.tgz"}}}}}
    ut, finns = _kor_fil(tmp_path, "package-lock.json", lock)
    assert not finns and "loose-envify" in ut


def test_v1_som_stammer_rors_inte(tmp_path):
    lock = {"lockfileVersion": 1, "dependencies": {
        "react": {"version": "18.3.1", "resolved": "https://registry.npmjs.org/react/-/react-18.3.1.tgz",
                  "dependencies": {"js-tokens": {"version": "4.0.0",
                                                 "resolved": "https://registry.npmjs.org/js-tokens/-/js-tokens-4.0.0.tgz"}}},
        "fsevents": {"version": "2.3.3", "bundled": True}}}
    ut, finns = _kor_fil(tmp_path, "package-lock.json", lock)
    assert finns and ut == ""


def test_trasig_lasfil_anvands_inte(tmp_path):
    ut, finns = _kor_fil(tmp_path, "npm-shrinkwrap.json", '{"lockfileVersion": 3, "packages": {')
    assert not finns and "VARNING npm-shrinkwrap.json" in ut


def test_omskriven_replit_adress_med_fel_paket_tar_bort_lasfilen(tmp_path):
    """Värdbytet (Replit → npm) behåller filnamnet; pekar det på ett annat paket används låsfilen inte."""
    lock = {"lockfileVersion": 3, "packages": {
        "node_modules/react": {"version": "18.3.1",
                               "resolved": "http://package-firewall.replit.local/npm/react/-/ond-modul-1.0.0.tgz"}}}
    ut, finns = _kor_fil(tmp_path, "package-lock.json", lock)
    assert not finns and "VARNING package-lock.json" in ut
