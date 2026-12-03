"""Tester för formai-data-lagret (F-41): CRUD, isolering mellan projekt, nycklar."""
from app.store import Store


def test_crud_roundtrip(tmp_path):
    s = Store(str(tmp_path))
    rec = s.create("proj-a", "ansokningar", {"namn": "Anna", "dagar": 5})
    assert rec["id"] and rec["data"]["namn"] == "Anna"

    got = s.get("proj-a", "ansokningar", rec["id"])
    assert got["data"]["dagar"] == 5

    upd = s.update("proj-a", "ansokningar", rec["id"], {"namn": "Anna", "dagar": 7})
    assert upd["data"]["dagar"] == 7
    assert upd["updated_at"] >= upd["created_at"]

    assert len(s.list("proj-a", "ansokningar")) == 1
    assert s.collections("proj-a") == [{"collection": "ansokningar", "count": 1}]

    assert s.delete("proj-a", "ansokningar", rec["id"]) is True
    assert s.get("proj-a", "ansokningar", rec["id"]) is None


def test_isolation_between_projects(tmp_path):
    s = Store(str(tmp_path))
    s.create("proj-a", "data", {"x": 1})
    s.create("proj-b", "data", {"x": 2})
    a = s.list("proj-a", "data")
    b = s.list("proj-b", "data")
    assert len(a) == 1 and a[0]["data"]["x"] == 1
    assert len(b) == 1 and b[0]["data"]["x"] == 2
    # En apps poster syns aldrig i en annans datalager:
    assert {r["data"]["x"] for r in a}.isdisjoint({r["data"]["x"] for r in b})


def test_project_keys(tmp_path):
    s = Store(str(tmp_path))
    p = s.provision("proj-a")
    assert p["project_key"].startswith("pk_")
    # Idempotent — samma nyckel andra gången:
    assert s.provision("proj-a")["project_key"] == p["project_key"]
    assert s.verify("proj-a", p["project_key"]) is True
    assert s.verify("proj-a", "fel-nyckel") is False
    assert s.verify("proj-a", None) is False
    # Annan projektnyckel gäller inte för proj-a:
    q = s.provision("proj-b")
    assert s.verify("proj-a", q["project_key"]) is False


def test_delete_project(tmp_path):
    s = Store(str(tmp_path))
    s.provision("proj-a")
    s.create("proj-a", "data", {"x": 1})
    assert s.delete_project("proj-a") is True
    assert s.collections("proj-a") == []
    assert s.verify("proj-a", s.provision("proj-a")["project_key"]) is True  # nyprovisionering funkar


def test_unsafe_names_are_sanitised(tmp_path):
    s = Store(str(tmp_path))
    # Slashar/punkter i project_id får inte gå utanför data_dir:
    rec = s.create("../../etc", "col", {"x": 1})
    assert rec["id"]
    assert len(s.list("../../etc", "col")) == 1


# ---- Behörighet per post (2026-11-20) -------------------------------------------
def test_skapare_sparas_men_lamnas_inte_ut(tmp_path):
    s = Store(str(tmp_path))
    rec = s.create("p", "c", {"x": 1}, skapad_av="anna@exempelby.se")
    assert "egen" not in rec and "skapad_av" not in rec
    got = s.get("p", "c", rec["id"])
    assert set(got) == {"id", "collection", "data", "created_at", "updated_at"}
    assert "anna" not in str(s.list("p", "c"))


def test_egen_bara_med_vy(tmp_path):
    s = Store(str(tmp_path))
    a = s.create("p", "c", {"x": 1}, skapad_av="anna@x.se", vem="anna@x.se")
    assert a["egen"] is True
    s.create("p", "c", {"x": 2}, skapad_av="bo@x.se")
    egen = {r["data"]["x"]: r["egen"] for r in s.list("p", "c", vem="anna@x.se")}
    assert egen == {1: True, 2: False}


def test_filter_pa_skapare(tmp_path):
    s = Store(str(tmp_path))
    a = s.create("p", "c", {"x": 1}, skapad_av="anna@x.se")
    b = s.create("p", "c", {"x": 2}, skapad_av="bo@x.se")
    assert [r["data"]["x"] for r in s.list("p", "c", bara_skapad_av="anna@x.se")] == [1]
    assert s.get("p", "c", b["id"], kraver_skapad_av="anna@x.se") is None
    assert s.update("p", "c", b["id"], {"x": 9}, kraver_skapad_av="anna@x.se") is None
    assert s.delete("p", "c", b["id"], kraver_skapad_av="anna@x.se") is False
    assert s.get("p", "c", b["id"])["data"]["x"] == 2          # orörd
    assert s.update("p", "c", a["id"], {"x": 5}, kraver_skapad_av="anna@x.se")["data"]["x"] == 5
    assert s.delete("p", "c", a["id"], kraver_skapad_av="anna@x.se") is True


def test_okand_skapare_matchar_aldrig(tmp_path):
    s = Store(str(tmp_path))
    gammal = s.create("p", "c", {"x": 1})                     # som före kolumnen: NULL
    for vem in ("", "anna@x.se"):
        assert s.list("p", "c", bara_skapad_av=vem) == []
        assert s.update("p", "c", gammal["id"], {"x": 2}, kraver_skapad_av=vem) is None
    assert s.list("p", "c", vem="anna@x.se")[0]["egen"] is False


def test_migrering_av_gammal_databas(tmp_path):
    import sqlite3
    db = tmp_path / "p.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE records(id TEXT PRIMARY KEY, collection TEXT NOT NULL, "
                "data TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    con.execute("INSERT INTO records VALUES('r1','c','{\"x\": 1}','t','t')")
    con.commit()
    con.close()
    s = Store(str(tmp_path))
    assert s.list("p", "c")[0]["data"] == {"x": 1}
    s.create("p", "c", {"x": 2}, skapad_av="anna@x.se")
    assert [r["data"]["x"] for r in s.list("p", "c", bara_skapad_av="anna@x.se")] == [2]


def test_api_headrar(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main as m

    monkeypatch.setattr(m, "store", Store(str(tmp_path)))
    monkeypatch.setattr(m.settings, "require_project_key", False)
    c = TestClient(m.app)
    anna = {"X-Forma-Skapare": "Anna@x.se"}
    bo = {"X-Forma-Skapare": "bo@x.se"}
    r1 = c.post("/v1/p/c", json={"x": 1}, headers=anna).json()
    assert "egen" not in r1                                    # delad: som förut
    c.post("/v1/p/c", json={"x": 2}, headers=bo)
    lista = c.get("/v1/p/c", headers={**anna, "X-Forma-Filter-Skapare": "anna@x.se",
                                      "X-Forma-Egen-Vy": "1"}).json()["records"]
    assert [(r["data"]["x"], r["egen"]) for r in lista] == [(1, True)]
    tom = c.get("/v1/p/c", headers={"X-Forma-Filter-Skapare": ""}).json()["records"]
    assert tom == []
    assert c.delete(f"/v1/p/c/{r1['id']}", headers={"X-Forma-Filter-Skapare": "bo@x.se"}).status_code == 404
    assert c.delete(f"/v1/p/c/{r1['id']}", headers={"X-Forma-Filter-Skapare": "anna@x.se"}).status_code == 200
