"""R-1 (kodgenomgången 2026-11-21): påminnelser kräver en inloggad medarbetare med åtkomst,
också i en PUBLIK app.

Grinden släpper publika appar utan inloggning. Routerna kollade bara att appen fanns, så
vem som helst på internet kunde läsa påminnelserna (mottagarnas e-post), stänga av dem och
lägga nya som mejlar organisationens adresser. Medarbetare har SSO-cookien och ska inte märka något.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import _common, paminnelser, policy_client
from app._common import reg
from app.main import app

client = TestClient(app)
PID = "test-paminnelser-publik"
AGARE = "agare@exempelby.se"
KOLLEGA = "kollega@exempelby.se"
KAKA = {"agare": AGARE, "kollega": KOLLEGA, "extern": "nagon@gmail.com"}
PAMINNELSE = {"till": "handlaggare@exempelby.se", "amne": "Dags att följa upp",
              "text": "Område 7 ska följas upp.", "nar": "2030-01-01"}


def _kaka(vem: str) -> dict:
    return {"cookie": f"_forma_oauth2={vem}"}


@pytest.fixture(autouse=True)
def _publik_app(tmp_path, monkeypatch):
    monkeypatch.setattr(paminnelser.settings, "apps_dir", str(tmp_path), raising=False)
    reg.upsert(PID, "Uppföljning", "nyckel", owner_email=AGARE)
    monkeypatch.setattr(reg, "atkomstniva", lambda pid, nu=None: "publik")

    async def sso(cookie):
        for namn, mail in KAKA.items():
            if cookie and f"_forma_oauth2={namn}" in cookie:
                return mail
        return ""
    monkeypatch.setattr(_common, "_email_ur_sso_session", sso)

    async def nej(e):
        return False
    monkeypatch.setattr(policy_client, "is_admin", nej)


def test_anonym_far_inte_lagga_lista_eller_stanga_av():
    rad = paminnelser.lagg(PID, "a@exempelby.se", "Ämne", "", "2030-01-01", "en gång", AGARE)
    assert client.post(f"/app/{PID}/paminnelser", json=PAMINNELSE).status_code == 401
    lista = client.get(f"/app/{PID}/paminnelser")
    assert lista.status_code == 401
    assert "a@exempelby.se" not in lista.text
    assert client.delete(f"/app/{PID}/paminnelser/{rad['id']}").status_code == 401
    assert paminnelser.lista(PID)[0]["aktiv"] is True


def test_konto_utanfor_staden_far_inte():
    assert client.post(f"/app/{PID}/paminnelser", json=PAMINNELSE,
                       headers=_kaka("extern")).status_code == 403


def test_medarbetare_marker_ingen_skillnad():
    """En publik app är öppen för alla med stadskonto — som förut, men nu inloggat."""
    r = client.post(f"/app/{PID}/paminnelser", json=PAMINNELSE, headers=_kaka("kollega"))
    assert r.status_code == 200, r.text
    rad = r.json()["paminnelse"]
    assert rad["skapad_av"] == KOLLEGA
    lista = client.get(f"/app/{PID}/paminnelser", headers=_kaka("agare")).json()["paminnelser"]
    assert [p["id"] for p in lista] == [rad["id"]]
    assert client.delete(f"/app/{PID}/paminnelser/{rad['id']}", headers=_kaka("agare")).status_code == 200
    assert paminnelser.lista(PID) == []


def test_okand_app_ger_404_fore_inloggning():
    assert client.get("/app/finns-inte-alls/paminnelser").status_code == 404
