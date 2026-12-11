"""Symboliska länkar ur bygget följs aldrig (2026-12-11).

Bygget kör appens egen kod i byggboxen. Den koden kan lägga en länk i dist/ som pekar på
något i app-sandbox (andra appars data under /apps, /proc/self/environ). Länken är ofarlig i
byggboxen men löstes förr upp i app-sandbox när dist kopierades till utkastet, och innehållet
bakom den serverades sedan som en fil i appen. Det som MÅSTE hålla:
  * jobbkatalogen rensas från länkar innan något i app-sandbox läser den,
  * kopiorna till utkast, versioner och återställning följer aldrig en länk,
  * servering lämnar aldrig ut en fil vars verkliga sökväg ligger utanför appens katalog,
  * länkarnas mål rörs aldrig.
"""
from __future__ import annotations

import os

import pytest
from fastapi import HTTPException

from app import utkast, versions

HEMLIGT = "HEMLIGT-INNEHALL-FRAN-ANNAN-APP"


def _lanka(mal: str, lank: str) -> None:
    try:
        os.symlink(mal, lank, target_is_directory=os.path.isdir(mal))
    except (OSError, NotImplementedError):
        pytest.skip("symboliska länkar kan inte skapas här (Windows utan utvecklarläge)")


@pytest.fixture
def hemlighet(tmp_path):
    annan = tmp_path / "annan-app"
    annan.mkdir()
    (annan / "data.json").write_text(HEMLIGT, encoding="utf-8")
    return annan


def _bygge_med_lankar(tmp_path, hemlighet):
    out = tmp_path / "dist"
    out.mkdir()
    (out / "index.html").write_text("<html>app</html>", encoding="utf-8")
    _lanka(str(hemlighet / "data.json"), str(out / "stold.json"))
    _lanka(str(hemlighet), str(out / "stold-katalog"))
    return out


def _allt_innehall(katalog) -> str:
    text = ""
    for rot, _k, filer in os.walk(katalog):
        for f in filer:
            p = os.path.join(rot, f)
            if not os.path.islink(p):
                with open(p, encoding="utf-8", errors="replace") as fh:
                    text += fh.read()
    return text


def test_ta_bort_lankar_tar_lankarna_men_aldrig_malen(tmp_path, hemlighet):
    out = _bygge_med_lankar(tmp_path, hemlighet)
    assert versions.ta_bort_lankar(str(out)) == 2
    assert sorted(os.listdir(out)) == ["index.html"]
    assert (hemlighet / "data.json").read_text(encoding="utf-8") == HEMLIGT


def test_utkastet_far_aldrig_innehallet_bakom_en_lank(tmp_path, hemlighet):
    out = _bygge_med_lankar(tmp_path, hemlighet)
    apps = tmp_path / "apps"
    apps.mkdir()
    dst = utkast.skriv_utkast(str(apps), "p1", str(out))
    assert os.path.isfile(os.path.join(dst, "index.html"))
    assert HEMLIGT not in _allt_innehall(dst)
    assert not any(os.path.islink(os.path.join(r, n))
                   for r, k, f in os.walk(dst) for n in k + f)


def test_versionen_och_aterstallningen_foljer_aldrig_en_lank(tmp_path, hemlighet):
    out = _bygge_med_lankar(tmp_path, hemlighet)
    apps = tmp_path / "apps"
    src = apps / "p1" / "_build" / "src"
    src.mkdir(parents=True)
    _lanka(str(hemlighet / "data.json"), str(src / "stold.txt"))
    meta = versions.snapshot(str(apps), "p1", str(src), str(out))
    assert meta.get("version") == 1
    vdir = versions._version_dir(str(apps), "p1", 1)
    assert HEMLIGT not in _allt_innehall(vdir)

    # En äldre version på disken kan ha länkar kvar: återställningen tar inte med dem.
    _lanka(str(hemlighet / "data.json"), os.path.join(vdir, "dist", "gammal-stold.json"))
    live = apps / "p1" / "dist"
    res = versions.restore(str(apps), "p1", 1, str(src), str(live))
    assert res.get("ok", True) is not False
    assert HEMLIGT not in _allt_innehall(live)


def test_servering_lamnar_aldrig_ut_en_fil_utanfor_appen(tmp_path, hemlighet):
    from app.routers import runtime
    root = tmp_path / "live"
    root.mkdir()
    (root / "index.html").write_text("<html>app</html>", encoding="utf-8")
    _lanka(str(hemlighet / "data.json"), str(root / "stold.json"))
    with pytest.raises(HTTPException) as fel:
        runtime._servera_fran("p1", str(root), "stold.json")
    assert fel.value.status_code == 404
    assert runtime._inom(str(root), str(root / "index.html"))
