"""Tester för rate limit-fönstret (S1). Tiden matas in explicit — inga sleep-anrop."""
from __future__ import annotations

import pytest

from app import ratelimit


@pytest.fixture(autouse=True)
def _rensa():
    ratelimit.reset()
    yield
    ratelimit.reset()


def test_slapper_igenom_upp_till_taket_och_raknar_ner():
    r1 = ratelimit.check("api", "nyckel-1", limit=3, now=1000.0)
    r2 = ratelimit.check("api", "nyckel-1", limit=3, now=1000.1)
    r3 = ratelimit.check("api", "nyckel-1", limit=3, now=1000.2)
    assert [r.allowed for r in (r1, r2, r3)] == [True, True, True]
    assert [r.remaining for r in (r1, r2, r3)] == [2, 1, 0]


def test_fjarde_anropet_nekas_med_retry_after():
    for i in range(3):
        ratelimit.check("api", "nyckel-1", limit=3, now=1000.0 + i * 0.1)
    nekad = ratelimit.check("api", "nyckel-1", limit=3, now=1000.5)
    assert not nekad.allowed and nekad.remaining == 0
    # Äldsta anropet faller ur fönstret efter 60 s -> ~59,5 s kvar, avrundat uppåt.
    assert 59 <= nekad.retry_after <= 61


def test_fonstret_glider_sa_taket_slapper():
    for i in range(3):
        ratelimit.check("api", "nyckel-1", limit=3, now=1000.0 + i * 0.1)
    assert not ratelimit.check("api", "nyckel-1", limit=3, now=1030.0).allowed
    # 61 s senare har alla tre fallit ur fönstret.
    assert ratelimit.check("api", "nyckel-1", limit=3, now=1061.0).allowed


def test_nycklar_raknas_var_for_sig():
    for i in range(3):
        ratelimit.check("api", "nyckel-1", limit=3, now=1000.0 + i * 0.1)
    assert not ratelimit.check("api", "nyckel-1", limit=3, now=1000.4).allowed
    assert ratelimit.check("api", "nyckel-2", limit=3, now=1000.4).allowed


def test_hinkar_raknas_var_for_sig():
    for i in range(3):
        ratelimit.check("api", "nyckel-1", limit=3, now=1000.0 + i * 0.1)
    assert ratelimit.check("api-image", "nyckel-1", limit=3, now=1000.4).allowed


def test_limit_noll_stanger_av_begransningen():
    r = ratelimit.check("api", "nyckel-1", limit=0, now=1000.0)
    assert r.allowed and r.remaining == -1        # -1 = "ingen gräns" i headern


def test_saknad_identitet_hamnar_i_delad_hink():
    """Fail-safe: en väg utan identitet ska begränsas, inte bli obegränsad."""
    for i in range(2):
        assert ratelimit.check("api", None, limit=2, now=1000.0 + i * 0.1).allowed
    assert not ratelimit.check("api", "", limit=2, now=1000.3).allowed


def test_reset_nollar_allt():
    ratelimit.check("api", "nyckel-1", limit=1, now=1000.0)
    assert not ratelimit.check("api", "nyckel-1", limit=1, now=1000.1).allowed
    ratelimit.reset()
    assert ratelimit.check("api", "nyckel-1", limit=1, now=1000.2).allowed
