"""Mönstret som skiljer testrester från riktiga appar.

Det enda som får gå fel här är att en RIKTIG app träffas. Allt annat är kosmetika:
missar mönstret en testrest ligger den kvar och stör en siffra, men markeras någons
app som avvecklad stör det någons arbete.
"""
from __future__ import annotations

from app.stada_testrester import ar_testrest, kandidater

TESTRESTER = [
    "e2e-share", "e2e2-files", "e2e-b-isoA", "e2e-suite-open", "e2e-gate-int-1789030597",
    "conf-namn", "conf2-reg", "rep-multi", "rep2-multi", "rep-namn",
    "diag", "diag-dash-1789019401", "probe-bygg-1", "bench-codestral-22b",
    "finns-inte",
]

RIKTIGA = [
    "app-28633b87", "app-e217a277", "app-9e2f0d77",
    # Namn som BÖRJAR som ett mönster men inte är det — de får inte träffas.
    "appen-e2e", "rapportverktyg", "diagnoskoder", "message-arkiv", "confluence-sok",
    "e2eapp", "repetitionsschema", "benchmarking-app",
    # Bolt-tidens id:n SER ut som skräp men är riktiga appar med riktiga ägare —
    # "Exempelby Landmark Guessing Game", "PDF to Markdown Converter", ett
    # "Journal System" klassat känsligt. Upptäckt i torrkörningen 2026-09-16, innan
    # de hann markeras avvecklade. Ett fult id är inget bevis.
    "msg-cAfBgbtXTk1Bc4FV4mUBkLHR-0", "msg-xRfkFSQGXhSqcjMXi7KfP9dj-0",
]


def test_testrester_kanns_igen():
    for pid in TESTRESTER:
        assert ar_testrest(pid), pid


def test_riktiga_appar_ror_vi_aldrig():
    for pid in RIKTIGA:
        assert not ar_testrest(pid), pid


def test_redan_avvecklade_listas_inte_igen():
    poster = {
        "e2e-share": {"status": "avvecklad", "titel": "E2E"},
        "conf-namn": {"status": "aktiv", "titel": "Konf"},
        "app-abc123": {"status": "aktiv", "titel": "Riktig"},
    }
    ut = [r["project_id"] for r in kandidater([], poster)]
    assert ut == ["conf-namn"]
