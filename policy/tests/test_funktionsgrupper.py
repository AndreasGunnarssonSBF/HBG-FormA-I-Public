"""Funktionsgrupperna — grunden för alla, övriga verktyg per grupp (beslut 2026-11-02).

Testerna vaktar det som faktiskt kan gå sönder:
  1. att grunden aldrig kan stängas ute av en tom eller trasig fil,
  2. att ett verktyg är stängt BÅDE i menyn och på adressen och i endpointen bakom sidan —
     en dold länk är ingen åtkomstkontroll,
  3. att medlemmar, admins och en öppnad grupp kommer in,
  4. att Lyssna inte kan öppnas för alla och att dess gamla lista fortfarande gäller,
  5. att bara admins kan läsa och ändra grupperna (listan är namngivna personer).
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from app import _common, funktioner, funktionsgrupper, lyssnagrupp
from app.config import settings
from app.main import app

client = TestClient(app)

UTANFOR = "pilot@exempelby.se"
MEDLEM = "medlem@exempelby.se"
ADMIN = "chef@exempelby.se"
H_UTANFOR = {"X-Auth-Request-Email": UTANFOR}
H_MEDLEM = {"X-Auth-Request-Email": MEDLEM}
H_ADMIN = {"X-Auth-Request-Email": ADMIN}

GRUND = ["bygg", "kom-igang", "chatt", "mina-appar", "hjalp", "bakom-kulisserna"]
GRUPPVERKTYG = ["intranat", "sharepoint", "bevakning", "bild", "transkribering", "transkript", "moten"]
# Grupper utan egen menypost (2026-11-22): serverfunktioner styr byggprompten och ./fn i app-sandbox.
GRUPP_UTAN_MENY = ["serverfunktioner"]


# Samma namn som conftest-fixturen, så att den här filen får stängda grupper.
@pytest.fixture(autouse=True)
def _funktionsgrupper_oppna(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "funktionsgrupper_path", str(tmp_path / "_funktionsgrupper.json"))
    monkeypatch.setattr(settings, "funktioner_path", str(tmp_path / "_funktioner.json"))
    monkeypatch.setattr(lyssnagrupp, "_seed", set)
    monkeypatch.setattr(lyssnagrupp, "_load", list)
    ar_admin = lambda e: (e or "").strip().lower() == ADMIN  # noqa: E731
    monkeypatch.setattr(funktionsgrupper.admins, "is_admin", ar_admin)
    monkeypatch.setattr(lyssnagrupp.admins, "is_admin", ar_admin)
    monkeypatch.setattr(_common, "is_admin", ar_admin)
    from app.routers import admin as admin_rutt
    monkeypatch.setattr(admin_rutt, "is_admin", ar_admin)
    return tmp_path / "_funktionsgrupper.json"


def _flaggor(headers) -> dict[str, bool]:
    svar = client.get("/funktioner", headers=headers)
    assert svar.status_code == 200
    return {f["id"]: f["pa"] for f in svar.json()["funktioner"]}


# --- Grunden ------------------------------------------------------------------

def test_katalogen_stammer_med_besluten():
    """Varje grupp pekar på en känd funktion, och en funktion ligger bara i en grupp.
    Chatt och Bakom kulisserna får aldrig hamna i en grupp — det är beslutets kärna."""
    i_grupp = [fid for g in funktionsgrupper.GRUPPER for fid in g["funktioner"]]
    assert sorted(i_grupp) == sorted(GRUPPVERKTYG + GRUPP_UTAN_MENY)
    assert not set(GRUND) & set(i_grupp)
    assert set(i_grupp) <= funktioner._KANDA


def test_utan_fil_ser_man_bara_grunden():
    flaggor = _flaggor(H_UTANFOR)
    for fid in GRUND:
        assert flaggor[fid] is True, f"{fid} ska alla inloggade se"
    for fid in GRUPPVERKTYG:
        assert flaggor[fid] is False, f"{fid} ska vara dolt utanför gruppen"


def test_trasig_fil_stanger_grupperna_men_aldrig_grunden(_funktionsgrupper_oppna):
    _funktionsgrupper_oppna.write_text("{inte json", encoding="utf-8")
    flaggor = _flaggor(H_UTANFOR)
    assert flaggor["chatt"] is True and flaggor["bygg"] is True
    assert flaggor["bild"] is False


def test_skrapvarde_oppnar_inte_gruppen(_funktionsgrupper_oppna):
    """Bara ett uttryckligt true öppnar — en sträng eller en lista får inte göra det."""
    _funktionsgrupper_oppna.write_text('{"bild": {"oppen": "ja", "medlemmar": "nej"}}', encoding="utf-8")
    assert funktionsgrupper.har_tillgang("bild", UTANFOR) is False


def test_chatt_och_bakom_kulisserna_ar_oppna():
    assert client.get("/chatt", headers=H_UTANFOR).status_code == 200
    assert client.get("/bakom-kulisserna", headers=H_UTANFOR).status_code == 200


# --- Grinden: sidan och endpointen bakom ---------------------------------------

@pytest.mark.parametrize("vag", ["/intranet", "/sharepoint", "/bild", "/transkribering",
                                 "/transkript", "/moten", "/bevakning"])
def test_sidan_ar_stangd_utanfor_gruppen(vag):
    svar = client.get(vag, headers=H_UTANFOR)
    assert svar.status_code == 403
    assert "lägga till dig" in svar.text.replace("l&auml;gga", "lägga")


@pytest.mark.parametrize("vag,kropp", [
    ("/intranet/fraga", {"fraga": "x"}),
    ("/intranet/fraga/stream", {"fraga": "x"}),
    ("/sharepoint/fraga", {"fraga": "x"}),
    ("/sharepoint/fraga/stream", {"fraga": "x"}),
    ("/images", {"prompt": "en katt"}),
    ("/transkript/summarize", {"text": "x"}),
])
def test_endpointen_bakom_sidan_ar_stangd(vag, kropp):
    """Det här är grinden som håller: sidan går att gå förbi, endpointen inte."""
    assert client.post(vag, json=kropp, headers=H_UTANFOR).status_code == 403


def test_uppladdningen_ar_stangd():
    files = {"file": ("anteckning.txt", io.BytesIO(b"hej"), "text/plain")}
    assert client.post("/transcribe", files=files, headers=H_UTANFOR).status_code == 403


def test_utan_identitet_ar_verktygen_stangda():
    assert funktionsgrupper.har_tillgang("bild", None) is False
    assert client.post("/images", json={"prompt": "en katt"}).status_code == 403


def test_bevakningens_api_ar_stangt():
    assert client.get("/bevakning/api/start", headers=H_UTANFOR).status_code == 403


def test_chatten_far_inte_bevakningens_verktyg_utanfor_gruppen():
    from app import chatt
    val = {"klass": "öppen"}
    assert chatt.verktyg_galler("hur går bevakningen", val, UTANFOR) is False
    funktionsgrupper.lagg_till("omvarld", MEDLEM)
    assert chatt.verktyg_galler("hur går bevakningen", val, MEDLEM) is True


def test_avstangd_funktion_ser_avstangd_ut_for_alla():
    """Flaggan först: 404 och inte 403 — även för en admin."""
    funktioner.satt("bild", False)
    assert client.get("/bild", headers=H_ADMIN).status_code == 404
    assert client.post("/images", json={"prompt": "en katt"}, headers=H_UTANFOR).status_code == 404


# --- Vem som kommer in --------------------------------------------------------

def test_medlem_kommer_in_i_sin_grupp_men_inte_i_andra():
    assert funktionsgrupper.lagg_till("kallor", MEDLEM, added_by=ADMIN)["ok"] is True
    flaggor = _flaggor(H_MEDLEM)
    assert flaggor["intranat"] is True and flaggor["sharepoint"] is True
    assert flaggor["bild"] is False
    assert client.get("/intranet", headers=H_MEDLEM).status_code == 200
    assert client.get("/bild", headers=H_MEDLEM).status_code == 403


def test_ena_gruppen_oppnar_bada_transkriberingslagena():
    funktionsgrupper.lagg_till("transkribering", MEDLEM)
    assert client.get("/transkribering", headers=H_MEDLEM).status_code == 200
    assert client.get("/transkript", headers=H_MEDLEM).status_code == 200
    files = {"file": ("anteckning.txt", io.BytesIO(b"hej"), "text/plain")}
    assert client.post("/transcribe", files=files, headers=H_MEDLEM).status_code == 200


def test_epost_jamfors_utan_hansyn_till_versaler():
    funktionsgrupper.lagg_till("bild", "Medlem@Exempelby.se")
    assert funktionsgrupper.har_tillgang("bild", " medlem@exempelby.se ") is True


def test_admin_ser_allt():
    flaggor = _flaggor(H_ADMIN)
    for fid in GRUPPVERKTYG:
        assert flaggor[fid] is True


def test_oppen_grupp_slapper_in_alla_och_gar_att_stanga_igen():
    funktionsgrupper.lagg_till("transkribering", MEDLEM)
    assert funktionsgrupper.satt_oppen("transkribering", True)["ok"] is True
    assert client.get("/transkribering", headers=H_UTANFOR).status_code == 200
    assert funktionsgrupper.satt_oppen("transkribering", False)["ok"] is True
    assert client.get("/transkribering", headers=H_UTANFOR).status_code == 403
    # Att öppna och stänga får inte kosta medlemslistan.
    assert client.get("/transkribering", headers=H_MEDLEM).status_code == 200


def test_borttagen_medlem_tappar_tillgangen():
    funktionsgrupper.lagg_till("bild", MEDLEM)
    assert funktionsgrupper.ta_bort("bild", MEDLEM)["ok"] is True
    assert funktionsgrupper.har_tillgang("bild", MEDLEM) is False
    assert funktionsgrupper.ta_bort("bild", MEDLEM)["ok"] is False


def test_dubbletter_och_ogiltiga_adresser_avvisas():
    assert funktionsgrupper.lagg_till("bild", "inte-en-adress")["ok"] is False
    assert funktionsgrupper.lagg_till("bild", MEDLEM)["ok"] is True
    assert funktionsgrupper.lagg_till("bild", MEDLEM.upper())["ok"] is False
    assert funktionsgrupper.lagg_till("finns-inte", MEDLEM)["ok"] is False


# --- Lyssna -------------------------------------------------------------------

def test_lyssna_kan_inte_oppnas_for_alla():
    assert funktionsgrupper.satt_oppen("lyssna", True)["ok"] is False
    assert funktionsgrupper.har_tillgang("moten", UTANFOR) is False


def test_lyssnas_gamla_lista_galler(monkeypatch):
    """Ingen som redan står i Lyssna-gruppen ska tappa sin behörighet."""
    monkeypatch.setattr(lyssnagrupp, "_load", lambda: [{"email": MEDLEM}])
    assert funktionsgrupper.har_tillgang("moten", MEDLEM) is True
    rad = next(g for g in funktionsgrupper.alla_grupper() if g["id"] == "lyssna")
    assert [m["email"] for m in rad["medlemmar"]] == [MEDLEM]


def test_lyssna_medlem_far_motesanteckningar_utan_transkriberingsgruppen(monkeypatch):
    """Boten och mötessidan går samma väg som Transkript. Utan undantaget hade en
    Lyssna-medlem fått transkriptet men inga anteckningar."""
    from app import transkript

    async def _falsk(text, user):
        return "Beslut: något."
    monkeypatch.setattr(transkript, "summarize", _falsk)
    monkeypatch.setattr(lyssnagrupp, "_load", lambda: [{"email": MEDLEM}])
    svar = client.post("/transkript/summarize", json={"text": "Vi beslutade."}, headers=H_MEDLEM)
    assert svar.status_code == 200


# --- Admin-ytan ----------------------------------------------------------------

def test_bara_admins_ser_och_andrar_grupperna():
    assert client.get("/admin/grupper", headers=H_UTANFOR).status_code == 403
    assert client.get("/admin/grupper/data", headers=H_UTANFOR).status_code == 403
    assert client.post("/admin/grupper/bild/medlemmar", json={"email": UTANFOR},
                       headers=H_UTANFOR).status_code == 403
    assert client.delete(f"/admin/grupper/bild/medlemmar/{MEDLEM}", headers=H_UTANFOR).status_code == 403
    assert client.post("/admin/grupper/bild/oppen", json={"oppen": True},
                       headers=H_UTANFOR).status_code == 403
    assert funktionsgrupper.har_tillgang("bild", UTANFOR) is False


def test_admin_hanterar_en_grupp_hela_vagen():
    assert client.get("/admin/grupper", headers=H_ADMIN).status_code == 200
    svar = client.post("/admin/grupper/bild/medlemmar", json={"email": MEDLEM}, headers=H_ADMIN).json()
    assert svar["ok"] is True
    rad = next(g for g in client.get("/admin/grupper/data", headers=H_ADMIN).json()["grupper"]
               if g["id"] == "bild")
    assert rad["medlemmar"][0]["email"] == MEDLEM and rad["medlemmar"][0]["added_by"] == ADMIN
    assert client.get("/bild", headers=H_MEDLEM).status_code == 200
    client.delete(f"/admin/grupper/bild/medlemmar/{MEDLEM}", headers=H_ADMIN)
    assert client.get("/bild", headers=H_MEDLEM).status_code == 403


# --- Menyerna -----------------------------------------------------------------

def _policymeny(headers) -> str:
    html = client.get("/welcome", headers=headers).text
    return html.split('class="fnav"', 1)[1].split("</div></div>", 1)[0]


def test_policymenyn_visar_bara_grunden_utanfor_grupperna():
    nav = _policymeny(H_UTANFOR)
    for namn in ("Bygg", "Hjälp", "Bakom kulisserna"):
        assert namn in nav
    # Chatt togs bort ur menyn 2026-11-06: den nås från promptrutan på startsidan.
    # Sidan finns kvar för alla (test_chatt_och_bakom_kulisserna_ar_oppna).
    assert ">Chatt<" not in nav
    for namn in ("Fråga intranätet", "Fråga SharePoint", "Omvärldsbevakning", "Bildskapare", "Transkribering"):
        assert namn not in nav, f"{namn} syns i policy-menyn utanför gruppen"


def test_policymenyn_visar_verktyget_for_medlem():
    funktionsgrupper.lagg_till("bild", MEDLEM)
    nav = _policymeny(H_MEDLEM)
    assert "Bildskapare" in nav and "Fråga intranätet" not in nav


def test_bannern_visar_gruppverktyg_forst_pa_uttryckligt_ja():
    """Header.tsx: "saknat id = på" får inte gälla gruppverktygen, annars står de kvar för
    alla så fort /funktioner dröjer eller inte går att nå."""
    import os
    import re
    rot = os.path.join(os.path.dirname(__file__), "..", "..", "forma-ui", "src", "components")
    with open(os.path.join(rot, "Header.tsx"), encoding="utf-8") as f:
        kallkod = f.read()
    rad = re.search(r"const DEFAULT_AV = new Set\(\[(.*?)\]\)", kallkod, re.S)
    assert rad, "hittade inte DEFAULT_AV i Header.tsx"
    idn = set(re.findall(r"'([^']+)'", rad.group(1)))
    saknas = set(GRUPPVERKTYG) - idn
    assert not saknas, f"gruppverktyg som visas innan svaret kommit: {saknas}"


# --- Serverfunktioner (2026-11-22) ----------------------------------------------

def test_serverfunktioner_ar_av_tills_flaggan_slas_pa_och_galler_bara_gruppen():
    """Av som standard, även för admins. Påslagen: bara gruppens medlemmar (och admins)."""
    assert _flaggor(H_ADMIN)["serverfunktioner"] is False
    assert _flaggor(H_MEDLEM)["serverfunktioner"] is False
    funktioner.satt("serverfunktioner", True)
    assert _flaggor(H_ADMIN)["serverfunktioner"] is True
    assert _flaggor(H_MEDLEM)["serverfunktioner"] is False
    funktionsgrupper.lagg_till("serverfunktioner", MEDLEM)
    assert _flaggor(H_MEDLEM)["serverfunktioner"] is True
    assert _flaggor(H_UTANFOR)["serverfunktioner"] is False
    funktioner.satt("serverfunktioner", False)
    assert _flaggor(H_MEDLEM)["serverfunktioner"] is False
