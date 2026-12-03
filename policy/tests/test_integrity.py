"""Tester för integritetsvakten (integrity.py + /integritet).

Det som MÅSTE hålla: en avvikelse får inte tystna av sig själv. Angriparens ändring
ska inte kunna bli den nya baslinjen bara för att vakten kör igen — bara en namngiven
admin får godkänna."""
from __future__ import annotations

import json
import os

from fastapi.testclient import TestClient

from app import integrity
from app.config import settings
from app.main import app

client = TestClient(app)

ADMIN = {"x-auth-request-email": "permanent.admin@exempelby.se"}


def _rensa():
    path = os.path.join(settings.projects_dir, "_integrity.json")
    if os.path.exists(path):
        os.remove(path)


def _rapport(**poster):
    return {"kalla": "test", "poster": poster or {"git.commit": "abc123"}}


def test_forsta_korningen_satter_baslinje():
    _rensa()
    k = integrity.ingest(_rapport(**{"git.commit": "abc123", "fil.env": "aaa"}))
    assert k["status"] == "baslinje satt"
    assert k["avvikelser"] == []
    assert integrity.status()["antal_poster"] == 2


def test_oforandrat_ger_ingen_avvikelse():
    _rensa()
    integrity.ingest(_rapport(**{"git.commit": "abc123"}))
    k = integrity.ingest(_rapport(**{"git.commit": "abc123"}))
    assert k["status"] == "oförändrat"
    assert k["avvikelser"] == []


def test_andrad_borttagen_och_tillagd_post_upptacks():
    _rensa()
    integrity.ingest(_rapport(**{"a": "1", "b": "2"}))
    k = integrity.ingest(_rapport(**{"a": "9", "c": "3"}))
    typer = {(a["post"], a["typ"]) for a in k["avvikelser"]}
    assert ("a", "ändrad") in typer
    assert ("b", "borttagen") in typer
    assert ("c", "tillagd") in typer
    assert k["status"] == "avvikelse"


def test_avvikelse_ligger_kvar_tills_admin_godkanner():
    """Baseline drift-skyddet: samma avvikelse rapporteras igen nästa körning."""
    _rensa()
    integrity.ingest(_rapport(**{"a": "1"}))
    integrity.ingest(_rapport(**{"a": "2"}))          # avvikelse
    k = integrity.ingest(_rapport(**{"a": "2"}))      # samma tillstånd igen
    assert k["status"] == "avvikelse"                 # inte "oförändrat"
    assert integrity.status()["oppna_avvikelser"]


def test_godkand_baslinje_slutar_larma():
    _rensa()
    integrity.ingest(_rapport(**{"a": "1", "b": "2"}))
    integrity.ingest(_rapport(**{"a": "2", "c": "3"}))
    integrity.godkann_baslinje("admin@exempelby.se", "driftsattning #82")
    k = integrity.ingest(_rapport(**{"a": "2", "c": "3"}))
    assert k["status"] == "oförändrat"
    st = integrity.status()
    assert st["baslinje"]["satt_av"] == "admin@exempelby.se"
    assert st["baslinje"]["kommentar"] == "driftsattning #82"
    assert st["oppna_avvikelser"] == []


def test_godkanna_utan_korning_ger_fel():
    _rensa()
    try:
        integrity.godkann_baslinje("admin@exempelby.se")
    except ValueError:
        pass
    else:
        raise AssertionError("Förväntade ValueError när ingen körning finns")


def test_tom_rapport_avvisas():
    _rensa()
    for trasig in ({}, {"poster": {}}, {"poster": "nej"}):
        try:
            integrity.ingest(trasig)
        except ValueError:
            continue
        raise AssertionError(f"Förväntade ValueError för {trasig}")


def test_ingest_cli_lasar_stdin(monkeypatch, capsys):
    _rensa()
    from app import integrity_ingest
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps(_rapport(a="1"))))
    assert integrity_ingest.main() == 0            # första körningen: baslinje
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps(_rapport(a="2"))))
    assert integrity_ingest.main() == 2            # avvikelse → exitkod 2 för cron
    assert "avvikelse" in capsys.readouterr().out


def test_sidan_och_data_kraver_admin():
    assert client.get("/integritet").status_code == 403
    assert client.get("/integritet/data").status_code == 403
    assert client.post("/integritet/baslinje", json={"kommentar": "x"}).status_code == 403


def test_admin_ser_status_och_kan_godkanna():
    _rensa()
    integrity.ingest(_rapport(a="1"))
    integrity.ingest(_rapport(a="2"))
    r = client.get("/integritet/data", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert len(r.json()["oppna_avvikelser"]) == 1
    r = client.post("/integritet/baslinje", json={"kommentar": "känd ändring"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["baslinje"]["satt_av"] == ADMIN["x-auth-request-email"]
    assert client.get("/integritet/data", headers=ADMIN).json()["oppna_avvikelser"] == []
