"""Filer för stora för AI:n (2026-10-21): importerad app = en index.html på 678 kB.
Modellen såg aldrig koden och bad henne klistra in en fil som inte fanns."""
from app import generate


def test_stor_kallfil_flaggas_men_inte_datafiler(monkeypatch):
    filer = [("index.html", "x" * 678_000), ("public/arenden.json", "[" + "1," * 300_000 + "1]"),
             ("src/main.js", "kod")]
    monkeypatch.setattr(generate.nulage, "las_kallkod", lambda app_id: filer)
    assert generate.for_stora_filer("app-x") == [("index.html", 678_000)]


def test_trasig_lasning_falls_inte(monkeypatch):
    def boom(app_id):
        raise OSError("borta")
    monkeypatch.setattr(generate.nulage, "las_kallkod", boom)
    assert generate.for_stora_filer("app-x") == []


def test_prompten_hanvisar_inte_till_kor_pa_server_och_ber_inte_om_kod():
    for lane in (False, True):
        p = generate._system_prompt(lane)
        assert "Klart! Klicka på knappen Kör på server" not in p
        assert "Be ALDRIG användaren klistra in kod" in p
        assert "Publicera ändringar" in p
