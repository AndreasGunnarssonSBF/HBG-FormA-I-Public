"""Serverfunktioner per app, fas 1 (2026-11-22): app/serverfn.py och routers/fn.py.

Grindarna (inloggad, flaggan för ägaren, åtkomst, klass öppen/intern, utkastet bara för ägaren,
taket per minut), körningen (jobbkatalogen, svaret, loggen utan innehåll) och funktionens väg
tillbaka in i plattformen (nyckeln → användaren, bara appens egna vägar). Själva containern
provas på servern (se DRIFTSATTNING_LOGG); här ersätts runnern av en fejk.
"""
from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

AGARE = "agare@exempelby.se"
BESOKARE = "besokare@exempelby.se"
ANNAN = "annan@exempelby.se"
MARKE = "\x1eFORMA_FN_SVAR "
FUNKTION = "export default async (req, plattform) => ({ ok: true });\n"


def H(e):
    return {"X-Auth-Request-Email": e}


def _svar(status=200, typ="json", kropp='{"ok": true}', stage="ok", stderr=""):
    return {"rc": 0, "stage": stage, "stdout": "brus\n" + MARKE + json.dumps(
        {"status": status, "typ": typ, "kropp": kropp}) + "\n", "stderr": stderr, "ms": 300}


@pytest.fixture()
def miljo(tmp_path, monkeypatch):
    from app import policy_client, ratelimit, serverfn
    from app._common import reg, settings

    apps = tmp_path / "apps"
    work = tmp_path / "work"
    apps.mkdir()
    work.mkdir()
    monkeypatch.setattr(settings, "apps_dir", str(apps))
    monkeypatch.setattr(settings, "buildwork_dir", str(work))
    serverfn.nollstall()
    ratelimit.reset()

    agare = {"app-1": AGARE, "app-2": AGARE, "agarlos": None}
    monkeypatch.setattr(reg, "get", lambda pid: {"project_id": pid, "owner_email": agare[pid],
                                                 "project_key": "k"} if pid in agare else None)
    monkeypatch.setattr(reg, "touch", lambda pid: None)
    atkomst = {("app-1", AGARE), ("app-1", BESOKARE), ("app-2", AGARE), ("agarlos", BESOKARE)}
    monkeypatch.setattr(reg, "has_access", lambda pid, mail: (pid, mail) in atkomst)
    monkeypatch.setattr(reg, "rattigheter", lambda pid, mail: {"roller": [], "se_alla": False, "hantera": False})

    flagga = {"pa": {AGARE}}

    async def _har(fid, email):
        return fid == "serverfunktioner" and email in flagga["pa"]

    async def _admin(e):
        return False
    monkeypatch.setattr(policy_client, "har_funktion", _har)
    monkeypatch.setattr(policy_client, "is_admin", _admin)

    sett: list[dict] = []
    svar = {"res": _svar()}

    async def _runner(jobb):
        d = os.path.join(str(work), jobb)
        filer = {}
        for rot, _, fs in os.walk(d):
            for f in fs:
                p = os.path.join(rot, f)
                filer[os.path.relpath(p, d).replace(os.sep, "/")] = open(p, encoding="utf-8").read()
        sett.append({"jobb": jobb, "filer": filer})
        return svar["res"]
    monkeypatch.setattr(serverfn, "_anropa_runner", _runner)

    def app_med(pid="app-1", klass="intern", live=None, utkast=None):
        rot = apps / pid
        rot.mkdir(exist_ok=True)
        (rot / "project.md").write_text(f"# App\n\nDataklass: {klass}\n", encoding="utf-8")
        for katalog, filer in (("dist", live), ("_utkast", utkast)):
            if filer is None:
                continue
            (rot / katalog).mkdir(exist_ok=True)
            (rot / katalog / "index.html").write_text("<html><body>app</body></html>", encoding="utf-8")
            (rot / katalog / "_server").mkdir(exist_ok=True)
            for namn, kod in filer.items():
                (rot / katalog / "_server" / namn).write_text(kod, encoding="utf-8")

    from app import main
    return {"klient": TestClient(main.app), "sett": sett, "svar": svar, "flagga": flagga,
            "app_med": app_med, "work": work, "apps": apps}


# ---- Grindarna ---------------------------------------------------------------------------
def test_kor_funktionen_och_svarar(miljo):
    miljo["app_med"](live={"boka.js": FUNKTION, "hjalp.js": "export const x = 1;\n"})
    r = miljo["klient"].post("/app/app-1/fn/boka?pass=2", headers=H(BESOKARE), json={"pass": "fm"})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True}
    assert r.headers["cache-control"] == "no-store"
    jobb = miljo["sett"][0]["filer"]
    assert set(jobb) == {"main.js", "forbered.js", "plattform.js", "uppdrag.js", "fn/boka.js", "fn/hjalp.js"}
    # Förberedelsen (tystar console) importeras FÖRE appens kod.
    rader = [r for r in jobb["main.js"].splitlines() if r.startswith("import")]
    assert rader[0] == 'import "./forbered.js";' and rader[-1] == 'import fn from "./fn/boka.js";'
    uppdrag = json.loads(jobb["uppdrag.js"][len("export default "):].rstrip(";\n"))
    assert uppdrag["req"] == {"method": "POST", "query": {"pass": "2"}, "body": {"pass": "fm"},
                              "user": {"email": BESOKARE}}
    assert uppdrag["gateway"] == "http://fn-gateway:8098" and len(uppdrag["nyckel"]) >= 40
    # Jobbkatalogen städas och nyckeln slutar gälla när körningen är slut.
    assert os.listdir(miljo["work"]) == []
    from app import serverfn
    assert serverfn.aktiv(uppdrag["nyckel"]) is None


def test_ingen_inloggning_401(miljo):
    miljo["app_med"](live={"boka.js": FUNKTION})
    r = miljo["klient"].post("/app/app-1/fn/boka", json={})
    assert r.status_code == 401
    assert miljo["sett"] == []


def test_flaggan_av_for_agaren_404(miljo):
    miljo["app_med"](live={"boka.js": FUNKTION})
    miljo["flagga"]["pa"] = {BESOKARE}          # besökaren har den, ägaren inte: ägaren avgör
    r = miljo["klient"].post("/app/app-1/fn/boka", headers=H(BESOKARE), json={})
    assert r.status_code == 404
    assert miljo["sett"] == []


def test_agarlos_app_far_inga_funktioner(miljo):
    miljo["app_med"]("agarlos", live={"boka.js": FUNKTION})
    r = miljo["klient"].post("/app/agarlos/fn/boka", headers=H(BESOKARE), json={})
    assert r.status_code == 404


def test_utan_atkomst_403(miljo):
    miljo["app_med"](live={"boka.js": FUNKTION})
    r = miljo["klient"].post("/app/app-1/fn/boka", headers=H(ANNAN), json={})
    assert r.status_code == 403
    assert miljo["sett"] == []


@pytest.mark.parametrize("klass,status", [
    ("öppen", 200), ("intern", 200), ("personuppgift", 403), ("känslig", 403), ("<fyll i>", 403)])
def test_bara_oppen_och_intern(miljo, klass, status):
    miljo["app_med"](klass=klass, live={"boka.js": FUNKTION})
    r = miljo["klient"].post("/app/app-1/fn/boka", headers=H(BESOKARE), json={})
    assert r.status_code == status


@pytest.mark.parametrize("namn", ["Boka", "a.b", "x" * 41, "_privat", "bo%20ka"])
def test_ogiltigt_namn_404(miljo, namn):
    miljo["app_med"](live={"boka.js": FUNKTION})
    r = miljo["klient"].post(f"/app/app-1/fn/{namn}", headers=H(BESOKARE), json={})
    assert r.status_code == 404
    assert miljo["sett"] == []


def test_saknad_funktion_404(miljo):
    miljo["app_med"](live={"boka.js": FUNKTION})
    r = miljo["klient"].post("/app/app-1/fn/avboka", headers=H(BESOKARE), json={})
    assert r.status_code == 404 and "avboka" in r.json()["detail"]


def test_inte_json_400(miljo):
    miljo["app_med"](live={"boka.js": FUNKTION})
    r = miljo["klient"].post("/app/app-1/fn/boka", headers={**H(BESOKARE), "Content-Type": "application/json"},
                             content=b"{inte json")
    assert r.status_code == 400


def test_tak_per_minut(miljo, monkeypatch):
    from app._common import settings
    monkeypatch.setattr(settings, "fn_rate_per_min", 2)
    miljo["app_med"](live={"boka.js": FUNKTION})
    k = miljo["klient"]
    koder = [k.get("/app/app-1/fn/boka", headers=H(BESOKARE)).status_code for _ in range(3)]
    assert koder == [200, 200, 429]
    assert k.get("/app/app-1/fn/boka", headers=H(AGARE)).status_code == 200   # per person


def test_utkastets_kod_kors_i_forhandsvisningen(miljo):
    miljo["app_med"](live={"boka.js": "// live\n" + FUNKTION}, utkast={"boka.js": "// utkast\n" + FUNKTION})
    k = miljo["klient"]
    assert k.post("/app/app-1/_utkast/fn/boka", headers=H(AGARE), json={}).status_code == 200
    assert k.post("/app/app-1/fn/boka", headers=H(AGARE), json={}).status_code == 200
    assert miljo["sett"][0]["filer"]["fn/boka.js"].startswith("// utkast")
    assert miljo["sett"][1]["filer"]["fn/boka.js"].startswith("// live")


def test_utkastet_bara_for_agaren(miljo):
    miljo["app_med"](live={"boka.js": FUNKTION}, utkast={"boka.js": FUNKTION})
    r = miljo["klient"].post("/app/app-1/_utkast/fn/boka", headers=H(BESOKARE), json={})
    assert r.status_code == 403
    assert miljo["sett"] == []


def test_klienten_kan_inte_marka_utkast(miljo):
    """Märket sätts bara av UtkastOmskrivning. En header eller query gör ingenting."""
    miljo["app_med"](live={"boka.js": "// live\n" + FUNKTION}, utkast={"boka.js": "// utkast\n" + FUNKTION})
    miljo["klient"].post("/app/app-1/fn/boka?forma_utkast=1", headers={**H(BESOKARE), "forma_utkast": "1"}, json={})
    assert miljo["sett"][0]["filer"]["fn/boka.js"].startswith("// live")


def test_serverkoden_serveras_aldrig_som_fil(miljo):
    miljo["app_med"](live={"boka.js": FUNKTION}, utkast={"boka.js": FUNKTION})
    k = miljo["klient"]
    for vag in ("/app/app-1/_server/boka.js", "/app/app-1/_server/", "/app/app-1/_utkast/_server/boka.js"):
        r = k.get(vag, headers=H(AGARE))
        assert r.status_code == 404, vag
        assert "export default" not in r.text and "<html>" not in r.text


# ---- Svaret och loggen ------------------------------------------------------------------
@pytest.mark.parametrize("res,status,ct,innehall", [
    (_svar(409, "json", '{"detail":"Fullbokat"}'), 409, "application/json", "Fullbokat"),
    (_svar(200, "text", "hej"), 200, "text/plain", "hej"),
    (_svar(999, "json", "{}"), 500, "application/json", "{}"),
    ({"rc": 124, "stage": "timeout", "stdout": "", "stderr": ""}, 504, "application/json", "tog för lång tid"),
    ({"rc": 1, "stage": "ok", "stdout": "", "stderr": "error: Uncaught SyntaxError: Unexpected token\n  at x"},
     500, "application/json", "SyntaxError"),
    ({"rc": 1, "stage": "start-error", "stdout": "", "stderr": "x"}, 503, "application/json", "kunde inte startas"),
    ({"rc": 133, "stage": "ok", "stdout": "", "stderr": "<--- Last few GCs --->\n..."}, 500, "application/json",
     "för mycket minne"),
    ({"rc": 137, "stage": "ok", "stdout": "", "stderr": ""}, 500, "application/json", "för mycket minne"),
])
def test_tolka_svaret(miljo, res, status, ct, innehall):
    miljo["app_med"](live={"boka.js": FUNKTION})
    miljo["svar"]["res"] = res
    r = miljo["klient"].post("/app/app-1/fn/boka", headers=H(BESOKARE), json={})
    assert r.status_code == status
    assert r.headers["content-type"].startswith(ct)
    assert innehall in r.text


def test_for_stort_svar(miljo):
    miljo["app_med"](live={"boka.js": FUNKTION})
    miljo["svar"]["res"] = _svar(200, "text", "x" * 1_000_001)
    r = miljo["klient"].post("/app/app-1/fn/boka", headers=H(BESOKARE), json={})
    assert r.status_code == 500 and "för stort" in r.json()["detail"]


def test_loggen_har_app_funktion_tid_status_men_aldrig_innehall(miljo):
    from app import obslog, serverfn
    miljo["app_med"](live={"boka.js": FUNKTION})
    miljo["svar"]["res"] = _svar(200, "json", '{"hemlig": "19121212-1212"}')
    miljo["klient"].post("/app/app-1/fn/boka", headers=H(BESOKARE), json={"namn": "Anna Andersson"})
    s = serverfn.statistik()
    assert s["antal"] == 1 and s["fel"] == 0
    assert set(s["senaste"][0]) == {"tid", "app", "funktion", "ms", "status", "utfall"}
    assert s["senaste"][0]["app"] == "app-1" and s["senaste"][0]["funktion"] == "boka"
    allt = json.dumps(s, ensure_ascii=False) + json.dumps(obslog.recent(limit=20), ensure_ascii=False)
    for hemlighet in ("19121212-1212", "Anna Andersson", BESOKARE):
        assert hemlighet not in allt


def test_runnern_nere_ger_503_och_loggas(miljo, monkeypatch):
    from app import serverfn
    miljo["app_med"](live={"boka.js": FUNKTION})

    async def _nere(jobb):
        raise ConnectionError("nere")
    monkeypatch.setattr(serverfn, "_anropa_runner", _nere)
    r = miljo["klient"].post("/app/app-1/fn/boka", headers=H(BESOKARE), json={})
    assert r.status_code == 503
    assert serverfn.statistik()["senaste"][0]["utfall"] == "runner-fel"
    assert os.listdir(miljo["work"]) == []


def test_korningar_kraver_admin_nyckel(miljo):
    k = miljo["klient"]
    assert k.get("/apps/_fn/korningar").status_code in (401, 403)
    r = k.get("/apps/_fn/korningar", headers={"X-Admin-Key": "test-admin"})
    assert r.status_code == 200 and r.json()["antal"] == 0


# ---- Funktionens väg tillbaka in i plattformen ------------------------------------------
@pytest.fixture()
def korning(miljo):
    from app import serverfn
    nyckel = "n" * 43
    serverfn._registrera(nyckel, serverfn.Korning(app="app-1", email=BESOKARE, funktion="boka",
                                                  frist=10**12))
    return {"Authorization": f"Bearer {nyckel}"}


def test_nyckeln_blir_anvandaren(miljo, korning):
    r = miljo["klient"].get("/_fn/me", headers=korning)
    assert r.status_code == 200 and r.json()["email"] == BESOKARE


def test_identitets_header_fran_funktionen_ignoreras(miljo, korning):
    r = miljo["klient"].get("/_fn/me", headers={**korning, **H(ANNAN)})
    assert r.json()["email"] == BESOKARE


def test_data_gar_till_appens_datalager_som_anvandaren(miljo, korning, monkeypatch):
    from app.routers import runtime
    sett = []

    async def _proxy(method, pid, path, key, params=None, json_body=None, extra_headers=None):
        sett.append({"method": method, "pid": pid, "path": path, "params": params, "body": json_body,
                     "skapare": (extra_headers or {}).get("X-Forma-Skapare")})
        return 200, {"records": []}
    monkeypatch.setattr(runtime.hd, "proxy", _proxy)
    k = miljo["klient"]
    assert k.get("/_fn/data/bokningar?pass=fm", headers=korning).json() == {"records": []}
    assert k.post("/_fn/data/bokningar", headers=korning, json={"pass": "fm"}).status_code == 200
    assert sett[0] == {"method": "GET", "pid": "app-1", "path": "bokningar", "params": {"pass": "fm"},
                       "body": None, "skapare": BESOKARE}
    assert sett[1]["body"] == {"pass": "fm"} and sett[1]["skapare"] == BESOKARE


def test_okand_eller_slut_nyckel_401(miljo):
    from app import serverfn
    k = miljo["klient"]
    assert k.get("/_fn/me").status_code == 401
    assert k.get("/_fn/me", headers={"Authorization": "Bearer " + "x" * 43}).status_code == 401
    serverfn._registrera("g" * 43, serverfn.Korning(app="app-1", email=BESOKARE, funktion="boka", frist=0))
    assert k.get("/_fn/me", headers={"Authorization": "Bearer " + "g" * 43}).status_code == 401


@pytest.mark.parametrize("metod,vag,status", [
    ("GET", "/_fn/files", 403),
    ("GET", "/_fn/fn/annan", 403),
    ("GET", "/_fn/peer/app-2/data/x", 403),
    ("GET", "/_fn/rum", 403),
    ("GET", "/_fn/ai/chat", 403),
    ("POST", "/_fn/ai/transcribe", 403),
    ("PUT", "/_fn/paminnelser/x", 403),
    ("POST", "/_fn/extern/smhi/x", 403),
    ("GET", "/_fn/me/x", 404),
])
def test_bara_appens_egna_vagar(miljo, korning, metod, vag, status):
    r = miljo["klient"].request(metod, vag, headers=korning)
    assert r.status_code == status


def test_kan_inte_na_en_annan_apps_data(miljo, korning, monkeypatch):
    """Körningen är bunden till app-1. Det finns ingen väg att peka om den till app-2."""
    from app.routers import runtime
    sett = []

    async def _proxy(method, pid, path, key, **kw):
        sett.append(pid)
        return 200, {"records": []}
    monkeypatch.setattr(runtime.hd, "proxy", _proxy)
    k = miljo["klient"]
    for vag in ("/_fn/data/..%2F..%2Fapp-2%2Fdata%2Fx", "/_fn/data/x?project_id=app-2"):
        k.get(vag, headers=korning)
    assert set(sett) <= {"app-1"}


def test_tak_for_plattformsanrop_per_korning(miljo, korning, monkeypatch):
    from app._common import settings
    monkeypatch.setattr(settings, "fn_max_anrop", 3)
    k = miljo["klient"]
    assert [k.get("/_fn/me", headers=korning).status_code for _ in range(4)] == [200, 200, 200, 429]


# ---- Bygget och prompten -----------------------------------------------------------------
def test_bygget_tar_med_bara_giltiga_filer(tmp_path):
    from app import serverfn
    work, ut = tmp_path / "w", tmp_path / "w" / "dist"
    (work / "server" / "under").mkdir(parents=True)
    ut.mkdir()
    (work / "server" / "boka.js").write_text(FUNKTION)
    (work / "server" / "Fel.js").write_text(FUNKTION)
    (work / "server" / "x.ts").write_text(FUNKTION)
    assert serverfn.kopiera_vid_bygge(str(work), str(ut)) == 1
    assert os.listdir(ut / "_server") == ["boka.js"]
    # Utan server/ blir det ingen _server/ – och en gammal tas bort.
    (work / "server" / "boka.js").unlink()
    assert serverfn.kopiera_vid_bygge(str(work), str(ut)) == 0
    assert not (ut / "_server").exists()


def test_receptet_bara_nar_flaggan_ar_pa():
    from app import generate
    av = generate._system_prompt(False)
    pa = generate._system_prompt(False, True)
    assert "SERVERFUNKTIONER" not in av and "bygg ALDRIG en backend" in av
    assert "SERVERFUNKTIONER" in pa and pa.rstrip().endswith(av.rstrip()[-200:])
    assert "SERVERFUNKTIONER" in generate._system_prompt(True, True)


@pytest.mark.anyio
@pytest.mark.parametrize("klass,har,vant", [
    ("öppen", True, True), ("intern", True, True), ("personuppgift", True, False),
    ("känslig", True, False), ("intern", False, False), (None, True, False)])
async def test_receptet_foljer_klass_och_flagga(monkeypatch, klass, har, vant):
    from app import generate, policy_client

    async def _har(fid, email):
        return har
    monkeypatch.setattr(policy_client, "har_funktion", _har)
    assert await generate._serverfunktioner_pa(AGARE, klass) is vant


@pytest.fixture
def anyio_backend():
    return "asyncio"
