"""Delade tredjepartsbibliotek på /app/_vendor/ — vägen, grinden och sökvägsspärren.

Poängen med hela konstruktionen är att `script-src` får förbli `'self'`. Testerna låser
därför tre saker som var och en tyst skulle upphäva den poängen:
  * att sökvägen inte går att ta sig UT ur (då vore /vendor en filläsare),
  * att grinden släpper igenom den utan inloggning (annars går publika appar sönder),
  * att `_vendor` inte kan tas av en app (då hade appen skuggats av biblioteket).
"""
from __future__ import annotations

import os

import pytest

from app import vendor


@pytest.fixture()
def vendorkatalog(tmp_path, monkeypatch):
    (tmp_path / "geogebra").mkdir()
    (tmp_path / "geogebra" / "deployggb.js").write_text("// låtsas-GeoGebra", encoding="utf-8")
    (tmp_path / "hemlig.txt").write_text("inte ett bibliotek", encoding="utf-8")
    monkeypatch.setattr(vendor, "VENDOR_DIR", str(tmp_path))
    return tmp_path


def test_hittar_fil_i_biblioteket(vendorkatalog):
    assert vendor.sok_fil("geogebra/deployggb.js")


def test_okand_fil_ger_none(vendorkatalog):
    assert vendor.sok_fil("geogebra/finns-inte.js") is None


def test_tom_sokvag_ger_none(vendorkatalog):
    assert vendor.sok_fil("") is None


@pytest.mark.parametrize("elak", [
    "../etc/passwd",
    "geogebra/../../etc/passwd",
    "/etc/passwd",
    "geogebra/./../../../../etc/hosts",
])
def test_tar_sig_inte_ut_ur_katalogen(vendorkatalog, elak):
    """Traversering ska ge None — inte en fil någon annanstans på disken."""
    assert vendor.sok_fil(elak) is None


def test_symlank_ut_ur_katalogen_blockeras(vendorkatalog, tmp_path):
    """En symlänk INNE i katalogen får inte bli en väg ut. `os.path.normpath` hade
    släppt igenom det här; realpath är skälet till att den inte gör det."""
    utanfor = tmp_path.parent / "utanfor.txt"
    utanfor.write_text("hemligt", encoding="utf-8")
    lank = vendorkatalog / "geogebra" / "genväg.txt"
    try:
        os.symlink(utanfor, lank)
    except (OSError, NotImplementedError):
        pytest.skip("symlänkar kräver rättigheter som inte finns här (Windows)")
    assert vendor.sok_fil("geogebra/genväg.txt") is None


def test_installerade_ser_skillnad_pa_tom_och_fylld(vendorkatalog):
    assert vendor.installerade()["geogebra"] is True
    os.remove(vendorkatalog / "geogebra" / "deployggb.js")
    assert vendor.installerade()["geogebra"] is False, \
        "en katalog utan prov-filen är en HALV uppackning och ska inte räknas som installerad"


def test_vendor_id_ar_reserverat_i_registret(tmp_path, monkeypatch):
    """En app med id `_vendor` hade gått att skapa men aldrig gått att öppna —
    vendor-routen ligger före catch-allen. Registret vägrar i stället."""
    from app.registry import Registry

    reg = Registry(str(tmp_path / "reg.db"))
    with pytest.raises(ValueError):
        reg.upsert("_vendor", "kapad app", None)


def test_grinden_slapper_vendor_utan_inloggning():
    """En PUBLIK app laddar biblioteket utan inloggning. Krävde grinden identitet här
    hade just de apparna gått sönder — de som är till för att spridas."""
    import asyncio

    from app.routers.sharing import access_gate

    svar = asyncio.run(access_gate(
        x_forwarded_uri="/app/_vendor/geogebra/deployggb.js",
        x_forwarded_host="forma.formai.example", x_forwarded_proto="https",
        x_auth_request_email=None, cf_access_authenticated_user_email=None, cookie=None,
    ))
    assert svar.status_code == 204


def test_vendor_routen_ligger_fore_app_catch_allen():
    """`/app/_vendor/...` får inte läsas som ett projekt-id. Gör den det svarar
    catch-allen 404 'Appen finns inte' och biblioteket är onåbart — utan att något
    test märker det, eftersom 404 ser likadant ut som en saknad fil."""
    from app.routers import runtime

    vagar = [r.path for r in runtime.router.routes]
    assert "/app/_vendor/{rel:path}" in vagar
    assert vagar.index("/app/_vendor/{rel:path}") < vagar.index("/app/{project_id}/{path:path}")


def test_vendor_routen_ger_404_for_okand_fil(vendorkatalog):
    """404 ska komma från vendor-routen (\"finns inte i /_vendor\") och inte från
    app-catch-allen (\"Appen finns inte\") — annars är ordningen fel utan att någon ser det."""
    import asyncio

    from fastapi import HTTPException

    from app.routers.runtime import vendor_fil

    with pytest.raises(HTTPException) as ex:
        asyncio.run(vendor_fil("geogebra/finns-inte.js"))
    assert ex.value.status_code == 404
    assert "_vendor" in str(ex.value.detail)


def test_appcheck_pekar_pa_den_lokala_kopian():
    """En inklistrad GeoGebra-sida ska få veta vilken rad som ska ändras, inte bara nej."""
    from app import appcheck

    html = '<script src="https://www.geogebra.org/apps/deployggb.js"></script>'
    assert appcheck.EXTERNAL_SCRIPT.search(html)
    assert appcheck.VENDOR_SCRIPT.search(html)
    # En annan CDN ska INTE få GeoGebra-rådet.
    assert not appcheck.VENDOR_SCRIPT.search(
        '<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>'
    )
