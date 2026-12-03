"""Tester för AI-registret (registry.py + endpoints)."""
import json
import os

from fastapi.testclient import TestClient

from app import project_md, reviews
from app.config import settings
from app.main import app

client = TestClient(app)

PROJECT_MD = """# Bokningsapp för lokaler

## Syfte
Boka kommunens lokaler.

## Datahantering
Dataklass: intern
Bokningsuppgifter och lokalnamn.

## Beroenden
formai-data

## Köra lokalt
docker compose up

## Ändringslogg
- 2026-06-01: skapad
- 2026-06-10: ändrad
"""


def _make_project(pid: str, content: str = PROJECT_MD) -> None:
    project_md.write_project_md(pid, content)


def _codereview(pid: str, verdict: str = "GODKÄND") -> None:
    """Skriv en kodgranskningsrapport som app-sandbox skulle ha gjort.

    Registret visar bara KODKÄNDA appar, så en app utan rapport är gömd — därför
    behöver de flesta testerna en godkänd rapport för att appen ska dyka upp."""
    d = os.path.join(settings.projects_dir, "_codereviews")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, pid + ".json"), "w", encoding="utf-8") as f:
        json.dump({"verdict": verdict, "counts": {}, "findings": []}, f, ensure_ascii=False)


def test_register_lists_projects_with_fields():
    _make_project("reg-bokning")
    _codereview("reg-bokning")
    r = client.get("/registry")
    assert r.status_code == 200
    entries = r.json()["entries"]
    e = next(x for x in entries if x["project_id"] == "reg-bokning")
    assert e["titel"] == "Bokningsapp för lokaler"
    assert e["risknivå"] == "intern"
    assert e["status"] == "aktiv"          # default
    assert e["saknar_agare"] is True       # ingen ägare angiven än
    assert e["skapad"] == "2026-06-01"


def test_set_owner_and_status_overlay(som_admin):
    _make_project("reg-meta")
    r = client.post("/registry/reg-meta/meta", headers=som_admin,
                    json={"owner": "Anna Svensson", "status": "avvecklad"})
    assert r.json()["ok"] is True
    e = client.get("/registry/reg-meta").json()
    assert e["agare"] == "Anna Svensson"
    assert e["agare_kalla"] == "utpekad"
    assert e["status"] == "avvecklad"
    assert e["saknar_agare"] is False


def test_invalid_status_rejected(som_admin):
    _make_project("reg-bad")
    r = client.post("/registry/reg-bad/meta", headers=som_admin, json={"status": "trasig"})
    assert r.json()["ok"] is False


def test_agaren_gar_inte_att_skriva_om_av_vem_som_helst():
    """Endpointen var helt ogrindad: vem som helst som var inloggad kunde peka ut sig
    själv som ägare på någon annans app — eller sätta den till avvecklad."""
    _make_project("reg-obehorig")
    r = client.post("/registry/reg-obehorig/meta",
                    headers={"X-Auth-Request-Email": "nagon.annan@exempelby.se"},
                    json={"owner": "Någon Annan"})
    assert r.status_code == 403
    assert client.get("/registry/reg-obehorig").json()["agare"] is None


def test_agaren_arvs_fran_byggaren(monkeypatch):
    """Registret räknade "saknar ägare" trots att app-sandbox hela tiden vetat vem som
    byggt appen. Nu ärvs byggaren när ingen pekats ut — och det syns att den är ärvd."""
    from app import registry

    _make_project("reg-arvd")
    e = registry.build_entry("reg-arvd", "bygg.aren@exempelby.se")
    assert e["agare"] == "bygg.aren@exempelby.se"
    assert e["byggare"] == "bygg.aren@exempelby.se"
    assert e["agare_utpekad"] is None
    assert e["agare_kalla"] == "byggare"
    assert e["saknar_agare"] is False
    # Utan byggare fungerar allt som förut.
    assert registry.build_entry("reg-arvd")["saknar_agare"] is True


def test_utpekad_agare_vinner_over_byggaren(som_admin):
    """Ägarskapet ska gå att FLYTTA — annars kan det inte lämnas över när någon slutar."""
    from app import registry

    _make_project("reg-flyttad")
    client.post("/registry/reg-flyttad/meta", headers=som_admin,
                json={"owner": "Chefen Chefsson"})
    e = registry.build_entry("reg-flyttad", "bygg.aren@exempelby.se")
    assert e["agare"] == "Chefen Chefsson"
    assert e["byggare"] == "bygg.aren@exempelby.se"
    assert e["agare_kalla"] == "utpekad"


def test_filter_by_klass_and_query():
    _make_project("reg-intern1")
    _codereview("reg-intern1")
    by_klass = client.get("/registry", params={"klass": "intern"}).json()["entries"]
    assert all(e["risknivå"] == "intern" for e in by_klass)
    by_q = client.get("/registry", params={"q": "bokning"}).json()["entries"]
    assert any("bokning" in e["project_id"] for e in by_q)


def test_open_reviews_counted():
    _make_project("reg-withreview")
    reviews.create_review("reg-withreview", "känslig", "klassning", "test", {})
    e = client.get("/registry/reg-withreview").json()
    assert e["granskningar"] >= 1
    assert e["oppna_granskningar"] >= 1


def test_csv_export():
    _make_project("reg-csv")
    _codereview("reg-csv")
    r = client.get("/registry.csv")
    assert r.status_code == 200
    assert "project_id;titel;agare" in r.text
    assert "reg-csv" in r.text


def test_register_page_served(som_admin):
    assert "AI-register" in client.get("/register", headers=som_admin).text


# --- Registret visar bara kodkända appar (beslut 2026-08-31) -----------------

def _ids(params=None):
    return [e["project_id"] for e in client.get("/registry", params=params or {}).json()["entries"]]


def test_ogranskad_app_gomms():
    _make_project("reg-ogranskad")        # ingen kodgranskningsrapport
    assert "reg-ogranskad" not in _ids()
    assert "reg-ogranskad" in _ids({"include": "alla"})


def test_anmarkning_och_avvisad_gomms():
    _make_project("reg-anmarkning")
    _codereview("reg-anmarkning", "ANMÄRKNING")
    _make_project("reg-avvisad")
    _codereview("reg-avvisad", "AVVISAD")
    synliga = _ids()
    assert "reg-anmarkning" not in synliga
    assert "reg-avvisad" not in synliga
    assert set(_ids({"include": "alla"})) >= {"reg-anmarkning", "reg-avvisad"}


def test_app_som_vantar_pa_beslut_gomms():
    """Kodkänd MEN med en klassningsgranskning som väntar → inte färdigbedömd."""
    _make_project("reg-vantar")
    _codereview("reg-vantar")
    assert "reg-vantar" in _ids()
    reviews.create_review("reg-vantar", "känslig", "klassning", "test", {})
    assert "reg-vantar" not in _ids()
    assert "reg-vantar" in _ids({"include": "alla"})


def test_kodgranskning_finns_i_posten_och_csv():
    _make_project("reg-verdict")
    _codereview("reg-verdict")
    e = client.get("/registry/reg-verdict").json()
    assert e["kodgranskning"] == "GODKÄND"
    assert e["kodkand"] is True
    assert "kodgranskning" in client.get("/registry.csv").text.splitlines()[0]


def test_counts_raknar_de_gomda():
    _make_project("reg-dold-räknas")
    c = client.get("/registry").json()["counts"]
    assert c["dolda"] >= 1
    assert c["dolda_ej_kodkand"] >= 1
