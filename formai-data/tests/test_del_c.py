"""Del C (2026-11-20): jämförelser, fritext, sammanställning, schema och batch i ./data.
Varje test vaktar också att behörighetsfiltret (bara_skapad_av/kraver_skapad_av) gäller."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import main as m
from app.store import Fragefel, Schemafel, Store, tolka_villkor


@pytest.fixture
def s(tmp_path):
    st = Store(str(tmp_path))
    for i, (status, belopp, datum, text, vem) in enumerate([
        ("ny", 50, "2026-01-10", "Bygglov för carport", "anna@x.se"),
        ("pågår", 150, "2026-02-03", "Bygglov för altan", "bo@x.se"),
        ("klar", 300, "2026-02-20", "Strandskydd vid sjön", "anna@x.se"),
        ("ny", 1200, "2026-03-01", "Förhandsbesked för villa", "bo@x.se"),
    ]):
        st.create("p", "arenden", {"nr": i, "status": status, "belopp": belopp,
                                   "datum": datum, "text": text}, skapad_av=vem)
    return st


def nr(rader):
    return sorted(r["data"]["nr"] for r in rader)


def test_jamforelser_och_intervall(s):
    v = tolka_villkor
    assert nr(s.list("p", "arenden", villkor=v({"belopp__gt": "100"}))) == [1, 2, 3]
    assert nr(s.list("p", "arenden", villkor=v({"belopp__gte": "150", "belopp__lt": "1000"}))) == [1, 2]
    assert nr(s.list("p", "arenden", villkor=v({"datum__gte": "2026-02-01", "datum__lte": "2026-02-28"}))) == [1, 2]
    assert nr(s.list("p", "arenden", villkor=v({"status__in": "ny,pågår"}))) == [0, 1, 3]
    assert nr(s.list("p", "arenden", villkor=v({"status__ne": "ny"}))) == [1, 2]
    assert nr(s.list("p", "arenden", villkor=v({"text__contains": "BYGGLOV"}))) == [0, 1]
    assert nr(s.list("p", "arenden", villkor=v({"status": "ny"}))) == [0, 3]      # likhet som förut


def test_id_in_och_falt_med_dubbelt_understreck(s):
    alla = s.list("p", "arenden")
    ids = ",".join(r["id"] for r in alla if r["data"]["nr"] in (1, 2))
    assert nr(s.list("p", "arenden", villkor=tolka_villkor({"id__in": ids}))) == [1, 2]
    # Okänd "operator" = ett vanligt fältnamn (bakåtkompatibelt).
    assert tolka_villkor({"a__b": "1"}) == [("a__b", "eq", 1)]
    with pytest.raises(Fragefel):
        tolka_villkor({"x__in": ",".join(str(i) for i in range(300))})


def test_injektion_i_falt_och_varden_gar_inte(s):
    v = tolka_villkor({"belopp) OR 1=1 --__gt": "0", "status": "x' OR '1'='1"})
    assert s.list("p", "arenden", villkor=v) == []


def test_fritext_med_fts_och_prefix(s):
    assert nr(s.list("p", "arenden", sok="bygglov")) == [0, 1]
    assert nr(s.list("p", "arenden", sok="bygg altan")) == [1]              # alla ord, prefix
    assert nr(s.list("p", "arenden", sok="forhandsbesked")) == [3]          # diakritik ignoreras
    assert s.list("p", "arenden", sok='" OR 1 --') == []                    # ingen FTS-syntax från appen
    # Ändring och radering hålls i synk.
    r = s.list("p", "arenden", sok="strandskydd")[0]
    s.update("p", "arenden", r["id"], {**r["data"], "text": "Dispens"})
    assert s.list("p", "arenden", sok="strandskydd") == []
    assert len(s.list("p", "arenden", sok="dispens")) == 1
    s.delete("p", "arenden", r["id"])
    assert s.list("p", "arenden", sok="dispens") == []


def test_fritext_respekterar_behorigheten(s):
    assert nr(s.list("p", "arenden", sok="bygglov", bara_skapad_av="anna@x.se")) == [0]


def test_fts_byggs_for_gammal_databas(tmp_path):
    db = tmp_path / "gammal.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE records(id TEXT PRIMARY KEY, collection TEXT NOT NULL, "
                "data TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    con.execute("""INSERT INTO records VALUES('r1','c','{"t": "gammal post om bygglov"}','t','t')""")
    con.commit()
    con.close()
    assert [r["id"] for r in Store(str(tmp_path)).list("gammal", "c", sok="bygglov")] == ["r1"]


def test_sammanstallning(s):
    r = s.sammanstall("p", "arenden", grupp="status", matt={"summa": ["belopp"], "max": ["belopp"]})
    g = {x["grupp"]: x for x in r["grupper"]}
    assert r["totalt"] == 4 and g["ny"]["antal"] == 2 and g["ny"]["summa"]["belopp"] == 1250
    assert g["klar"]["max"]["belopp"] == 300
    per_manad = s.sammanstall("p", "arenden", grupp="datum:manad", matt={"medel": ["belopp"]})
    assert {x["grupp"]: x["antal"] for x in per_manad["grupper"]} == {"2026-01": 1, "2026-02": 2, "2026-03": 1}
    utan_grupp = s.sammanstall("p", "arenden", matt={"summa": ["belopp"]})
    assert utan_grupp["grupper"] == [{"grupp": None, "antal": 4, "summa": {"belopp": 1700}}]
    filtrerad = s.sammanstall("p", "arenden", grupp="status", villkor=tolka_villkor({"belopp__gt": "100"}))
    assert filtrerad["totalt"] == 3
    with pytest.raises(Fragefel):
        s.sammanstall("p", "arenden", grupp="datum:vecka")


def test_sammanstallning_med_egna_raknar_bara_egna(s):
    r = s.sammanstall("p", "arenden", grupp="status", matt={"summa": ["belopp"]}, bara_skapad_av="anna@x.se")
    assert r["totalt"] == 2 and sum(g["summa"]["belopp"] for g in r["grupper"]) == 350
    assert s.sammanstall("tom", "x") == {"grupper": [], "totalt": 0}


SCHEMA = {"arenden": {"falt": {
    "titel": {"typ": "text", "krav": True, "max": 20},
    "belopp": {"typ": "tal", "min": 0},
    "status": {"typ": "text", "val": ["ny", "klar"], "standard": "ny"},
    "datum": {"typ": "datum"},
    "diarienr": {"typ": "text"},
}, "unik": ["diarienr"]}}


def test_schema_validerar_och_fyller_standard(tmp_path):
    st = Store(str(tmp_path))
    st.satt_scheman("p", SCHEMA)
    r = st.create("p", "arenden", {"titel": "Ett", "belopp": 5, "diarienr": "A-1", "extra": "tillåtet"})
    assert r["data"]["status"] == "ny" and r["data"]["extra"] == "tillåtet"
    with pytest.raises(Schemafel) as e:
        st.create("p", "arenden", {"belopp": -1, "status": "okänd", "datum": "igår"})
    assert len(e.value.fel) == 4 and any("titel måste fyllas i" in f for f in e.value.fel)
    with pytest.raises(Schemafel) as e:
        st.create("p", "arenden", {"titel": "Två", "diarienr": "A-1"})
    assert "redan" in e.value.fel[0]
    assert st.update("p", "arenden", r["id"], {**r["data"], "titel": "Nytt namn"})  # samma diarienr, samma post
    with pytest.raises(Schemafel):
        st.update("p", "arenden", r["id"], {"titel": "x" * 30})
    st.create("p", "annat", {"vad": "som helst"})                                   # samling utan schema
    assert st.scheman("p")["arenden"]["unik"] == ["diarienr"]
    st.satt_scheman("p", {})
    assert st.scheman("p") == {} and st.create("p", "arenden", {})                  # borttaget = som förut


def test_ogiltigt_schema_avvisas(tmp_path):
    st = Store(str(tmp_path))
    for fel in ({"a": {"falt": {"x": {"typ": "hittepa"}}}}, {"a": {"falt": {"x y": "text"}}},
                {"a": {"falt": {"x": "text"}, "unik": ["y"]}}):
        with pytest.raises(Fragefel):
            st.satt_scheman("p", fel)


def test_batch_allt_eller_inget(s):
    alla = {r["data"]["nr"]: r for r in s.list("p", "arenden")}
    res = s.batch("p", [
        {"op": "skapa", "samling": "arenden", "data": {"nr": 9}},
        {"op": "andra", "samling": "arenden", "id": alla[0]["id"], "data": {"nr": 0, "status": "klar"}},
        {"op": "radera", "samling": "arenden", "id": alla[3]["id"]},
    ], skapad_av="anna@x.se")
    assert [r["op"] for r in res] == ["skapa", "andra", "radera"]
    assert nr(s.list("p", "arenden")) == [0, 1, 2, 9]
    fore = nr(s.list("p", "arenden"))
    with pytest.raises(LookupError):
        s.batch("p", [{"op": "skapa", "samling": "arenden", "data": {"nr": 10}},
                      {"op": "radera", "samling": "arenden", "id": "finns-inte"}])
    assert nr(s.list("p", "arenden")) == fore                                       # rollback
    with pytest.raises(LookupError):   # kraver_skapad_av: bo får inte radera annas post
        s.batch("p", [{"op": "radera", "samling": "arenden", "id": alla[0]["id"], "kraver_skapad_av": "bo@x.se"}])
    with pytest.raises(Fragefel):
        s.batch("p", [])
    with pytest.raises(Fragefel):
        s.batch("p", [{"op": "skapa", "samling": "x"}] * 101)


def test_batch_rullar_tillbaka_vid_schemafel(tmp_path):
    st = Store(str(tmp_path))
    st.satt_scheman("p", SCHEMA)
    with pytest.raises(Schemafel) as e:
        st.batch("p", [{"op": "skapa", "samling": "arenden", "data": {"titel": "ok"}},
                       {"op": "skapa", "samling": "arenden", "data": {}}])
    assert e.value.fel[0].startswith("Operation 2:") and st.list("p", "arenden") == []


def test_api(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "store", Store(str(tmp_path)))
    monkeypatch.setattr(m.settings, "require_project_key", False)
    monkeypatch.setattr(m.settings, "master_key", "hemlig")
    c = TestClient(m.app)
    for b in (10, 20, 30):
        assert c.post("/v1/p/k", json={"b": b, "t": f"post {b}"}).status_code == 200
    assert [r["data"]["b"] for r in c.get("/v1/p/k?b__gte=20&order=b&order_dir=asc").json()["records"]] == [20, 30]
    assert len(c.get("/v1/p/k?q=post").json()["records"]) == 3
    assert c.get("/v1/p/k?b__in=").status_code == 400
    sam = c.get("/v1/p/k/_sammanstall?summa=b").json()
    assert sam["totalt"] == 3 and sam["grupper"][0]["summa"]["b"] == 60
    # Schema: bara med admin-nyckeln.
    assert c.put("/v1/admin/projects/p/scheman", json={"scheman": {"k": {"falt": {"b": "heltal"}}}}).status_code == 401
    assert c.put("/v1/admin/projects/p/scheman", headers={"X-Admin-Key": "hemlig"},
                 json={"scheman": {"k": {"falt": {"b": {"typ": "heltal", "krav": True}}}}}).status_code == 200
    r = c.post("/v1/p/k", json={"b": "tio"})
    assert r.status_code == 422 and r.json()["fel"] == ["b ska vara ett heltal."]
    assert "kunde inte sparas" in r.json()["detail"]
    ett = c.get("/v1/p/k").json()["records"][0]
    assert c.put(f"/v1/p/k/{ett['id']}", json={}).status_code == 422
    assert c.post("/v1/p/_batch", json={"operationer": [{"op": "skapa", "samling": "k", "data": {"b": 1}},
                                                         {"op": "skapa", "samling": "k", "data": {}}]}).status_code == 422
    assert len(c.get("/v1/p/k").json()["records"]) == 3
    ok = c.post("/v1/p/_batch", json={"operationer": [{"op": "skapa", "samling": "k", "data": {"b": 4}}]},
                headers={"X-Forma-Skapare": "anna@x.se"})
    assert ok.status_code == 200 and ok.json()["resultat"][0]["op"] == "skapa"
