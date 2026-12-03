"""Enhetstester för tillgänglighetsgranskning (WCAG, risk 13). Offline."""
import tempfile

from app import accessreview


def test_no_lines_ej_kord():
    r = accessreview.parse_lines([])
    assert r["verdict"] == "EJ_KÖRD"


def test_none_line_godkand():
    r = accessreview.parse_lines(["none"])
    assert r["verdict"] == "GODKÄND"
    assert r["findings"] == []


def test_serious_is_avvisad():
    r = accessreview.parse_lines([
        "serious|color-contrast|Elements must have sufficient color contrast",
        "minor|region|All page content should be contained by landmarks",
    ])
    assert r["verdict"] == "AVVISAD"
    assert r["counts"]["ALLVARLIG"] == 1 and r["counts"]["LÄTT"] == 1
    assert r["findings"][0]["rule"] == "color-contrast"  # allvarligast först


def test_moderate_only_anmarkning():
    r = accessreview.parse_lines(["moderate|label|Form elements must have labels"])
    assert r["verdict"] == "ANMÄRKNING"


def test_unknown_impact_ignored_but_counts_as_run():
    r = accessreview.parse_lines(["bogus|x|y"])
    assert r["verdict"] == "GODKÄND"  # kördes, men okänd nivå räknas ej som fynd


def test_save_load_roundtrip():
    apps = tempfile.mkdtemp(prefix="a11y-store-")
    accessreview.save(apps, "app-7", {"verdict": "GODKÄND"})
    assert accessreview.load(apps, "app-7")["verdict"] == "GODKÄND"
    assert accessreview.load(apps, "saknas") is None
