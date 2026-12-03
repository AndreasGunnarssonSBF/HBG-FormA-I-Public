"""Tester för ansökningskön (S2). Ansökan är underlag — aldrig fullmakt."""
from __future__ import annotations

import pytest

from app import api_applications as apps
from app.config import settings


@pytest.fixture(autouse=True)
def _store(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "api_applications_path", str(tmp_path / "ansokningar.json"))


def _ansok(**over):
    args = dict(
        applicant_email="Anna.Andersson@exempelby.se",
        consumer="Intranätets synpunktsanalys",
        syfte="Sammanfatta inkomna synpunkter från medborgardialogen inför samråd.",
        scopes_onskade=["ai:chat", "portfolio:read"],
        klass_uppgiven="öppen",
    )
    args.update(over)
    return apps.create_application(**args)


def test_ansokan_skapas_som_vantande_med_historik():
    a = _ansok()
    assert a["status"] == apps.STATUS_PENDING
    assert a["applicant_email"] == "anna.andersson@exempelby.se"     # normaliserad
    assert a["owner_email"] == "anna.andersson@exempelby.se"         # ägare = sökande
    assert a["scopes_onskade"] == ["ai:chat", "portfolio:read"]
    assert a["key_id"] is None and a["beviljade_scopes"] is None
    assert len(a["historik"]) == 1 and a["historik"][0]["vad"] == "ansökan inkom"


def test_egen_forvaltare_kan_anges():
    a = _ansok(owner_email="Bo.Berg@exempelby.se")
    assert a["owner_email"] == "bo.berg@exempelby.se"


@pytest.mark.parametrize("kwargs, trasigt", [
    ({"consumer": "x"}, "Namn"),                       # för kort namn
    ({"syfte": "kort"}, "Syfte"),                      # syfte utan innehåll
    ({"applicant_email": "inte-en-adress"}, "e-post"),
    ({"applicant_email": ""}, "e-post"),
])
def test_ofullstandig_ansokan_avvisas(kwargs, trasigt):
    with pytest.raises(apps.ApplicationError) as ei:
        _ansok(**kwargs)
    assert trasigt.lower() in str(ei.value).lower()
    assert apps.list_applications() == []


def test_okand_scope_avvisas_redan_i_ansokan():
    from app.api_keys import ApiKeyError
    with pytest.raises(ApiKeyError):
        _ansok(scopes_onskade=["ai:chattt"])


def test_scope_som_byggs_far_onskas_men_inte_beviljas():
    """Att anmäla intresse för en yta som byggs är rimligt. Att bevilja den är det inte."""
    a = _ansok(scopes_onskade=["ai:chat", "mcp"])
    assert "mcp" in a["scopes_onskade"]
    with pytest.raises(apps.ApplicationError) as ei:
        apps.validate_scopes_for_grant(a["scopes_onskade"])
    assert "mcp" in str(ei.value)
    # Utan den går det igenom.
    assert apps.validate_scopes_for_grant(["ai:chat"]) == ["ai:chat"]


def test_lista_och_rakna():
    a1 = _ansok()
    _ansok(applicant_email="bo@exempelby.se")
    apps.reject(a1["id"], by="admin@exempelby.se", comment="Ingen förvaltare utsedd.")

    assert len(apps.list_applications()) == 2
    assert len(apps.list_applications(status=apps.STATUS_PENDING)) == 1
    assert len(apps.list_applications(applicant_email="BO@exempelby.se")) == 1
    c = apps.counts()
    assert c["pending"] == 1 and c["rejected"] == 1 and c["total"] == 2


def test_ratning_kraver_motivering():
    a = _ansok()
    with pytest.raises(apps.ApplicationError):
        apps.reject(a["id"], by="admin@exempelby.se", comment="   ")
    assert apps.get_application(a["id"])["status"] == apps.STATUS_PENDING


def test_ratad_ansokan_bar_vem_och_varfor():
    a = _ansok()
    r = apps.reject(a["id"], by="Admin@exempelby.se", comment="Saknar rättsligt stöd.")
    assert r["status"] == apps.STATUS_REJECTED
    assert r["decided_by"] == "admin@exempelby.se"
    assert r["comment"] == "Saknar rättsligt stöd."
    assert r["historik"][-1]["vad"] == "ratad"


def test_komplettering_gar_tillbaka_till_kon():
    a = _ansok()
    apps.request_info(a["id"], by="admin@exempelby.se", comment="Vilken data skickas in?")
    assert apps.get_application(a["id"])["status"] == apps.STATUS_NEEDS_INFO

    ny = apps.supplement(a["id"], by="anna@exempelby.se", text="Endast publika synpunkter.")
    assert ny["status"] == apps.STATUS_PENDING
    assert "Endast publika synpunkter." in ny["app_beskrivning"]
    assert [h["vad"] for h in ny["historik"]][-2:] == ["komplettering begärd",
                                                       "kompletterad av sökanden"]


def test_tom_komplettering_avvisas():
    a = _ansok()
    with pytest.raises(apps.ApplicationError):
        apps.supplement(a["id"], by="anna@exempelby.se", text="  ")
    with pytest.raises(apps.ApplicationError):
        apps.request_info(a["id"], by="admin@exempelby.se", comment="")


def test_godkannande_markeras_forst_nar_nyckeln_finns():
    """mark_approved anropas EFTER utfärdandet — ansökan får aldrig stå godkänd tom."""
    a = _ansok()
    r = apps.mark_approved(a["id"], by="admin@exempelby.se", key_id="abc123",
                           scopes=["ai:chat"], klass="öppen", comment="OK")
    assert r["status"] == apps.STATUS_APPROVED
    assert r["key_id"] == "abc123"
    assert r["beviljade_scopes"] == ["ai:chat"] and r["beviljad_klass"] == "öppen"
    assert "abc123" in r["historik"][-1]["vad"]


def test_beslut_pa_okand_ansokan_ger_none():
    assert apps.reject("finns-inte", by="a@exempelby.se", comment="x") is None
    assert apps.supplement("finns-inte", by="a@exempelby.se", text="x") is None
