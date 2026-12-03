"""Kod med allvarliga fynd blir inte live utan en admins granskning (2026-11-03).

Förut sparades bara verdikten AVVISAD, medan startsidan lovade att träffar granskas av en
människa före publicering. Bygget och förhandsvisningen är fortfarande öppna för ägaren.
"""
from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app import codereview, policy_client, utkast, versions
from app._common import _src_dir, reg, settings
from app.main import app

client = TestClient(app)

AGARE = "agare@exempelby.se"
ADMIN = "admin@exempelby.se"
FARLIG = "export const x = eval(input);\n"
FARLIG2 = "export const x = eval(input);\nexport const y = new Function(input);\n"


def _som(epost: str) -> dict:
    return {"X-Admin-Key": "test-admin", "X-Auth-Request-Email": epost}


@pytest.fixture(autouse=True)
def _admin(monkeypatch):
    async def _ar_admin(e):
        return e == ADMIN
    monkeypatch.setattr(policy_client, "is_admin", _ar_admin)


def _skriv(pid: str, kod: str) -> None:
    src = _src_dir(pid)
    os.makedirs(src, exist_ok=True)
    with open(os.path.join(src, "main.js"), "w", encoding="utf-8") as fh:
        fh.write(kod)


@pytest.fixture()
def appen(tmp_path):
    """En app med ett färdigt utkast och den givna källkoden."""
    pid = f"kod-{uuid.uuid4().hex[:8]}"
    reg.upsert(pid, "Test", "nyckel", owner_email=AGARE)
    bygge = tmp_path / "bygge"
    bygge.mkdir()
    (bygge / "index.html").write_text("<html></html>", encoding="utf-8")
    utkast.skriv_utkast(settings.apps_dir, pid, str(bygge))
    _skriv(pid, "export const ok = 1;\n")
    return pid


def _publicera(pid: str, som: str = AGARE):
    return client.post(f"/apps/{pid}/publicera", headers=_som(som))


def test_ren_kod_publiceras(appen):
    assert _publicera(appen).status_code == 200
    assert utkast.har_live(settings.apps_dir, appen)


def test_avvisad_kod_stoppas_och_live_ar_oforandrad(appen):
    _skriv(appen, FARLIG)
    svar = _publicera(appen)
    assert svar.status_code == 409
    assert "1 allvarligt fynd (dynamisk-kod)" in svar.json()["detail"]
    assert not utkast.har_live(settings.apps_dir, appen)


def test_admin_stoppas_ocksa_tills_granskningen_ar_gjord(appen):
    """Att vara admin räcker inte: granskningen ska finnas, med namn och motivering."""
    _skriv(appen, FARLIG)
    assert _publicera(appen, ADMIN).status_code == 409


def test_stoppad_app_hamnar_i_admins_ko_men_inte_ett_oprovat_utkast(appen):
    pid2 = f"kod-{uuid.uuid4().hex[:8]}"
    reg.upsert(pid2, "Experiment", "nyckel", owner_email=AGARE)
    codereview.save(settings.apps_dir, pid2, {"verdict": "AVVISAD", "findings": [
        {"severity": "HÖG", "kind": "dynamisk-kod", "file": "a.js", "excerpt": "eval(x)"}]})
    _skriv(appen, FARLIG)
    _publicera(appen)
    ko = client.get("/apps/_kodgranskning", headers=_som(ADMIN)).json()["appar"]
    ids = [r["project_id"] for r in ko]
    assert appen in ids and pid2 not in ids
    assert next(r for r in ko if r["project_id"] == appen)["findings"][0]["kind"] == "dynamisk-kod"


def test_bara_admin_ser_kon_och_kan_slappa(appen):
    _skriv(appen, FARLIG)
    _publicera(appen)
    assert client.get("/apps/_kodgranskning", headers=_som(AGARE)).status_code == 403
    svar = client.post(f"/apps/{appen}/codereview/godkann", headers=_som(AGARE),
                       json={"motivering": "Det är min egen kod och den är säker."})
    assert svar.status_code == 403
    assert _publicera(appen).status_code == 409


def test_slapp_kraver_namn_och_motivering(appen):
    _skriv(appen, FARLIG)
    _publicera(appen)
    kort = client.post(f"/apps/{appen}/codereview/godkann", headers=_som(ADMIN), json={"motivering": "ok"})
    assert kort.status_code == 422
    utan_namn = client.post(f"/apps/{appen}/codereview/godkann", headers={"X-Admin-Key": "test-admin"},
                            json={"motivering": "Fyndet är ett testvärde utan betydelse."})
    assert utan_namn.status_code == 403


def test_efter_granskning_gar_det_att_publicera_och_namnet_sparas(appen):
    _skriv(appen, FARLIG)
    _publicera(appen)
    svar = client.post(f"/apps/{appen}/codereview/godkann", headers=_som(ADMIN),
                       json={"motivering": "Fyndet är ett testvärde utan betydelse."})
    assert svar.status_code == 200
    assert _publicera(appen).status_code == 200
    rapport = codereview.load(settings.apps_dir, appen)
    assert rapport["manniskogranskning"]["av"] == ADMIN
    ids = [r["project_id"] for r in client.get("/apps/_kodgranskning", headers=_som(ADMIN)).json()["appar"]]
    assert appen not in ids


def test_nytt_fynd_efter_granskningen_stoppar_igen(appen):
    _skriv(appen, FARLIG)
    _publicera(appen)
    client.post(f"/apps/{appen}/codereview/godkann", headers=_som(ADMIN),
                json={"motivering": "Fyndet är ett testvärde utan betydelse."})
    _skriv(appen, FARLIG2)
    assert _publicera(appen).status_code == 409


def test_samma_fynd_pa_annan_rad_kraver_ingen_ny_granskning(appen):
    _skriv(appen, FARLIG)
    _publicera(appen)
    client.post(f"/apps/{appen}/codereview/godkann", headers=_som(ADMIN),
                json={"motivering": "Fyndet är ett testvärde utan betydelse."})
    _skriv(appen, "// en ny första rad\n" + FARLIG)
    assert _publicera(appen).status_code == 200


def test_atergang_till_farlig_version_stoppas(appen, tmp_path):
    """Regressionsvakt: "Återgå hit" byter kod utan att bygga, så en lagrad verdikt ljuger."""
    _skriv(appen, FARLIG)
    bygge = utkast.utkast_dir(settings.apps_dir, appen)
    versions.snapshot(settings.apps_dir, appen, _src_dir(appen), bygge, "farlig", AGARE)
    _skriv(appen, "export const ok = 1;\n")
    versions.snapshot(settings.apps_dir, appen, _src_dir(appen), bygge, "ren", AGARE)
    assert _publicera(appen).status_code == 200
    svar = client.post(f"/apps/{appen}/revert", headers=_som(AGARE), json={"version": 1})
    assert svar.status_code == 200
    assert _publicera(appen).status_code == 409


def test_direktuppladdning_kan_inte_ga_runt_sparren(appen):
    """POST /files skriver rakt till det publicerade. Samma spärr där."""
    svar = client.post(f"/apps/{appen}/files", headers=_som(AGARE),
                       json={"files": [{"path": "index.html", "content": "<script>eval(x)</script>"}]})
    assert svar.status_code == 409
    assert not utkast.har_live(settings.apps_dir, appen)


def test_avvisad_kod_stoppar_ocksa_bredare_atkomst(appen):
    _skriv(appen, FARLIG)
    svar = client.post(f"/app/{appen}/publish", headers=_som(AGARE), json={"niva": "organisationen", "manader": 3})
    assert svar.status_code == 409
    assert reg.get(appen)["publish_status"] is None


def test_kan_granskningen_inte_koras_publiceras_inget(appen, monkeypatch):
    def _trasig(*a, **k):
        raise OSError("disken är borta")
    monkeypatch.setattr(codereview, "review", _trasig)
    assert _publicera(appen).status_code == 409
    assert not utkast.har_live(settings.apps_dir, appen)
