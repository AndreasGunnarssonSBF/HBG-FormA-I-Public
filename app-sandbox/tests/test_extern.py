"""./extern — läsande proxy mot godkända externa API:er (steg 4–5, 2026-11-20).
Planens B4: sökväg utanför mönstret 403, okänd källa 404, säker app 404, personuppgifter
stoppas, omdirigering följs inte, för stora svar och icke-JSON stoppas, anropsgränsen slår
till, cachen träffar, nyckeln syns aldrig. Inget anrop lämnar testet: httpx går mot en
MockTransport och Presidio är ersatt."""
from __future__ import annotations

import json
import os
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from app import extern, generate, ratelimit
from app import main as m
from app._common import reg
from app.config import settings
from app.routers import extern as rx

AGARE = "agare.ext@exempelby.se"
ANNAN = "annan.ext@exempelby.se"
HEMLIS = "superhemlig-nyckel-123"
client = TestClient(m.app)

KATALOG = """
kallor:
  - id: smhi-prognos
    namn: SMHI
    bas: https://opendata-download-metfcst.smhi.se
    sokvagar:
      - '^/api/category/snow1g/version/1/geotype/point/lon/-?\\d{1,3}(\\.\\d{1,6})?/lat/-?\\d{1,2}(\\.\\d{1,6})?/data\\.json$'
    cache_sek: 900
    max_kb: 4
    per_app_per_min: 3
    aktiv: true
  - id: med-nyckel
    namn: Källa med nyckel
    bas: https://api.exempel.se
    sokvagar: ['^/v1/hallplatser$']
    parametrar: {namn: '^[A-Za-zÅÄÖåäö ]{1,40}$'}
    hemlighet: {fil: exempelnyckel, header: X-Api-Key}
    cache_sek: 0
    aktiv: true
  - id: avstangd
    namn: Av
    bas: https://av.exempel.se
    sokvagar: ['^/x$']
    aktiv: false
  - id: trasig
    bas: http://inte-https.se
    sokvagar: ['^/x$']
    aktiv: true
"""


@pytest.fixture
def miljo(monkeypatch, tmp_path):
    kat = tmp_path / "externa_kallor.yaml"
    kat.write_text(KATALOG, encoding="utf-8")
    hem = tmp_path / "hemligheter"
    hem.mkdir()
    (hem / "exempelnyckel").write_text(HEMLIS + "\n", encoding="utf-8")
    monkeypatch.setattr(settings, "externa_kallor_config", str(kat))
    monkeypatch.setattr(settings, "extern_hemligheter", str(hem))
    monkeypatch.setattr(settings, "extern_proxy", "pa")
    extern.nollstall()
    ratelimit.reset()

    anrop: list[httpx.Request] = []
    svar = {"fn": lambda req: httpx.Response(200, json={"ok": True, "url": str(req.url.path)})}

    def handler(req: httpx.Request) -> httpx.Response:
        anrop.append(req)
        return svar["fn"](req)
    monkeypatch.setattr(extern, "_klientfabrik",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False))

    pii_fynd = {"v": {}}

    async def _pii(text, url, timeout=5.0):
        return pii_fynd["v"]
    monkeypatch.setattr(rx.pii, "upptack_entiteter", _pii)

    loggar: list[str] = []
    monkeypatch.setattr(rx.obslog, "log_event", lambda kind, **kw: loggar.append(json.dumps(kw)))
    yield {"anrop": anrop, "svar": svar, "pii": pii_fynd, "loggar": loggar}
    extern.nollstall()


def _app(klass: str | None = "öppen") -> str:
    pid = f"ext-{uuid.uuid4().hex[:8]}"
    reg.upsert(pid, "Test", "nyckel", owner_email=AGARE)
    d = os.path.join(settings.apps_dir, pid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "project.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# Test\n\n## Datahantering\nDataklass: {klass}\n" if klass else "# Test\n")
    return pid


SMHI = "/extern/smhi-prognos/api/category/snow1g/version/1/geotype/point/lon/12.69/lat/56.04/data.json"
H = {"X-Auth-Request-Email": AGARE}


def test_oppen_app_far_json_fran_kallan(miljo):
    pid = _app()
    r = client.get(f"/app/{pid}{SMHI}", headers=H)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert r.headers["content-type"].startswith("application/json")
    assert str(miljo["anrop"][0].url).startswith("https://opendata-download-metfcst.smhi.se/api/category/snow1g")
    assert miljo["anrop"][0].method == "GET"


def test_listan_visar_bara_aktiva_giltiga_kallor(miljo):
    pid = _app()
    ids = [k["id"] for k in client.get(f"/app/{pid}/extern", headers=H).json()["kallor"]]
    assert ids == ["smhi-prognos", "med-nyckel"]          # avstängd och trasig syns inte
    _, fel = extern.katalog()
    assert any("trasig" in f and "https" in f for f in fel)


@pytest.mark.parametrize("klass", ["intern", "personuppgift", "känslig", None])
def test_app_som_inte_ar_oppen_far_404(miljo, klass):
    pid = _app(klass)
    r = client.get(f"/app/{pid}{SMHI}", headers=H)
    assert r.status_code == 404 and not miljo["anrop"]
    assert client.get(f"/app/{pid}/extern", headers=H).status_code == 404


def test_flaggan_av_stanger_allt(miljo, monkeypatch):
    monkeypatch.setattr(settings, "extern_proxy", "av")
    assert client.get(f"/app/{_app()}{SMHI}", headers=H).status_code == 404


def test_utan_atkomst_till_appen_nekas(miljo):
    r = client.get(f"/app/{_app()}{SMHI}", headers={"X-Auth-Request-Email": ANNAN})
    assert r.status_code == 403 and not miljo["anrop"]


def test_okand_eller_avstangd_kalla_404(miljo):
    pid = _app()
    for k in ("finns-inte", "avstangd", "trasig"):
        assert client.get(f"/app/{pid}/extern/{k}/x", headers=H).status_code == 404


@pytest.mark.parametrize("vag", [
    "/extern/smhi-prognos/api/category/snow1g/version/1/geotype/point/lon/12.69/lat/56.04/data.json/../../x",
    "/extern/smhi-prognos/api/category/pmp3g/version/2/geotype/point/lon/12.69/lat/56.04/data.json",
    "/extern/smhi-prognos/api/category/snow1g/version/1/geotype/point/lon/abc/lat/56.04/data.json",
    "/extern/smhi-prognos/admin",
])
def test_sokvag_utanfor_monstret_403(miljo, vag):
    r = client.get(f"/app/{_app()}{vag}", headers=H)
    assert r.status_code in (403, 404) and not miljo["anrop"]


def test_okand_eller_felaktig_parameter_403(miljo):
    pid = _app()
    assert client.get(f"/app/{pid}{SMHI}?x=1", headers=H).status_code == 403
    assert client.get(f"/app/{pid}/extern/med-nyckel/v1/hallplatser?namn=Knutpunkten;DROP",
                      headers=H).status_code == 403
    assert not miljo["anrop"]


@pytest.mark.parametrize("varde", ["anna.svensson@exempelby.se", "19800101-1234", "8001011234"])
def test_personuppgifter_stoppas_innan_nagot_skickas(miljo, monkeypatch, varde):
    # Mönstret släpper igenom allt, så att det är PII-kontrollen som stoppar.
    k = extern.katalog()[0]["med-nyckel"]
    monkeypatch.setitem(k.parametrar, "namn", __import__("re").compile(r"^.{1,60}$"))
    r = client.get(f"/app/{_app()}/extern/med-nyckel/v1/hallplatser", params={"namn": varde}, headers=H)
    assert r.status_code == 403 and "personuppgifter" in r.json()["detail"] and not miljo["anrop"]


def test_presidio_traff_stoppar_och_presidio_nere_stoppar(miljo):
    pid = _app()
    miljo["pii"]["v"] = {"PERSON": 1}
    assert client.get(f"/app/{pid}/extern/med-nyckel/v1/hallplatser?namn=Anna Svensson", headers=H).status_code == 403
    miljo["pii"]["v"] = None
    assert client.get(f"/app/{pid}/extern/med-nyckel/v1/hallplatser?namn=Knutpunkten", headers=H).status_code == 503
    assert not miljo["anrop"]


def test_omdirigering_foljs_inte(miljo):
    miljo["svar"]["fn"] = lambda req: httpx.Response(302, headers={"Location": "https://annan.example/"})
    r = client.get(f"/app/{_app()}{SMHI}", headers=H)
    assert r.status_code == 502 and len(miljo["anrop"]) == 1


def test_icke_json_och_for_stort_svar_stoppas(miljo):
    pid = _app()
    miljo["svar"]["fn"] = lambda req: httpx.Response(200, text="<html>", headers={"content-type": "text/html"})
    assert client.get(f"/app/{pid}{SMHI}", headers=H).status_code == 502
    miljo["svar"]["fn"] = lambda req: httpx.Response(200, json={"x": "a" * 5000})   # max_kb 4
    assert client.get(f"/app/{pid}{SMHI.replace('12.69', '12.7')}", headers=H).status_code == 502


def test_cachen_traffar_och_anropsgransen_slar_till(miljo):
    pid = _app()
    for _ in range(3):
        assert client.get(f"/app/{pid}{SMHI}", headers=H).status_code == 200
    assert len(miljo["anrop"]) == 1                       # två cacheträffar
    for lon in ("12.1", "12.2"):
        assert client.get(f"/app/{pid}{SMHI.replace('12.69', lon)}", headers=H).status_code == 200
    r = client.get(f"/app/{pid}{SMHI.replace('12.69', '12.3')}", headers=H)
    assert r.status_code == 429                           # per_app_per_min: 3
    assert client.get(f"/app/{_app()}{SMHI.replace('12.69', '12.3')}", headers=H).status_code == 200  # annan app


def test_nyckeln_syns_aldrig(miljo):
    pid = _app()
    r = client.get(f"/app/{pid}/extern/med-nyckel/v1/hallplatser?namn=Knutpunkten", headers=H)
    assert r.status_code == 200
    assert miljo["anrop"][0].headers["X-Api-Key"] == HEMLIS        # den skickas till källan …
    assert HEMLIS not in r.text                                    # … men aldrig tillbaka,
    assert not any(HEMLIS in rad or "Knutpunkten" in rad for rad in miljo["loggar"])  # inte i loggen
    assert HEMLIS not in json.dumps(client.get(f"/app/{pid}/extern", headers=H).json())
    assert not any(HEMLIS in str(n) for n in extern._cache)


def test_saknad_nyckel_ger_503(miljo):
    os.remove(os.path.join(settings.extern_hemligheter, "exempelnyckel"))
    r = client.get(f"/app/{_app()}/extern/med-nyckel/v1/hallplatser?namn=Knutpunkten", headers=H)
    assert r.status_code == 503 and not miljo["anrop"]


def test_utkastvagen_gar_samma_vag(miljo):
    r = client.get(f"/app/{_app()}/_utkast{SMHI}", headers=H)
    assert r.status_code == 200 and len(miljo["anrop"]) == 1


def test_adminlistan_kraver_admin(miljo, monkeypatch):
    from app import policy_client
    nyckel = {"X-Admin-Key": "test-admin"}
    assert client.get("/apps/_extern", headers=nyckel).status_code == 403

    async def _admin(mail):
        return mail == "admin.ext@exempelby.se"
    monkeypatch.setattr(policy_client, "is_admin", _admin)
    assert client.get("/apps/_extern", headers={**nyckel, **H}).status_code == 403
    client.get(f"/app/{_app()}{SMHI}", headers=H)
    d = client.get("/apps/_extern", headers={**nyckel, "X-Auth-Request-Email": "admin.ext@exempelby.se"}).json()
    assert {k["id"] for k in d["kallor"]} == {"smhi-prognos", "med-nyckel", "avstangd"}
    assert d["katalogfel"] and d["statistik"][0]["anrop"] == 1
    assert HEMLIS not in json.dumps(d)


def test_byggprompten_listar_bara_aktiva_kallor_och_bara_i_oppna_lanen(miljo, monkeypatch):
    oppen = generate._open_lane_block()
    assert "EXTERNA DATA (./extern" in oppen
    assert "./extern/smhi-prognos/" in oppen or "smhi-prognos —" in oppen
    assert "avstangd" not in oppen and "trasig" not in oppen and HEMLIS not in oppen
    assert "EXTERNA DATA" not in generate.FORMA_BUILD_SYSTEM_PROMPT       # säkra lanen: inget
    monkeypatch.setattr(settings, "extern_proxy", "av")
    assert "EXTERNA DATA" not in generate._open_lane_block()


def test_utan_katalog_inget_recept(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "externa_kallor_config", str(tmp_path / "saknas.yaml"))
    extern.nollstall()
    assert "EXTERNA DATA" not in generate._open_lane_block()


def test_repots_riktiga_katalog_gar_att_lasa(monkeypatch):
    """Katalogen i repot ska tolkas utan fel. 2026-11-20 bröt ett okvoterat kolon i licens-
    texten hela filen i drift — proxyn stängdes (fail-closed) men ingen källa fungerade."""
    import pathlib
    import re as _re
    fil = pathlib.Path(__file__).resolve().parents[2] / "config" / "externa_kallor.yaml"
    if not fil.exists():  # pragma: no cover - sviten körs utan resten av repot
        pytest.skip("config/ saknas bredvid app-sandbox")
    monkeypatch.setattr(settings, "externa_kallor_config", str(fil))
    extern.nollstall()
    kallor, fel = extern.katalog()
    assert fel == [] and kallor["smhi-prognos"].aktiv
    assert "air_temperature" in kallor["smhi-prognos"].svar      # formatet följer med till prompten
    k = kallor["smhi-prognos"]
    exempel = _re.sub(r"^\./extern/smhi-prognos", "", k.exempel)
    assert extern.kontrollera(k, exempel, {}) == exempel     # exemplet i prompten är giltigt
    extern.nollstall()
