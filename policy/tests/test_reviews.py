"""Tester för granskningslagringen (F-11 admin-flagga)."""
import pytest

from app import reviews
from app.config import settings


def test_review_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "reviews_path", str(tmp_path / "r.json"))
    rec = reviews.create_review("proj-1", "personuppgift", "klassning", "skäl",
                                {"personal": ["namn"]})
    assert rec["status"] == "pending"
    assert reviews.counts()["pending"] == 1

    listed = reviews.list_reviews("pending")
    assert len(listed) == 1 and listed[0]["id"] == rec["id"]

    done = reviews.decide_review(rec["id"], "approved", "ser ok ut", "Alva")
    assert done["status"] == "approved"
    assert done["decision_by"] == "Alva"
    assert done["comment"] == "ser ok ut"

    assert reviews.counts() == {"pending": 0, "approved": 1, "rejected": 0, "total": 1}
    assert reviews.get_review(rec["id"])["status"] == "approved"
    assert reviews.list_reviews("pending") == []


def test_reject_with_comment(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "reviews_path", str(tmp_path / "r.json"))
    rec = reviews.create_review("proj-2", "öppen", "bekräftelse", "skäl")
    done = reviews.decide_review(rec["id"], "rejected", "bör vara intern", "plattformsteamet")
    assert done["status"] == "rejected" and done["comment"] == "bör vara intern"


def test_invalid_decision_raises():
    with pytest.raises(ValueError):
        reviews.decide_review("x", "maybe")
