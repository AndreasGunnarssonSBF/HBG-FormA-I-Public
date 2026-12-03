"""`./rum` (2026-10-20, en pilotanvändare): rum där bara inbjudna läser och skriver.

Varje test vaktar ett lås som SERVERN håller — inte appens gränssnitt. Hade låsen bara
funnits i appen hade vem som helst med åtkomst till appen kunnat läsa alla teams lappar.
"""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import main as m
from app import rum

ADMIN = {"X-Admin-Key": "test-admin"}
VARD = {"X-Auth-Request-Email": "vard.rum@exempelby.se"}
DELTAGARE = {"X-Auth-Request-Email": "deltagare.rum@exempelby.se"}
UTOMSTAENDE = {"X-Auth-Request-Email": "annat.team.rum@exempelby.se"}

client = TestClient(m.app)


async def _fake_provision(project_id):
    return {"project_id": project_id, "project_key": f"pk_{project_id}"}


def _app(pid, monkeypatch):
    # Ingen ägare = alla inloggade kommer åt APPEN — precis läget där rummet måste skydda.
    monkeypatch.setattr(m.hd, "provision", _fake_provision)
    assert client.post(f"/apps/{pid}", json={"title": pid}, headers=ADMIN).status_code == 200


def _rum(pid, dolt=True):
    r = client.post(f"/app/{pid}/rum", headers=VARD, json={
        "namn": "Retro v42", "inbjudna": ["Deltagare.Rum@exempelby.se"], "dolt": dolt})
    assert r.status_code == 200, r.text
    return r.json()["rum"]


def test_bara_inbjudna_ser_rummet(monkeypatch):
    _app("rum-a", monkeypatch)
    rid = _rum("rum-a")["id"]
    assert [x["id"] for x in client.get("/app/rum-a/rum", headers=DELTAGARE).json()["rum"]] == [rid]
    assert client.get("/app/rum-a/rum", headers=UTOMSTAENDE).json()["rum"] == []
    # Utomstående får 404 — inte ens att rummet finns avslöjas.
    assert client.get(f"/app/rum-a/rum/{rid}", headers=UTOMSTAENDE).status_code == 404
    assert client.get(f"/app/rum-a/rum/{rid}/poster", headers=UTOMSTAENDE).status_code == 404
    assert client.post(f"/app/rum-a/rum/{rid}/poster", headers=UTOMSTAENDE,
                       json={"data": {"text": "smyg"}}).status_code == 404


def test_dolt_lage_visar_bara_egna_tills_vardet_visar(monkeypatch):
    _app("rum-b", monkeypatch)
    rid = _rum("rum-b")["id"]
    client.post(f"/app/rum-b/rum/{rid}/poster", headers=VARD, json={"data": {"text": "värdens"}})
    client.post(f"/app/rum-b/rum/{rid}/poster", headers=DELTAGARE, json={"data": {"text": "min"}})

    d = client.get(f"/app/rum-b/rum/{rid}/poster", headers=DELTAGARE).json()
    assert d["lage"] == "dolt"
    assert [p["data"]["text"] for p in d["poster"]] == ["min"]
    assert d["dolda"] == 1 and d["skribenter"] == 2
    # Värden ser inte heller andras lappar innan de visas.
    assert [p["data"]["text"] for p in client.get(
        f"/app/rum-b/rum/{rid}/poster", headers=VARD).json()["poster"]] == ["värdens"]

    # Deltagaren får inte vända på läget.
    assert client.put(f"/app/rum-b/rum/{rid}", headers=DELTAGARE, json={"lage": "visat"}).status_code == 403
    assert client.put(f"/app/rum-b/rum/{rid}", headers=VARD, json={"lage": "visat"}).status_code == 200
    d = client.get(f"/app/rum-b/rum/{rid}/poster", headers=DELTAGARE).json()
    assert sorted(p["data"]["text"] for p in d["poster"]) == ["min", "värdens"]


def test_forfattaren_lamnas_aldrig_ut(monkeypatch):
    _app("rum-c", monkeypatch)
    rid = _rum("rum-c", dolt=False)["id"]
    client.post(f"/app/rum-c/rum/{rid}/poster", headers=DELTAGARE, json={"data": {"text": "x"}})
    for h in (VARD, DELTAGARE):
        p = client.get(f"/app/rum-c/rum/{rid}/poster", headers=h).json()["poster"][0]
        assert "av" not in p and "deltagare.rum" not in str(p)
        assert p["egen"] is (h is DELTAGARE)


def test_bara_forfattaren_andrar_och_vard_eller_forfattare_tar_bort(monkeypatch):
    _app("rum-d", monkeypatch)
    rid = _rum("rum-d", dolt=False)["id"]
    pid = client.post(f"/app/rum-d/rum/{rid}/poster", headers=DELTAGARE,
                      json={"data": {"text": "a"}}).json()["post"]["id"]
    assert client.put(f"/app/rum-d/rum/{rid}/poster/{pid}", headers=VARD,
                      json={"data": {"text": "b"}}).status_code == 403
    assert client.put(f"/app/rum-d/rum/{rid}/poster/{pid}", headers=DELTAGARE,
                      json={"data": {"text": "b"}}).json()["post"]["data"]["text"] == "b"
    assert client.delete(f"/app/rum-d/rum/{rid}/poster/{pid}", headers=VARD).status_code == 200


def test_bara_varden_styr_rummet_och_tillstandet_syns_for_alla(monkeypatch):
    _app("rum-e", monkeypatch)
    rid = _rum("rum-e")["id"]
    assert client.put(f"/app/rum-e/rum/{rid}", headers=DELTAGARE,
                      json={"tillstand": {"summering": "x"}}).status_code == 403
    client.put(f"/app/rum-e/rum/{rid}", headers=VARD, json={"tillstand": {"summering": "klar"}})
    assert client.get(f"/app/rum-e/rum/{rid}", headers=DELTAGARE).json()["rum"]["tillstand"] == {"summering": "klar"}
    # Ta bort en inbjuden → personen kommer inte in längre.
    client.put(f"/app/rum-e/rum/{rid}", headers=VARD, json={"inbjudna": []})
    assert client.get(f"/app/rum-e/rum/{rid}", headers=DELTAGARE).status_code == 404
    assert client.delete(f"/app/rum-e/rum/{rid}", headers=DELTAGARE).status_code == 404
    assert client.delete(f"/app/rum-e/rum/{rid}", headers=VARD).json()["raderat"] is True
    assert client.get(f"/app/rum-e/rum/{rid}", headers=VARD).status_code == 404


def test_gallring_raderar_utgangna_rum(monkeypatch):
    _app("rum-f", monkeypatch)
    r = _rum("rum-f")
    rid = r["id"]
    slut = datetime.fromisoformat(r["raderas"])
    assert timedelta(days=29) < slut - datetime.now(timezone.utc) <= timedelta(days=30)
    client.post(f"/app/rum-f/rum/{rid}/poster", headers=VARD, json={"data": {"text": "t"}})
    rum.gallra(slut - timedelta(seconds=1))                           # strax före slutdatum
    assert client.get(f"/app/rum-f/rum/{rid}", headers=VARD).status_code == 200
    assert rum.gallra(slut + timedelta(seconds=1), torr=True) >= 1   # torrkörning raderar inget
    assert client.get(f"/app/rum-f/rum/{rid}", headers=VARD).status_code == 200
    assert rum.gallra(slut + timedelta(seconds=1)) >= 1
    assert client.get(f"/app/rum-f/rum/{rid}", headers=VARD).status_code == 404


def test_radera_appen_tar_med_sig_rummen(monkeypatch):
    _app("rum-g", monkeypatch)
    _rum("rum-g")
    client.delete("/apps/rum-g", headers=ADMIN)
    assert rum.radera_appens_rum("rum-g") == 0     # redan borta


def test_utkastet_nar_samma_rum(monkeypatch):
    _app("rum-h", monkeypatch)
    rid = _rum("rum-h")["id"]
    r = client.get(f"/app/rum-h/_utkast/rum/{rid}", headers=DELTAGARE)
    assert r.status_code == 200 and r.json()["rum"]["id"] == rid


def test_ogiltig_inbjudan_och_for_stor_post(monkeypatch):
    _app("rum-i", monkeypatch)
    assert client.post("/app/rum-i/rum", headers=VARD,
                       json={"namn": "x", "inbjudna": ["inte en adress"]}).status_code == 422
    rid = _rum("rum-i")["id"]
    assert client.post(f"/app/rum-i/rum/{rid}/poster", headers=VARD,
                       json={"data": {"text": "x" * 5000}}).status_code == 422


# ---- Länkläget (2026-11-17, PLAN_rum_lanklage.md) ----------------------------

def _lankrum(pid):
    r = client.post(f"/app/{pid}/rum", headers=VARD, json={"namn": "Teams-retro", "lank": True})
    assert r.status_code == 200, r.text
    return r.json()["rum"]


def _ga_med(pid, rid, kod, h=UTOMSTAENDE):
    return client.post(f"/app/{pid}/rum/{rid}/ga-med", headers=h, json={"kod": kod})


def test_lankkod_slapper_in_och_sedan_ar_man_medlem(monkeypatch):
    _app("rum-l1", monkeypatch)
    r = _lankrum("rum-l1")
    rid, kod = r["id"], r["lankkod"]
    assert r["lank"] is True and len(kod) >= 20
    assert client.get(f"/app/rum-l1/rum/{rid}", headers=UTOMSTAENDE).status_code == 404   # inte med än
    g = _ga_med("rum-l1", rid, kod)
    assert g.status_code == 200 and g.json()["rum"]["id"] == rid
    assert _ga_med("rum-l1", rid, kod).status_code == 200                                  # två gånger = ok
    assert [x["id"] for x in client.get("/app/rum-l1/rum", headers=UTOMSTAENDE).json()["rum"]] == [rid]
    # Efter anslutning fungerar posterna precis som för inbjudna — och författaren syns aldrig.
    client.post(f"/app/rum-l1/rum/{rid}/poster", headers=UTOMSTAENDE, json={"data": {"text": "lapp"}})
    client.put(f"/app/rum-l1/rum/{rid}", headers=VARD, json={"lage": "visat"})
    p = client.get(f"/app/rum-l1/rum/{rid}/poster", headers=VARD).json()["poster"][0]
    assert p["data"]["text"] == "lapp" and "av" not in p and "annat.team" not in str(p)
    # Värden går "med" i sitt eget rum utan att bli dubbel medlem.
    assert _ga_med("rum-l1", rid, kod, VARD).status_code == 200
    assert client.get(f"/app/rum-l1/rum/{rid}", headers=VARD).json()["rum"]["inbjudna"] == [
        "annat.team.rum@exempelby.se"]


def test_fel_kod_stangd_lank_och_vanligt_rum_ger_404(monkeypatch):
    _app("rum-l2", monkeypatch)
    r = _lankrum("rum-l2")
    rid = r["id"]
    for kod in ("fel", "", None, r["lankkod"] + "x", {"kod": 1}):
        assert _ga_med("rum-l2", rid, kod).status_code == 404
    assert _ga_med("rum-l2", "finnsinte", r["lankkod"]).status_code == 404
    # Rätt kod till ett ANNAT rum hjälper inte.
    vanligt = _rum("rum-l2")
    assert vanligt["lank"] is False and vanligt["lankkod"] is None
    assert _ga_med("rum-l2", vanligt["id"], r["lankkod"]).status_code == 404
    assert _ga_med("rum-l2", vanligt["id"], "").status_code == 404
    # Rätt rum men annan app → finns inte.
    _app("rum-l2b", monkeypatch)
    assert _ga_med("rum-l2b", rid, r["lankkod"]).status_code == 404


def test_stang_och_rotera_lanken_befintliga_finns_kvar(monkeypatch):
    _app("rum-l3", monkeypatch)
    r = _lankrum("rum-l3")
    rid, gammal = r["id"], r["lankkod"]
    assert _ga_med("rum-l3", rid, gammal, DELTAGARE).status_code == 200
    # Deltagaren får inte styra länken.
    assert client.put(f"/app/rum-l3/rum/{rid}", headers=DELTAGARE, json={"ny_lank": True}).status_code == 403

    ny = client.put(f"/app/rum-l3/rum/{rid}", headers=VARD, json={"ny_lank": True}).json()["rum"]["lankkod"]
    assert ny and ny != gammal
    assert _ga_med("rum-l3", rid, gammal).status_code == 404                       # gamla länken död
    assert client.get(f"/app/rum-l3/rum/{rid}", headers=DELTAGARE).status_code == 200  # men hon är kvar

    stangd = client.put(f"/app/rum-l3/rum/{rid}", headers=VARD, json={"lank": False}).json()["rum"]
    assert stangd["lank"] is False and stangd["lankkod"] is None
    assert _ga_med("rum-l3", rid, ny).status_code == 404
    assert client.get(f"/app/rum-l3/rum/{rid}", headers=DELTAGARE).status_code == 200

    oppnad = client.put(f"/app/rum-l3/rum/{rid}", headers=VARD, json={"lank": True}).json()["rum"]
    assert oppnad["lank"] is True and oppnad["lankkod"] not in (None, gammal, ny)
    assert _ga_med("rum-l3", rid, oppnad["lankkod"]).status_code == 200
    # lank=True på ett rum som redan har länk byter INTE kod (då hade delade länkar dött).
    igen = client.put(f"/app/rum-l3/rum/{rid}", headers=VARD, json={"lank": True}).json()["rum"]
    assert igen["lankkod"] == oppnad["lankkod"]


def test_bara_varden_ser_koden_och_adresserna(monkeypatch):
    _app("rum-l4", monkeypatch)
    r = _lankrum("rum-l4")
    rid, kod = r["id"], r["lankkod"]
    _ga_med("rum-l4", rid, kod, DELTAGARE)
    _ga_med("rum-l4", rid, kod, UTOMSTAENDE)
    for h in (DELTAGARE, UTOMSTAENDE):
        for x in (client.get(f"/app/rum-l4/rum/{rid}", headers=h).json()["rum"],
                  client.get("/app/rum-l4/rum", headers=h).json()["rum"][0],
                  _ga_med("rum-l4", rid, kod, h).json()["rum"]):
            assert x["inbjudna"] == [] and x["lankkod"] is None
            assert x["lank"] is True and x["antal_medlemmar"] == 3
            assert "deltagare.rum" not in str(x) and "annat.team" not in str(x)
    v = client.get(f"/app/rum-l4/rum/{rid}", headers=VARD).json()["rum"]
    assert v["lankkod"] == kod
    assert v["inbjudna"] == ["annat.team.rum@exempelby.se", "deltagare.rum@exempelby.se"]


def test_utganget_lankrum_och_fullt_rum(monkeypatch):
    _app("rum-l5", monkeypatch)
    r = _lankrum("rum-l5")
    rid, kod = r["id"], r["lankkod"]
    monkeypatch.setattr(rum, "_nu", lambda: datetime.fromisoformat(r["raderas"]) + timedelta(seconds=1))
    assert _ga_med("rum-l5", rid, kod).status_code == 404
    monkeypatch.undo()
    _app("rum-l5b", monkeypatch)
    r = _lankrum("rum-l5b")
    monkeypatch.setattr(rum, "MAX_INBJUDNA", 1)
    assert _ga_med("rum-l5b", r["id"], r["lankkod"], DELTAGARE).status_code == 200
    assert _ga_med("rum-l5b", r["id"], r["lankkod"], UTOMSTAENDE).status_code == 422


def test_gammal_databas_utan_lankkod_migreras(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr(rum.settings, "apps_dir", str(tmp_path))
    gammal = sqlite3.connect(tmp_path / "_rum.db")
    gammal.executescript(
        """CREATE TABLE rum(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, namn TEXT NOT NULL,
               vard TEXT NOT NULL, lage TEXT NOT NULL, tillstand TEXT,
               skapad TEXT NOT NULL, raderas TEXT NOT NULL);
           INSERT INTO rum VALUES('r1','app-x','Gammal','v@exempelby.se','dolt',NULL,
               '2026-11-01T00:00:00+00:00','2099-01-01T00:00:00+00:00');""")
    gammal.commit()
    gammal.close()
    x = rum.hamta("app-x", "r1", "v@exempelby.se")
    assert x["namn"] == "Gammal" and x["lank"] is False and x["lankkod"] is None
    assert rum.ga_med("app-x", "r1", "ny@exempelby.se", "vad som helst") is None


def test_ga_med_kraver_inloggning(monkeypatch):
    _app("rum-l6", monkeypatch)
    r = _lankrum("rum-l6")
    assert client.post(f"/app/rum-l6/rum/{r['id']}/ga-med", json={"kod": r["lankkod"]}).status_code in (401, 403)


def test_byggprompten_kanner_till_rum():
    from app import generate
    for lane in (False, True):
        p = generate._system_prompt(lane)
        assert "RUM (bara inbjudna" in p and "POST ./rum" in p
        assert "gardin, inte ett lås" in p
        # Länkläget: gå med före GET, och aldrig tyst tillbaka till en sparad session
        # (det var exakt Reflektions fel 2026-11-17).
        assert "./rum/<id>/ga-med" in p and "kod=<lankkod>" in p
        assert "Fall ALDRIG tyst tillbaka" in p
