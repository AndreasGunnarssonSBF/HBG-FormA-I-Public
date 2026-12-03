"""Driftlägets hälsovakt (halsa.py, 2026-11-21).

Vakten själv startar aldrig i testerna (HALSA_VAKT=av i conftest). Här prövas logiken
med påhittade kontroller: omprövningen, spärrarnas nollnåd, larmen och ögonblicksbilden.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import halsa
from app.halsa import FEL, OK, VARNING, Kontroll, Utfall, Vakt

ADMIN, VANLIG = "admin.support@exempelby.se", "vanlig@exempelby.se"


def _k(id_="x", kritisk=False, fn=None, langsam_ms=2000):
    return Kontroll(id_, id_.upper(), "tjanst", ["policy"], "test", 30, fn or (lambda: Utfall(OK, "bra")),
                    kritisk=kritisk, langsam_ms=langsam_ms)


def test_ett_enstaka_fel_blir_varning_och_omprovas_snabbt():
    k = _k()
    v = Vakt([k])
    v.registrera(k, Utfall(FEL, "borta"), 5, nu=1000)
    s = v.lage["x"]
    assert s.status == VARNING and "kontrolleras igen" in s.detalj
    assert s.nasta == 1000 + halsa.OMPROVNING_S
    v.registrera(k, Utfall(FEL, "borta"), 5, nu=1010)
    assert v.lage["x"].status == FEL
    v.registrera(k, Utfall(OK, "bra"), 5, nu=1040)
    assert v.lage["x"].status == OK and v.lage["x"].missar == 0


def test_en_sparr_som_slapper_igenom_ar_fel_direkt_men_en_som_inte_svarar_provas_om():
    k = _k(kritisk=True)
    v = Vakt([k])
    v.registrera(k, Utfall(FEL, "öppen", oppen=True), 5, nu=1000)
    assert v.lage["x"].status == FEL
    k2 = _k("y", kritisk=True)
    v2 = Vakt([k2])
    v2.registrera(k2, Utfall(FEL, "svarar inte"), 5, nu=1000)      # omstart, nätfel
    assert v2.lage["y"].status == VARNING


def test_sso_404_under_omstart_ar_inte_en_oppen_dorr(monkeypatch):
    class R:
        def __init__(self, kod, plats=""):
            self.status_code, self.headers = kod, {"location": plats}
    svar = {"support": R(404)}
    monkeypatch.setattr(halsa._extern, "get", lambda adress: next(
        (r for n, r in svar.items() if n in adress), R(302, "https://login.microsoftonline.com/x")))
    u = halsa._sso()
    assert u.status == VARNING and not u.oppen
    svar["support"] = R(200)
    u = halsa._sso()
    assert u.status == FEL and u.oppen


def test_undantag_och_langsamhet():
    def krasch():
        raise TimeoutError()
    k1, k2 = _k("a", kritisk=True, fn=krasch), _k("b", fn=lambda: Utfall(OK, "bra"), langsam_ms=-1)
    v = Vakt([k1, k2])
    v.kor(k1)
    v.kor(k2)
    assert v.lage["a"].status == VARNING and "TimeoutError" in v.lage["a"].detalj
    v.kor(k1)
    assert v.lage["a"].status == FEL
    assert v.lage["b"].status == VARNING and "Långsam" in v.lage["b"].detalj


def test_handelser_bara_vid_byte_och_inte_for_starten():
    k = _k(kritisk=True)
    v = Vakt([k])
    v.registrera(k, Utfall(OK, "bra"), 1, nu=1)
    v.registrera(k, Utfall(OK, "bra"), 1, nu=2)
    assert not v.handelser
    v.registrera(k, Utfall(FEL, "öppen", oppen=True), 1, nu=3)
    v.registrera(k, Utfall(OK, "bra"), 1, nu=4)
    assert [(h["fran"], h["till"]) for h in v.handelser] == [(FEL, OK), (OK, FEL)]


def test_larm_ett_per_halvtimme_och_ett_nar_det_fungerar_igen():
    mejl = []
    k = _k(kritisk=True)
    v = Vakt([k], larm=lambda amne, text: mejl.append(amne))
    v.registrera(k, Utfall(FEL, "öppen", oppen=True), 1, nu=10_000)
    v.registrera(k, Utfall(OK, "bra"), 1, nu=10_060)
    v.registrera(k, Utfall(FEL, "öppen", oppen=True), 1, nu=10_120)     # inom halvtimmen: inget nytt fel-mejl
    assert mejl == ["FormA(I): X fungerar inte", "FormA(I): X fungerar igen"]
    v.registrera(k, Utfall(OK, "bra"), 1, nu=10_180)
    v.registrera(k, Utfall(FEL, "öppen", oppen=True), 1, nu=10_000 + halsa.LARM_PAUS_S + 1)
    assert mejl[-1] == "FormA(I): X fungerar inte"


def test_ogonblicksbilden_raknar_och_valjer_varsta():
    a, b = _k("a", kritisk=True), _k("b")
    v = Vakt([a, b])
    v.registrera(a, Utfall(OK, "bra"), 1)
    v.registrera(b, Utfall(FEL, "borta"), 1)                 # första missen → varning
    o = v.ogonblick()
    assert o["status"] == VARNING and o["antal"][OK] == 1 and o["antal"][VARNING] == 1
    assert o["kontroller"][0]["historik"] and set(o["grupper"]) >= {"tjanst", "sparr"}
    json.dumps(o)                                            # måste gå att skicka som JSON


def test_kontrollerna_ar_unika_och_pekar_pa_kartans_komponenter():
    lista = halsa.kontroller()
    assert len({k.id for k in lista}) == len(lista)
    kritiska = {k.id for k in lista if k.kritisk}
    assert {"sso", "utbildningssparr", "apinyckel", "supportsparr", "klassning", "maskning"} <= kritiska
    karta = Path(__file__).resolve().parents[2] / "Överlämning" / "support-portal" / "src" / "data" / "komponenter.json"
    if not karta.exists():
        pytest.skip("supportportalen finns inte i det här trädet")
    noder = {n["id"] for n in json.loads(karta.read_text(encoding="utf-8"))["noder"]}
    for k in lista:
        assert set(k.noder) <= noder, (k.id, set(k.noder) - noder)
    assert set(halsa.EJ_OVERVAKADE) <= noder


def test_maskningskontrollen_och_klassningskontrollen(monkeypatch):
    from app import pii
    monkeypatch.setattr(pii, "maskera_text", lambda t, *a, **k: t.replace("19121212-1212", "<PNR>"))
    u = halsa._maskning()
    assert u.status == FEL and "anna.test@exempel.se" in u.detalj
    monkeypatch.setattr(pii, "maskera_text", lambda *a, **k: None)
    assert halsa._maskning().status == FEL
    u = halsa._klassning()                                   # den riktiga klassningen, biverkningsfri
    assert u.status == OK, u.detalj


@pytest.fixture()
def klient(monkeypatch):
    from app.main import app
    from app.routers import support as support_router
    monkeypatch.setattr(support_router, "is_admin", lambda e: e == ADMIN)
    return TestClient(app)


def test_endpointen_bara_for_admins_och_avstangd_i_testerna(klient):
    assert klient.get("/support-api/halsa", headers={"X-Auth-Request-Email": VANLIG}).status_code == 403
    r = klient.get("/support-api/halsa", headers={"X-Auth-Request-Email": ADMIN})
    assert r.status_code == 200 and r.json().get("avstangd") is True


def test_serverfunktionerna_i_driftlaget(monkeypatch):
    """Körningsloggen från app-sandbox: antal, fel, avbrutna – och varning när mer än var
    femte körning faller. Bara app, funktion, tid och status visas."""
    class R:
        def __init__(self, kod, data=None):
            self.status_code, self._d = kod, data or {}

        def json(self):
            return self._d
    sett = {}

    def _get(adress, headers=None):
        sett["adress"], sett["nyckel"] = adress, (headers or {}).get("X-Admin-Key")
        return svar["r"]
    svar = {"r": R(404)}
    monkeypatch.setattr(halsa._intern, "get", _get)
    monkeypatch.setattr(halsa.settings, "app_sandbox_master_key", "hemlig", raising=False)
    assert halsa._serverfunktioner().status == OK                    # inte driftsatt än
    assert sett["adress"].endswith("/apps/_fn/korningar") and sett["nyckel"] == "hemlig"
    svar["r"] = R(200, {"antal": 0})
    assert "Inga körningar" in halsa._serverfunktioner().detalj
    svar["r"] = R(200, {"antal": 10, "fel": 1, "avbrutna": 0, "median_ms": 420,
                        "senaste": [{"app": "a", "funktion": "boka", "status": 200, "ms": 400}]})
    u = halsa._serverfunktioner()
    assert u.status == OK and "10 körningar" in u.detalj and u.varden["senaste"] == ["a/boka 200 400 ms"]
    svar["r"] = R(200, {"antal": 10, "fel": 2, "avbrutna": 1, "median_ms": 420})
    assert halsa._serverfunktioner().status == VARNING
    svar["r"] = R(500)
    assert halsa._serverfunktioner().status == VARNING
    assert any(k.id == "serverfunktioner" for k in halsa.kontroller())


def test_ollama_fel_nar_modellen_kors_pa_processorn(monkeypatch):
    """ollama som tappat grafikkortet svarar fortfarande på /api/ps, men size_vram < size.
    Då ska kontrollen vara fel (inte grön), med andelen som ligger på GPU:n."""
    class R:
        def __init__(self, kod, data=None):
            self.status_code, self._d = kod, data or {}

        def json(self):
            return self._d
    svar = {"r": R(200, {"models": []})}
    monkeypatch.setattr(halsa._intern, "get", lambda adress, **k: svar["r"])
    assert halsa._ollama().status == VARNING                         # ingen modell i minnet

    svar["r"] = R(200, {"models": [{"name": "formai-coder", "size": 1000, "size_vram": 1000}]})
    u = halsa._ollama()
    assert u.status == OK and "formai-coder" in u.detalj and u.varden["andel_gpu_procent"] == {"formai-coder": 100}

    svar["r"] = R(200, {"models": [{"name": "formai-coder", "size": 1000, "size_vram": 250}]})
    u = halsa._ollama()
    assert u.status == FEL and "processorn" in u.detalj and "25 % på GPU:n" in u.detalj

    svar["r"] = R(200, {"models": [{"name": "formai-coder", "size": 1000, "size_vram": 0}]})
    u = halsa._ollama()
    assert u.status == FEL and "0 % på GPU:n" in u.detalj

    svar["r"] = R(500)
    assert halsa._ollama().status == FEL


def test_beroendegranskningen_i_driftlaget(monkeypatch, tmp_path):
    """Veckans granskning av låsfilerna: fel när den aldrig har körts, har uteblivit eller hittat
    sårbarheter; varning vid verktygsfel; ok annars. Trasig indata sparas aldrig."""
    import io
    from datetime import datetime, timedelta, timezone

    from app import beroendegranskning as bg
    monkeypatch.setattr(bg.settings, "projects_dir", str(tmp_path))
    assert halsa._beroendegranskning().status == FEL and "aldrig" in halsa._beroendegranskning().detalj

    for trasig in ("inte json", "[]", '{"granskade": []}', '{"granskade": ["a"], "fynd": "x"}'):
        monkeypatch.setattr("sys.stdin", io.StringIO(trasig))
        assert bg.main() == 1
    assert bg.status() is None

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"granskade": ["policy/requirements.lock"]})))
    assert bg.main() == 0
    u = halsa._beroendegranskning()
    assert u.status == OK and "1 låsfiler" in u.detalj

    bg.spara({"granskade": ["a", "b"], "fel": ["npm audit forma-ui: registret svarade inte"]})
    assert halsa._beroendegranskning().status == VARNING

    bg.spara({"granskade": ["a"], "fynd": [{"fil": "policy/requirements.lock", "paket": "jinja2",
                                              "version": "3.1.4", "id": "GHSA-x", "fix": "3.1.5"}]})
    u = halsa._beroendegranskning()
    assert u.status == FEL and "1 kända" in u.detalj and "jinja2" in u.varden["fynd"][0]

    gammal = bg.status()
    gammal["tid"] = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat()
    Path(bg._path()).write_text(json.dumps(gammal), encoding="utf-8")
    u = halsa._beroendegranskning()
    assert u.status == FEL and "Har inte kört på 9 dagar" in u.detalj
    assert any(k.id == "beroenden" for k in halsa.kontroller())


def test_lokala_modellen_upptagen_i_kon_ar_varning_inte_larm(monkeypatch):
    """En plats i ollama: vaktens anrop köar bakom ett appbygge. Det ska inte mejla (2026-11-30)."""
    import httpx
    svar = {"r": None}

    def post(*a, **k):
        if svar["r"] is None:
            raise httpx.ReadTimeout("kö")
        return svar["r"]
    monkeypatch.setattr(halsa._intern, "post", post)
    larm = []
    fn = halsa._ai("formai-coder", en_plats=True)
    k = Kontroll("ai-lokal", "Lokala modellen", "ai", ["ollama"], "test", halsa.AI_S, fn, langsam_ms=10**9)
    v = Vakt([k], larm=lambda amne, text: larm.append(amne))

    nu = 1000
    for _ in range(halsa.LOKAL_UPPTAGEN_MAX - 1):       # bygget pågår: varning, inget mejl
        v.kor(k)
        assert v.lage["ai-lokal"].status == VARNING and "Upptagen" in v.lage["ai-lokal"].detalj
    assert larm == []
    svar["r"] = httpx.Response(200, json={})              # bygget klart: grönt, räknaren nollas
    v.kor(k)
    assert v.lage["ai-lokal"].status == OK
    svar["r"] = None
    v.kor(k)
    assert v.lage["ai-lokal"].status == VARNING and larm == []

    # Fastnat på riktigt: efter LOKAL_UPPTAGEN_MAX tidsgränser i rad blir det fel och ett mejl.
    for _ in range(halsa.LOKAL_UPPTAGEN_MAX + 1):
        v.kor(k)
    assert v.lage["ai-lokal"].status == FEL and len(larm) == 1


def test_molnmodellernas_tidsgrans_ar_fortfarande_fel(monkeypatch):
    import httpx

    def post(*a, **k):
        raise httpx.ReadTimeout("borta")
    monkeypatch.setattr(halsa._intern, "post", post)
    k = Kontroll("ai-claude", "Claude", "ai", ["litellm"], "test", halsa.AI_S, halsa._ai("formai-frontier"))
    v = Vakt([k])
    v.kor(k)
    v.kor(k)
    assert v.lage["ai-claude"].status == FEL and "ReadTimeout" in v.lage["ai-claude"].detalj
