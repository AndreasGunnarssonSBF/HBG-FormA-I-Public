"""Behovsprocessen (2026-10-08): byggd men AV som standard.

Vaktar tre saker: att funktionen verkligen landar avstängd (och inte drar med sig något
annat), att processens regler håller — chefen och bara chefen förankrar, valideringen
kräver hela checklistan, stegen kommer i ordning — och att inga mejl går iväg medan
funktionen är av.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import admins, behovsprocess as bp, funktioner
from app.config import settings
from app.main import app

client = TestClient(app)

BESTALLARE = "bestallare.test@exempelby.se"
CHEF = "chef.test@exempelby.se"
AGARE = "agare.test@exempelby.se"
ADMIN = "admin.test@exempelby.se"
UTOMSTAENDE = "annan.test@exempelby.se"

FORMULAR = {
    "verksamhet": "Stadsbyggnad", "titel": "Skolskjutskarta", "behov": "Planera hållplatser.",
    "typ": "visualisering", "malgrupp": "Handläggare", "dataklass": "öppen",
    "chef": CHEF, "systemagare": AGARE,
}


@pytest.fixture(autouse=True)
def _isolera(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "behovsprocess_path", str(tmp_path / "_behovsprocess.json"))
    monkeypatch.setattr(settings, "funktioner_path", str(tmp_path / "_funktioner.json"))
    monkeypatch.setattr(admins, "is_admin", lambda e: (e or "").lower() == ADMIN)


@pytest.fixture()
def pa(monkeypatch):
    """Funktionen påslagen + en mejlfånge i stället för SMTP."""
    funktioner.satt(bp.FID, True)
    skickat: list[tuple[str, str]] = []
    from app import mail
    monkeypatch.setattr(mail, "skicka", lambda till, amne, text, **kw: (skickat.append((till, amne)) or (True, "ok")))
    return skickat


def H(e):
    return {"X-Auth-Request-Email": e}


# ---- avstängd som standard --------------------------------------------------

def test_landar_avstangd_men_inget_annat_rubbas():
    assert funktioner.ar_pa(bp.FID) is False
    lage = funktioner.lage()
    assert lage[bp.FID] is False
    assert all(v for k, v in lage.items() if k not in funktioner._DEFAULT_AV), \
        "default-av får inte smitta andra funktioner"
    assert next(f for f in funktioner.alla() if f["id"] == bp.FID)["pa"] is False


def test_admin_kan_sla_pa_och_av():
    assert funktioner.satt(bp.FID, True)["ok"] and funktioner.ar_pa(bp.FID) is True
    funktioner.satt(bp.FID, False)
    assert funktioner.ar_pa(bp.FID) is False


def test_avstangd_finns_inte_for_vanliga_anvandare():
    assert client.get("/behov", headers=H(BESTALLARE)).status_code == 404
    assert client.get("/behov/api/arenden", headers=H(BESTALLARE)).status_code == 404
    assert client.post("/behov/api/arenden", json=FORMULAR, headers=H(BESTALLARE)).status_code == 404


def test_avstangd_admin_far_forhandsvisa():
    r = client.get("/behov", headers=H(ADMIN))
    assert r.status_code == 200 and "Förhandsvisning för administratörer" in r.text
    assert client.get("/behov/api/arenden", headers=H(ADMIN)).json()["pa"] is False


def test_avstangd_inga_mejl_bara_logg(monkeypatch):
    from app import mail
    monkeypatch.setattr(mail, "skicka", lambda *a, **k: pytest.fail("mejl skickades fast funktionen är av"))
    a = bp.skapa(ADMIN, {**FORMULAR})
    assert any("ej skickat" in h["handelse"] for h in a["historik"])


# ---- processens regler (påslagen) -------------------------------------------

def test_hela_flodet(pa):
    r = client.post("/behov/api/arenden", json=FORMULAR, headers=H(BESTALLARE))
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["status"] == "vantar_chef" and a["mina_roller"] == ["bestallare"]
    assert pa[-1][0] == CHEF                                     # chefen fick mejl
    aid = a["id"]

    r = client.post(f"/behov/api/arenden/{aid}/forankra", json={"ja": True, "tid_avsatt": "4 h/vecka"},
                    headers=H(CHEF))
    assert r.json()["status"] == "forankrat" and pa[-1][0] == BESTALLARE

    r = client.post(f"/behov/api/arenden/{aid}/app", json={"app_id": "app-420f8f32"}, headers=H(BESTALLARE))
    assert r.json()["status"] == "byggs"

    alla = {k: True for k in bp.VALIDERING}
    r = client.post(f"/behov/api/arenden/{aid}/validera", json={"checklista": alla}, headers=H(AGARE))
    assert r.json()["status"] == "validerat"

    r = client.post(f"/behov/api/arenden/{aid}/aterrapport", json={"resultat": "Kartan används."},
                    headers=H(BESTALLARE))
    assert r.json()["status"] == "levererat" and pa[-1] == (CHEF, pa[-1][1])
    assert "levererat" in pa[-1][1]


def test_bara_chefen_forankrar_inte_ens_admin(pa):
    aid = bp.skapa(BESTALLARE, {**FORMULAR})["id"]
    for vem in (BESTALLARE, ADMIN, AGARE):
        r = client.post(f"/behov/api/arenden/{aid}/forankra", json={"ja": True, "tid_avsatt": "x"},
                        headers=H(vem))
        assert r.status_code == 403, vem


def test_man_kan_inte_vara_sin_egen_chef(pa):
    with pytest.raises(bp.ProcessFel):
        bp.skapa(CHEF, {**FORMULAR})


def test_systemagare_och_chef_maste_vara_stadens_adresser(pa):
    with pytest.raises(bp.ProcessFel):
        bp.skapa(BESTALLARE, {**FORMULAR, "chef": "chef@gmail.com"})
    with pytest.raises(bp.ProcessFel):
        bp.skapa(BESTALLARE, {**FORMULAR, "systemagare": ""})


def test_avslag_kraver_kommentar_och_ja_kraver_tid(pa):
    aid = bp.skapa(BESTALLARE, {**FORMULAR})["id"]
    with pytest.raises(bp.ProcessFel):
        bp.forankra(aid, CHEF, ja=False, kommentar="")
    with pytest.raises(bp.ProcessFel):
        bp.forankra(aid, CHEF, ja=True, tid_avsatt="")
    assert bp.forankra(aid, CHEF, ja=False, kommentar="Inte nu.")["status"] == "avslaget"


def test_validering_kraver_hela_checklistan(pa):
    aid = bp.skapa(BESTALLARE, {**FORMULAR})["id"]
    bp.forankra(aid, CHEF, ja=True, tid_avsatt="2 dagar")
    bp.koppla_app(aid, BESTALLARE, "app-1")
    nastan = {k: True for k in bp.VALIDERING}
    nastan["ai_innehall_granskat"] = False
    with pytest.raises(bp.ProcessFel) as e:
        bp.validera(aid, BESTALLARE, nastan)
    assert "AI-genererat" in str(e.value)


def test_stegen_kommer_i_ordning(pa):
    aid = bp.skapa(BESTALLARE, {**FORMULAR})["id"]
    r = client.post(f"/behov/api/arenden/{aid}/app", json={"app_id": "app-1"}, headers=H(BESTALLARE))
    assert r.status_code == 409                                  # inte förankrat än
    r = client.post(f"/behov/api/arenden/{aid}/aterrapport", json={"resultat": "x"}, headers=H(BESTALLARE))
    assert r.status_code == 409


def test_utomstaende_ser_inte_arendet(pa):
    aid = bp.skapa(BESTALLARE, {**FORMULAR})["id"]
    assert client.get(f"/behov/api/arenden/{aid}", headers=H(UTOMSTAENDE)).status_code == 404
    assert client.get("/behov/api/arenden", headers=H(UTOMSTAENDE)).json()["arenden"] == []
    assert [a["id"] for a in client.get("/behov/api/arenden", headers=H(CHEF)).json()["arenden"]] == [aid]


# ---- menyerna ---------------------------------------------------------------

def _nav(html: str) -> str:
    return html.split('class="fnav"', 1)[1].split("</div></div>", 1)[0]


def test_policymenyn_visar_inte_lanken_medan_den_ar_av():
    nav = _nav(client.get("/welcome", headers=H(ADMIN)).text)
    assert "Behov och förankring" not in nav                    # inte ens för admin
    assert "Hjälp" in nav


def test_policymenyn_visar_lanken_nar_den_slagits_pa():
    funktioner.satt(bp.FID, True)
    nav = _nav(client.get("/welcome", headers=H(BESTALLARE)).text)
    assert 'href="/behov"' in nav


def test_forma_ui_menyn_doljer_default_av_utan_uttryckligt_ja():
    """Header.tsx tolkar 'saknat id = på'. För behovsprocessen måste det vara tvärtom,
    annars syns länken i bannern om /funktioner inte hunnit svara."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2] / "forma-ui/src/components/Header.tsx").read_text(encoding="utf-8")
    assert "DEFAULT_AV = new Set(['behovsprocess'" in src
    assert "fid: 'behovsprocess'" in src
    # serverfunktioner (2026-11-22) är av som standard men har ingen menypost i bannern.
    utan_meny = {"serverfunktioner"}
    assert set(funktioner._DEFAULT_AV) - utan_meny == {"behovsprocess"}, \
        "ny default-av-funktion? lägg in den i Header.tsx DEFAULT_AV"
    assert not any(f"fid: '{fid}'" in src for fid in utan_meny), "fick den en menypost? lägg in den i DEFAULT_AV"
