"""Tester för scope-katalogen (S2) — den text admin fattar beslut på.

Poängen med dessa tester: dokumentationen ska inte kunna glida ifrån koden. En scope som
finns i koden men inte i katalogen skulle visas som "Odokumenterad behörighet" för admin,
och en endpoint som inte står i katalogen skulle vara en behörighet ingen läst om.
"""
from __future__ import annotations

from app import api_docs, api_keys
from app.routers import api_v1


def test_katalogen_tacker_exakt_alla_scopes():
    assert set(api_docs.SCOPES) == set(api_keys.VALID_SCOPES)


def test_varje_scope_har_alla_beslutsfalt():
    """Fälten är vad admin-sidan renderar — ett tomt fält är ett hål i beslutsunderlaget."""
    for key, info in api_docs.SCOPES.items():
        for falt in ("titel", "vad_det_ar", "kostnad", "personuppgifter", "risk", "status"):
            assert info.get(falt), f"{key} saknar {falt}"
        for falt in ("kan_byggas", "kan_inte", "att_kontrollera", "endpoints"):
            assert info.get(falt), f"{key} saknar {falt}"
        assert info["status"] in ("aktiv", "kommer")
        assert info["risk"] in ("låg", "medel", "hög")


def test_scope_som_inte_ar_byggd_ar_inte_beviljbar():
    beviljbara = api_docs.grantable_scopes()
    for key, info in api_docs.SCOPES.items():
        if info["status"] == "kommer":
            assert key not in beviljbara
            assert info.get("kommer_kommentar"), f"{key} måste förklara varför den väntar"
        else:
            assert key in beviljbara


def test_dokumenterade_endpoints_finns_i_koden():
    """Varje `aktiv` scope ska peka på vägar som verkligen är byggda i /v1."""
    riktiga = set()
    for r in api_v1.router.routes:
        for metod in getattr(r, "methods", set()) or set():
            if metod in ("GET", "POST"):
                riktiga.add(f"{metod} {r.path}")

    for key, info in api_docs.SCOPES.items():
        if info["status"] != "aktiv":
            continue
        for ep in info["endpoints"]:
            assert ep in riktiga, f"{key}: dokumenterad endpoint saknas i koden: {ep}"


def test_alla_v1_endpoints_ar_dokumenterade():
    """Och omvänt: ingen byggd /v1-väg får sakna dokumentation."""
    dokumenterade = {ep for i in api_docs.SCOPES.values() for ep in i["endpoints"]}
    # Plus de få vägar som bara kräver en giltig nyckel (schemat) — de är uppräknade
    # i api_docs.SCOPE_FRIA_ENDPOINTS just för att de ska vara omöjliga att smyga in.
    dokumenterade |= api_docs.SCOPE_FRIA_ENDPOINTS
    for r in api_v1.router.routes:
        for metod in getattr(r, "methods", set()) or set():
            if metod in ("GET", "POST"):
                assert f"{metod} {r.path}" in dokumenterade, \
                    f"odokumenterad endpoint: {metod} {r.path}"


def test_klasstexterna_tacker_alla_dataklasser_och_har_modeller():
    payload = api_docs.klass_payload()
    assert {k["klass"] for k in payload} == {"öppen", "intern", "personuppgift", "känslig"}
    for k in payload:
        assert k["vad_det_ar"] and k["exempel"] and k["konsekvens"]
        assert k["tillatna_modeller"], f"{k['klass']} saknar tillåtna modeller"
    # Beslut 2026-08-31: intern hanteras av lokal modell.
    intern = next(k for k in payload if k["klass"] == "intern")
    assert intern["tillatna_modeller"] == ["formai-coder"]


def test_docs_payload_har_allt_granssnitten_behover():
    d = api_docs.docs_payload()
    for nyckel in ("scopes", "klasser", "beviljbara_scopes", "gateway_klar",
                   "gateway_kommentar", "standard", "livscykel", "sakerhet"):
        assert nyckel in d
    for nyckel in ("rate_limit_per_min", "manadsbudget_usd", "giltighet_dagar",
                   "rotation_timmar", "auto_sparr_oanvand_dagar"):
        assert nyckel in d["standard"]
    assert len(d["livscykel"]) >= 4 and len(d["sakerhet"]) >= 3


def test_gateway_status_speglar_konfigurationen(monkeypatch):
    """Admin ska se ATT gatewayen inte är kopplad — inte upptäcka det vid Godkänn."""
    from app.config import settings
    monkeypatch.setattr(settings, "litellm_master_key", "")
    d = api_docs.docs_payload()
    assert d["gateway_klar"] is False and "LITELLM_MASTER_KEY" in d["gateway_kommentar"]

    monkeypatch.setattr(settings, "litellm_master_key", "sk-test-master")
    d = api_docs.docs_payload()
    assert d["gateway_klar"] is True and d["gateway_kommentar"] == ""


def test_okand_scope_ger_en_varnande_post():
    info = api_docs.scope_info("hittepa:scope")
    assert info["status"] == "okänd"
    assert "godkänn inte" in info["vad_det_ar"].lower()
