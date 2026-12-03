"""Delningar som inte tappas bort (2026-10-16, en pilotanvändare).

Sara delade sin NIS 2-app med Kim, en admin godkände. Två dagar senare byggde hon
om appen som en ny och raderade den gamla. Delningen låg kvar som "godkänd" mot ett id
som inte fanns, Kim kom inte in — och Sara kunde inte se det, eftersom Mina appar
aldrig visade vem en app var delad med.

A: radering tar med sig delningarna (och sparar mottagaren i historiken).
B: ägaren ser antal delningar per app.
C: ägaren får tidigare mottagare föreslagna; admin-kön märker återdelningar —
   men INGET godkänns automatiskt.
"""
from fastapi.testclient import TestClient

from app import main as m
from app._common import reg

ADMIN = {"X-Admin-Key": "test-admin"}
SARA = {"X-Auth-Request-Email": "sara.dfm@exempelby.se"}
KIM = "kim.dfm@exempelby.se"

client = TestClient(m.app)


async def _fake_provision(project_id):
    return {"project_id": project_id, "project_key": f"pk_{project_id}"}


def _deploy(pid, owner_headers, monkeypatch, title=None):
    monkeypatch.setattr(m.hd, "provision", _fake_provision)
    r = client.post(f"/apps/{pid}", json={"title": title or pid}, headers={**ADMIN, **owner_headers})
    assert r.status_code == 200, r.text


def _dela_och_godkann(pid, mail, agare=SARA):
    r = client.post(f"/app/{pid}/share", json={"email": mail}, headers=agare)
    assert r.status_code == 200, r.text
    sid = r.json()["share"]["id"]
    assert client.post(f"/shares/{sid}/approve", headers=ADMIN).status_code == 200
    return sid


def test_radering_tar_med_sig_delningarna(monkeypatch):
    _deploy("dfm-gammal", SARA, monkeypatch, "NIS 2 (gammal)")
    _dela_och_godkann("dfm-gammal", KIM)
    assert reg.list_shares("dfm-gammal")

    assert client.delete("/apps/dfm-gammal", headers=ADMIN).json()["deleted"] is True
    assert reg.list_shares("dfm-gammal") == [], "delningen låg kvar efter raderingen"
    assert not any(s["project_id"] == "dfm-gammal" for s in reg.foraldralosa_delningar())


def test_ny_app_far_tidigare_mottagare_foreslagna_men_ingen_atkomst(monkeypatch):
    agare = {"X-Auth-Request-Email": "agare.v.dfm@exempelby.se"}
    _deploy("dfm-v1", agare, monkeypatch, "NIS 2 v1")
    _dela_och_godkann("dfm-v1", KIM, agare)
    client.delete("/apps/dfm-v1", headers=ADMIN)
    _deploy("dfm-v2", agare, monkeypatch, "NIS 2 v2")

    r = client.get("/app/dfm-v2/share/forslag", headers=agare)
    assert r.status_code == 200, r.text
    forslag = r.json()["forslag"]
    assert [f["email"] for f in forslag] == [KIM]
    assert forslag[0]["app"] == "NIS 2 v1"
    # Förslaget är bara ett förslag: Kim kommer INTE in i den nya appen.
    assert not reg.has_access("dfm-v2", KIM)


def test_forslaget_tiger_om_den_som_redan_har_en_delning(monkeypatch):
    _deploy("dfm-a", SARA, monkeypatch)
    _deploy("dfm-b", SARA, monkeypatch)
    _dela_och_godkann("dfm-a", KIM)
    client.post("/app/dfm-b/share", json={"email": KIM}, headers=SARA)   # väntar
    assert client.get("/app/dfm-b/share/forslag", headers=SARA).json()["forslag"] == []


def test_bara_agaren_far_se_forslagen(monkeypatch):
    _deploy("dfm-privat", SARA, monkeypatch)
    r = client.get("/app/dfm-privat/share/forslag",
                   headers={"X-Auth-Request-Email": "nagon.annan@exempelby.se"})
    assert r.status_code == 403


def test_admin_kon_marker_aterdelning_men_godkanner_inte(monkeypatch):
    _deploy("dfm-k1", SARA, monkeypatch, "Gammal")
    _dela_och_godkann("dfm-k1", KIM)
    client.delete("/apps/dfm-k1", headers=ADMIN)
    _deploy("dfm-k2", SARA, monkeypatch, "Ny")
    sid = client.post("/app/dfm-k2/share", json={"email": KIM}, headers=SARA).json()["share"]["id"]
    ny = client.post("/app/dfm-k2/share", json={"email": "okand.dfm@exempelby.se"},
                     headers=SARA).json()["share"]["id"]

    rader = {s["id"]: s for s in client.get("/shares", headers=ADMIN).json()["shares"]}
    assert rader[sid]["status"] == "pending", "återdelningen godkändes automatiskt"
    assert rader[sid]["tidigare_godkand"] is True
    assert rader[sid]["app_title"] == "Ny"
    assert rader[ny]["tidigare_godkand"] is False


def test_mina_appar_visar_antal_delningar(monkeypatch):
    _deploy("dfm-kort", SARA, monkeypatch)
    _dela_och_godkann("dfm-kort", KIM)
    client.post("/app/dfm-kort/share", json={"email": "vantar.dfm@exempelby.se"}, headers=SARA)
    appar = client.get("/apps?mine=1", headers={**ADMIN, **SARA}).json()["apps"]
    kort = next(a for a in appar if a["project_id"] == "dfm-kort")
    assert kort["delningar"] == {"aktiva": 1, "vantar": 1}


def test_engangsstadning_av_foraldralosa(monkeypatch):
    _deploy("dfm-spoke", SARA, monkeypatch)
    _dela_och_godkann("dfm-spoke", "spoke.dfm@exempelby.se")
    # Så såg det ut före rättelsen: appen borta ur registret, delningen kvar.
    con = reg._conn()
    with con:
        con.execute("DELETE FROM apps WHERE project_id='dfm-spoke'")
    con.close()
    assert any(s["project_id"] == "dfm-spoke" for s in reg.foraldralosa_delningar())

    assert reg.stada_foraldralosa_delningar() >= 1
    assert not any(s["project_id"] == "dfm-spoke" for s in reg.foraldralosa_delningar())
    # Mottagaren finns kvar som förslag för den som begärde delningen.
    _deploy("dfm-efter", SARA, monkeypatch)
    assert "spoke.dfm@exempelby.se" in [f["email"] for f in reg.tidigare_mottagare(
        "sara.dfm@exempelby.se", "dfm-efter")]
