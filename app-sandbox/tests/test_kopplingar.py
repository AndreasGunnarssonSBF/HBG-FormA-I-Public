"""Kopplingarna (pilot 2026-10-05): Matomo, Search Console, Ungapped → en apps ./data.

Det som MÅSTE hålla:
  * nycklar lämnar aldrig servern och står aldrig i en adress;
  * bara sammanställd statistik — skyddsnätet tar bort det som liknar personuppgifter;
  * intern data skrivs aldrig i en öppen app;
  * en körning varje natt ger inga dubbletter, och topplistor som krympt städas;
  * inget test går ut på nätet.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
from datetime import date
from urllib.parse import parse_qs

import httpx
import pytest

from app import kopplingar as k, kopplingar_kor, kopplingskallor as kk
from app._common import reg
from app.config import settings

IDAG = date(2026, 10, 5)
REPO = os.path.join(os.path.dirname(__file__), "..", "..")


def svar(data, status=200):
    return httpx.Response(status, json=data, request=httpx.Request("GET", "https://x"))


def koppling(**over):
    d = {"id": "kf-matomo", "typ": "matomo", "aktiv": False, "app": "", "agare": "agare@exempelby.se",
         "klass": "intern", "hemlighet": "kf-matomo-token",
         "installningar": {"bas_url": "https://matomo.example", "site_id": 3, "dagar": 2}}
    d.update(over)
    return k.validera(d)


# ---- Konfiguration ---------------------------------------------------------------------------

def test_repots_kopplingar_ar_giltiga_och_avstangda():
    alla, fel = k.las_konfig(os.path.join(REPO, "config", "kopplingar.yaml"))
    assert fel == [] and {x["id"] for x in alla} == {"kf-matomo", "kf-search-console", "kf-ungapped"}
    assert not any(x["aktiv"] for x in alla)          # landar avstängda
    assert {x["klass"] for x in alla} == {"öppen"}     # summor utan personer — delbar panel (2026-10-05)


@pytest.mark.parametrize("over, ord_", [
    ({"klass": "personuppgift"}, "sammanställd statistik"),
    ({"agare": ""}, "agare"),
    ({"typ": "facebook"}, "typ måste vara"),
    ({"aktiv": True, "app": ""}, "måste ha en app"),
    ({"hemlighet": "../../etc/passwd"}, "hemlighet"),
])
def test_validering(over, ord_):
    with pytest.raises(ValueError, match=ord_):
        koppling(**over)


# ---- Skyddsnätet --------------------------------------------------------------------------------

def test_rensa_tar_bort_det_som_liknar_personuppgifter():
    post, n = k.rensa({"nyckel": "kampanj:1", "kampanjnamn": "Oktober", "email": "a@b.se", "namn": "Anna",
                       "antal_prenumeranter": 1200, "sida": "https://x/", "notering": "kontakta anna@exempelby.se",
                       "pnr": "19800101-1234", "besok": 5})
    assert post == {"nyckel": "kampanj:1", "kampanjnamn": "Oktober", "antal_prenumeranter": 1200,
                    "sida": "https://x/", "notering": "[borttaget]", "pnr": "[borttaget]", "besok": 5}
    assert n == 4


def test_fragedelen_tas_bort_ur_adresser():
    assert kk.utan_fragedel("https://kommun.example/sok?email=a@b.se#x") == "https://kommun.example/sok"


# ---- Matomo ---------------------------------------------------------------------------------------

def matomo_http(anrop):
    def http(metod, url, **kw):
        anrop.append((metod, url, kw.get("data")))
        m = kw["data"]["method"]
        return svar({
            "VisitsSummary.get": {"2026-10-03": {"nb_visits": 120, "nb_uniq_visitors": 90, "nb_actions": 300,
                                                 "bounce_rate": "45%", "avg_time_on_site": 61},
                                  "2026-10-04": []},
            "Actions.getPageUrls": [{"label": "/bygglov", "url": "https://h.se/bygglov?namn=Anna", "nb_visits": 50, "nb_hits": 70}],
            "Referrers.getReferrerType": [{"label": "Sökmotorer", "nb_visits": 80}],
            "DevicesDetection.getType": [{"label": "Smartphone", "nb_visits": 60}],
        }[m])
    return http


def test_matomo_token_i_kroppen_aldrig_i_adressen():
    anrop = []
    ut = kk.matomo({"bas_url": "https://matomo.example/", "site_id": 3, "dagar": 2}, "HEMLIG", IDAG, matomo_http(anrop))
    assert all(m == "POST" and "HEMLIG" not in url and d["token_auth"] == "HEMLIG" for m, url, d in anrop)
    assert [p["datum"] for p in ut["besok"]] == ["2026-10-03", "2026-10-04"]
    assert ut["besok"][0]["avvisning_procent"] == 45.0 and ut["besok"][1]["besok"] == 0      # tom dag = 0
    assert ut["sidor"][0]["sida"] == "https://h.se/bygglov"                                   # ?namn=… borta
    assert anrop[0][2]["date"] == "2026-10-03,2026-10-04"                                     # t.o.m. i går
    assert not any("Live." in d["method"] for _, _, d in anrop)


def test_matomo_fel_ger_begripligt_besked():
    with pytest.raises(kk.KallFel, match="nekade åtkomst"):
        kk.matomo({"bas_url": "https://m.example", "site_id": 1}, "t", IDAG, lambda *a, **kw: svar({}, 401))
    with pytest.raises(kk.KallFel, match="ogiltig token"):
        kk.matomo({"bas_url": "https://m.example", "site_id": 1}, "t", IDAG,
                  lambda *a, **kw: svar({"result": "error", "message": "ogiltig token"}))
    with pytest.raises(kk.KallFel, match="https"):
        kk.matomo({"bas_url": "http://m.example", "site_id": 1}, "t", IDAG)


# ---- Search Console -------------------------------------------------------------------------------

def test_search_console_signerar_jwt_och_hamtar_sammanstallt():
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    privat = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = privat.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption()).decode()
    konto = json.dumps({"client_email": "forma@proj.iam.gserviceaccount.com", "private_key": pem,
                        "token_uri": "https://oauth2.googleapis.com/token"})
    sett = {}

    def http(metod, url, **kw):
        if "oauth2" in url:
            jwt = kw["data"]["assertion"]
            h, c, s = jwt.split(".")
            pad = lambda x: x + "=" * (-len(x) % 4)  # noqa: E731
            privat.public_key().verify(base64.urlsafe_b64decode(pad(s)), f"{h}.{c}".encode(),
                                       padding.PKCS1v15(), hashes.SHA256())        # äkta signatur
            sett["krav"] = json.loads(base64.urlsafe_b64decode(pad(c)))
            return svar({"access_token": "TOKEN"})
        sett.setdefault("fragor", []).append((url, kw["json"], kw["headers"]))
        dim = kw["json"]["dimensions"][0]
        return svar({"rows": {
            "date": [{"keys": ["2026-10-01"], "clicks": 10, "impressions": 200, "ctr": 0.05, "position": 7.25}],
            "query": [{"keys": ["anna andersson bygglov"], "clicks": 1, "impressions": 12, "ctr": 0.08, "position": 4},
                      {"keys": ["bygglov exempelby"], "clicks": 40, "impressions": 900, "ctr": 0.0444, "position": 2.1}],
            "page": [{"keys": ["https://kommun.example/bygglov?utm=x"], "clicks": 30, "impressions": 500, "ctr": 0.06, "position": 3}],
        }[dim]})

    ut = kk.search_console({"webbplats": "sc-domain:kommun.example", "dagar": 28}, konto, IDAG, http)
    assert sett["krav"]["scope"] == kk.GSC_SCOPE and sett["krav"]["iss"].startswith("forma@")
    url, kropp, huvud = sett["fragor"][0]
    assert "sc-domain%3Akommun.example" in url and huvud["Authorization"] == "Bearer TOKEN"
    assert kropp["endDate"] == "2026-10-02"                      # tre dygns fördröjning hos Google
    assert ut["dagar"][0] == {"nyckel": "dag:2026-10-01", "datum": "2026-10-01", "klick": 10, "visningar": 200,
                              "ctr_procent": 5.0, "position": 7.2}
    # Sällsynta sökord (under 50 visningar) kan vara ett namn — de följer inte med.
    assert [(s["plats"], s["sokord"]) for s in ut["sokord"]] == [(1, "bygglov exempelby")]
    assert ut["sidor"][0]["sida"] == "https://kommun.example/bygglov"


def test_search_console_trasig_nyckelfil():
    with pytest.raises(kk.KallFel, match="giltig JSON"):
        kk.search_console({"webbplats": "x"}, "inte json", IDAG)
    with pytest.raises(kk.KallFel, match="saknar 'private_key'"):
        kk.search_console({"webbplats": "x"}, json.dumps({"client_email": "a", "token_uri": "b"}), IDAG)


# ---- Ungapped ---------------------------------------------------------------------------------------

def test_ungapped_vantar_pa_dokumentationen():
    with pytest.raises(kk.KallFel, match="API-dokumentation"):
        kk.ungapped({"sokvag": "", "falt": {}}, "nyckel", IDAG)


def test_ungapped_sparar_bara_vitlistade_falt():
    kallsvar = {"data": [{"id": 7, "name": "Oktoberbrevet", "sent": 1200, "opens": 600,
                          "recipients": [{"email": "anna@exempelby.se"}], "subscriber_list": "Alla"}]}
    sett = {}
    ut = kk.ungapped({"sokvag": "/v1/campaigns", "lista": "data", "falt": {"name": "kampanjnamn", "sent": "antal_skickade",
                                                                          "opens": "antal_oppnade"}},
                     "NYCKEL", IDAG, lambda m, url, **kw: (sett.update(url=url, h=kw["headers"]), svar(kallsvar))[1])
    assert ut == {"kampanjer": [{"nyckel": "kampanj:7", "kampanjnamn": "Oktoberbrevet", "antal_skickade": 1200,
                                 "antal_oppnade": 600}]}
    assert sett["h"] == {"Authorization": "Bearer NYCKEL"} and sett["url"] == "https://api.ungapped.com/v1/campaigns"


# ---- Motorn ------------------------------------------------------------------------------------------

class Lager:
    """formai-data i minnet: samling → {id: data}."""
    def __init__(self):
        self.d, self.n = {}, 0

    async def proxy(self, metod, pid, path, key, params=None, json_body=None):
        assert key == "pk-test"
        delar = path.split("/")
        s = self.d.setdefault(delar[0], {})
        if metod == "GET":
            return 200, {"records": [{"id": i, "data": v} for i, v in s.items()]}
        if metod == "POST":
            self.n += 1
            s[f"r{self.n}"] = json_body
            return 200, {"id": f"r{self.n}"}
        if metod == "PUT":
            s[delar[1]] = json_body
            return 200, {}
        if metod == "DELETE":
            s.pop(delar[1])
            return 200, {}


@pytest.fixture()
def app_med_lager(monkeypatch):
    pid = "app-kopplingstest"
    reg.upsert(pid, "Panel", "pk-test", owner_email="agare@exempelby.se")
    os.makedirs(os.path.join(settings.apps_dir, pid), exist_ok=True)
    with open(os.path.join(settings.apps_dir, pid, "project.md"), "w", encoding="utf-8") as fh:
        fh.write("# Panel\n\nDataklass: intern\n")
    lager = Lager()
    monkeypatch.setattr(k.hd, "proxy", lager.proxy)
    return pid, lager


def kor(kopp, http, **kw):
    return asyncio.run(k.kor(kopp, IDAG, http=http, hamta_hemlighet=lambda n: "HEMLIG", **kw))


def test_nattlig_korning_ger_inga_dubbletter_och_stadar_topplistor(app_med_lager):
    pid, lager = app_med_lager
    kopp = koppling(app=pid)
    r1 = kor(kopp, matomo_http([]))
    assert r1["ok"] and r1["samlingar"]["matomo_besok"]["skapade"] == 2
    r2 = kor(kopp, matomo_http([]))
    assert r2["samlingar"]["matomo_besok"] == {"poster": 2, "skapade": 0, "uppdaterade": 2, "borttagna": 0}
    assert len(lager.d["matomo_besok"]) == 2 and all(v["koppling"] == "kf-matomo" for v in lager.d["matomo_besok"].values())
    # Topplistan krymper → den gamla platsen 2 städas bort.
    lager.d["matomo_sidor"]["extra"] = {"nyckel": "sida:2", "sida": "/gammal"}
    kor(kopp, matomo_http([]))
    assert [v["nyckel"] for v in lager.d["matomo_sidor"].values()] == ["sida:1"]
    (status,) = lager.d[k.STATUS_SAMLING].values()
    assert status["ok"] is True and status["samlingar"]["matomo_besok"] == 2


def test_torr_korning_skriver_ingenting(app_med_lager):
    pid, lager = app_med_lager
    r = kor(koppling(app=pid), matomo_http([]), torr=True)
    assert r["ok"] and r["samlingar"]["matomo_besok"] == {"poster": 2} and lager.d == {}


def test_intern_data_skrivs_aldrig_i_en_oppen_app(app_med_lager):
    pid, lager = app_med_lager
    with open(os.path.join(settings.apps_dir, pid, "project.md"), "w", encoding="utf-8") as fh:
        fh.write("Dataklass: öppen\n")
    r = kor(koppling(app=pid), lambda *a, **kw: pytest.fail("källan ska inte ens anropas"))
    assert not r["ok"] and "öppen app" in r["fel"] and lager.d == {}


def test_saknad_nyckel_syns_i_statusen(app_med_lager):
    pid, lager = app_med_lager

    def ingen(namn):
        raise kk.KallFel(f"hemligheten '{namn}' finns inte i hemlighetskatalogen")
    r = asyncio.run(k.kor(koppling(app=pid), IDAG, http=matomo_http([]), hamta_hemlighet=ingen))
    assert not r["ok"] and "finns inte" in r["fel"]
    (status,) = lager.d[k.STATUS_SAMLING].values()
    assert status["ok"] is False and "finns inte" in status["fel"]


def test_hemlighet_las_fran_katalogen(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "kopplingar_hemligheter", str(tmp_path))
    (tmp_path / "kf-matomo-token").write_text("abc123\n", encoding="utf-8")
    assert k.hemlighet("kf-matomo-token") == "abc123"
    with pytest.raises(kk.KallFel, match="finns inte"):
        k.hemlighet("saknas")


def test_cli_utan_aktiva_kopplingar(monkeypatch, capsys):
    monkeypatch.setattr(settings, "kopplingar_config", os.path.join(REPO, "config", "kopplingar.yaml"))
    assert kopplingar_kor.main([]) == 0 and "ingen aktiv koppling" in capsys.readouterr().out
