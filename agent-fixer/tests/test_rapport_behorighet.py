"""GET /report/{id} visar ett ärende bara för den som också ser det i listningen
(2026-12-11): anmälaren, den i "Gäller användare", admins — och automatiska ärenden.
Alla andra får 404, så att svaret inte avslöjar att id:t finns."""
from __future__ import annotations

import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("FIXER_DATA", tempfile.mkdtemp(prefix="fixer-test-"))
os.environ.setdefault("FIXER_WORKTREES_DIR", tempfile.mkdtemp(prefix="fixer-wt-"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402

ANMALARE, GALLER, ANNAN, ADMIN = ("anmalare@exempelby.se", "galler@exempelby.se",
                                  "annan@exempelby.se", "admin@exempelby.se")
client = TestClient(main.app)


def h(mail):
    return {"X-Auth-Request-Email": mail}


@pytest.fixture(autouse=True)
def admins(monkeypatch):
    main._admin_cache.clear()
    monkeypatch.setattr(main, "_ar_admin", lambda e: e == ADMIN)
    yield
    while not main._jobs.empty():
        main._jobs.get_nowait()


@pytest.fixture()
def rid():
    r = client.post("/report", headers=h(ANMALARE),
                    data={"description": "Personnummer i texten, känsligt", "for_email": GALLER})
    assert r.status_code == 200
    return r.json()["id"]


def test_anmalaren_ser_arendet(rid):
    r = client.get(f"/report/{rid}", headers=h(ANMALARE))
    assert r.status_code == 200 and r.json()["id"] == rid and "stages" in r.json()


def test_den_i_galler_anvandare_ser_arendet(rid):
    assert client.get(f"/report/{rid}", headers=h(GALLER.upper())).status_code == 200


def test_annan_inloggad_far_404_som_for_okant_id(rid):
    r = client.get(f"/report/{rid}", headers=h(ANNAN))
    okant = client.get("/report/ffffffffffff", headers=h(ANNAN))
    assert r.status_code == 404 and okant.status_code == 404
    assert r.json() == okant.json()                       # samma svar: avslöjar inte att id:t finns
    assert "känsligt" not in r.text
    assert client.get(f"/report/{rid}").status_code == 404  # utan identitet


def test_admin_ser_arendet(rid):
    assert client.get(f"/report/{rid}", headers=h(ADMIN)).status_code == 200


def test_svaret_avslojar_inga_sokvagar_pa_servern():
    """Bilagorna ligger på disken under FIXER_DATA; svaret ger bara antalet, aldrig sökvägen."""
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    r = client.post("/report", headers=h(ANMALARE), data={"description": "Knappen gör inget"},
                    files=[("bilagor", ("a.png", io.BytesIO(png), "image/png")),
                           ("bilagor", ("logg.txt", io.BytesIO(b"TypeError: x"), "text/plain"))])
    rid = r.json()["id"]
    d = client.get(f"/report/{rid}", headers=h(ANMALARE)).json()
    assert d["antal_bilagor"] == 2
    assert "bilagor" not in d and "image_path" not in d
    for varde in d.values():
        if isinstance(varde, str):
            assert not os.path.isabs(varde) and main.DATA not in varde and "/data/" not in varde, varde


def test_automatiska_arenden_syns_som_i_listningen():
    arende = main._skapa_auto_arende("Felmeddelande: x", {"sig": "s"})
    assert client.get(f"/report/{arende}", headers=h(ANNAN)).status_code == 200
