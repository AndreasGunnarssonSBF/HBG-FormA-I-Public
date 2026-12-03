"""Fynd #6: per-användar-rate-limit på byggda appars AI-anrop."""
from app import ratelimit


def setup_function():
    ratelimit.reset()


def test_allows_up_to_limit_then_blocks():
    # Fast klocka (now) → deterministiskt: 3 tillåtna, 4:e nekad.
    for i in range(3):
        assert ratelimit.check("ai", "anna@exempelby.se", 3, now=1000.0) is True, i
    assert ratelimit.check("ai", "anna@exempelby.se", 3, now=1000.0) is False


def test_window_slides():
    for _ in range(3):
        assert ratelimit.check("ai", "b@exempelby.se", 3, now=1000.0) is True
    assert ratelimit.check("ai", "b@exempelby.se", 3, now=1000.0) is False
    # 61 s senare → fönstret har rullat → tillåts igen.
    assert ratelimit.check("ai", "b@exempelby.se", 3, now=1061.0) is True


def test_per_identity_isolation():
    assert ratelimit.check("ai", "x@exempelby.se", 1, now=5.0) is True
    assert ratelimit.check("ai", "x@exempelby.se", 1, now=5.0) is False
    assert ratelimit.check("ai", "y@exempelby.se", 1, now=5.0) is True  # annan användare opåverkad


def test_disabled_when_limit_zero():
    for _ in range(100):
        assert ratelimit.check("ai", "z@exempelby.se", 0) is True


def test_anon_shares_bucket():
    assert ratelimit.check("ai", None, 1, now=9.0) is True
    assert ratelimit.check("ai", "", 1, now=9.0) is False  # tom identitet = samma 'anon'-hink
