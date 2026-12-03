"""Tester för samtyckes-lagringen (F-25)."""
from app import consent
from app.config import settings


def test_record_and_check(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "consent_path", str(tmp_path / "c.json"))
    assert consent.has_consented("Anna@Exempelby.se") is False
    rec = consent.record("Anna@Exempelby.se")
    assert rec["user"] == "anna@exempelby.se" and rec["version"] == consent.CONSENT_VERSION
    assert consent.has_consented("anna@exempelby.se") is True
    # idempotent — inget dubblettregistrering:
    consent.record("anna@exempelby.se")
    assert len(consent.list_consents()) == 1


def test_empty_user_not_consented(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "consent_path", str(tmp_path / "c.json"))
    assert consent.has_consented("") is False
    assert consent.has_consented(None) is False


def test_new_version_requires_new_consent(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "consent_path", str(tmp_path / "c.json"))
    consent.record("u@x.se", version="1.0")
    assert consent.has_consented("u@x.se", version="1.0") is True
    assert consent.has_consented("u@x.se", version="2.0") is False
