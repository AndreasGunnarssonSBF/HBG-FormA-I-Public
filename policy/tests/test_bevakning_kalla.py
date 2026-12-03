"""Egna källor och säker hämtning (bevakning_kalla.py, 2026-11-18).

Det som ska hålla: bara https mot publika adresser — även efter omdirigering — så att en
användare inte kan få policy att läsa en intern tjänst; sociala medier stoppas med ett
begripligt besked; en adress blir RSS om den har ett flöde (direkt, utpekat eller på /feed)
och annars sidbevakning med ett föreslaget mönster; förvaltningen kan spärra en domän.
Inget test går ut på nätet: DNS och HTTP byts ut.
"""
from __future__ import annotations

import socket
from datetime import date

import pytest

from app import bevakning, bevakning_kalla as bk, bevakning_tjanst as tj, funktioner

IDAG = date(2026, 11, 18)
ANNA = "anna@exempelby.se"


@pytest.fixture(autouse=True)
def miljo(tmp_path, monkeypatch):
    for mod in (bevakning, funktioner):
        monkeypatch.setattr(mod.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "funktioner_path", "", raising=False)
    monkeypatch.setattr(tj, "is_admin", lambda e: False)
    tj._anrop.clear()

    def dns(vard, port, type=None):          # noqa: A002
        ip = {"intern.exempel.se": "10.1.2.3", "meta.exempel.se": "169.254.169.254",
              "lokal.exempel.se": "127.0.0.1"}.get(vard, "93.184.216.34")
        if vard.replace(".", "").isdigit():
            ip = vard
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]
    monkeypatch.setattr(bk.socket, "getaddrinfo", dns)
    return tmp_path


RSS = ("<?xml version='1.0'?><rss><channel><title>Exempelbloggen</title>"
       + "".join(f"<item><title>Inlägg nummer {i} om AI</title><link>https://exempel.se/p/inlagg-{i}</link>"
                 f"<pubDate>Mon, 1{i} Nov 2026 08:00:00 GMT</pubDate></item>" for i in range(1, 4))
       + "</channel></rss>")
SIDA = ("<html><head><title>Exempel – nyheter</title></head><body><nav><a href='/om-oss/kontakt-oss'>Kontakt</a></nav>"
        + "".join(f"<a href='/nyheter/2026-11-1{i}-en-lang-nyhet-om-ai'>En lång nyhet om AI nummer {i}</a>" for i in range(1, 5))
        + "<a href='/om'>Om</a></body></html>")


# ---- Spärren mot interna adresser ---------------------------------------------------------

@pytest.mark.parametrize("url,besked", [
    ("http://exempel.se/rss", "https"),
    ("https://exempel.se:8080/rss", "port 443"),
    ("https://anna:hemligt@exempel.se/", "inloggningsuppgifter"),
    ("https://intern.exempel.se/", "publik"),
    ("https://meta.exempel.se/latest/meta-data", "publik"),
    ("https://lokal.exempel.se/", "publik"),
    ("https://10.0.0.5/", "publik"),
    ("https://litellm/", "publik"),
    ("https://redis.internal/", "publik"),
])
def test_bara_publika_https_adresser(url, besked):
    with pytest.raises(bk.Spärr, match=besked):
        bk.kontrollera(url)


def test_publik_adress_slapps():
    assert bk.kontrollera("https://www.exempel.se/feed") == "www.exempel.se"


def test_omdirigering_till_intern_adress_stoppas(monkeypatch):
    """Första hoppet är publikt, men svaret pekar om till en intern adress."""
    anrop = []

    class Svar:
        def __init__(self, status, location=None):
            self.status_code, self.headers, self.extensions, self.encoding = status, {"location": location} if location else {}, {}, "utf-8"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_bytes(self):
            yield b"hemligt"

    class Klient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def stream(self, metod, url):
            anrop.append(url)
            return Svar(302, "https://10.0.0.7/admin") if "exempel.se" in url else Svar(200)
    monkeypatch.setattr(bk.httpx, "Client", Klient)
    with pytest.raises(bk.Spärr):
        bk.hamta("https://exempel.se/rss")
    assert anrop == ["https://exempel.se/rss"]          # den interna adressen anropades aldrig


def test_hamtaren_ar_den_sakra_for_alla_kallor(monkeypatch):
    sett = []
    monkeypatch.setattr(bk, "hamta", lambda url: (sett.append(url), (200, "x"))[1])
    assert bevakning.hamta_http("https://exempel.se/rss") == (200, "x") and sett == ["https://exempel.se/rss"]


# ---- Spärrlistan ------------------------------------------------------------------------------

def test_forvaltningen_kan_sparra_en_doman():
    bk.sparra("https://www.exempel.se/nyheter", "admin@exempelby.se", "Tillåter inte automatisk läsning")
    assert "exempel.se" in bk.las_sparrade()
    with pytest.raises(bk.Spärr, match="spärrad"):
        bk.kontrollera("https://blogg.exempel.se/feed")      # underdomäner också
    bk.ta_bort_sparr("exempel.se")
    assert bk.kontrollera("https://blogg.exempel.se/feed")
    with pytest.raises(ValueError):
        bk.sparra("inte en domän", "admin@exempelby.se")


# ---- Prova en adress ------------------------------------------------------------------------

def hamtare(sidor: dict):
    def f(url):
        return (200, sidor[url]) if url in sidor else (404, "")
    return f


def test_rss_direkt():
    r = bk.undersok("exempel.se/feed", hamta_fn=hamtare({"https://exempel.se/feed": RSS}), idag=IDAG)
    assert r["form"] == "rss" and r["namn"] == "Exempelbloggen" and r["antal"] == 3 and r["url"] == "https://exempel.se/feed"


def test_sida_som_pekar_ut_sitt_flode():
    html = "<html><head><link rel='alternate' type='application/rss+xml' href='/nyhetsbrev/arkiv.xml'></head><body></body></html>"
    r = bk.undersok("https://exempel.se/nyhetsbrev", hamta_fn=hamtare({
        "https://exempel.se/nyhetsbrev": html, "https://exempel.se/nyhetsbrev/arkiv.xml": RSS}), idag=IDAG)
    assert r["form"] == "rss" and r["url"] == "https://exempel.se/nyhetsbrev/arkiv.xml"


def test_substack_far_sitt_flode():
    r = bk.undersok("https://kommunnytt.substack.com", hamta_fn=hamtare({
        "https://kommunnytt.substack.com": "<html><body>Välkommen</body></html>",
        "https://kommunnytt.substack.com/feed": RSS}), idag=IDAG)
    assert r["form"] == "rss" and r["url"] == "https://kommunnytt.substack.com/feed"


def test_webbsida_utan_rss_blir_sidbevakning_med_monster():
    r = bk.undersok("https://exempel.se/nyheter", hamta_fn=hamtare({"https://exempel.se/nyheter": SIDA}), idag=IDAG)
    assert r["form"] == "sida" and r["monster"] == "/nyheter/" and r["antal"] == 4
    assert all("nyhet om AI" in x["titel"] for x in r["exempel"])


def test_monstret_gar_ett_led_djupare_nar_nyheterna_delar_det():
    html = ("".join(f"<a href='/sv/nyheter/en-lang-nyhet-nummer-{i}'>En lång nyhet om AI nummer {i}</a>" for i in range(5))
            + "<a href='/sv/om-oss/var-organisation'>Vår organisation och ledning</a>")
    assert bk.foresla_monster(html, "https://www.ai.se/sv/nyheter") == "/sv/nyheter/"
    blandat = "".join(f"<a href='/sv/{d}/en-lang-sida-{i}'>Sida {i}</a>" for i, d in enumerate(["a", "b", "c", "d"]))
    assert bk.foresla_monster(blandat, "https://exempel.se/") == "/sv/"


def test_artal_i_monstret_blir_tidlost():
    html = "".join(f"<a href='/2026/november/en-lang-nyhet-nummer-{i}'>En lång nyhet nummer {i}</a>" for i in range(4))
    assert bk.foresla_monster(html, "https://news.linkedin.com/news") == "/20"
    html = "".join(f"<a href='/nyheter/2026/en-lang-nyhet-nummer-{i}'>En lång nyhet nummer {i}</a>" for i in range(4))
    assert bk.foresla_monster(html, "https://exempel.se/nyheter") == "/nyheter/20"


@pytest.mark.parametrize("url,socialt", [
    ("https://www.linkedin.com/in/anna-andersson", True),
    ("https://www.linkedin.com/company/exempelby-kommun/posts/", True),
    ("https://www.linkedin.com/posts/anna_ai-activity-123", True),
    ("https://www.linkedin.com/pulse/ai-i-kommuner-anna", True),
    ("https://www.linkedin.com/", True),
    ("https://news.linkedin.com/news", False),
    ("https://www.linkedin.com/blog/", False),
    ("https://www.linkedin.com/business/sales/blog/", False),
    ("https://www.facebook.com/exempelby", True),
    ("https://exempel.se/linkedin-tips", False),
])
def test_linkedins_egna_publikationer_gar_bra(url, socialt):
    assert bk.ar_socialt_innehall(url) is socialt


def test_flode_som_kopierar_linkedin_inlagg_stoppas():
    flode = ("<rss><channel><title>LinkedIn via rss.app</title>" + "".join(
        f"<item><title>Inlägg {i} av Anna</title><link>https://www.linkedin.com/posts/anna_inlagg-{i}</link>"
        f"<pubDate>Mon, 1{i} Nov 2026 08:00:00 GMT</pubDate></item>" for i in range(1, 4)) + "</channel></rss>")
    with pytest.raises(bk.Spärr, match="LinkedIn"):
        bk.undersok("https://rss.app/feeds/abc.xml", hamta_fn=hamtare({"https://rss.app/feeds/abc.xml": flode}), idag=IDAG)


def test_linkedin_stoppas_med_forklaring():
    with pytest.raises(bk.Spärr, match="inloggning"):
        bk.undersok("https://www.linkedin.com/company/exempelby-kommun", hamta_fn=lambda u: pytest.fail("ska inte hämtas"))


def test_inget_att_bevaka_ger_besked():
    with pytest.raises(ValueError, match="varken ett RSS-flöde"):
        bk.undersok("https://exempel.se", hamta_fn=hamtare({"https://exempel.se": "<html><a href='/om'>Om</a></html>"}), idag=IDAG)


# ---- Självbetjäningen -----------------------------------------------------------------------

def test_egen_kalla_blir_en_kalla_i_motorn():
    utkast = {"namn": "Egna", "fragor": ["Vad händer med AI?"], "kallval": [
        {"typ": "egen", "url": "https://exempel.se/feed", "form": "rss", "namn": "Exempelbloggen"},
        {"typ": "egen", "url": "https://exempel.se/nyheter", "form": "sida", "monster": "/nyheter/", "namn": "Exempel"},
        {"typ": "egen", "url": "http://osaker.se/feed", "form": "rss"},           # inte https → rensas bort
        {"typ": "egen", "url": "https://exempel.se/x", "form": "sida"}]}           # sida utan mönster → bort
    p = bevakning.validera(tj.bygg_profil(utkast, ANNA, "u-egna"), "u-egna.json")
    assert [(k["typ"], k["adress"], k.get("monster")) for k in p["kallor"]] == [
        ("rss", "https://exempel.se/feed", None), ("sida", "https://exempel.se/nyheter", "/nyheter/")]


def test_sparrad_eller_intern_egen_kalla_kan_inte_sparas():
    bk.sparra("exempel.se", "admin@exempelby.se")
    utkast = {"namn": "Egna", "fragor": ["Vad?"], "kallval": [
        {"typ": "egen", "url": "https://exempel.se/feed", "form": "rss", "namn": "Ex"},
        {"typ": "egen", "url": "https://intern.exempel.se/feed", "form": "rss", "namn": "Intern"}]}
    with pytest.raises(ValueError, match="spärrad"):
        tj.bygg_profil(utkast, ANNA, "u-x")


def test_api_prova_kalla_och_sparr_bara_for_admin(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routers import bevakning as router_mod
    admin = "admin@exempelby.se"
    monkeypatch.setattr(router_mod, "is_admin", lambda e: e == admin)
    monkeypatch.setattr(tj, "is_admin", lambda e: e == admin)
    monkeypatch.setattr(bk, "hamta", hamtare({"https://exempel.se/feed": RSS}))
    app = FastAPI()
    app.include_router(router_mod.router)
    k = TestClient(app)
    r = k.post("/bevakning/api/prova-kalla", json={"url": "https://exempel.se/feed"}, headers={"X-Auth-Request-Email": ANNA})
    assert r.status_code == 200 and r.json()["form"] == "rss"
    r = k.post("/bevakning/api/prova-kalla", json={"url": "https://www.linkedin.com/in/someone"}, headers={"X-Auth-Request-Email": ANNA})
    assert r.status_code == 422 and "LinkedIn" in r.json()["detail"]
    assert k.post("/bevakning/api/sparrade-domaner", json={"doman": "exempel.se"}, headers={"X-Auth-Request-Email": ANNA}).status_code == 403
    assert k.post("/bevakning/api/sparrade-domaner", json={"doman": "exempel.se"}, headers={"X-Auth-Request-Email": admin}).status_code == 200
    fv = k.get("/bevakning/api/forvaltning", headers={"X-Auth-Request-Email": admin}).json()
    assert "exempel.se" in fv["sparrade"] and "egna_kallor" in fv
    assert k.delete("/bevakning/api/sparrade-domaner/exempel.se", headers={"X-Auth-Request-Email": admin}).json()["sparrade"] == {}
