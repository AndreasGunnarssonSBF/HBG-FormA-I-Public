"""Kommunprofilen för gränssnittet: /profil, logotyp och palett (paketeringen fas 1b, 2026-12-03)."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import adresser, profil
from app.config import settings
from app.main import app


@pytest.fixture()
def katalog(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "config_dir", str(tmp_path))
    (tmp_path / "profil").mkdir()
    return tmp_path / "profil"


@pytest.fixture()
def klient():
    return TestClient(app)


def test_profilen_foljer_kommunprofilen(klient, katalog):
    data = klient.get("/profil").json()
    assert data["namn"] and data["ort"] and data["mejldoman"]
    assert data["logotyp"] is None
    assert data["oppen_modell"] == adresser.OPPEN_MODELL


def test_logotyp_serveras_med_stangd_csp(klient, katalog):
    (katalog / "logotyp.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
    assert klient.get("/profil").json()["logotyp"] == "/profil/logotyp.svg"
    r = klient.get("/profil/logotyp.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert klient.get("/profil/logotyp.png").status_code == 404
    assert klient.get("/profil/palett.json").status_code == 404


def test_utan_palett_ar_cssen_tom(klient, katalog):
    r = klient.get("/profil/palett.css")
    assert r.status_code == 200 and r.text == ""
    assert profil.palett_css_sidor() == ""


def test_paletten_blir_rgb_och_hex(klient, katalog):
    (katalog / "palett.json").write_text(json.dumps({
        "ljus": {"accent": "#1b365d", "band": "#000000"},
        "mork": {"accent": "#C3D7EE"},
    }), encoding="utf-8")
    css = klient.get("/profil/palett.css").text
    assert ":root{--accent: 27 54 93;--band: 0 0 0;}" in css
    assert "html.dark{--accent: 195 215 238;}" in css
    assert profil.palett_css_sidor() == ":root{--accent:#1B365D;--band:#000000;}"


@pytest.mark.parametrize("namn,varde", [
    ("accent", "red"),                              # inte hex
    ("accent", "#1B365D;} body{display:none"),      # försök att bära in CSS
    ("Accent }", "#1B365D"),                        # fel namn
    ("accent", "#12345"),                           # för kort
])
def test_paletten_slapper_bara_namn_och_hex(katalog, namn, varde):
    (katalog / "palett.json").write_text(json.dumps({"ljus": {namn: varde}}), encoding="utf-8")
    assert profil.palett() == {"ljus": {}, "mork": {}}
    assert profil.palett_css_gui() == ""


def test_trasig_palett_faller_tillbaka(katalog):
    (katalog / "palett.json").write_text("{inte json", encoding="utf-8")
    assert profil.palett() == {"ljus": {}, "mork": {}}


def test_serverrenderade_sidor_far_profilens_palett(katalog):
    from app import welcome
    (katalog / "palett.json").write_text(json.dumps({"ljus": {"accent": "#112233"}}), encoding="utf-8")
    html = welcome.med_tokens("<html><head></head><body></body></html>")
    assert html.index("--accent:#112233") > html.index(welcome.MARKOR)
