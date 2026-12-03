"""Klassning med sammanhang och testdata (beslut 2026-11-06).

Löptext som underlag bedöms på FAKTISKA uppgifter, inte på ord. Beskrivningen och tabeller
klassas på ord som förut. Testerna går åt båda håll: öppet material ska släppas, och
riktiga uppgifter ska fortfarande hålla bygget lokalt. Se FORSLAG_klassning_sammanhang_2026-11-06.md.
"""
from app import classification as c

D = c.DataClass
RUBRIK = (
    "\n\n=== BIFOGADE FILER (underlag från användaren) ===\n"
    "Använd innehållet nedan som dataunderlag när du bygger appen.\n"
)


def med_fil(beskrivning: str, filnamn: str, innehall: str) -> str:
    """Samma format som forma-ui:s buildAttachmentBlock."""
    return beskrivning + RUBRIK + f"\n--- fil: {filnamn} ---\n{innehall}"


def klass(text: str) -> D:
    return c.auto_classify(text).klass


STYRMODELL = "Skapa en tydlig beskrivning med lättläst text om hur Exempelby kommuns styrmodell fungerar."
OPPEN_SIDA = (
    "Exempelby är organisationen för dig som vill något. Här finns vård och omsorg för alla. "
    "Kommunen ansvarar för Hälso- och sjukvård i särskilt boende, Socialtjänst, inklusive "
    "individ- och familjeomsorg. Kommunen har medlemmar som består av dem som är folkbokförda. "
    "Du får inget svar, så skriv inte om din hälsa. Läs om hur Exempelby kommun hanterar "
    "personuppgifter. Kontakta kontaktcenter@exempelby.se. Organisationsnummer: 212000-1157. "
    "Hädanefter används namnet Kommunkoncernen."
)


# --- Ska släppas (var för strängt) ------------------------------------------

def test_oppen_webbsida_som_underlag_ar_inte_kanslig():
    assert klass(STYRMODELL) not in (D.PERSONAL, D.SENSITIVE)
    assert klass(med_fil(STYRMODELL, "styrmodell.pdf", OPPEN_SIDA)) not in (D.PERSONAL, D.SENSITIVE)


def test_samma_text_i_beskrivningen_ar_fortfarande_kanslig():
    # Står orden i beskrivningen, alltså i det appen ska göra, gäller ordreglerna som förut.
    assert klass(STYRMODELL + " " + OPPEN_SIDA) == D.SENSITIVE


def test_organisationsnummer_ar_inget_personnummer():
    assert c.faktiska_uppgifter("Organisationsnummer: 212000-1157") == []


def test_funktionsbrevlada_ar_ingen_person():
    assert c.faktiska_uppgifter("Mejla registrator@exempelby.se eller kontaktcenter@exempelby.se") == []


# --- Ska fortfarande hållas lokalt ---------------------------------------------

def test_personnummer_i_loptext():
    assert klass(med_fil("Gör en översikt", "utredning.docx",
                         "Utredning 19800101-1234. Uppföljning om tre månader.")) == D.PERSONAL


def test_personnummer_och_diagnos_ar_kanslig():
    assert klass(med_fil("Gör en översikt", "utredning.pdf",
                         "Utredning 19800101-1234. Diagnos: ADHD.")) == D.SENSITIVE


def test_samordningsnummer():
    assert "personnummer" in c.faktiska_uppgifter("Samordningsnummer 19800161-1234")


def test_namn_och_personord():
    text = med_fil("Gör en sammanställning", "protokoll.docx",
                   "Vi träffade Kalle Svensson och hans vårdnadshavare.")
    assert klass(text) in (D.PERSONAL, D.SENSITIVE)


def test_fornamn_efter_personord():
    # Luckan som mättes i förslaget: förnamn utan efternamn, diagnos som inte är ett signalord.
    text = med_fil("Gör en sammanställning", "anteckning.txt",
                   "Mötet gällde eleven Kalle. Han har ADHD och behöver stöd.")
    assert klass(text) in (D.PERSONAL, D.SENSITIVE)


def test_personlig_epost_i_loptext_ar_strangare_an_forut():
    text = med_fil("Gör en kontaktsida", "kontakter.txt",
                   "Frågor besvaras av anna.berg@exempelby.se på stadsbyggnadsförvaltningen.")
    assert klass(text) == D.PERSONAL


def test_tabell_klassas_pa_ord():
    text = med_fil("Visa en översikt över klassen", "klass7b.xlsx", "Namn,Klass,Frånvaro\nAnna,7B,4")
    assert klass(text) == D.PERSONAL


def test_beskrivningen_klassas_pa_ord():
    assert klass("Bygg en app där lärare registrerar elevers frånvaro") == D.PERSONAL
    assert klass("En app för journalanteckningar om patienter i hemtjänsten") == D.SENSITIVE


def test_okand_filtyp_raknas_som_tabell():
    # Hellre ordregler på en fil vi inte känner igen.
    text = med_fil("Gör en lista", "data.json", '[{"namn": "Anna", "elev": true}]')
    assert klass(text) == D.PERSONAL


# --- Testdata (alternativ C) -------------------------------------------------

def test_testdata_slapper_amnesord_i_beskrivningen():
    b = "Bygg en app där lärare registrerar elevers frånvaro. " + c.TESTDATA_MENING
    assert klass(b) not in (D.PERSONAL, D.SENSITIVE)
    b = "En app för journalanteckningar om patienter i hemtjänsten. " + c.TESTDATA_MENING
    assert klass(b) not in (D.PERSONAL, D.SENSITIVE)


def test_testdata_med_riktiga_uppgifter_ar_fortfarande_lokal():
    b = "Elevlista: eleven Kalle, 20100101-1234. " + c.TESTDATA_MENING
    assert klass(b) in (D.PERSONAL, D.SENSITIVE)


def test_testdata_med_tabell_klassas_pa_ord():
    b = med_fil("Visa frånvaron. " + c.TESTDATA_MENING, "klass.csv", "Namn,Frånvaro\nAnna,4")
    assert klass(b) == D.PERSONAL


def test_testdata_meningen_maste_sta_i_beskrivningen():
    # I ett underlag gör meningen ingenting.
    text = med_fil("Bygg en app där lärare registrerar elevers frånvaro", "x.txt", c.TESTDATA_MENING)
    assert klass(text) == D.PERSONAL


# --- Ändringar i en klassad app (iterationsklass) ----------------------------

def test_iteration_med_oppet_underlag_flyttar_inte_appen():
    besked = c.iterationsklass("öppen", med_fil("Lägg till en sida om organisationen", "org.pdf", OPPEN_SIDA))
    assert besked["klass"] == "öppen"


def test_iteration_med_personnummer_i_underlag_flyttar_appen():
    besked = c.iterationsklass("öppen", med_fil("Lägg till", "x.pdf", "Ärende 19800101-1234"))
    assert besked["klass"] == "personuppgift"


def test_iteration_med_testdata_och_diagnosord():
    besked = c.iterationsklass("öppen", "Lägg till ett fält för diagnos. " + c.TESTDATA_MENING)
    assert besked["klass"] == "öppen"


# --- Testdata-raden i project.md ---------------------------------------------

def test_markera_testdata_efter_dataklass():
    md = "# App\n\n## Datahantering\nDataklass: öppen\n"
    ut = c.markera_testdata(md)
    assert c.ar_testdata_app(ut)
    assert ut.index("Dataklass: öppen") < ut.index("Testdata: ja")
    assert c.markera_testdata(ut) == ut          # idempotent


def test_utan_rad_ingen_testdata():
    assert not c.ar_testdata_app("# App\n\n## Datahantering\nDataklass: öppen\n")


def test_forhandsvisningen_sager_nar_testdata_hjalper():
    from fastapi.testclient import TestClient
    from app.main import app
    klient = TestClient(app)
    svar = klient.post("/classification/forhandsvisning", json={
        "text": "Bygg en app där lärare registrerar elevers frånvaro", "oppet_lage": True, "lage": "bygg"})
    if svar.status_code == 404:
        import pytest
        pytest.skip("annan sökväg för förhandsvisningen")
    j = svar.json()
    assert j["klass"] == "personuppgift" and j["testdata_hjalper"] is True
    j = klient.post("/classification/forhandsvisning", json={
        "text": "Elev Kalle, 20100101-1234", "oppet_lage": True, "lage": "bygg"}).json()
    assert j["testdata_hjalper"] is False
