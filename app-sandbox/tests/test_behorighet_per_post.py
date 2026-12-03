"""Behörighet per post (2026-11-20, PLAN_behorighet_per_post_och_extern_proxy.md del A).

Varje test vaktar ett lås som SERVERN håller, inte appens gränssnitt. formai-data körs på
riktigt: den fejkade proxyn anropar formai-datas `Store` och tolkar headrarna precis som
formai-data/app/main.py gör.
"""
from __future__ import annotations

import importlib.util
import pathlib
import tempfile

import pytest
from fastapi.testclient import TestClient

from app import main as m
from app import behorighet, policy_client
from app._common import reg
from app.routers import runtime

_STORE_PY = pathlib.Path(__file__).resolve().parents[2] / "formai-data" / "app" / "store.py"
if not _STORE_PY.exists():  # pragma: no cover - sviten körs utan resten av repot
    pytest.skip("formai-data saknas bredvid app-sandbox", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("formaidata_store_for_test", _STORE_PY)
_store_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_store_mod)

ADMIN_KEY = {"X-Admin-Key": "test-admin"}
AGARE = "agare.bpp@exempelby.se"
ROLL = "handlaggare.bpp@exempelby.se"     # se_alla + hantera
LASARE = "lasare.bpp@exempelby.se"        # bara se_alla
VANLIG = "vanlig.bpp@exempelby.se"
ADMIN = "admin.bpp@exempelby.se"
UTOMSTAENDE = "annan.bpp@exempelby.se"   # ingen åtkomst till appen alls

client = TestClient(m.app)


def h(mail: str) -> dict:
    return {"X-Auth-Request-Email": mail}


class FejkHbgData:
    """formai-data i minnet, med samma headertolkning som formai-data/app/main.py."""

    def __init__(self) -> None:
        self.store = _store_mod.Store(tempfile.mkdtemp(prefix="bpp-data-"))
        self.headrar: list[dict] = []
        self.batchar: list = []

    async def proxy(self, method, pid, path, key, params=None, json_body=None, extra_headers=None):
        hd = dict(extra_headers or {})
        self.headrar.append(hd)
        skapare = (hd.get("X-Forma-Skapare") or "").strip().lower() or None
        filt = hd.get("X-Forma-Filter-Skapare")
        vem = (skapare or "") if hd.get("X-Forma-Egen-Vy") == "1" else None
        delar = [d for d in path.split("/") if d]
        s = self.store
        params = {k: str(v) for k, v in (params or {}).items()}
        if delar == ["_collections"]:
            return 200, {"collections": s.collections(pid)}
        if delar == ["_batch"]:
            # Som formai-data: bara operationerna app-sandbox byggt om, skaparen ur headern.
            self.batchar.append(json_body)
            try:
                return 200, {"resultat": s.batch(pid, (json_body or {}).get("operationer"), skapad_av=skapare)}
            except LookupError as e:
                return 404, {"detail": str(e)}
        coll = delar[0]
        villkor = _store_mod.tolka_villkor(params)
        if len(delar) == 2 and delar[1] == "_sammanstall":
            matt = {fn: params[fn].split(",") for fn in ("summa", "medel", "min", "max") if params.get(fn)}
            return 200, s.sammanstall(pid, coll, grupp=params.get("grupp"), matt=matt,
                                      bara_skapad_av=filt, villkor=villkor, sok=params.get("q"))
        if len(delar) == 1:
            if method == "GET":
                return 200, {"records": s.list(pid, coll, limit=int(params.get("limit", 100)),
                                               villkor=villkor, sok=params.get("q"),
                                               bara_skapad_av=filt, vem=vem)}
            return 200, s.create(pid, coll, json_body or {}, skapad_av=skapare, vem=vem)
        rid = delar[1]
        if method == "GET":
            rec = s.get(pid, coll, rid, kraver_skapad_av=filt, vem=vem)
        elif method == "PUT":
            rec = s.update(pid, coll, rid, json_body or {}, kraver_skapad_av=filt, vem=vem)
        else:
            rec = {"deleted": True} if s.delete(pid, coll, rid, kraver_skapad_av=filt) else None
        return (200, rec) if rec is not None else (404, {"detail": "Posten finns inte."})


@pytest.fixture
def data(monkeypatch):
    fejk = FejkHbgData()
    monkeypatch.setattr(runtime.hd, "proxy", fejk.proxy)

    async def _is_admin(mail):
        return (mail or "").lower() == ADMIN
    monkeypatch.setattr(policy_client, "is_admin", _is_admin)
    return fejk


_raknare = iter(range(10_000))


def _app(regel: str | None = None, samling: str = "arenden") -> str:
    """En app som ägs av AGARE och är delad med ROLL, LASARE och VANLIG."""
    pid = f"bpp-{next(_raknare)}"
    reg.upsert(pid, pid, f"pk_{pid}", owner_email=AGARE)
    for mail in (ROLL, LASARE, VANLIG):
        reg.decide_share(reg.request_share(pid, mail, AGARE)["id"], True, ADMIN)
    reg.satt_roll(pid, ROLL, "handläggare", True, True, AGARE)
    reg.satt_roll(pid, LASARE, "läsare", True, False, AGARE)
    if regel:
        reg.satt_regel(pid, samling, regel, AGARE)
    return pid


def _skapa(pid, mail, text, samling="arenden"):
    r = client.post(f"/app/{pid}/data/{samling}", headers=h(mail), json={"text": text})
    return r


def _texter(pid, mail, samling="arenden"):
    r = client.get(f"/app/{pid}/data/{samling}", headers=h(mail))
    assert r.status_code == 200, r.text
    return sorted(x["data"]["text"] for x in r.json()["records"])


# ---- beslutstabellen ---------------------------------------------------------------
@pytest.mark.parametrize("regel,metod,post,se_alla,hantera,vantat", [
    ("delad", "GET", False, False, False, "tillat"),
    ("delad", "DELETE", True, False, False, "tillat"),
    ("alla_laser_egna_andrar", "GET", False, False, False, "tillat"),
    ("alla_laser_egna_andrar", "PUT", True, False, False, "filtrera"),
    ("alla_laser_egna_andrar", "PUT", True, False, True, "tillat"),
    ("alla_laser_roller_andrar", "GET", False, False, False, "tillat"),
    ("alla_laser_roller_andrar", "GET", True, False, False, "tillat"),
    ("alla_laser_roller_andrar", "POST", False, False, False, "nekad"),
    ("alla_laser_roller_andrar", "POST", False, True, False, "nekad"),
    ("alla_laser_roller_andrar", "POST", False, False, True, "tillat"),
    ("alla_laser_roller_andrar", "PUT", True, True, False, "nekad"),
    ("alla_laser_roller_andrar", "DELETE", True, False, False, "nekad"),
    ("alla_laser_roller_andrar", "PUT", True, False, True, "tillat"),
    ("egna", "GET", False, False, False, "filtrera"),
    ("egna", "GET", True, True, False, "tillat"),
    ("egna", "POST", False, False, False, "tillat"),
    ("egna", "DELETE", True, False, False, "filtrera"),
    ("inlamning", "GET", False, False, False, "tom"),
    ("inlamning", "GET", True, False, False, "finns_inte"),
    ("inlamning", "POST", False, False, False, "tillat"),
    ("inlamning", "PUT", True, True, False, "finns_inte"),
    ("inlamning", "PUT", True, False, True, "tillat"),
    ("bara_roller", "POST", False, True, False, "nekad"),
    ("bara_roller", "POST", False, False, True, "tillat"),
    ("bara_roller", "GET", False, False, False, "tom"),
    ("hittepa", "GET", False, True, True, "nekad"),
])
def test_beslut(regel, metod, post, se_alla, hantera, vantat):
    assert behorighet.beslut(regel, metod, post, se_alla, hantera).utfall == vantat


# ---- delad: byte för byte som i dag --------------------------------------------------
def test_delad_beter_sig_som_forut(data):
    pid = _app()
    r = _skapa(pid, VANLIG, "a")
    assert r.status_code == 200
    rec = r.json()
    assert set(rec) == {"id", "collection", "data", "created_at", "updated_at"}
    assert _texter(pid, AGARE) == ["a"]
    assert client.put(f"/app/{pid}/data/arenden/{rec['id']}", headers=h(ROLL),
                      json={"text": "b"}).json()["data"] == {"text": "b"}
    one = client.get(f"/app/{pid}/data/arenden/{rec['id']}", headers=h(AGARE)).json()
    assert set(one) == {"id", "collection", "data", "created_at", "updated_at"}
    assert client.delete(f"/app/{pid}/data/arenden/{rec['id']}", headers=h(LASARE)).json() == {"deleted": True}
    # Den som inte har åtkomst till appen kommer fortfarande inte in.
    assert client.get(f"/app/{pid}/data/arenden", headers=h(UTOMSTAENDE)).status_code == 403
    # Skaparen skickas med, men inget filter och ingen egen-vy.
    assert all("X-Forma-Filter-Skapare" not in x and "X-Forma-Egen-Vy" not in x for x in data.headrar)
    assert data.headrar[0]["X-Forma-Skapare"] == VANLIG


# ---- egna --------------------------------------------------------------------------
def test_egna(data):
    pid = _app("egna")
    a = _skapa(pid, VANLIG, "vanligs").json()
    b = _skapa(pid, AGARE, "agarens").json()
    assert a["egen"] is True
    assert _texter(pid, VANLIG) == ["vanligs"]
    assert _texter(pid, AGARE) == ["agarens", "vanligs"]
    assert _texter(pid, LASARE) == ["agarens", "vanligs"]
    # En annans post ser ut som en post som inte finns (GET ger 200 null, som en saknad post).
    assert client.get(f"/app/{pid}/data/arenden/{b['id']}", headers=h(VANLIG)).json() is None
    assert client.get(f"/app/{pid}/data/arenden/{a['id']}", headers=h(VANLIG)).json()["egen"] is True
    assert client.put(f"/app/{pid}/data/arenden/{b['id']}", headers=h(VANLIG),
                      json={"text": "x"}).status_code == 404
    assert client.delete(f"/app/{pid}/data/arenden/{b['id']}", headers=h(VANLIG)).status_code == 404
    assert client.delete(f"/app/{pid}/data/arenden/{b['id']}", headers=h(LASARE)).status_code == 404
    assert client.put(f"/app/{pid}/data/arenden/{a['id']}", headers=h(VANLIG),
                      json={"text": "ny"}).status_code == 200
    assert client.delete(f"/app/{pid}/data/arenden/{a['id']}", headers=h(ROLL)).status_code == 200


def test_forfalskad_skapare_ignoreras(data):
    pid = _app("egna")
    _skapa(pid, AGARE, "agarens")
    r = client.post(f"/app/{pid}/data/arenden?_skapad_av={VANLIG}", headers={
        **h(VANLIG), "X-Forma-Skapare": AGARE, "X-Forma-Filter-Skapare": AGARE},
        json={"text": "smyg", "skapad_av": AGARE})
    assert r.status_code == 200
    assert data.headrar[-1]["X-Forma-Skapare"] == VANLIG
    r = client.get(f"/app/{pid}/data/arenden?skapad_av={AGARE}", headers={
        **h(VANLIG), "X-Forma-Filter-Skapare": AGARE, "X-Forma-Egen-Vy": "0"})
    assert [x["data"]["text"] for x in r.json()["records"]] == ["smyg"]


# ---- alla_laser_egna_andrar -------------------------------------------------------
def test_alla_laser_egna_andrar(data):
    pid = _app("alla_laser_egna_andrar")
    a = _skapa(pid, VANLIG, "vanligs").json()
    b = _skapa(pid, AGARE, "agarens").json()
    assert _texter(pid, VANLIG) == ["agarens", "vanligs"]
    assert client.put(f"/app/{pid}/data/arenden/{b['id']}", headers=h(VANLIG),
                      json={"text": "x"}).status_code == 404
    assert client.put(f"/app/{pid}/data/arenden/{a['id']}", headers=h(VANLIG),
                      json={"text": "ny"}).status_code == 200
    assert client.put(f"/app/{pid}/data/arenden/{a['id']}", headers=h(ROLL),
                      json={"text": "rättad"}).status_code == 200


# ---- alla_laser_roller_andrar -----------------------------------------------------
def test_alla_laser_roller_andrar(data):
    pid = _app("alla_laser_roller_andrar")
    # Bara roller med hantera (och ägaren) lägger till; övriga får 403 med en förklaring.
    assert _skapa(pid, VANLIG, "x").status_code == 403
    assert _skapa(pid, LASARE, "x").status_code == 403
    a = _skapa(pid, AGARE, "agarens").json()
    b = _skapa(pid, ROLL, "rollens").json()
    # Alla läser allt, även en enskild post.
    for mail in (VANLIG, LASARE, ROLL, AGARE):
        assert _texter(pid, mail) == ["agarens", "rollens"]
    assert client.get(f"/app/{pid}/data/arenden/{a['id']}", headers=h(VANLIG)).json()["data"]["text"] == "agarens"
    # Den som ser posten men inte får ändra får 403, inte 404: posten finns ju.
    for mail in (VANLIG, LASARE):
        r = client.put(f"/app/{pid}/data/arenden/{a['id']}", headers=h(mail), json={"text": "x"})
        assert r.status_code == 403 and "roll" in r.json()["detail"]
        assert client.delete(f"/app/{pid}/data/arenden/{b['id']}", headers=h(mail)).status_code == 403
    # Roller med hantera ändrar även andras poster, och ägaren ändrar rollens.
    assert client.put(f"/app/{pid}/data/arenden/{a['id']}", headers=h(ROLL),
                      json={"text": "rättad"}).status_code == 200
    assert client.put(f"/app/{pid}/data/arenden/{b['id']}", headers=h(AGARE),
                      json={"text": "ägaren rättade"}).status_code == 200
    assert _texter(pid, VANLIG) == ["rättad", "ägaren rättade"]
    assert client.delete(f"/app/{pid}/data/arenden/{b['id']}", headers=h(ROLL)).status_code == 200


def test_alla_laser_roller_andrar_batch(data):
    pid = _app("alla_laser_roller_andrar")
    a = _skapa(pid, AGARE, "agarens").json()
    for op in ({"op": "skapa", "samling": "arenden", "data": {"text": "smyg"}},
               {"op": "andra", "samling": "arenden", "id": a["id"], "data": {"text": "smyg"}},
               {"op": "radera", "samling": "arenden", "id": a["id"]}):
        r = client.post(f"/app/{pid}/data/_batch", headers=h(VANLIG), json={"operationer": [op]})
        assert r.status_code == 403, (op["op"], r.status_code, r.text)
    assert _texter(pid, VANLIG) == ["agarens"]


# ---- inlamning ---------------------------------------------------------------------
def test_inlamning(data):
    pid = _app("inlamning")
    a = _skapa(pid, VANLIG, "ansökan").json()
    assert a["egen"] is True
    assert _texter(pid, VANLIG) == []
    assert client.get(f"/app/{pid}/data/arenden/{a['id']}", headers=h(VANLIG)).json() is None
    assert client.put(f"/app/{pid}/data/arenden/{a['id']}", headers=h(VANLIG),
                      json={"text": "x"}).status_code == 404
    assert client.delete(f"/app/{pid}/data/arenden/{a['id']}", headers=h(VANLIG)).status_code == 404
    assert _texter(pid, LASARE) == ["ansökan"]
    assert client.put(f"/app/{pid}/data/arenden/{a['id']}", headers=h(LASARE),
                      json={"text": "x"}).status_code == 404
    assert client.put(f"/app/{pid}/data/arenden/{a['id']}", headers=h(ROLL),
                      json={"text": "handlagd"}).status_code == 200
    assert _texter(pid, AGARE) == ["handlagd"]


# ---- bara_roller ------------------------------------------------------------------
def test_bara_roller(data):
    pid = _app("bara_roller")
    assert _skapa(pid, VANLIG, "x").status_code == 403
    assert _skapa(pid, LASARE, "x").status_code == 403
    assert _skapa(pid, ROLL, "intern").status_code == 200
    assert _texter(pid, VANLIG) == []
    assert _texter(pid, LASARE) == ["intern"]


# ---- admin, okänd regel, _collections, peer ---------------------------------------
def test_admin_ser_allt(data):
    pid = _app("egna")
    _skapa(pid, VANLIG, "vanligs")
    assert _texter(pid, ADMIN) == ["vanligs"]


def test_okand_regel_nekas(data):
    pid = _app()
    con = reg._conn()
    with con:
        con.execute("INSERT INTO samlingsregler(project_id,samling,regel,satt_at) "
                    "VALUES(?,?,?,?)", (pid, "arenden", "hittepa", "t"))
    con.close()
    for mail in (VANLIG, AGARE):
        assert client.get(f"/app/{pid}/data/arenden", headers=h(mail)).status_code == 403
        assert _skapa(pid, mail, "x").status_code == 403


def test_collections_doljer_skyddade_samlingar(data):
    pid = _app("inlamning")
    _skapa(pid, VANLIG, "ansökan")
    _skapa(pid, VANLIG, "öppen", samling="nyheter")
    vanlig = client.get(f"/app/{pid}/data/_collections", headers=h(VANLIG)).json()["collections"]
    assert [c["collection"] for c in vanlig] == ["nyheter"]
    lasare = client.get(f"/app/{pid}/data/_collections", headers=h(LASARE)).json()["collections"]
    assert sorted(c["collection"] for c in lasare) == ["arenden", "nyheter"]


def test_peer_proxyn_foljer_malappens_regler(data):
    mal = _app("egna")
    _skapa(mal, AGARE, "hemlig")
    _skapa(mal, VANLIG, "vanligs")
    kalla = _app()
    r = client.get(f"/app/{kalla}/peer/{mal}/data/arenden", headers=h(VANLIG))
    assert r.status_code == 200
    assert [x["data"]["text"] for x in r.json()["records"]] == ["vanligs"]
    r = client.get(f"/app/{kalla}/peer/{mal}/data/arenden", headers=h(LASARE))
    assert sorted(x["data"]["text"] for x in r.json()["records"]) == ["hemlig", "vanligs"]


# ---- API:t för regler och roller ---------------------------------------------------
def test_api_agaren_satter_regel_och_roll(data):
    pid = _app()
    r = client.put(f"/apps/{pid}/behorighet/samlingar/arenden",
                   headers={**ADMIN_KEY, **h(AGARE)}, json={"regel": "egna"})
    assert r.status_code == 200 and r.json()["regler"] == {"arenden": "egna"}
    r = client.put(f"/apps/{pid}/behorighet/roller/Ny.Person@exempelby.se",
                   headers={**ADMIN_KEY, **h(AGARE)}, json={"roll": "granskare", "se_alla": True})
    assert {"email": "ny.person@exempelby.se", "roll": "granskare", "se_alla": True,
            "hantera": False} in r.json()["roller"]
    v = client.get(f"/apps/{pid}/behorighet", headers={**ADMIN_KEY, **h(ADMIN)}).json()
    assert v["regler"] == {"arenden": "egna"} and "inlamning" in v["mojliga_regler"]
    # Tillbaka till delad tar bort raden helt.
    client.put(f"/apps/{pid}/behorighet/samlingar/arenden",
               headers={**ADMIN_KEY, **h(AGARE)}, json={"regel": "delad"})
    assert reg.regler(pid) == {}
    assert client.delete(f"/apps/{pid}/behorighet/roller/ny.person@exempelby.se",
                         headers={**ADMIN_KEY, **h(AGARE)}).status_code == 200


def test_api_nekar_andra_och_felaktiga_varden(data):
    pid = _app()
    for mail in (VANLIG, ROLL):
        assert client.put(f"/apps/{pid}/behorighet/samlingar/arenden",
                          headers={**ADMIN_KEY, **h(mail)}, json={"regel": "delad"}).status_code == 403
        assert client.get(f"/apps/{pid}/behorighet", headers={**ADMIN_KEY, **h(mail)}).status_code == 403
    assert client.put(f"/apps/{pid}/behorighet/samlingar/arenden",
                      headers=h(AGARE), json={"regel": "egna"}).status_code == 401
    bad = {**ADMIN_KEY, **h(AGARE)}
    assert client.put(f"/apps/{pid}/behorighet/samlingar/arenden", headers=bad,
                      json={"regel": "hittepa"}).status_code == 422
    assert client.put(f"/apps/{pid}/behorighet/samlingar/_files", headers=bad,
                      json={"regel": "egna"}).status_code == 422
    assert client.put(f"/apps/{pid}/behorighet/roller/inte-en-adress", headers=bad,
                      json={"roll": "x"}).status_code == 422


def test_radering_av_app_rensar_regler_och_roller(data):
    pid = _app("egna")
    assert reg.regler(pid) and reg.roller(pid)
    reg.delete(pid)
    assert reg.regler(pid) == {} and reg.roller(pid) == []


# ---- steg 2: ./me med roller och samlingslistan till fliken Behörighet -------------
def test_me_visar_roller_men_ger_inga_nya_rattigheter(data):
    pid = _app("egna")
    for mail, roller, se_alla, hantera in (
        (AGARE, ["ägare"], True, True),
        (ROLL, ["handläggare"], True, True),
        (LASARE, ["läsare"], True, False),
        (VANLIG, [], False, False),
        (ADMIN, ["admin"], True, True),
    ):
        me = client.get(f"/app/{pid}/me", headers=h(mail)).json()
        assert me["email"] == mail
        assert (me["roller"], me["se_alla"], me["hantera"]) == (roller, se_alla, hantera), mail
    # Utan inloggning: inga roller, och fälten finns ändå (appen ska inte krascha).
    me = client.get(f"/app/{pid}/me").json()
    assert me["email"] is None and me["roller"] == [] and me["se_alla"] is False
    # ./me styr bara gränssnittet: den vanliga användaren ser fortfarande bara sitt eget.
    _skapa(pid, AGARE, "ägarens")
    _skapa(pid, VANLIG, "vanligs")
    assert _texter(pid, VANLIG) == ["vanligs"]


def test_fliken_far_samlingar_med_antal_och_regel(data):
    pid = _app("inlamning", samling="ansokningar")
    _skapa(pid, AGARE, "a", samling="bokningar")
    _skapa(pid, VANLIG, "b", samling="bokningar")
    v = client.get(f"/apps/{pid}/behorighet", headers={**ADMIN_KEY, **h(AGARE)}).json()
    # bokningar har poster men ingen regel; ansokningar har en regel men inga poster än.
    assert v["samlingar"] == [
        {"samling": "ansokningar", "antal": 0, "regel": "inlamning"},
        {"samling": "bokningar", "antal": 2, "regel": "delad"},
    ]


def test_fliken_oppnas_aven_om_datalagret_inte_svarar(data, monkeypatch):
    pid = _app("egna")

    async def _nere(*a, **k):
        raise RuntimeError("formai-data nere")
    monkeypatch.setattr(runtime.hd, "proxy", _nere)
    r = client.get(f"/apps/{pid}/behorighet", headers={**ADMIN_KEY, **h(AGARE)})
    assert r.status_code == 200
    assert r.json()["samlingar"] == [{"samling": "arenden", "antal": 0, "regel": "egna"}]


# ---- steg 3: byggprompten föreslår, ägaren bekräftar; kodgranskningen varnar --------
import json  # noqa: E402
import os  # noqa: E402

from app import codereview, generate  # noqa: E402
from app._common import _src_dir  # noqa: E402


def test_forslagsfilen_tolkas_som_otillforlitlig_indata():
    assert behorighet.las_forslag(None) == {"forslag": [], "roller": []}
    assert behorighet.las_forslag("inte json") == {"forslag": [], "roller": []}
    assert behorighet.las_forslag("[1,2]") == {"forslag": [], "roller": []}
    f = behorighet.las_forslag(json.dumps({
        "forslag": [
            {"samling": "ansokningar", "regel": "inlamning", "varfor": "Bara  handläggare\nläser " + "x" * 300},
            {"samling": "ansokningar", "regel": "egna"},          # dubblett
            {"samling": "_files", "regel": "egna"},               # reserverad
            {"samling": "a/b", "regel": "egna"},                  # ogiltigt namn
            {"samling": "kommentarer", "regel": "delad"},         # standard är inget förslag
            {"samling": "x", "regel": "alla_far_allt"},           # okänd regel
            "skräp",
        ],
        "roller": [{"roll": "handläggare", "se_alla": True, "hantera": "ja"}, {"roll": "Handläggare"}, {"roll": ""}],
    }))
    assert [(x["samling"], x["regel"]) for x in f["forslag"]] == [("ansokningar", "inlamning")]
    assert f["forslag"][0]["varfor"].startswith("Bara handläggare läser") and len(f["forslag"][0]["varfor"]) == 200
    assert f["roller"] == [{"roll": "handläggare", "se_alla": True, "hantera": False}]  # bara True räknas


def test_fliken_visar_forslag_som_inte_redan_galler(data):
    pid = _app("egna")                       # arenden har redan egna
    os.makedirs(_src_dir(pid), exist_ok=True)
    with open(os.path.join(_src_dir(pid), behorighet.FORSLAGSFIL), "w", encoding="utf-8") as fh:
        json.dump({"forslag": [{"samling": "arenden", "regel": "egna"},
                               {"samling": "ansokningar", "regel": "inlamning", "varfor": "formulär"}],
                   "roller": [{"roll": "handläggare", "se_alla": True, "hantera": True}]}, fh)
    v = client.get(f"/apps/{pid}/behorighet", headers={**ADMIN_KEY, **h(AGARE)}).json()
    assert v["forslag"]["forslag"] == [{"samling": "ansokningar", "regel": "inlamning", "varfor": "formulär"}]
    assert v["forslag"]["roller"][0]["roll"] == "handläggare"
    # Förslaget aktiverar ingenting.
    assert reg.regel_for(pid, "ansokningar") == "delad"
    utan_fil = _app()
    assert client.get(f"/apps/{utan_fil}/behorighet", headers={**ADMIN_KEY, **h(AGARE)}).json()["forslag"] \
        == {"forslag": [], "roller": []}


def _granska(tmp_path, kod: str, regler=None) -> dict:
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "App.jsx").write_text(kod, encoding="utf-8")
    return codereview.review(str(tmp_path), regler)


def test_kodgranskningen_varnar_for_personfilter_utan_regel(tmp_path):
    kod = "const r = await fetch(`./data/arenden?email=${me.email}`);\n"
    rep = _granska(tmp_path, kod)
    fynd = [f for f in rep["findings"] if f["kind"] == "behorighet"]
    assert rep["verdict"] == "ANMÄRKNING" and len(fynd) == 1 and fynd[0]["severity"] == "MEDEL"
    assert "Mina appar → Behörighet" in fynd[0]["detail"]
    # Med en regel på samlingen håller servern låset → ingen varning (aldrig en blockering).
    assert _granska(tmp_path, kod, {"arenden": "egna"})["verdict"] == "GODKÄND"
    # Filter på något annat än person är inget problem.
    assert _granska(tmp_path, "fetch('./data/arenden?status=klar')\n")["verdict"] == "GODKÄND"


def test_kodgranskningen_noterar_filtrering_i_webblasaren(tmp_path):
    kod = "const mina = poster.filter(p => p.data.email === me.email);\n"
    rep = _granska(tmp_path, kod)
    assert rep["verdict"] == "GODKÄND"  # bara LÅG: kan vara ren vy-logik
    assert [f["severity"] for f in rep["findings"] if f["kind"] == "behorighet"] == ["LÅG"]
    assert not [f for f in _granska(tmp_path, kod, {"arenden": "egna"})["findings"] if f["kind"] == "behorighet"]


def test_byggprompten_lar_ut_serverregeln_inte_gardinen():
    p = generate.FORMA_BUILD_SYSTEM_PROMPT
    assert "BEHÖRIGHET (vem ser vilka poster" in p and behorighet.FORSLAGSFIL in p
    assert "filtrera listan med ?email=" not in p          # det gamla receptet var en gardin
    assert "roller, se_alla, hantera" in p
    for regel in behorighet.REGLER[1:]:
        assert f'"{regel}"' in p


# ---- Del C (steg 6–7): expand, sammanställning och batch följer reglerna ---------
def _post(pid, mail, samling, data):
    r = client.post(f"/app/{pid}/data/{samling}", headers=h(mail), json=data)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_expand_hamtar_relaterade_poster(data):
    pid = _app()
    p1 = _post(pid, AGARE, "personal", {"namn": "Handläggare Ett"})
    _post(pid, AGARE, "arenden", {"text": "a", "handlaggare_id": p1})
    _post(pid, AGARE, "arenden", {"text": "b", "handlaggare_id": "finns-inte"})
    _post(pid, AGARE, "arenden", {"text": "c"})
    r = client.get(f"/app/{pid}/data/arenden?expand=handlaggare_id:personal", headers=h(VANLIG)).json()
    ex = {x["data"]["text"]: x["expanderat"]["handlaggare_id"] for x in r["records"]}
    assert ex["a"]["data"]["namn"] == "Handläggare Ett" and ex["b"] is None and ex["c"] is None
    # En enskild post går också, och expand skickas aldrig vidare till formai-data.
    en = client.get(f"/app/{pid}/data/arenden/{r['records'][-1]['id']}?expand=handlaggare_id:personal",
                    headers=h(VANLIG)).json()
    assert "expanderat" in en


def test_expand_laecker_inte_en_skyddad_samling(data):
    pid = _app()
    reg.satt_regel(pid, "personal", "egna", AGARE)
    ag = _post(pid, AGARE, "personal", {"namn": "Ägarens"})
    va = _post(pid, VANLIG, "personal", {"namn": "Vanligs"})
    _post(pid, VANLIG, "arenden", {"text": "x", "ref": ag})
    _post(pid, VANLIG, "arenden", {"text": "y", "ref": va})
    rader = client.get(f"/app/{pid}/data/arenden?expand=ref:personal", headers=h(VANLIG)).json()["records"]
    ex = {x["data"]["text"]: x["expanderat"]["ref"] for x in rader}
    assert ex["x"] is None and ex["y"]["data"]["namn"] == "Vanligs"        # ägarens post syns inte
    reg.satt_regel(pid, "personal", "inlamning", AGARE)
    rader = client.get(f"/app/{pid}/data/arenden?expand=ref:personal", headers=h(VANLIG)).json()["records"]
    assert all(x["expanderat"]["ref"] is None for x in rader)
    rader = client.get(f"/app/{pid}/data/arenden?expand=ref:personal", headers=h(ROLL)).json()["records"]
    assert all(x["expanderat"]["ref"] for x in rader)                      # se_alla ser båda


def test_sammanstallning_och_sok_foljer_regeln(data):
    pid = _app("egna")
    _post(pid, AGARE, "arenden", {"text": "bygglov ägare", "belopp": 100})
    _post(pid, VANLIG, "arenden", {"text": "bygglov vanlig", "belopp": 5})
    sam = client.get(f"/app/{pid}/data/arenden/_sammanstall?summa=belopp", headers=h(VANLIG)).json()
    assert sam["totalt"] == 1 and sam["grupper"][0]["summa"]["belopp"] == 5
    sam = client.get(f"/app/{pid}/data/arenden/_sammanstall?summa=belopp", headers=h(AGARE)).json()
    assert sam["totalt"] == 2
    assert len(client.get(f"/app/{pid}/data/arenden?q=bygglov", headers=h(VANLIG)).json()["records"]) == 1
    assert len(client.get(f"/app/{pid}/data/arenden?belopp__gt=1", headers=h(VANLIG)).json()["records"]) == 1
    reg.satt_regel(pid, "arenden", "inlamning", AGARE)
    assert client.get(f"/app/{pid}/data/arenden/_sammanstall", headers=h(VANLIG)).json() == \
        {"grupper": [], "totalt": 0}


def test_batch_foljer_reglerna_och_kan_inte_forfalskas(data):
    pid = _app("egna")
    ag = _post(pid, AGARE, "arenden", {"text": "ägarens"})
    eget = _post(pid, VANLIG, "arenden", {"text": "vanligs"})
    # Den vanliga användaren försöker radera ägarens post och smuggla in ett behörighetsfält.
    r = client.post(f"/app/{pid}/data/_batch", headers=h(VANLIG), json={"operationer": [
        {"op": "skapa", "samling": "arenden", "data": {"text": "ny"}},
        {"op": "radera", "samling": "arenden", "id": ag, "kraver_skapad_av": None},
    ]})
    assert r.status_code == 404
    assert data.batchar[-1]["operationer"][1]["kraver_skapad_av"] == VANLIG    # servern satte det
    assert sorted(_texter(pid, AGARE)) == ["vanligs", "ägarens"]               # inget sparades
    r = client.post(f"/app/{pid}/data/_batch", headers=h(VANLIG), json={"operationer": [
        {"op": "andra", "samling": "arenden", "id": eget, "data": {"text": "ändrad"}},
        {"op": "skapa", "samling": "kommentarer", "data": {"t": "hej"}},
    ]})
    assert r.status_code == 200 and [x["op"] for x in r.json()["resultat"]] == ["andra", "skapa"]
    assert _texter(pid, VANLIG) == ["ändrad"]
    reg.satt_regel(pid, "beslut", "bara_roller", AGARE)
    r = client.post(f"/app/{pid}/data/_batch", headers=h(VANLIG),
                    json={"operationer": [{"op": "skapa", "samling": "beslut", "data": {}}]})
    assert r.status_code == 403
    for fel in ({}, {"operationer": []}, {"operationer": [{"op": "hacka", "samling": "x"}]},
                {"operationer": [{"op": "skapa", "samling": "_files"}]}):
        assert client.post(f"/app/{pid}/data/_batch", headers=h(VANLIG), json=fel).status_code == 400
    assert client.get(f"/app/{pid}/data/_batch", headers=h(VANLIG)).status_code in (200, 405)


def test_datamodellen_fran_bygget_blir_schema(monkeypatch, tmp_path):
    import asyncio
    from app import builder, formaidata_client
    skickat = []

    async def _satt(pid, scheman):
        skickat.append((pid, scheman))
        return (400, {"detail": "fel typ"}) if "trasig" in scheman else (200, {"scheman": scheman})
    monkeypatch.setattr(formaidata_client, "satt_scheman", _satt)
    job: dict = {}
    asyncio.run(builder._datamodell("app-x", str(tmp_path), job))
    assert skickat == [] and job == {}                                  # ingen fil: inget rörs
    (tmp_path / builder.DATAMODELLFIL).write_text(json.dumps(
        {"samlingar": {"arenden": {"falt": {"titel": {"typ": "text", "krav": True}}}}}), encoding="utf-8")
    asyncio.run(builder._datamodell("app-x", str(tmp_path), job))
    assert skickat[-1][0] == "app-x" and "arenden" in skickat[-1][1] and job["datamodell"] == "ok"
    (tmp_path / builder.DATAMODELLFIL).write_text('{"samlingar": {"trasig": {}}}', encoding="utf-8")
    asyncio.run(builder._datamodell("app-x", str(tmp_path), job))
    assert job["datamodell"].startswith("fel")
    (tmp_path / builder.DATAMODELLFIL).write_text("inte json", encoding="utf-8")
    asyncio.run(builder._datamodell("app-x", str(tmp_path), job))     # kraschar inte bygget
    assert job["datamodell"].startswith("fel")


def test_fliken_visar_datamodellen(data, monkeypatch):
    from app import formaidata_client

    async def _scheman(pid):
        return {"arenden": {"falt": {"titel": {"typ": "text", "krav": True}}, "unik": []}}
    monkeypatch.setattr(formaidata_client, "scheman", _scheman)
    v = client.get(f"/apps/{_app()}/behorighet", headers={**ADMIN_KEY, **h(AGARE)}).json()
    assert v["datamodell"]["arenden"]["falt"]["titel"]["krav"] is True


def test_byggprompten_lar_ut_det_nya_data_api_t():
    p = generate.FORMA_BUILD_SYSTEM_PROMPT
    for bit in ("__gt", "?q=", "/_sammanstall?grupp=", "expand=", "./data/_batch", "formai-datamodell.json"):
        assert bit in p, bit
