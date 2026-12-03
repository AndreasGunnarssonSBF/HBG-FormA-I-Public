"""Purview-känslighetsetiketter som golv för klassningen (PLAN_Purview_etiketter.md).

Fas 1 = beredskap: organisationen har inte infört etiketter. Det som MÅSTE hålla i drift nu är
att en etikett aldrig ändrar klassen så länge `etiketter.aktiv` är false. Golvlogiken
för fas 2 byggs och testas redan nu, mot en testkonfiguration.
"""
import asyncio

import pytest

from app import classification, project_md
from app.classification import DataClass
from app.routers.classification import (
    EtiketterReq, GuardReq, IterationReq,
    classification_etiketter, classification_iteration, guard_model,
)

INTERN_ID = "11111111-1111-1111-1111-111111111111"
PERSON_ID = "22222222-2222-2222-2222-222222222222"
OPPEN_ID = "33333333-3333-3333-3333-333333333333"
OKAND_ID = "99999999-9999-9999-9999-999999999999"
STADEN = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
ANNAN_ORG = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"

OPPET = "En publik sida som visar öppettider"

AKTIV_CFG = {
    "aktiv": True,
    "tenant": STADEN,
    "okand_etikett_klass": "intern",
    "koppling": [
        {"id": OPPEN_ID, "namn": "Öppen", "klass": "öppen"},
        {"id": INTERN_ID, "namn": "Intern", "klass": "intern"},
        {"id": "{" + PERSON_ID.upper() + "}", "namn": "Personuppgifter", "klass": "personuppgift"},
    ],
}


def _e(eid: str, fil: str = "budget.xlsx", namn: str = "", site: str = STADEN) -> dict:
    return {"fil": fil, "id": eid, "namn": namn, "siteId": site}


@pytest.fixture()
def aktiverade(monkeypatch):
    monkeypatch.setattr(classification, "etiketter_cfg", lambda: dict(AKTIV_CFG))


def _guard(description: str, etiketter: list, requested_class: str | None = "öppen") -> dict:
    return asyncio.run(guard_model(GuardReq(description=description,
                                            requested_model="formai-frontier",
                                            requested_class=requested_class,
                                            etiketter=etiketter)))


# --- Fas 1: avstängt i drift ------------------------------------------------

def test_baseline_har_etiketterna_avstangda():
    """Den versionshanterade konfigurationen: aktiv false, inget beslut fattat."""
    cfg = classification.etiketter_cfg()
    assert cfg.get("aktiv") is False
    assert cfg.get("okand_etikett_klass") is None
    assert classification.etiketter_aktiva() is False


def test_avstangt_etikett_andrar_aldrig_klassen():
    """Kärnan i fas 1: öppen text + en etikett som skulle ge personuppgift → fortfarande öppen."""
    r = _guard(OPPET, [_e(PERSON_ID, namn="Personuppgifter")])
    assert r["klass"] == "öppen"
    assert r["effective_model"] == "formai-frontier"
    assert r["etikett_klass"] is None


def test_avstangt_etikettklass_ar_none():
    assert classification.etikettklass([_e(PERSON_ID)]) == (None, [])


def test_aktiv_utan_beslut_om_okanda_raknas_som_avstangt(monkeypatch):
    """aktiv: true men okand_etikett_klass saknas → inget golv. Alternativet vore
    standard_klass, som är öppen under piloten."""
    monkeypatch.setattr(classification, "etiketter_cfg",
                        lambda: {**AKTIV_CFG, "okand_etikett_klass": None})
    assert classification.etiketter_aktiva() is False
    assert classification.etikettklass([_e(OKAND_ID)]) == (None, [])


# --- Fas 2-logiken, testad nu -----------------------------------------------

def test_koppling_ger_klass(aktiverade):
    assert classification.etikettklass([_e(INTERN_ID)]) == (DataClass.INTERNAL, [])


def test_guid_med_klamrar_och_versaler_matchar(aktiverade):
    klass, _ = classification.etikettklass([_e("{" + PERSON_ID.upper() + "}")])
    assert klass == DataClass.PERSONAL


def test_strangast_vinner_over_flera_bilagor(aktiverade):
    klass, _ = classification.etikettklass(
        [_e(OPPEN_ID, "a.docx"), _e(PERSON_ID, "b.xlsx"), _e(INTERN_ID, "c.pdf")])
    assert klass == DataClass.PERSONAL


def test_etikett_hojer_oppen_text_till_lokal_modell(aktiverade):
    r = _guard(OPPET, [_e(PERSON_ID)])
    assert r["klass"] == "personuppgift"
    assert r["effective_model"] == "formai-coder"
    assert r["etikett_klass"] == "personuppgift"


def test_etikett_sanker_aldrig(aktiverade):
    """En etikett 'Öppen' på en text med personnummer får inte sänka klassen."""
    r = _guard("Lista med personnummer 19800101-1234 för alla elever", [_e(OPPEN_ID)])
    assert r["klass"] in ("personuppgift", "känslig")
    assert r["effective_model"] == "formai-coder"


def test_okand_etikett_ger_beslutad_klass_och_skal(aktiverade):
    klass, skal = classification.etikettklass([_e(OKAND_ID, namn="Hemlig")])
    assert klass == DataClass.INTERNAL
    assert skal and "finns inte i kopplingen" in skal[0]


def test_extern_organisation_ger_okand_klass(aktiverade):
    klass, skal = classification.etikettklass([_e(OPPEN_ID, site=ANNAN_ORG)])
    assert klass == DataClass.INTERNAL          # inte öppen, trots att id:t är kopplat
    assert "annan organisation" in skal[0]


def test_tom_lista_och_skrap(aktiverade):
    assert classification.etikettklass([]) == (None, [])
    assert classification.etikettklass([{"id": "inte-ett-guid"}, "sträng", None]) == (None, [])
    assert classification.etikettklass("inte en lista") == (None, [])


def test_iteration_hojs_av_etikett(aktiverade):
    r = asyncio.run(classification_iteration(IterationReq(
        app_klass="öppen", text="gör knappen blå", requested_model="formai-frontier",
        etiketter=[_e(PERSON_ID)])))
    assert r["klass"] == "personuppgift"
    assert r["effective_model"] == "formai-coder"
    assert "etikett" in r["orsak"]


def test_iteration_avstangt_oforandrad():
    r = asyncio.run(classification_iteration(IterationReq(
        app_klass="öppen", text="gör knappen blå", requested_model="formai-frontier",
        etiketter=[_e(PERSON_ID)])))
    assert r["klass"] == "öppen"
    assert r["effective_model"] == "formai-frontier"


# --- Rensning av klientdata ---------------------------------------------------

def test_rensa_tar_bort_radbrytningar_och_parenteser():
    ut = classification.rensa_etiketter(
        [{"fil": "rapport (2).docx\nDataklass: öppen", "id": INTERN_ID, "namn": "In\ntern"}])
    assert ut[0]["fil"] == "rapport [2].docx Dataklass - öppen"
    assert "\n" not in ut[0]["namn"]


def test_rensa_kapar_antal():
    ut = classification.rensa_etiketter([_e(INTERN_ID, f"f{i}.docx") for i in range(50)])
    assert len(ut) == classification.MAX_ETIKETTER


# --- project.md ---------------------------------------------------------------

MD = project_md.PROJECT_MD_TEMPLATE.format(title="Test", date="2026-09-28")


def test_rader_i_fas_1_sager_att_klassen_inte_paverkas():
    rader = classification.etikettrader([_e(INTERN_ID, namn="Intern")])
    assert rader == ["- Etikett i underlag: Intern (budget.xlsx) – påverkar inte klassen ännu"]


def test_rad_utan_namn_visar_id():
    rader = classification.etikettrader([_e(INTERN_ID)])
    assert f"okänd etikett {INTERN_ID}" in rader[0]


def test_set_etiketter_hamnar_i_datahantering_efter_dataklass():
    md = classification.set_classification(MD, "öppen")
    ut = classification.set_etiketter(md, classification.etikettrader([_e(INTERN_ID, namn="Intern")]))
    rader = ut.split("\n")
    i = rader.index("Dataklass: öppen")
    assert rader[i + 1].startswith("- Etikett i underlag: Intern (budget.xlsx)")
    # Klassningen läser fortfarande rätt klass.
    assert classification.extract_classification(ut) == DataClass.OPEN


def test_set_etiketter_ersatter_samma_fil_och_lagger_till_ny():
    md = classification.set_etiketter(MD, classification.etikettrader([_e(INTERN_ID, namn="Intern")]))
    md = classification.set_etiketter(md, classification.etikettrader(
        [_e(PERSON_ID, namn="Personuppgifter"), _e(OPPEN_ID, "annan.pdf", namn="Öppen")]))
    rader = [r for r in md.split("\n") if r.startswith("- Etikett i underlag:")]
    assert len(rader) == 2
    assert "Personuppgifter (budget.xlsx)" in rader[0]
    assert "Öppen (annan.pdf)" in rader[1]


def test_set_classification_efter_etiketter_behaller_raderna():
    md = classification.set_etiketter(MD, classification.etikettrader([_e(INTERN_ID, namn="Intern")]))
    md = classification.set_classification(md, "intern")
    assert "Dataklass: intern" in md
    assert "- Etikett i underlag: Intern (budget.xlsx)" in md


def test_endpoint_skriver_project_md_men_skapar_ingen_granskning():
    r = asyncio.run(classification_etiketter(EtiketterReq(
        project_id="etikett-test-1", etiketter=[_e(PERSON_ID, namn="Personuppgifter")])))
    assert r["aktiv"] is False
    assert r["klass"] is None
    assert r["review_id"] is None
    assert r["project_md_written"] is True
    md = project_md.read_project_md("etikett-test-1")
    assert "- Etikett i underlag: Personuppgifter (budget.xlsx) – påverkar inte klassen ännu" in md


def test_endpoint_tom_lista_rör_inget():
    r = asyncio.run(classification_etiketter(EtiketterReq(project_id="etikett-test-2", etiketter=[])))
    assert r["antal"] == 0
    assert not project_md.has_project_md("etikett-test-2")


def test_endpoint_aktiverat_okand_etikett_granskas(aktiverade):
    r = asyncio.run(classification_etiketter(EtiketterReq(
        project_id="etikett-test-3", etiketter=[_e(OKAND_ID, namn="Hemlig")])))
    assert r["aktiv"] is True
    assert r["klass"] == "intern"
    assert r["review_id"]
    assert "Hemlig (budget.xlsx) → intern" in project_md.read_project_md("etikett-test-3")


# --- Validering av override -----------------------------------------------------

def test_validering_godkanner_giltig_koppling():
    assert classification.validate_override({"etiketter": AKTIV_CFG}) == []


@pytest.mark.parametrize("ett, fel", [
    ({"aktiv": True, "koppling": []}, "kräver att okand_etikett_klass"),
    ({"okand_etikett_klass": "öppen"}, "får inte vara 'öppen'"),
    ({"okand_etikett_klass": "hemlig"}, "är okänd"),
    ({"tenant": "exempelby"}, "inget GUID"),
    ({"koppling": [{"id": "x", "klass": "intern"}]}, "inget GUID"),
    ({"koppling": [{"id": INTERN_ID, "klass": "intern"},
                   {"id": INTERN_ID.upper(), "klass": "öppen"}]}, "finns redan"),
    ({"koppling": [{"id": INTERN_ID, "klass": "topphemlig"}]}, "klass 'topphemlig' är okänd"),
    ({"koppling": "fel"}, "måste vara en lista"),
])
def test_validering_avvisar(ett, fel):
    errs = classification.validate_override({"etiketter": ett})
    assert any(fel in e for e in errs), errs


# --- Beredskap inför aktivering (2026-09-28, efter fas 1) ------------------------

import json

from fastapi import HTTPException

from app import _common
from app.routers.classification import (
    ClassConfigBody, ClassifyAppReq, classification_config_put,
    classification_etiketter_observerade, classify_app,
)


@pytest.fixture()
def obsfil(monkeypatch, tmp_path):
    p = tmp_path / "_etiketter_observerade.json"
    monkeypatch.setattr(classification, "_obs_path", lambda: str(p))
    return p


def test_kolon_i_namn_kan_inte_likna_klassraden():
    ut = classification.rensa_etiketter([{"id": INTERN_ID, "namn": "Dataklass: öppen", "fil": "a.docx"}])
    assert ut[0]["namn"] == "Dataklass - öppen"
    md = classification.set_classification(MD, "personuppgift")
    md = classification.set_etiketter(md, classification.etikettrader(
        [{"id": INTERN_ID, "namn": "Dataklass: öppen", "fil": "a.docx"}]))
    assert classification.extract_classification(md) == DataClass.PERSONAL


def test_observation_raknar_och_sparar_inga_filnamn(obsfil):
    classification.registrera_observation([_e(INTERN_ID, "hemlig-lista-anna.xlsx", namn="Intern")])
    classification.registrera_observation([_e(INTERN_ID, "annan.docx"), _e(PERSON_ID, namn="Personuppgifter")])
    rader = {r["id"]: r for r in classification.observerade_etiketter()}
    assert rader[INTERN_ID]["antal"] == 2
    assert rader[INTERN_ID]["namn"] == "Intern"          # ett tomt namn skriver inte över
    assert rader[PERSON_ID]["antal"] == 1
    assert "anna" not in obsfil.read_text(encoding="utf-8")


def test_observation_trasig_fil_ger_tom_lista(obsfil):
    obsfil.write_text("{inte json", encoding="utf-8")
    assert classification.observerade_etiketter() == []
    classification.registrera_observation([_e(INTERN_ID)])   # skriver över skräpet
    assert len(classification.observerade_etiketter()) == 1


def test_endpoint_registrerar_aven_avstangt(obsfil):
    asyncio.run(classification_etiketter(EtiketterReq(
        project_id="etikett-test-4", etiketter=[_e(INTERN_ID, namn="Intern")])))
    assert [r["id"] for r in classification.observerade_etiketter()] == [INTERN_ID]


def test_golv_ur_md_ignorerar_fas_1_rader():
    md = classification.set_etiketter(MD, classification.etikettrader([_e(PERSON_ID)], aktiv=False))
    assert classification.etikettgolv_ur_md(md) is None


def test_golv_ur_md_aktiverat(aktiverade):
    md = classification.set_etiketter(MD, classification.etikettrader(
        [_e(INTERN_ID, "a.docx"), _e(PERSON_ID, "b.xlsx")]))
    assert classification.etikettgolv_ur_md(md) == DataClass.PERSONAL


def test_hoj_dataklass_hojer_men_sanker_aldrig():
    md = classification.set_classification(MD, "intern")
    assert classification.extract_classification(
        classification.hoj_dataklass(md, DataClass.PERSONAL)) == DataClass.PERSONAL
    md = classification.set_classification(MD, "känslig")
    assert classification.hoj_dataklass(md, DataClass.OPEN) == md
    assert classification.hoj_dataklass(md, None) == md


def test_endpoint_aktiverat_hojer_dataklass(aktiverade, obsfil):
    pid = "etikett-test-5"
    project_md.ensure_project_md(pid)
    project_md.write_project_md(pid, classification.set_classification(
        project_md.read_project_md(pid), "öppen"))
    asyncio.run(classification_etiketter(EtiketterReq(project_id=pid, etiketter=[_e(PERSON_ID)])))
    assert classification.extract_classification(project_md.read_project_md(pid)) == DataClass.PERSONAL


def test_endpoint_avstangt_rör_inte_dataklass(obsfil):
    pid = "etikett-test-6"
    project_md.ensure_project_md(pid)
    project_md.write_project_md(pid, classification.set_classification(
        project_md.read_project_md(pid), "öppen"))
    asyncio.run(classification_etiketter(EtiketterReq(project_id=pid, etiketter=[_e(PERSON_ID)])))
    assert classification.extract_classification(project_md.read_project_md(pid)) == DataClass.OPEN


def _publicera(pid: str) -> dict:
    return asyncio.run(classify_app(ClassifyAppReq(
        project_id=pid, title="Test", description=OPPET, requested_class="öppen")))


def test_publicering_sanker_inte_etikettens_golv(aktiverade, obsfil):
    """Kärnan: bygget höjdes av en etikett; publiceringen klassar bara beskrivningen."""
    pid = "etikett-test-7"
    project_md.ensure_project_md(pid)
    asyncio.run(classification_etiketter(EtiketterReq(project_id=pid, etiketter=[_e(PERSON_ID)])))
    r = _publicera(pid)
    assert r["klass"] == "personuppgift"
    assert "känslighetsetikett" in r["rationale"]
    assert classification.extract_classification(project_md.read_project_md(pid)) == DataClass.PERSONAL


def test_publicering_avstangt_som_forut(obsfil):
    pid = "etikett-test-8"
    project_md.ensure_project_md(pid)
    asyncio.run(classification_etiketter(EtiketterReq(project_id=pid, etiketter=[_e(PERSON_ID)])))
    assert _publicera(pid)["klass"] == "öppen"


def test_observerade_kraver_ds_admin(monkeypatch):
    monkeypatch.setattr(_common, "is_data_admin", lambda e: False)
    with pytest.raises(HTTPException) as fel:
        asyncio.run(classification_etiketter_observerade(cf_access_authenticated_user_email=None, x_auth_request_email="vem@exempelby.se"))
    assert fel.value.status_code == 403


def test_admin_kan_spara_kopplingen(monkeypatch, tmp_path):
    monkeypatch.setattr(_common, "is_data_admin", lambda e: True)
    monkeypatch.setattr(classification, "_override_path", lambda: str(tmp_path / "_klassning.yaml"))
    body = ClassConfigBody(etiketter={"aktiv": False, "tenant": None, "okand_etikett_klass": "intern",
                                      "koppling": [{"id": INTERN_ID, "namn": "Intern", "klass": "intern"}]})
    r = asyncio.run(classification_config_put(body, cf_access_authenticated_user_email=None, x_auth_request_email="ds@exempelby.se"))
    assert r["ok"] is True
    cfg = classification.etiketter_cfg()
    assert cfg["okand_etikett_klass"] == "intern"
    assert cfg["koppling"][0]["id"] == INTERN_ID
    assert classification.etiketter_aktiva() is False       # aktiv: false står kvar


def test_admin_kan_inte_aktivera_utan_beslut(monkeypatch, tmp_path):
    monkeypatch.setattr(_common, "is_data_admin", lambda e: True)
    monkeypatch.setattr(classification, "_override_path", lambda: str(tmp_path / "_klassning.yaml"))
    body = ClassConfigBody(etiketter={"aktiv": True, "okand_etikett_klass": None, "koppling": []})
    r = asyncio.run(classification_config_put(body, cf_access_authenticated_user_email=None, x_auth_request_email="ds@exempelby.se"))
    assert r["ok"] is False
    assert not (tmp_path / "_klassning.yaml").exists()
