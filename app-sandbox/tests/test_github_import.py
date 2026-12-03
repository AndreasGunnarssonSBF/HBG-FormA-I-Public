"""GitHub-repo som källa för importen (2026-11-23): tolkningen av adressen och endpointen."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import github_kalla as gk
from app import main as m
from app.routers import github

H = {"X-Admin-Key": "test-admin", "X-Auth-Request-Email": "anna@exempelby.se"}


@pytest.mark.parametrize("adress", [
    "https://github.com/organisationens-team/min-app",
    "github.com/organisationens-team/min-app.git",
    "http://www.github.com/organisationens-team/min-app/",
    "organisationens-team/min-app",
    "git@github.com:organisationens-team/min-app.git",
    "https://github.com/organisationens-team/min-app?tab=readme#start",
])
def test_repoadresser(adress):
    assert gk.tolka(adress) == [gk.Kandidat("organisationens-team", "min-app", "HEAD", "")]
    assert gk.tolka(adress)[0].url == "https://codeload.github.com/organisationens-team/min-app/zip/HEAD"


def test_gren_och_mapp_ger_kandidater_i_ordning():
    k = gk.tolka("https://github.com/o/r/tree/feature/ny/appen")
    assert [(x.ref, x.undermapp) for x in k] == [("feature", "ny/appen"), ("feature/ny", "appen"), ("feature/ny/appen", "")]
    assert k[1].url == "https://codeload.github.com/o/r/zip/refs/heads/feature/ny"
    assert k[1].tag_url == "https://codeload.github.com/o/r/zip/refs/tags/feature/ny"


def test_arkivadress():
    assert gk.tolka("https://github.com/o/r/archive/refs/heads/main.zip") == [gk.Kandidat("o", "r", "main", "")]


@pytest.mark.parametrize("adress", [
    "", "https://gitlab.com/o/r", "https://evil.example/github.com/o/r", "github.com/o",
    "github.com/o/r/blob/main/x.ts", "github.com/o/r/tree/../../etc", "github.com/-o/r",
    "github.com/o/r/tree/main/a b", "github.com/o/r@169.254.169.254", "github.com/o/r/tree",
])
def test_ogiltiga_adresser(adress):
    with pytest.raises(gk.GithubFel):
        gk.tolka(adress)


def test_hamtadressen_ar_alltid_codeload():
    for adress in ["github.com/o/r", "github.com/o/r/tree/a/b/c", "o/r.git"]:
        assert all(k.url.startswith("https://codeload.github.com/o/r/zip/") for k in gk.tolka(adress))


@pytest.fixture
def klient(monkeypatch):
    anrop: list[str] = []
    finns = {"https://codeload.github.com/o/r/zip/HEAD": b"PK-hela",
             "https://codeload.github.com/o/r/zip/refs/heads/feature/ny": b"PK-gren",
             "https://codeload.github.com/o/r/zip/refs/tags/v1": b"PK-tagg"}

    async def falsk(_k, url):
        anrop.append(url)
        return finns.get(url)
    monkeypatch.setattr(github, "_hamta", falsk)
    return TestClient(m.app), anrop


def test_endpoint_hamtar_repot(klient):
    c, anrop = klient
    r = c.post("/apps/_import/github", json={"adress": "https://github.com/o/r"}, headers=H)
    assert r.status_code == 200 and r.content == b"PK-hela"
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["x-forma-ref"] == "HEAD" and r.headers["x-forma-undermapp"] == ""


def test_endpoint_provar_gren_med_snedstreck_och_tagg(klient):
    c, anrop = klient
    r = c.post("/apps/_import/github", json={"adress": "github.com/o/r/tree/feature/ny/appen"}, headers=H)
    assert r.status_code == 200 and r.content == b"PK-gren"
    assert r.headers["x-forma-ref"] == "feature/ny" and r.headers["x-forma-undermapp"] == "appen"
    r = c.post("/apps/_import/github", json={"adress": "github.com/o/r/tree/v1"}, headers=H)
    assert r.content == b"PK-tagg"


def test_endpoint_privat_repo_ger_404_med_rad(klient):
    c, _ = klient
    r = c.post("/apps/_import/github", json={"adress": "github.com/o/privat"}, headers=H)
    assert r.status_code == 404 and "Download ZIP" in r.json()["detail"]


def test_endpoint_kraver_inloggning_och_giltig_adress(klient):
    c, anrop = klient
    assert c.post("/apps/_import/github", json={"adress": "o/r"},
                  headers={"X-Admin-Key": "test-admin"}).status_code == 401
    assert c.post("/apps/_import/github", json={"adress": "o/r"},
                  headers={"X-Admin-Key": "fel", "X-Auth-Request-Email": "a@b.se"}).status_code == 401
    r = c.post("/apps/_import/github", json={"adress": "https://gitlab.com/o/r"}, headers=H)
    assert r.status_code == 400 and anrop == []
