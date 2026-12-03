"""Signalord ska inte träffa inuti ord som betyder något annat (2026-11-11).

En pilotanvändare laddade upp en designfil och fick den flaggad på "sekundärfärg", som innehåller
"kund". Beslutet är att köra så mycket som möjligt i den öppna delen. Testerna vaktar båda
riktningarna: vanliga ord släpps fram, riktiga personord fäller som förut.
"""
from __future__ import annotations

import pytest

from app import classification as c


def _signaler(text: str) -> list[str]:
    s = c.detect_signals(text)
    return s["personal"] + s["sensitive"]


@pytest.mark.parametrize("text", [
    "Designen använder en primärfärg och en sekundärfärg.",
    "Animationen tar två sekunder och 300 millisekunder.",
    "Besökaren kunde se statistiken, och vi kunde filtrera.",
    "En kartläggning av organisationens lekplatser.",
    "Schemaläggning av städrundor och stenläggning av torget.",
    "Vardagsnära tips för en vanlig vardag längs boulevarden.",
    "Ett skuggsystem med elevation och en tjänsteleverantör.",
    "Appen ska fungera på mobiltelefon och visa filnamn och kolumnnamn.",
    "Stenbrott, kabelbrott och radbrott i rapporten.",
    "Naturvård, byggnadsvård och fiskevård i kommunen.",
    "En journalist skriver om EU:s medlemsstater.",
    "Information till medborgare om tvärfackliga team.",
    "Kundresa, kundnytta och kundupplevelse.",
    "Jordbrukare och lantbrukare i regionen.",
])
def test_vanliga_ord_ger_inga_signaler(text):
    assert _signaler(text) == []


@pytest.mark.parametrize("text,ord_", [
    ("Ett kundregister med kundnummer", "kund"),
    ("Lista över våra kunder", "kund"),
    ("Kunden ska kunna logga in", "kund"),
    ("Register över privatkund och företagskund", "kund"),
    ("Uppgifter om sexuell läggning", "läggning"),
    ("Formulär med förnamn och efternamn", "namn"),
    ("Spara telefonnummer", "telefon"),
    ("Register över hemvård och vårdcentral", "vård"),
    ("Elever i årskurs nio", "elev"),
    ("Anmälan om brott och inbrott", "brott"),
    ("En patientjournal", "journal"),
    ("Medlemsregister", "medlem"),
    ("Svenska medborgare med dubbelt pass", "medborgare"),
    ("Stöd till missbrukare och brukare", "brukare"),
])
def test_riktiga_ord_faller_som_forut(text, ord_):
    assert ord_ in _signaler(text)


def _med_fil(namn: str, innehall: str) -> str:
    return (f"Bygg en rapport\n\n=== BIFOGADE FILER (underlag från användaren) ===\n"
            f"Använd innehållet.\n\n--- fil: {namn} ---\n{innehall}")


@pytest.mark.parametrize("namn", ["design.css", "tema.scss", "App.tsx", "stil.md"])
def test_designfil_bedoms_pa_faktiska_uppgifter(namn):
    text = _med_fil(namn, "/* Färger för kunder och elever */ .a { color: red; }")
    assert c.auto_classify(text, "öppen").klass == c.DataClass.OPEN


def test_kod_med_riktiga_uppgifter_faller_anda():
    text = _med_fil("data.js", "const a = { pnr: '19850615-1236', mejl: 'kalle.karlsson@exempel.se' };")
    assert c.auto_classify(text, "öppen").klass == c.DataClass.PERSONAL


def test_orter_och_bolag_ar_inga_personnamn():
    """En pilotanvändare 2026-11-11: "Så styrs Exempelby" blev känslig på "Familjen Exempelby"."""
    text = ("Familjen Exempelby har 366 000 invånare. Exempelbys Hamn AB, Greater Copenhagen "
            "och Exempelby Arena och Scen AB. Klippan, Perstorp och Svalöv. Medarbetare Exempelby kommun.")
    assert c.faktiska_uppgifter(text) == []
    assert c.auto_classify(_med_fil("sa-styrs.pdf", text + " Vård och omsorg."), "öppen").klass == c.DataClass.OPEN


@pytest.mark.parametrize("text", [
    "Elevhälsa Alla elever har rätt till skolhälsovård.",
    "Kontakta dataskyddsombud@exempelby.se, ros@exempelby.se eller gymnasieantagningen@exempelby.se.",
    "Personalen Per tittar på det. Fråga deltagare Dag om schemat.",
])
def test_rubriker_och_funktionsbrevlador_ar_inga_personer(text):
    assert c.faktiska_uppgifter(text) == []


@pytest.mark.parametrize("text", [
    "Skicka till anna.svensson@exempelby.se",
    "Mejla kalle1985@gmail.com",
    "Per Olsson är förälder till eleven.",
])
def test_personliga_adresser_och_namn_med_efternamn_fangas(text):
    assert c.faktiska_uppgifter(text) != []


@pytest.mark.parametrize("text", [
    "Anna Svensson är vårdnadshavare till eleven.",
    "Eleven Kalle har svårt med läsningen.",
    "Brukaren som heter Ove behöver hjälp.",
    "Invånaren Per-Olof Nilsson har klagat.",
])
def test_riktiga_namn_fangas_fortfarande(text):
    assert c.faktiska_uppgifter(text) == ["namn på en person"]


@pytest.mark.parametrize("namn", ["lista.xlsx", "lista.csv", "export.json"])
def test_tabeller_bedoms_pa_ord_som_forut(namn):
    text = _med_fil(namn, "Namn;Elev\nAnna;ja")
    assert c.auto_classify(text, "öppen").klass == c.DataClass.PERSONAL
