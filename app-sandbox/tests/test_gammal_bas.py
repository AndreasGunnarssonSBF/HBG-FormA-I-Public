"""En gammal flik får inte skriva över en nyare version (2026-10-21, en pilotanvändare).

Supporten lade in version 17. Marias gamla flik, med koden från version 16, byggde en
minut senare — och eftersom ett bygge skickar HELA källkoden försvann version 17 tyst.
"""
import os

from fastapi.testclient import TestClient

from app import main as m
from app.config import settings
from app.routers import manage

ADMIN = {"X-Admin-Key": "test-admin"}
client = TestClient(m.app)


def _versioner(pid, *nums):
    for n in nums:
        os.makedirs(os.path.join(settings.apps_dir, pid, "versions", str(n)), exist_ok=True)


def _req(**kw):
    return manage.PublishReq(files=[], **kw)


def test_utan_bas_ingen_kontroll():
    _versioner("bas-a", 1, 2)
    assert manage._for_gammal_bas("bas-a", _req()) is None


def test_samma_bas_godkands_aldre_nekas():
    _versioner("bas-b", 16, 17)
    assert manage._for_gammal_bas("bas-b", _req(bas_version=17)) is None
    fel = manage._for_gammal_bas("bas-b", _req(bas_version=16))
    assert fel and "version 17" in fel and "Mina appar" in fel


def test_ny_app_utan_versioner():
    assert manage._for_gammal_bas("bas-ny", _req(bas_version=None)) is None
    assert manage._for_gammal_bas("bas-ny", _req(bas_version=3)) is not None


def test_endpointen_svarar_409_och_skriver_inget():
    _versioner("bas-c", 5, 6)
    r = client.post("/apps/bas-c/build", headers=ADMIN, json={
        "title": "x", "files": [{"path": "index.html", "content": "<p>gammal</p>", "encoding": "utf8"}],
        "bas_version": 5})
    assert r.status_code == 409, r.text
    assert "ändrats sedan du öppnade" in r.json()["detail"]
    assert not os.path.exists(os.path.join(settings.apps_dir, "bas-c", "src", "index.html"))
