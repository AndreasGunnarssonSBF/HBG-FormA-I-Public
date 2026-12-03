"""Notis-endpointen: n8n får mejla via plattformen — men bara n8n, och bara organisationen.

Bakgrund (2026-09-10): n8n hade noll credentials, och alternativet var att lägga in en
andra SMTP-uppsättning där. En endpoint är bättre — men en endpoint som skickar mejl är
en spam-relay om den inte gatas. Testerna nedan låser de tre låsen, och framför allt att
de INTE går att komma runt.
"""
from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import mail
from app.routers import notify


# Den formaterade versionen fångas separat: de gamla testerna jämför `skickade` med
# exakta tupler, och att bygga om dem alla för ett frivilligt fält vore att göra
# testerna svårare att läsa för en detalj de inte handlar om.
fangad_html: list[str | None] = []


@pytest.fixture()
def skickade(monkeypatch) -> list[tuple]:
    """Fångar utgående post i stället för att skicka den."""
    fangade: list[tuple] = []
    fangad_html.clear()

    def falsk_skicka(till, amne, text, kontrollera_doman=True, html=None):
        fangade.append((till, amne, text))
        fangad_html.append(html)
        return True, f"skickat till {till}"

    monkeypatch.setattr(notify.mail, "skicka", falsk_skicka)
    return fangade


@pytest.fixture()
def klient(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(notify.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(notify, "TOKEN", "hemlig")
    monkeypatch.setattr(notify, "TAK_PER_TIMME", 20)
    notify._skickade.clear()
    app = FastAPI()
    app.include_router(notify.router)
    return TestClient(app)


HDR = {"X-Notify-Token": "hemlig"}
BREV = {"till": "alva@exempelby.se", "amne": "Nya events",
        "text": "3 nya träffar", "kalla": "omvarldsbevakning"}


# ---- Låsen -----------------------------------------------------------------

def test_ratt_nyckel_skickar(klient, skickade):
    r = klient.post("/notify/mejl", json=BREV, headers=HDR)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert skickade == [("alva@exempelby.se", "Nya events", "3 nya träffar")]


def test_html_ar_frivilligt_och_skickas_vidare(klient, skickade):
    """Flöden som vill ha formaterad post får det — text måste ändå följa med."""
    brev = dict(BREV, html="<h1>Nya events</h1>")
    assert klient.post("/notify/mejl", json=brev, headers=HDR).status_code == 200
    assert fangad_html == ["<h1>Nya events</h1>"]
    assert skickade[0][2] == "3 nya träffar", "textversionen får aldrig falla bort"


def test_utan_html_blir_det_som_forr(klient, skickade):
    """Ett flöde som inte känner till fältet ska inte märka att det finns."""
    assert klient.post("/notify/mejl", json=BREV, headers=HDR).status_code == 200
    assert fangad_html == [None]


def test_html_utan_text_nekas(klient, skickade):
    """`text` är obligatorisk — annars kan ett flöde råka skicka HTML-only post,
    som skräppostfilter och skärmläsare hanterar sämre."""
    brev = {k: v for k, v in BREV.items() if k != "text"}
    brev["html"] = "<p>hej</p>"
    assert klient.post("/notify/mejl", json=brev, headers=HDR).status_code == 422
    assert skickade == []


@pytest.mark.parametrize("headers", [{}, {"X-Notify-Token": "fel"}])
def test_fel_eller_ingen_nyckel_skickar_inget(klient, skickade, headers):
    assert klient.post("/notify/mejl", json=BREV, headers=headers).status_code == 401
    assert skickade == [], "ett nekat anrop får aldrig ha hunnit skicka"


def test_utan_token_i_miljon_ar_endpointen_avstangd(klient, skickade, monkeypatch):
    """Fail-closed: en tom NOTIFY_TOKEN får inte bli 'alla nycklar duger'."""
    monkeypatch.setattr(notify, "TOKEN", "")
    assert klient.post("/notify/mejl", json=BREV, headers={"X-Notify-Token": ""}).status_code == 503
    assert skickade == []


@pytest.mark.parametrize("adress", [
    "nagon@gmail.com",
    "angripare@exempelby.se.example.com",   # domänen bara som prefix
    "inte-en-adress",
    "",
])
def test_bara_stadens_mottagare(klient, skickade, adress):
    r = klient.post("/notify/mejl", json={**BREV, "till": adress}, headers=HDR)
    assert r.status_code == 422, adress
    assert skickade == []


def test_underdoman_till_staden_gar_igenom(klient, skickade):
    r = klient.post("/notify/mejl", json={**BREV, "till": "n@intra.exempelby.se"},
                    headers=HDR)
    assert r.status_code == 200 and len(skickade) == 1


def test_taket_bromsar_en_skenande_loop(klient, skickade, monkeypatch):
    monkeypatch.setattr(notify, "TAK_PER_TIMME", 3)
    for _ in range(3):
        assert klient.post("/notify/mejl", json=BREV, headers=HDR).status_code == 200
    r = klient.post("/notify/mejl", json=BREV, headers=HDR)
    assert r.status_code == 429
    assert len(skickade) == 3, "det fjärde mejlet ska aldrig ha lämnat huset"


def test_misslyckad_sandning_ger_502_och_raknas_inte(klient, monkeypatch):
    monkeypatch.setattr(notify.mail, "skicka",
                        lambda *a, **k: (False, "kunde inte skicka: TimeoutError"))
    assert klient.post("/notify/mejl", json=BREV, headers=HDR).status_code == 502
    assert notify._skickade == [], "en misslyckad sändning ska inte äta av taket"


# ---- Journalen -------------------------------------------------------------

def test_journalen_sparar_utfall_men_aldrig_innehallet(klient, skickade, tmp_path):
    klient.post("/notify/mejl", json=BREV, headers=HDR)
    rader = json.loads((tmp_path / "_notis_logg.json").read_text(encoding="utf-8"))
    assert rader[0]["ok"] is True and rader[0]["kalla"] == "omvarldsbevakning"
    ratext = json.dumps(rader, ensure_ascii=False)
    assert "3 nya träffar" not in ratext and "Nya events" not in ratext


def test_loggen_kraver_nyckel(klient, skickade):
    klient.post("/notify/mejl", json=BREV, headers=HDR)
    assert klient.get("/notify/logg").status_code == 401
    r = klient.get("/notify/logg", headers=HDR)
    assert r.status_code == 200 and len(r.json()["poster"]) == 1


def test_trasig_journal_falller_inte_sandningen(klient, skickade, tmp_path):
    (tmp_path / "_notis_logg.json").write_text("{inte json", encoding="utf-8")
    assert klient.post("/notify/mejl", json=BREV, headers=HDR).status_code == 200


# ---- mail.py ---------------------------------------------------------------

def test_html_blir_alternativ_inte_ersattning(monkeypatch):
    """Brevet ska bli multipart/alternative med BÅDE text och HTML.

    Poängen: en klient som inte visar HTML (eller en skärmläsare) ska få den
    oformaterade texten — inte ett tomt mejl."""
    skickat = {}

    class FalskSMTP:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, *a, **kw):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            skickat["msg"] = msg

    monkeypatch.setenv("FIXER_SMTP_HOST", "smtp.test")
    monkeypatch.setenv("FIXER_SMTP_USER", "avsandare@test")
    monkeypatch.setattr(mail.smtplib, "SMTP", FalskSMTP)

    ok, _ = mail.skicka("alva@exempelby.se", "Ämne", "ren text",
                        html="<p>formaterat</p>")
    assert ok
    msg = skickat["msg"]
    assert msg.get_content_type() == "multipart/alternative"
    delar = {d.get_content_type(): d.get_content() for d in msg.iter_parts()}
    assert "ren text" in delar["text/plain"]
    assert "<p>formaterat</p>" in delar["text/html"]


def test_utan_html_ar_brevet_fortfarande_ren_text(monkeypatch):
    """Ingen regression för de flöden som inte skickar html (integritetsvakten m.fl.)."""
    skickat = {}

    class FalskSMTP:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, *a, **kw):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            skickat["msg"] = msg

    monkeypatch.setenv("FIXER_SMTP_HOST", "smtp.test")
    monkeypatch.setattr(mail.smtplib, "SMTP", FalskSMTP)
    ok, _ = mail.skicka("alva@exempelby.se", "Ämne", "ren text")
    assert ok and skickat["msg"].get_content_type() == "text/plain"


def test_integritetsvakten_slocknar_inte_av_domanlistan(monkeypatch):
    """Vaktens mottagare står i vår egen .env. Domänlistan finns för adresser som
    kommer in över nätet — den får inte kunna tysta ett larm."""
    monkeypatch.setenv("FIXER_SMTP_HOST", "")
    ok, notis = mail.skicka("nagon@annan.se", "ämne", "text", kontrollera_doman=False)
    assert not ok and "FIXER_SMTP_HOST" in notis, "stoppades av konfig, inte av domänen"
    ok, notis = mail.skicka("nagon@annan.se", "ämne", "text")
    assert not ok
