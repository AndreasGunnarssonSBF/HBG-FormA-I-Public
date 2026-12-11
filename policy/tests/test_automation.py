"""Flödes-detektorn: erbjud n8n INNAN någon skriver en kravspec vi inte kan bygga.

Bakgrund (2026-09-10): en användare skrev en genomtänkt spec för en app som skulle
bevaka event, hämta externt och mejla honom. Först EFTER att han tryckt Bygg fick han
veta att halva specen inte gick. Slutsatsen blir "verktyget är svagt" — inte "uppgiften
hörde hemma i n8n".

Testerna nedan låser det som avgör om en sådan notis hjälper eller stör: den ska tiga
om vanliga appar, tala om flöden, och aldrig blockera något.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import automation
from app.routers import automation as automation_router


@pytest.fixture()
def klient(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(automation.settings, "projects_dir", str(tmp_path), raising=False)
    app = FastAPI()
    app.include_router(automation_router.router)
    return TestClient(app)


# ---- Detektorn -------------------------------------------------------------

def test_beställarens_egen_prompt_upptacks():
    """Den text som utlöste hela funktionen. Går den inte igenom är resten teater."""
    text = ("Jag vill bygga en app som omvärldsbevakar events. Appen ska själva scanna "
            "marknaden efter online events och fysiska events. Appen ska rapportera "
            "tillbaka över email när den hittat något.")
    res = automation.upptack(text)
    assert res["flode"] is True
    assert len(res["kategorier"]) >= 2
    assert res["varfor"], "en notis utan skäl är bara ett nej"


@pytest.mark.parametrize("text", [
    "Bygg en app som varje dag hämtar från RSS och mejlar mig en sammanfattning.",
    "Ett verktyg som kontinuerligt bevakar marknaden och skickar e-post vid träff.",
    "Appen ska varje morgon hämta från vårt externa API och rapportera tillbaka.",
])
def test_tydliga_floden_upptacks(text):
    assert automation.upptack(text)["flode"] is True


@pytest.mark.parametrize("text", [
    "Appen ska schemalägga en körning varje morgon och rapportera tillbaka.",
    "Ett register där systemet påminner ansvarig handläggare varje kvartal.",
    "En app som mejlar mig en påminnelse varje månad när det är dags för uppföljning.",
])
def test_schema_plus_avisering_ar_INGET_flode_langre(text):
    """2026-09-23: appen kan lägga egna påminnelser (./paminnelser) och plattformen
    skickar dem. Att ändå erbjuda n8n vore att be användaren lära sig plattformens
    arkitektur för att lösa sitt jobb — beställarens invändning, ordagrant: 'våra
    användare ska inte kunna n8n eller att en app ska delas i 3 delar.'"""
    assert automation.upptack(text)["flode"] is False


def test_hamta_utifran_ar_fortfarande_ett_flode():
    """Gränsen som står kvar: appen når inte internet. Den fick inte suddas ut."""
    res = automation.upptack(
        "Varje vecka: hämta nya utlysningar från Vinnovas RSS och mejla mig.")
    assert res["flode"] is True
    assert any("internetåtkomst" in r for r in res["varfor"])


def test_varfor_papekar_inte_langre_att_appen_saknar_epost():
    """Stod det kvar sa rutan att appen inte kan något den faktiskt kan."""
    res = automation.upptack(
        "Hämta varje vecka från externt api och skicka e-post till mig.")
    assert not any("kan inte skicka e-post" in r for r in res["varfor"])


@pytest.mark.parametrize("text", [
    "En checklista för egenkontroll av lekplatser med bilder.",
    "Ett formulär för att anmäla fel i gatubelysningen.",
    "En sida som visar öppettider för organisationens simhallar.",
    "En app med en kontaktknapp som öppnar e-post till förvaltningen.",
    "Ett verktyg som automatiskt räknar ut moms.",
])
def test_vanliga_appar_ger_INGEN_notis(text):
    """Den viktigaste riktningen. En notis som dyker upp på varannan prompt lär folk
    att klicka bort den, och då är den borta även när den behövs."""
    assert automation.upptack(text)["flode"] is False


def test_veckodagar_raknas_som_schema():
    """Den första riktiga beställningen i kön — som detektorn teg om (2026-09-17).

    Folk skriver den dag de menar ("varje fredag"), inte "varje vecka". Utan
    veckodagarna träffade bara `avisera`, tvåkategorikravet föll, och prompten gick
    vidare till ett appbygge som aldrig hade kunnat hämta protokollen eller mejla."""
    text = ("Varje fredag: hämta nya beslut från kommunfullmäktiges protokoll och mejla "
            "mig en sammanfattning av de som rör stadsbyggnad.")
    res = automation.upptack(text)
    assert res["flode"] is True
    assert "schema" in res["kategorier"]


@pytest.mark.parametrize("text", [
    "På måndagar ska den hämta från rss och mejla mig.",
    "En gång i veckan: sök på nätet och skicka en rapport.",
    "Varannan vecka hämtar den från ett externt api och larmar mig vid ändring.",
    "Vid månadsskiftet: hämta från externa källor och skicka mejl till chefen.",
    "Varje kvartal ska den hämta från webben och rapportera tillbaka.",
])
def test_fler_periodord_upptacks(text):
    assert automation.upptack(text)["flode"] is True


@pytest.mark.parametrize("text", [
    "En app för att boka mötesrum på fredagar.",
    "Visa vilka veckodagar återvinningscentralen har öppet.",
    "Ett schema för sommarens fredagsaktiviteter på fritidsgården.",
])
def test_veckodag_ensam_racker_fortfarande_inte(text):
    """Priset för veckodagarna är brus i schema-kategorin. Tvåkategorikravet är det
    som gör priset betalbart — en dag i en helt vanlig app får aldrig utlösa notisen."""
    assert automation.upptack(text)["flode"] is False


@pytest.mark.parametrize("namn", ["Andersson", "Larsson", "Persson", "Karlsson"])
def test_efternamn_ar_inte_rss(namn):
    """'rss' som delsträng bor i Ande-RSS-on, La-RSS-on, Pe-RSS-on, Ka-RLSS-on …

    Upptäckt 2026-09-17 när detektorn kördes mot de 92 byggda apparnas titlar: en app
    vars titel bara innehöll ett personnamn räknades som "hämtar från externa källor".
    Förkortningar måste matcha som eget ord."""
    res = automation.upptack(f"En app som visar kontaktuppgifter till {namn}.")
    assert "hamta" not in res["kategorier"]


def test_rss_traffar_fortfarande_som_eget_ord():
    res = automation.upptack("Läs in ett RSS-flöde varje dag och mejla mig nyheterna.")
    assert "rss" in res["kategorier"].get("hamta", [])
    assert res["flode"] is True


@pytest.mark.parametrize("text", [
    "Bygg en app som hämtar nya statsbidrag från Statsbidragsportalen en gång i veckan",
    "hämta nya utlysningar från Statsbidragsportalen automatiskt varje vecka",
    "bevaka Statsbidragsportalen och påminn mig om sista ansökningsdag",
    "En app som håller koll på statsbidrag vi kan söka, uppdateras varje vecka",
])
def test_ord_mellan_verbet_och_fran_missas_inte(text):
    """Rapporterat 2026-09-18: 'hämta* från' krävde att `från` kom direkt efter verbet.
    Ingen skriver så — man skriver *vad* man hämtar först. Detektorn teg, användaren
    fick bygg-modellens nej-lista i stället och trodde att n8n-kopplingen var trasig."""
    assert automation.upptack(text)["flode"] is True


def test_ett_ensamt_ord_racker_inte():
    """'skicka e-post' kan vara en mailto-länk; 'automatiskt' säger folk om det mesta.
    Kravet på två kategorier är det som skiljer en notis från brus."""
    assert automation.upptack("Appen ska kunna skicka e-post till handläggaren.")["flode"] is False
    assert automation.upptack("Hämtar från en extern källa.")["flode"] is False


def test_tom_text_ar_inget_flode():
    assert automation.upptack("")["flode"] is False
    assert automation.upptack(None)["flode"] is False


# ---- Beställningen ---------------------------------------------------------

def test_kolla_kraver_ingen_behorighet(klient):
    """Anropas medan användaren skriver — den får inte kosta ett inloggningssteg."""
    r = klient.post("/automation/kolla", json={"text": "varje dag hämta från rss och mejla mig"})
    assert r.status_code == 200
    assert r.json()["flode"] is True


def test_begaran_sparas_och_syns_for_admin(klient, monkeypatch):
    monkeypatch.setattr(automation_router, "is_admin", lambda e: e == "chef@exempelby.se")
    r = klient.post("/automation/begar",
                    json={"prompt": "bevaka events varje dag och mejla mig"},
                    headers={"X-Auth-Request-Email": "user@exempelby.se"})
    assert r.status_code == 200
    bid = r.json()["begaran"]["id"]
    assert r.json()["begaran"]["status"] == "ny"

    r = klient.get("/automation/begaranden",
                   headers={"X-Auth-Request-Email": "chef@exempelby.se"})
    assert r.status_code == 200
    assert [b["id"] for b in r.json()["begaranden"]] == [bid]


def test_bara_admin_ser_koen(klient, monkeypatch):
    monkeypatch.setattr(automation_router, "is_admin", lambda e: e == "chef@exempelby.se")
    r = klient.get("/automation/begaranden",
                   headers={"X-Auth-Request-Email": "user@exempelby.se"})
    assert r.status_code == 403


def test_tom_prompt_avvisas(klient):
    r = klient.post("/automation/begar", json={"prompt": "   "},
                    headers={"X-Auth-Request-Email": "user@exempelby.se"})
    assert r.status_code == 422


def test_status_gar_att_flytta(klient, monkeypatch):
    monkeypatch.setattr(automation_router, "is_admin", lambda e: True)
    bid = klient.post("/automation/begar", json={"prompt": "varje dag hämta rss och mejla"},
                      headers={"X-Auth-Request-Email": "u@exempelby.se"}).json()["begaran"]["id"]
    r = klient.post(f"/automation/begaranden/{bid}/status", json={"ny_status": "klar"},
                    headers={"X-Auth-Request-Email": "chef@exempelby.se"})
    assert r.status_code == 200 and r.json()["begaran"]["status"] == "klar"
    r = klient.post("/automation/begaranden/finns-inte/status", json={"ny_status": "klar"},
                    headers={"X-Auth-Request-Email": "chef@exempelby.se"})
    assert r.status_code == 404


def test_cf_headern_ger_inte_admin(klient, monkeypatch):
    """Cf-Access-headern kan bara komma från klienten (Access är bortkopplat sedan
    2026-09-04). Den får varken öppna admin-grinden eller bli beställare (2026-12-11)."""
    monkeypatch.setattr(automation_router, "is_admin", lambda e: e == "chef@exempelby.se")
    cf = {"Cf-Access-Authenticated-User-Email": "chef@exempelby.se"}
    assert klient.get("/automation/begaranden", headers=cf).status_code == 403
    assert klient.get("/automation/n8n-nyckel", headers=cf).status_code == 403
    assert klient.post("/automation/bygg", json={"prompt": "x"}, headers=cf).status_code == 403
    r = klient.post("/automation/begar", json={"prompt": "varje dag hämta rss och mejla"},
                    headers={"X-Auth-Request-Email": "user@exempelby.se", **cf})
    assert r.status_code == 200
    rad = next(b for b in automation.begaranden() if b["id"] == r.json()["begaran"]["id"])
    assert "chef@exempelby.se" not in str(rad) and "user@exempelby.se" in str(rad)


def test_trasig_lagringsfil_ger_tom_lista_inte_krasch(klient, tmp_path):
    with open(automation._sokvag(), "w", encoding="utf-8") as fh:
        fh.write("{inte json")
    assert automation.begaranden() == []


# ---- NIS 2-texten som fick rutan att dyka upp (2026-10-14) ---------------------

NIS2_TEXT = (
    "Nivå 1-2 (Grundläggande förmåga)\n\nRutiner för incidenthantering finns delvis "
    "definierade, men tillämpningen är inte konsekvent och uppföljningen sker oregelbundet.\n\n"
    "Nivå 3-4 (Etablerad förmåga)\n\nIncidenthantering är en integrerad del av organisationens "
    "säkerhetsarbete. Incidenter identifieras och hanteras systematiskt, sårbarheter bevakas "
    "och prioriteras efter risk, roller och ansvar är tydliga och verksamheten har förmåga "
    "att snabbt återställa."
)


def test_inklistrad_mognadstext_ar_inget_flode():
    r = automation.upptack(NIS2_TEXT)
    assert r["flode"] is False, r["kategorier"]


def test_oregelbundet_ar_inte_regelbundet():
    assert automation._matchar("regelbundet", "uppföljningen sker oregelbundet") is False
    assert automation._matchar("regelbundet", "följ regelbundet upp") is True


def test_passiv_bevakas_ar_beskrivning_aktiv_bevaka_ar_bestallning():
    assert automation._matchar("bevaka*", "sårbarheter bevakas och prioriteras") is False
    assert automation._matchar("bevaka*", "bevaka statsbidragsportalen") is True
    assert automation._matchar("bevaka*", "den bevakar nya beslut") is True


def test_monster_borjar_vid_ordgrans_men_slutet_ar_oppet():
    assert automation._matchar("schemalag", "schemalagd körning") is True
    assert automation._matchar("omvärldsbevak", "omvärldsbevakningen") is True
    assert automation._matchar("hämta~från", "hämtar nya statsbidrag från portalen") is True
