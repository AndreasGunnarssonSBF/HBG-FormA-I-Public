"""Enhetstester för sårbarhetsskanning av beroenden (risk 5). Offline — parsar fixturer."""
import json
import tempfile

from app import depscan


def test_clean_audit_godkand():
    raw = json.dumps({"vulnerabilities": {}, "metadata": {"vulnerabilities": {"total": 0}}})
    r = depscan.parse_audit(raw)
    assert r["verdict"] == "GODKÄND"
    assert r["findings"] == []


def test_high_vuln_avvisad_npm7():
    raw = json.dumps({"vulnerabilities": {
        "lodash": {"severity": "high", "range": "<4.17.21", "fixAvailable": True,
                    "via": [{"title": "Prototype Pollution in lodash"}]},
        "ms": {"severity": "low", "range": "<2.0.0", "via": [{"title": "ReDoS"}]},
    }})
    r = depscan.parse_audit(raw)
    assert r["verdict"] == "AVVISAD"
    assert r["counts"]["HÖG"] == 1 and r["counts"]["LÅG"] == 1
    # Sorterad mest allvarlig först.
    assert r["findings"][0]["package"] == "lodash"
    assert "Prototype Pollution" in r["findings"][0]["title"]


def test_moderate_only_anmarkning():
    raw = json.dumps({"vulnerabilities": {
        "postcss": {"severity": "moderate", "range": "<8.4.31", "via": [{"title": "Line return parsing"}]},
    }})
    r = depscan.parse_audit(raw)
    assert r["verdict"] == "ANMÄRKNING"
    assert r["counts"]["MEDEL"] == 1


def test_critical_npm6_advisories_schema():
    raw = json.dumps({"advisories": {
        "1179": {"module_name": "minimist", "severity": "critical",
                  "vulnerable_versions": "<1.2.6", "title": "Prototype Pollution",
                  "patched_versions": ">=1.2.6"},
    }})
    r = depscan.parse_audit(raw)
    assert r["verdict"] == "AVVISAD"
    assert r["counts"]["KRITISK"] == 1
    assert r["findings"][0]["package"] == "minimist"


def test_garbage_json_ej_kord():
    r = depscan.parse_audit("not json at all")
    assert r["verdict"] == "EJ_KÖRD"


def test_npm_audit_fel_ar_inte_godkand():
    # npm audit kan svara {"error": ...} (nätfel, ENOLOCK). Förut blev det GODKÄND.
    raw = json.dumps({"error": {"code": "ENOLOCK", "summary": "This command requires an existing lockfile."}})
    r = depscan.parse_audit(raw)
    assert r["verdict"] == "EJ_KÖRD"
    assert "ENOLOCK" in r["summary"]
    assert depscan.parse_audit("[]")["verdict"] == "EJ_KÖRD"


def _scan(d):
    import asyncio
    return asyncio.run(depscan.scan(str(d)))


def test_scan_laser_byggboxens_rapport(tmp_path):
    # T-2: build.sh lämnar `npm audit --json` i jobbkatalogen; app-sandbox kör ingen npm.
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / depscan.AUDIT_FIL).write_text(json.dumps({"vulnerabilities": {
        "vite": {"severity": "moderate", "range": "<5.4.12", "via": [{"title": "x"}]}}}), encoding="utf-8")
    r = _scan(tmp_path)
    assert r["verdict"] == "ANMÄRKNING" and r["findings"][0]["package"] == "vite"


def test_scan_utan_rapport_ej_kord(tmp_path):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    assert _scan(tmp_path)["verdict"] == "EJ_KÖRD"
    (tmp_path / depscan.AUDIT_FIL).write_text("", encoding="utf-8")   # tidsgräns i byggboxen
    assert _scan(tmp_path)["verdict"] == "EJ_KÖRD"


def test_scan_utan_package_json_ej_kord(tmp_path):
    assert _scan(tmp_path)["verdict"] == "EJ_KÖRD"


def test_save_load_roundtrip():
    apps = tempfile.mkdtemp(prefix="depscan-store-")
    depscan.save(apps, "app-9", {"verdict": "GODKÄND"})
    assert depscan.load(apps, "app-9")["verdict"] == "GODKÄND"
    assert depscan.load(apps, "saknas") is None
