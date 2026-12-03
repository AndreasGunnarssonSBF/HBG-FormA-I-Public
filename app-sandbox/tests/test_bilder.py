"""Bilder i appar (bilder.py + /apps/{id}/bilder), 2026-10-05.

Det som MÅSTE hålla:
  * bara i den öppna delen, högst 5 MB, bara riktiga bilder (innehållet stämmer med typen),
    SVG utan skript/länkar;
  * bilderna överlever varje bygge (som ersätter all källkod) och läggs i public/bilder/;
  * de följer aldrig med som "källkod" tillbaka till webbläsaren/modellen;
  * bara ägaren (eller admin) rör en ägd apps bilder.
"""
from __future__ import annotations

import base64
import os

import pytest
from fastapi.testclient import TestClient

from app import bilder, main as m, policy_client
from app.routers import manage

ADMIN = {"X-Admin-Key": "test-admin"}
ANNA = {**ADMIN, "X-Auth-Request-Email": "anna@exempelby.se"}
BJORN = {**ADMIN, "X-Auth-Request-Email": "bjorn@exempelby.se"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
SVG_REN = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'

client = TestClient(m.app)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def klassa(pid: str, klass: str) -> None:
    d = os.path.join(m.settings.apps_dir, pid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "project.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# App\n\nDataklass: {klass}\n")      # samma format som classify_app skriver


@pytest.fixture(autouse=True)
def ingen_admin(monkeypatch):
    async def nej(email):
        return False
    monkeypatch.setattr(policy_client, "is_admin", nej)


def ladda(pid, namn, data, headers=ANNA, open_lane=True):
    return client.post(f"/apps/{pid}/bilder", headers=headers,
                       json={"namn": namn, "data_base64": b64(data), "open_lane": open_lane})


# ---- Validering ----------------------------------------------------------------------------

def test_namn_rensas_och_fel_typ_nekas():
    assert bilder.rent_namn("Min Logga (2).PNG") == "min-logga-2.png"
    assert bilder.rent_namn("foto.JPEG") == "foto.jpg"
    with pytest.raises(ValueError, match="Bara PNG"):
        bilder.rent_namn("virus.exe")


@pytest.mark.parametrize("namn, data, ok", [
    ("a.png", PNG, True), ("a.jpg", JPG, True), ("a.svg", SVG_REN, True),
    ("a.png", b"<html>inte en bild</html>", False),                   # fel innehåll för typen
    ("a.svg", b'<svg><script>alert(1)</script></svg>', False),
    ("a.svg", b'<svg onload="alert(1)"></svg>', False),
    ("a.svg", b'<svg><image href="https://evil.example/x.png"/></svg>', False),
])
def test_bara_riktiga_och_rena_bilder(namn, data, ok):
    assert bilder._ar_bild(namn, data) is ok


def test_storleksgrans_5_mb():
    stor = b"\x89PNG\r\n\x1a\n" + b"\x00" * (bilder.MAX_BYTES + 1)
    with pytest.raises(ValueError, match="högst 5 MB"):
        bilder.spara("app-bild-stor", "stor.png", stor)


# ---- API ----------------------------------------------------------------------------------

def test_ladda_upp_lista_och_ta_bort():
    pid = "app-bild-1"
    r = ladda(pid, "Logga.png", PNG)
    assert r.status_code == 200, r.text
    assert r.json()["bild"] == {"namn": "logga.png", "sokvag": "./bilder/logga.png", "bytes": len(PNG), "typ": "image/png"}
    assert [b["namn"] for b in client.get(f"/apps/{pid}/bilder", headers=ANNA).json()["bilder"]] == ["logga.png"]
    assert client.delete(f"/apps/{pid}/bilder/logga.png", headers=ANNA).json()["bilder"] == []
    assert client.delete(f"/apps/{pid}/bilder/logga.png", headers=ANNA).status_code == 404


def test_bara_oppna_delen():
    klassa("app-bild-intern", "intern")
    r = ladda("app-bild-intern", "logga.png", PNG, open_lane=True)       # klassen vinner över önskan
    assert r.status_code == 403 and "öppna läget" in r.json()["detail"]
    assert ladda("app-bild-ny", "logga.png", PNG, open_lane=False).status_code == 403   # ny app, säkra läget
    klassa("app-bild-oppen", "öppen")
    assert ladda("app-bild-oppen", "logga.png", PNG, open_lane=False).status_code == 200


def test_fel_bild_ger_begripligt_besked():
    r = ladda("app-bild-2", "x.png", b"<html>")
    assert r.status_code == 422 and "giltig bild" in r.json()["detail"]
    assert client.post("/apps/app-bild-2/bilder", headers=ANNA,
                       json={"namn": "x.png", "data_base64": "%%%inte base64%%%", "open_lane": True}).status_code == 422


def test_bara_agaren_ror_en_agd_apps_bilder(monkeypatch):
    async def prov(pid):
        return {"project_id": pid, "project_key": f"pk_{pid}"}
    monkeypatch.setattr(m.hd, "provision", prov)
    assert client.post("/apps/app-bild-agd", json={"title": "x"}, headers=ANNA).status_code == 200
    klassa("app-bild-agd", "öppen")
    assert ladda("app-bild-agd", "logga.png", PNG, headers=BJORN).status_code == 403
    assert ladda("app-bild-agd", "logga.png", PNG, headers=ANNA).status_code == 200
    assert client.get("/apps/app-bild-agd/bilder", headers=BJORN).status_code == 403
    assert client.get("/apps/app-bild-agd/bilder").status_code in (401, 403)          # utan nyckel


# ---- Byggkedjan -------------------------------------------------------------------------------

def test_bilderna_overlever_bygget_och_foljer_inte_med_som_kallkod():
    pid = "app-bild-bygg"
    bilder.spara(pid, "logga.png", PNG)
    bilder.spara(pid, "ikon.svg", SVG_REN)
    filer = [manage.PublishFile(path="index.html", content="<html></html>"),
             manage.PublishFile(path="public/bilder/logga.png", content=b64(b"FEJK"), encoding="base64")]
    manage._write_source(pid, filer)
    rot = m.settings.apps_dir + f"/{pid}/_build"
    with open(f"{rot}/public/bilder/logga.png", "rb") as fh:
        assert fh.read() == PNG                     # serverns bild, inte klientens
    manage._write_source(pid, [manage.PublishFile(path="index.html", content="<html>2</html>")])
    assert sorted(os.listdir(f"{rot}/public/bilder")) == ["ikon.svg", "logga.png"]   # kvar efter nästa bygge
    kallkod = [f["path"] for f in manage._read_source(pid)]
    assert kallkod == ["index.html"]                # SVG:n räknas inte som källkod
    bilder.ta_bort(pid, "ikon.svg")
    manage._write_source(pid, [manage.PublishFile(path="index.html", content="<html>3</html>")])
    assert os.listdir(f"{rot}/public/bilder") == ["logga.png"]
