"""Tester för auto-klassningsflödet (F-11) — Kravspec 3.2.1."""
from app import classification as c


def test_detect_signals_personal_and_collection():
    s = c.detect_signals("En app för att samla in namn och personnummer")
    assert "namn" in s["personal"] and "personnummer" in s["personal"]
    assert s["collection"]  # "samla in"
    assert not s["sensitive"]


def test_sensitive_escalates_and_flags():
    r = c.auto_classify("Registrera patienters diagnos och hälsa")
    assert r.klass == c.DataClass.SENSITIVE
    assert r.needs_review and not r.needs_confirmation


def test_personal_escalates_and_flags():
    r = c.auto_classify("Ett formulär där medborgare fyller i namn och adress")
    assert r.klass == c.DataClass.PERSONAL
    assert r.needs_review


def test_plain_info_no_review():
    r = c.auto_classify("En informationssida om bibliotekets öppettider")
    assert r.needs_review is False
    assert r.needs_confirmation is False
    assert r.klass in (c.DataClass.INTERNAL, c.DataClass.OPEN)


def test_collection_without_signals_asks_confirmation():
    r = c.auto_classify("Ett formulär för att samla in synpunkter")
    assert r.needs_confirmation is True
    assert r.needs_review is True
    assert r.confirmation_question


def test_template_class_respected_when_no_signals():
    r = c.auto_classify("En enkel sida", template_class="öppen")
    assert r.klass == c.DataClass.OPEN
    assert r.needs_review is False


def test_personal_signal_beats_open_template():
    # Även om mallen är öppen ska personuppgifts-signal eskalera (fail-safe uppåt).
    r = c.auto_classify("Samla in namn och personnummer", template_class="öppen")
    assert r.klass == c.DataClass.PERSONAL
    assert r.needs_review
