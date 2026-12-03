"""Gallringsmotorn — spärrarna är det som testas.

Poängen med testerna är inte att bevisa att motorn KAN radera, utan att den
INTE gör det utan beslut: utan frist, utan huvudströmbrytare, eller på en post
vars tidsstämpel inte går att tolka. Arkivlagen gör felaktig radering värre än
utebliven radering.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from app import gallring
from app.config import settings


def _iso(dagar_sedan: float) -> str:
    return (datetime.now(timezone.utc)
            - timedelta(days=dagar_sedan)).isoformat(timespec="seconds")


@pytest.fixture()
def projekt(tmp_path, monkeypatch):
    """Egen projekt-katalog per test (motorn skriver i settings.projects_dir)."""
    monkeypatch.setattr(settings, "projects_dir", str(tmp_path))
    return tmp_path


def _policy(monkeypatch, slag: list[dict], aktiverad: bool = True) -> None:
    monkeypatch.setattr(gallring, "load_policy",
                        lambda: {"version": "test", "aktiverad": aktiverad,
                                 "historik_max": 5, "uppgiftsslag": slag})


def _skriv(projekt, namn: str, data) -> str:
    path = os.path.join(str(projekt), namn)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return path


_LISTSLAG = {"id": "testlogg", "namn": "Testlogg", "kalla": "json_lista",
             "fil": "_test.json", "tidsfalt": "created_at", "atgard": "radera"}


# --- den riktiga konfigurationen ---------------------------------------------

def test_riktiga_konfigurationen_gallrar_inget_an():
    """Skarpa config/gallring.yaml ska vara avstängd och sakna frister tills
    dataskyddssamordnaren beslutat. Faller detta test har någon slagit på
    gallring — kontrollera att beslutet finns i dokumenthanteringsplanen."""
    policy = gallring.load_policy()
    assert policy["uppgiftsslag"], "gallring.yaml lästes inte in"
    assert policy["aktiverad"] is False
    assert all(s.get("frist_dagar") is None for s in policy["uppgiftsslag"])


def test_alla_uppgiftsslag_har_kand_kalla():
    # app_filer tillkom 2026-09-23: underlag uppladdade i byggda appar. De ligger i
    # datatjänsten, så motorn beställer gallringen av app-sandbox — men BESLUTET
    # (frist + de tre spärrarna) stannar här, som för alla andra källor.
    kanda = {"json_lista", "json_objekt_lista", "katalog", "extern", "ingen_lagring",
             "app_filer"}
    for slag in gallring.load_policy()["uppgiftsslag"]:
        assert slag.get("kalla") in kanda, f"{slag.get('id')}: okänd källa"
        assert slag.get("id") and slag.get("namn") and slag.get("arkivlag")


# --- spärrarna ---------------------------------------------------------------

def test_utan_frist_raderas_inget(projekt, monkeypatch):
    _skriv(projekt, "_test.json", [{"created_at": _iso(9999)}])
    _policy(monkeypatch, [{**_LISTSLAG, "frist_dagar": None}])

    korning = gallring.kor(torrkorning=False)
    rad = korning["uppgiftsslag"][0]

    assert rad["status"] == "frist_saknas"
    assert korning["antal_raderade"] == 0
    with open(os.path.join(str(projekt), "_test.json"), encoding="utf-8") as f:
        assert len(json.load(f)) == 1


def test_avstangd_huvudstrombrytare_raderar_inte(projekt, monkeypatch):
    _skriv(projekt, "_test.json", [{"created_at": _iso(400)}])
    _policy(monkeypatch, [{**_LISTSLAG, "frist_dagar": 30}], aktiverad=False)

    korning = gallring.kor(torrkorning=False)

    assert korning["torrkorning"] is True
    assert korning["uppgiftsslag"][0]["status"] == "torrkorning"
    with open(os.path.join(str(projekt), "_test.json"), encoding="utf-8") as f:
        assert len(json.load(f)) == 1


def test_torrkorning_rapporterar_men_ror_inget(projekt, monkeypatch):
    _skriv(projekt, "_test.json", [{"created_at": _iso(400)}, {"created_at": _iso(1)}])
    _policy(monkeypatch, [{**_LISTSLAG, "frist_dagar": 30}])

    rad = gallring.inventera()["uppgiftsslag"][0]

    assert rad["status"] == "torrkorning"
    assert (rad["antal"], rad["antal_over_frist"]) == (2, 1)
    with open(os.path.join(str(projekt), "_test.json"), encoding="utf-8") as f:
        assert len(json.load(f)) == 2


def test_otolkbar_tidsstampel_behalls(projekt, monkeypatch):
    _skriv(projekt, "_test.json", [{"created_at": "i förrgår"}, {},
                                   {"created_at": _iso(400)}])
    _policy(monkeypatch, [{**_LISTSLAG, "frist_dagar": 30}])

    rad = gallring.kor(torrkorning=False)["uppgiftsslag"][0]

    assert rad["antal_okand_tid"] == 2
    assert rad["raderade"] == 1
    with open(os.path.join(str(projekt), "_test.json"), encoding="utf-8") as f:
        assert len(json.load(f)) == 2


def test_annan_atgard_an_radera_ror_inget(projekt, monkeypatch):
    """`anonymisera` är inte byggt — då ska motorn låta bli, inte radera."""
    _skriv(projekt, "_test.json", [{"created_at": _iso(400)}])
    _policy(monkeypatch, [{**_LISTSLAG, "frist_dagar": 30, "atgard": "anonymisera"}])

    rad = gallring.kor(torrkorning=False)["uppgiftsslag"][0]

    assert rad["status"] == "frist_saknas"
    with open(os.path.join(str(projekt), "_test.json"), encoding="utf-8") as f:
        assert len(json.load(f)) == 1


# --- att den faktiskt gallrar när allt är på plats ----------------------------

def test_gallrar_over_frist_och_sparar_resten(projekt, monkeypatch):
    _skriv(projekt, "_test.json",
           [{"created_at": _iso(400), "x": "gammal"},
            {"created_at": _iso(31), "x": "precis över"},
            {"created_at": _iso(29), "x": "precis under"}])
    _policy(monkeypatch, [{**_LISTSLAG, "frist_dagar": 30}])

    korning = gallring.kor(torrkorning=False)

    assert korning["antal_raderade"] == 2
    with open(os.path.join(str(projekt), "_test.json"), encoding="utf-8") as f:
        kvar = json.load(f)
    assert [p["x"] for p in kvar] == ["precis under"]


def test_json_objekt_lista_ror_bara_sin_nyckel(projekt, monkeypatch):
    _skriv(projekt, "_integrity.json",
           {"baseline": {"rors": "ej"}, "historik": [{"tid": _iso(400)},
                                                     {"tid": _iso(1)}]})
    _policy(monkeypatch, [{"id": "integritetslogg", "namn": "I", "atgard": "radera",
                           "kalla": "json_objekt_lista", "fil": "_integrity.json",
                           "nyckel": "historik", "tidsfalt": "tid", "frist_dagar": 30}])

    gallring.kor(torrkorning=False)

    with open(os.path.join(str(projekt), "_integrity.json"), encoding="utf-8") as f:
        data = json.load(f)
    assert data["baseline"] == {"rors": "ej"}
    assert len(data["historik"]) == 1


def test_katalog_skyddar_plattformens_egna_filer(projekt, monkeypatch):
    gammal = datetime.now(timezone.utc) - timedelta(days=400)
    stamp = (gammal.timestamp(), gammal.timestamp())
    for namn in ("_consents.json", "gammal-app", "ny-app"):
        path = os.path.join(str(projekt), namn)
        os.makedirs(path) if not namn.endswith(".json") else open(path, "w").close()
    for namn in ("_consents.json", "gammal-app"):
        os.utime(os.path.join(str(projekt), namn), stamp)
    _policy(monkeypatch, [{"id": "projektfiler", "namn": "P", "kalla": "katalog",
                           "katalog": "", "atgard": "radera", "frist_dagar": 30}])

    rad = gallring.kor(torrkorning=False)["uppgiftsslag"][0]

    assert rad["raderade"] == 1
    kvar = set(os.listdir(str(projekt))) - {"_gallring.json"}
    assert kvar == {"_consents.json", "ny-app"}


def test_katalog_ser_djup_andring(projekt, monkeypatch):
    """En app vars rot är gammal men som ändrats djupt inne är AKTIV — den får
    inte gallras. Katalogens egen mtime räcker alltså inte som åldersmått."""
    gammal = (datetime.now(timezone.utc) - timedelta(days=400)).timestamp()
    app = os.path.join(str(projekt), "app")
    os.makedirs(os.path.join(app, "src"))
    fil = os.path.join(app, "src", "index.ts")
    open(fil, "w").close()
    for path in (app, os.path.join(app, "src")):
        os.utime(path, (gammal, gammal))
    _policy(monkeypatch, [{"id": "projektfiler", "namn": "P", "kalla": "katalog",
                           "katalog": "", "atgard": "radera", "frist_dagar": 30}])

    rad = gallring.kor(torrkorning=False)["uppgiftsslag"][0]

    assert rad["antal_over_frist"] == 0
    assert os.path.exists(fil)


# --- externa lager och rapporten ---------------------------------------------

def test_extern_med_frist_men_utan_driftinstallning_ar_avvikelse(projekt, monkeypatch):
    slag = {"id": "handelselogg_llm", "namn": "H", "kalla": "extern",
            "atgard": "radera", "frist_dagar": 90}
    _policy(monkeypatch, [slag])

    utan = gallring.kor(torrkorning=False, externa_fakta={})
    med = gallring.kor(torrkorning=False, externa_fakta={"handelselogg_llm": "90d"})

    assert utan["uppgiftsslag"][0]["status"] == "atgard_saknas"
    assert utan["avvikelser"] == ["handelselogg_llm"]
    assert med["uppgiftsslag"][0]["status"] == "extern"
    assert med["avvikelser"] == []


def test_ingen_lagring_rapporteras_utan_atgard(projekt, monkeypatch):
    _policy(monkeypatch, [{"id": "ljudfiler", "namn": "L", "kalla": "ingen_lagring",
                           "atgard": "ingen", "frist_dagar": None}])

    rad = gallring.kor(torrkorning=False)["uppgiftsslag"][0]

    assert rad["status"] == "ingen_lagring"


def test_korningen_sparas_och_kapas(projekt, monkeypatch):
    _policy(monkeypatch, [{**_LISTSLAG, "frist_dagar": None}])

    for _ in range(7):
        gallring.kor()

    with open(os.path.join(str(projekt), "_gallring.json"), encoding="utf-8") as f:
        assert len(json.load(f)["korningar"]) == 5      # historik_max i _policy()
    assert gallring.senaste_korning()["version"] == "test"


def test_status_listar_det_som_saknar_beslut(projekt, monkeypatch):
    _policy(monkeypatch, [{**_LISTSLAG, "frist_dagar": None},
                          {"id": "ljudfiler", "namn": "L", "kalla": "ingen_lagring",
                           "atgard": "ingen", "frist_dagar": None}])

    status = gallring.status()

    assert status["uppgiftsslag_utan_frist"] == ["testlogg"]   # ej ljudfiler
    assert status["aktiverad"] is True


def test_trasigt_uppgiftsslag_stoppar_inte_resten(projekt, monkeypatch):
    _skriv(projekt, "_test.json", [{"created_at": _iso(1)}])
    _policy(monkeypatch, [{"id": "trasig", "namn": "T", "kalla": "fantasi",
                           "atgard": "radera", "frist_dagar": 30},
                          {**_LISTSLAG, "frist_dagar": 30}])

    korning = gallring.kor(torrkorning=False)

    assert korning["uppgiftsslag"][0]["status"] == "fel"
    assert korning["uppgiftsslag"][1]["status"] == "inget_att_gallra"
    assert korning["avvikelser"] == ["trasig"]


# --- DS-Admins styrning från admin-fliken -------------------------------------

from fastapi import FastAPI                        # noqa: E402
from fastapi.testclient import TestClient          # noqa: E402

from app.routers import gallring as gallring_router  # noqa: E402

DS = {"X-Auth-Request-Email": settings.admin_emails.split(",")[0].strip()}
VANLIG = {"X-Auth-Request-Email": "medarbetare@exempelby.se"}


@pytest.fixture()
def klient(projekt):
    """TestClient med isolerad projekt-katalog (overriden skrivs där).

    Bara gallrings-routern monteras — app.main drar in MCP-servern, som inte
    behöver finnas för att testa den här grinden."""
    app = FastAPI()
    app.include_router(gallring_router.router)
    return TestClient(app)


def test_sidan_och_apiet_kraver_ds_admin(klient):
    assert klient.get("/gallring", headers=VANLIG).status_code == 403
    assert klient.get("/gallring/status", headers=VANLIG).status_code == 403
    assert klient.put("/gallring/config", json={"aktiverad": True},
                      headers=VANLIG).status_code == 403
    assert klient.post("/gallring/torrkor", headers=VANLIG).status_code == 403
    assert klient.get("/gallring", headers=DS).status_code == 200


def test_ds_admin_sparar_frist_och_den_slar_igenom(klient, projekt):
    r = klient.put("/gallring/config", headers=DS,
                   json={"aktiverad": True, "frister": {"integritetslogg": 365}})

    assert r.json()["ok"] is True
    status = klient.get("/gallring/status", headers=DS).json()
    assert status["aktiverad"] is True
    assert status["override"]["av"] == DS["X-Auth-Request-Email"].lower()
    frist = {s["id"]: s["frist_dagar"] for s in status["uppgiftsslag"]}
    assert frist["integritetslogg"] == 365
    assert frist["samtycken"] is None          # orörda slag ärver baseline
    assert "integritetslogg" not in status["uppgiftsslag_utan_frist"]


def test_allman_handling_kraver_diarienummer(klient):
    utan = klient.put("/gallring/config", headers=DS,
                      json={"frister": {"samtycken": 365}}).json()
    med = klient.put("/gallring/config", headers=DS,
                     json={"frister": {"samtycken": 365},
                           "arkivbeslut": {"samtycken": "DNR 2026-123"}}).json()

    assert utan["ok"] is False
    assert "diarienummer" in " ".join(utan["errors"])
    assert med["ok"] is True


def test_orimliga_beslut_avvisas(klient):
    svar = klient.put("/gallring/config", headers=DS, json={
        "frister": {"ljudfiler": 30, "hittepa": 30, "integritetslogg": 0,
                    "hallbarhetslogg": 999999}}).json()

    fel = " ".join(svar["errors"])
    assert svar["ok"] is False
    assert "ljudfiler" in fel and "hittepa" in fel
    assert "integritetslogg" in fel and "hallbarhetslogg" in fel


def test_aterstall_tar_bort_beslutet(klient):
    klient.put("/gallring/config", headers=DS,
               json={"aktiverad": True, "frister": {"integritetslogg": 365}})

    klient.delete("/gallring/config", headers=DS)

    status = klient.get("/gallring/status", headers=DS).json()
    assert status["aktiverad"] is False and status["har_override"] is False
    assert all(s["frist_dagar"] is None for s in status["uppgiftsslag"])


def test_torrkorning_fran_sidan_raderar_inte_och_larmar_inte_om_externa(klient, projekt):
    _skriv(projekt, "_sustainability.json", [{"created_at": _iso(400)}])
    klient.put("/gallring/config", headers=DS,
               json={"aktiverad": True,
                     "frister": {"hallbarhetslogg": 30, "handelselogg_llm": 90}})

    korning = klient.post("/gallring/torrkor", headers=DS).json()

    rader = {r["id"]: r for r in korning["uppgiftsslag"]}
    assert korning["torrkorning"] is True and korning["antal_raderade"] == 0
    assert rader["hallbarhetslogg"]["antal_over_frist"] == 1
    # Webbsidan ser inte driftens inställningar — det får inte se ut som en avvikelse.
    assert rader["handelselogg_llm"]["status"] == "extern"
    assert korning["avvikelser"] == []
    with open(os.path.join(str(projekt), "_sustainability.json"), encoding="utf-8") as f:
        assert len(json.load(f)) == 1


# --- app_filer: underlagen i byggda appar (2026-09-23) -----------------------

def test_appfiler_utan_frist_ror_ingenting(monkeypatch):
    """Fail-closed: `frist_dagar: null` betyder beslut saknas → app-sandbox anropas inte
    ens. En glömd frist ska leda till att underlagen BEHÅLLS."""
    anrop = []

    def sparr(*a, **kw):
        anrop.append(a)
        raise AssertionError("app-sandbox anropades trots att frist saknas")

    monkeypatch.setattr(gallring.httpx, "post", sparr)
    slag = {"id": "appfiler", "namn": "Underlag", "kalla": "app_filer",
            "frist_dagar": None, "atgard": "radera", "arkivlag": "x"}
    rad = gallring._bedom(slag, aktiverad=True, torrkorning=False, externa_fakta=None)
    assert rad["status"] == "ingen_frist"
    assert anrop == []


def test_appfiler_skickar_torrkorning_vidare(monkeypatch):
    """Torrkörningen får inte tappas på vägen till app-sandbox — då raderar den skarpt."""
    skickat = {}

    class Svar:
        status_code = 200

        @staticmethod
        def json():
            return {"gamla": [], "raderade": 0, "appar_genomsokta": 2}

    def fake_post(url, json=None, headers=None, timeout=None):
        skickat.update(json or {})
        return Svar()

    monkeypatch.setattr(gallring.httpx, "post", fake_post)
    slag = {"id": "appfiler", "namn": "Underlag", "kalla": "app_filer",
            "frist_dagar": 30, "atgard": "radera", "arkivlag": "x"}
    rad = gallring._bedom(slag, aktiverad=False, torrkorning=True, externa_fakta=None)
    assert skickat["torrkorning"] is True
    assert skickat["dagar"] == 30
    assert rad["status"] == "torrkorning"
