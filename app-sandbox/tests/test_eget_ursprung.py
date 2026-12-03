"""Eget ursprung för appar (kodgenomgången 2026-11-21, F-SAK-06).

Apparna serverades på plattformens ursprung (forma.<domän>/app/<id>/), så deras JavaScript
körde som plattformen. Nu bor varje app på <etikett>-app.<domän>. De här testerna vaktar:
  * att etiketten är DNS-duglig och unik även för gamla id (msg-AbC…),
  * att plattformsvärdarna aldrig serverar en app (302 vidare, POST nekas),
  * att en appvärd bara serverar SIN app (annars läser app A app B:s data),
  * att inloggningen från en appvärd går via forma med absolut returadress.
"""
import re
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app import _common, ursprung
from app import main as m

ADMIN = {"X-Admin-Key": "test-admin"}
DNS = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


# ---- etiketten -----------------------------------------------------------------------

def test_dnsdugligt_id_anvands_rakt_av():
    assert ursprung.etikett("matematikverkstaden") == "matematikverkstaden"
    assert ursprung.vard("app-ff3c7c48") == "app-ff3c7c48-app.formai.example"
    assert ursprung.bas("min-app") == "https://min-app-app.formai.example"


def test_ovriga_id_hashas_till_dnsduglig_etikett():
    for pid in ("msg-aUNwrTV9nHtFszOmPWlSnp4y-0", "med_understreck", "a" * 70, "-borjar-med-streck", "Versal"):
        e = ursprung.etikett(pid)
        assert re.fullmatch(r"x[0-9a-f]{20}", e), (pid, e)
        assert DNS.fullmatch(e + ursprung.SUFFIX)


def test_tva_id_kan_inte_dela_vard():
    """Ett id som SER UT som en hash-etikett hashas också – annars kunde någon döpa sin app
    till en annan apps etikett och få samma ursprung."""
    offer = "msg-aUNwrTV9nHtFszOmPWlSnp4y-0"
    forklaring = ursprung.etikett(offer)              # 'x' + 20 hex
    assert ursprung.etikett(forklaring) != forklaring
    assert ursprung.vard(forklaring) != ursprung.vard(offer)
    # Stora/små bokstäver: 'Foo' och 'foo' får olika värdar.
    assert ursprung.vard("Foo") != ursprung.vard("foo")


def test_vardklassning():
    assert ursprung.ar_appvard("min-app-app.formai.example")
    assert ursprung.ar_appvard("Min-App-app.formai.example:443")
    assert not ursprung.ar_appvard("forma.formai.example")
    assert not ursprung.ar_appvard("-app.formai.example")
    assert not ursprung.ar_appvard("x-app.evil.se")
    assert ursprung.hor_ihop("min-app-app.formai.example", "min-app")
    assert not ursprung.hor_ihop("min-app-app.formai.example", "annan-app")
    assert ursprung.ar_plattformsvard("forma.formai.example")
    assert ursprung.ar_plattformsvard("skapa.formai.example")
    assert not ursprung.ar_plattformsvard("min-app-app.formai.example")
    for intern in ("app-sandbox:8090", "testserver", "localhost", ""):
        assert not ursprung.ar_plattformsvard(intern)


# ---- plattformsvärdarna serverar aldrig en app ------------------------------------------

def test_forma_skickar_appen_vidare_till_egen_vard():
    c = TestClient(m.app)
    r = c.get("/app/min-app/sida?x=1", headers={"Host": "forma.formai.example"}, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://min-app-app.formai.example/app/min-app/sida?x=1"


def test_skapa_forhandsvisning_skickas_vidare():
    c = TestClient(m.app)
    r = c.get("/app/min-app/_utkast/", headers={"Host": "skapa.formai.example"}, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://min-app-app.formai.example/app/min-app/_utkast/"


def test_gammalt_id_skickas_till_hashad_vard():
    c = TestClient(m.app)
    pid = "msg-aUNwrTV9nHtFszOmPWlSnp4y-0"
    r = c.get(f"/app/{pid}/", headers={"Host": "forma.formai.example"}, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == f"https://{ursprung.vard(pid)}/app/{pid}/"


def test_post_pa_plattformsvard_nekas():
    c = TestClient(m.app)
    r = c.post("/app/min-app/data/x", json={}, headers={"Host": "forma.formai.example"})
    assert r.status_code == 403
    assert "min-app-app.formai.example" in r.json()["detail"]


def test_plattformens_knappar_nar_fram_pa_plattformsvarden():
    """Mina appar (forma) anropar /app/<id>/overlat, /share, /shares … – plattforms-API:er,
    inte appens innehåll. Ursprungsspärren gav dem 403/302 i sex dagar (2026-11-27)."""
    c = TestClient(m.app)
    h = {"Host": "forma.formai.example"}
    for metod, vag in [("POST", "overlat"), ("POST", "share"), ("DELETE", "share"), ("GET", "shares"),
                       ("GET", "share/forslag"), ("POST", "publish"), ("POST", "publish/decide"),
                       ("POST", "atkomst/sank")]:
        r = c.request(metod, f"/app/finns-inte/{vag}", json={"email": "a@exempelby.se"},
                      headers=h, follow_redirects=False)
        # Endpointen själv svarar (404 för en app som inte finns) – inte ursprungsspärren.
        assert r.status_code != 302, (metod, vag)
        assert "egen adress" not in r.text, (metod, vag, r.status_code, r.text)


def test_bara_exakta_plattformsvagar_slapps():
    """Allt annat under /app/<id>/ – appens egna sidor och API:er – stoppas som förut."""
    c = TestClient(m.app)
    h = {"Host": "forma.formai.example"}
    assert c.post("/app/min-app/overlat/x", json={}, headers=h).status_code == 403
    assert c.post("/app/min-app/data/share", json={}, headers=h).status_code == 403
    assert c.get("/app/min-app/overlat", headers=h, follow_redirects=False).status_code == 302


def test_delade_bibliotek_skickas_inte_vidare():
    c = TestClient(m.app)
    r = c.get("/app/_vendor/fixa-knapp.js", headers={"Host": "forma.formai.example"}, follow_redirects=False)
    assert r.status_code != 302


def test_interna_anrop_rors_inte():
    """policy, hälsovakten och testerna anropar app-sandbox direkt – de ska aldrig få 302."""
    c = TestClient(m.app)
    r = c.get("/app/finns-inte/", follow_redirects=False)            # Host: testserver
    assert r.status_code != 302


# ---- grinden på appvärden ------------------------------------------------------------------

def _skapa_privat(c, monkeypatch, pid):
    async def _prov(project_id):
        return {"project_id": project_id, "project_key": f"pk_{project_id}"}
    monkeypatch.setattr(m.hd, "provision", _prov)
    r = c.post(f"/apps/{pid}", json={"title": "x"},
               headers={**ADMIN, "X-Auth-Request-Email": "agare@exempelby.se"})
    assert r.status_code == 200, r.text


def _gate(c, host, uri, **extra):
    return c.get("/access/gate", follow_redirects=False,
                 headers={"X-Forwarded-Uri": uri, "X-Forwarded-Host": host, **extra})


def test_appvard_serverar_inte_annan_app(monkeypatch):
    c = TestClient(m.app)
    _skapa_privat(c, monkeypatch, "ursprung-a")
    _skapa_privat(c, monkeypatch, "ursprung-b")

    async def _agaren(cookie):
        return "agare@exempelby.se"
    monkeypatch.setattr(_common, "_email_ur_sso_session", _agaren)
    assert _gate(c, "ursprung-a-app.formai.example", "/app/ursprung-a/", cookie="s=1").status_code == 204
    # Samma inloggade ägare, men app B:s data via app A:s värd → nej.
    assert _gate(c, "ursprung-a-app.formai.example", "/app/ursprung-b/data/x", cookie="s=1").status_code == 404


def test_appvard_exponerar_inget_annat(monkeypatch):
    c = TestClient(m.app)
    for uri in ("/apps", "/shares", "/obs/recent", "/", "/app/"):
        assert _gate(c, "ursprung-a-app.formai.example", uri).status_code == 404, uri
    assert _gate(c, "ursprung-a-app.formai.example", "/app/_vendor/fixa-knapp.js").status_code == 204


def test_inloggning_fran_appvard_gar_via_forma(monkeypatch):
    c = TestClient(m.app)
    _skapa_privat(c, monkeypatch, "ursprung-c")

    async def _ingen(cookie):
        return ""
    monkeypatch.setattr(_common, "_email_ur_sso_session", _ingen)
    g = _gate(c, "ursprung-c-app.formai.example", "/app/ursprung-c/")
    assert g.status_code == 303
    loc = urlparse(g.headers["location"])
    assert (loc.scheme, loc.netloc, loc.path) == ("https", "forma.formai.example", "/oauth2/start")
    assert parse_qs(loc.query)["rd"] == ["https://ursprung-c-app.formai.example/app/ursprung-c/"]
