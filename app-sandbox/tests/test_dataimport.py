"""CSV-import till ./data (2026-11-23): tolkningen (app/csvimport.py) och endpointen
(routers/dataimport.py) mot formai-datas riktiga Store i minnet."""
from __future__ import annotations

import importlib.util
import pathlib
import tempfile

import pytest
from fastapi.testclient import TestClient

from app import csvimport, policy_client
from app import main as m
from app._common import reg
from app.routers import dataimport

SUPABASE = ("id,created_at,lekplats,fel,antal,akut\n"
            "3,2026-02-01T10:00:00+00:00,Fredriksdal,Gungan trasig,2,true\n"
            "1,2026-01-01T09:00:00+00:00,Slottshagen,Rutschkanan sprucken,1,false\n"
            "2,2026-01-15T12:00:00+00:00,Ramlösa,,3,f\n")
BASE44 = ("﻿plats;beskrivning;status;id;created_date;updated_date;created_by;is_sample\n"
          "Drottninggatan 5;Lampan blinkar;ny;66a1;2026-03-01T08:00:00.000Z;2026-03-01T08:00:00.000Z;anna@exempel.se;false\n"
          "Kullagatan 2;Släckt;åtgärdad;66a2;2026-03-02T08:00:00.000Z;2026-03-02T08:00:00.000Z;bo@exempel.se;false\n")


def test_supabase_export_tolkas_med_typer_och_ordning():
    f = csvimport.forbered(SUPABASE)
    typer = {k["falt"]: k["typ"] for k in f["kolumner"]}
    assert typer == {"importerat_id": "heltal", "created_at": "text", "lekplats": "text", "fel": "text",
                     "antal": "heltal", "akut": "bool"}
    assert f["fel"] == [] and f["antal"] == 3 and f["personuppgifter"] == {}
    # Äldst först, gamla id:t som importerat_id, tomt fält utelämnat.
    assert [p["lekplats"] for p in f["poster"]] == ["Slottshagen", "Ramlösa", "Fredriksdal"]
    assert f["poster"][1] == {"importerat_id": 2, "created_at": "2026-01-15T12:00:00+00:00", "lekplats": "Ramlösa",
                              "antal": 3, "akut": False}
    assert any("importerat_id" in v for v in f["varningar"])


def test_base44_export_semikolon_bom_och_plattformsfalt():
    f = csvimport.forbered(BASE44)
    med = [k["rubrik"] for k in f["kolumner"] if k["med"]]
    assert med == ["plats", "beskrivning", "status", "id", "created_date"]     # created_by m.fl. utelämnade
    assert f["personuppgifter"] == {}                                           # e-posten låg i created_by
    assert any("created_by" in v for v in f["varningar"])
    # Väljer ägaren själv in created_by syns e-postadresserna.
    f2 = csvimport.forbered(BASE44, valda=["plats", "created_by"])
    assert f2["personuppgifter"] == {"created_by": ["e-postadress"]}


def test_datamodellen_styr_typer_och_stoppar_felaktiga_rader():
    schema = {"falt": {"antal": {"typ": "tal"}, "status": {"typ": "text", "val": ["ny", "klar"]},
                       "plats": {"typ": "text", "krav": True}}}
    text = "plats;antal;status\nA;1,5;ny\n;2;klar\nC;x;okänd\n"
    f = csvimport.forbered(text, schema)
    assert f["poster"][0] == {"plats": "A", "antal": 1.5, "status": "ny"}
    fel = " | ".join(f["fel"])
    assert "Rad 3: plats måste fyllas i" in fel and 'Rad 4, antal: "x" är inte ett tal' in fel
    assert "Rad 4: status ska vara en av ny, klar" in fel


def test_personnummer_kraver_giltigt_datum_och_kontrollsiffra():
    assert csvimport.personuppgifter_i("19121212-1212") == ["personnummer"]
    assert csvimport.personuppgifter_i("121212+1212") == ["personnummer"]
    assert csvimport.personuppgifter_i("121212-1213") == []           # fel kontrollsiffra
    assert csvimport.personuppgifter_i("Order 2026134512") == []       # månad 13
    assert csvimport.personuppgifter_i("kontakt@exempelby.se") == ["e-postadress"]


def test_las_csv_gransar_och_tomma_filer():
    with pytest.raises(csvimport.CsvFel):
        csvimport.las_csv("")
    with pytest.raises(csvimport.CsvFel):
        csvimport.las_csv("bara,rubriker\n")
    assert csvimport.falt_namn("Färdig datum", 1) == "Fardig_datum"
    assert csvimport.falt_namn("2024", 3) == "f_2024" and csvimport.falt_namn("???", 4) == "kolumn_4"
    assert csvimport.samling_fran_filnamn("rapporter_rows.csv") == "rapporter"
    assert csvimport.samling_fran_filnamn("Felanmalan_export (1).csv") == "Felanmalan"


# ---- endpointen ------------------------------------------------------------------------
_STORE_PY = pathlib.Path(__file__).resolve().parents[2] / "formai-data" / "app" / "store.py"
AGARE = "agare.csv@exempelby.se"
ANNAN = "annan.csv@exempelby.se"
client = TestClient(m.app)


@pytest.fixture
def lager(monkeypatch):
    if not _STORE_PY.exists():  # pragma: no cover
        pytest.skip("formai-data saknas bredvid app-sandbox")
    spec = importlib.util.spec_from_file_location("formaidata_store_csv", _STORE_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    store = mod.Store(tempfile.mkdtemp(prefix="csv-data-"))
    anrop = []

    async def proxy(method, pid, path, key, params=None, json_body=None, extra_headers=None):
        anrop.append((method, path, len((json_body or {}).get("operationer") or []),
                      (extra_headers or {}).get("X-Forma-Skapare")))
        assert path == "_batch"
        try:
            return 200, {"resultat": store.batch(pid, json_body["operationer"],
                                                 skapad_av=(extra_headers or {}).get("X-Forma-Skapare"))}
        except mod.Schemafel as e:
            return 422, {"detail": e.fel}

    async def scheman(pid):
        return {}

    async def is_admin(mail):
        return False
    monkeypatch.setattr(dataimport.hd, "proxy", proxy)
    monkeypatch.setattr(dataimport.hd, "scheman", scheman)
    monkeypatch.setattr(policy_client, "is_admin", is_admin)
    klass = {"v": "öppen"}
    monkeypatch.setattr(dataimport, "_dataklass", lambda pid: klass["v"])
    return store, anrop, klass


_nr = iter(range(10_000))


def _app() -> str:
    pid = f"csv-{next(_nr)}"
    reg.upsert(pid, pid, f"pk_{pid}", owner_email=AGARE)
    return pid


def _post(pid, mail=AGARE, **kropp):
    # Som forma-ui:s nginx: admin-nyckeln och den inloggades e-post.
    return client.post(f"/apps/{pid}/dataimport", headers={"X-Admin-Key": "test-admin", "X-Auth-Request-Email": mail},
                       json=kropp)


def test_forhandsgranskning_sparar_inget_och_inlasning_sparar_i_ordning(lager):
    store, anrop, _ = lager
    pid = _app()
    r = _post(pid, samling="rapporter", csv=SUPABASE)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["kan_lasas_in"] and j["antal"] == 3 and j["inlasta"] == 0 and anrop == []
    r = _post(pid, samling="rapporter", csv=SUPABASE, las_in=True)
    assert r.json()["inlasta"] == 3
    poster = store.list(pid, "rapporter", limit=10)
    assert sorted(p["data"]["lekplats"] for p in poster) == ["Fredriksdal", "Ramlösa", "Slottshagen"]
    assert anrop == [("POST", "_batch", 3, AGARE)]


def test_stora_filer_skrivs_hundra_at_gangen(lager):
    store, anrop, _ = lager
    pid = _app()
    text = "namn_pa_sak,nr\n" + "".join(f"sak {i},{i}\n" for i in range(250))
    r = _post(pid, samling="saker", csv=text, las_in=True)
    assert r.json()["inlasta"] == 250 and [a[2] for a in anrop] == [100, 100, 50]


def test_personuppgifter_stoppas_i_oppen_app_men_inte_i_personuppgiftsapp(lager):
    store, anrop, klass = lager
    pid = _app()
    text = "plats,anmalare\nTorget,anna.andersson@exempel.se\n"
    j = _post(pid, samling="anmalningar", csv=text, las_in=True).json()
    assert not j["kan_lasas_in"] and j["inlasta"] == 0 and anrop == []
    assert "anmalare (e-postadress)" in j["stopp"][0] and "öppen" in j["stopp"][0]
    # Ägaren väljer bort kolumnen → går igenom.
    j = _post(pid, samling="anmalningar", csv=text, kolumner=["plats"], las_in=True).json()
    assert j["inlasta"] == 1
    klass["v"] = "personuppgift"
    j = _post(pid, samling="anmalningar", csv=text, las_in=True).json()
    assert j["inlasta"] == 1 and j["stopp"] == []


def test_bara_agaren_och_giltiga_samlingar(lager):
    pid = _app()
    assert _post(pid, mail=ANNAN, samling="x", csv=SUPABASE).status_code == 403
    assert _post(pid, samling="_hemlig", csv=SUPABASE).status_code == 400
    assert _post(pid, samling="x", csv="").status_code == 422
