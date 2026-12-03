"""Klassning av en ÄNDRING i en redan klassad app (2026-09-25).

Bakgrund, uppmätt i drift: en app som ÄR en presentation om dataskydd ("DPIA-assistent",
"dataskyddskonsekvensbedömning") klassades om till personuppgift vid varje liten ändring,
eftersom signalorden står i appens egen text. Nedgraderingen till den lokala modellen
gjorde att appens 304 000 tecken inte rymdes — modellen såg inte appen och skrev om den.

Regeln som testas: **att skriva om personuppgifter är inte att hantera dem.** Appens egen
klass väger tyngre än ämnesord i ändringen — men bara tills ändringen innehåller något
som ser ut som faktiska uppgifter.
"""
from __future__ import annotations

import pytest

from app import classification


def test_amnesord_flyttar_inte_en_oppen_app():
    """Marias fall, ordagrant."""
    res = classification.iterationsklass(
        "öppen",
        "Lägg till ett kort: DPIA-assistent. Nytta: stöttar arbetet med "
        "dataskyddskonsekvensbedömningar och personuppgifter i verksamheten.")
    assert res["klass"] == "öppen"
    assert res["harda"] == []


def test_personnummer_i_andringen_drar_ned():
    """Där risken faktiskt finns: uppgifter som klistras in NU."""
    res = classification.iterationsklass("öppen", "Lägg in Anna 19850101-1234 i listan.")
    assert res["klass"] == "personuppgift"
    assert "personnummer" in res["harda"]


def test_epostadress_i_andringen_drar_ned():
    res = classification.iterationsklass("öppen", "Skicka till anna.berg@exempelby.se")
    assert res["klass"] == "personuppgift"


def test_kansliga_uppgifter_drar_ned_aven_som_ord():
    """GDPR art. 9: felet åt fel håll är för dyrt — ord räcker."""
    res = classification.iterationsklass("öppen", "Visa patientens diagnos i kortet.")
    assert res["klass"] == "känslig"


@pytest.mark.parametrize("app_klass", ["personuppgift", "känslig"])
def test_appens_klass_ar_ett_golv(app_klass):
    """En app som hanterar personuppgifter får aldrig lyftas av en oskyldig ändring."""
    res = classification.iterationsklass(app_klass, "gör knappen blå")
    assert res["klass"] == app_klass


def test_langt_siffertal_ar_inte_ett_personnummer():
    """Ordgränsen i mönstret: ordernummer och tidsstämplar ska inte fälla en app."""
    res = classification.iterationsklass("öppen", "Visa ordernummer 12345678901234 i tabellen.")
    assert res["klass"] == "öppen"


def test_app_utan_klass_klassas_som_ett_forstabygge():
    """Gamla appar saknar dataklass i project.md — då får texten avgöra, som förut."""
    res = classification.iterationsklass(None, "Lägg in personnummer och namn på eleverna.")
    assert res["klass"] in ("personuppgift", "känslig")
