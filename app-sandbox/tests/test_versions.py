"""Tester för versionshistoriken: snapshot vid bygge, återgång utan ombyggnad.

Det som faktiskt måste hålla är att en återgång ger tillbaka EXAKT den kod som
kördes då, att den inte raderar något (man ska kunna ångra sin ångring), och att
bygg-cachen (node_modules) överlever."""
import os

from app import versions


def _app(tmp_path, pid="min-app"):
    """Lägg upp en app med källkod i _build/ och ett bygge i dist/."""
    root = tmp_path / pid
    src, dist = root / "_build", root / "dist"
    (src / "src").mkdir(parents=True)
    (src / "node_modules" / "react").mkdir(parents=True)
    (src / "node_modules" / "react" / "index.js").write_text("cache", encoding="utf-8")
    dist.mkdir(parents=True)
    return str(tmp_path), pid, str(src), str(dist)


def _skriv(src, dist, kod):
    with open(os.path.join(src, "src", "App.jsx"), "w", encoding="utf-8") as fh:
        fh.write(kod)
    with open(os.path.join(dist, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(f"<h1>{kod}</h1>")


def test_snapshot_sparar_kalla_och_bygge_men_inte_node_modules(tmp_path):
    apps, pid, src, dist = _app(tmp_path)
    _skriv(src, dist, "v1")
    meta = versions.snapshot(apps, pid, src, dist, note="Första bygget", author="a@b.se")

    assert meta["version"] == 1 and meta["note"] == "Första bygget"
    v = tmp_path / pid / "versions" / "1"
    assert (v / "src" / "src" / "App.jsx").read_text(encoding="utf-8") == "v1"
    assert (v / "dist" / "index.html").exists()
    # node_modules är bygg-cache, inte källkod — den ska inte kopieras per version.
    assert not (v / "src" / "node_modules").exists()


def test_snapshot_utan_bygge_hoppas_over(tmp_path):
    apps, pid, src, _ = _app(tmp_path)
    res = versions.snapshot(apps, pid, src, str(tmp_path / pid / "finns-inte"))
    assert res.get("skipped") and versions.list_versions(apps, pid) == []


def test_restore_ger_tillbaka_gammal_kod_och_behaller_historiken(tmp_path):
    apps, pid, src, dist = _app(tmp_path)
    _skriv(src, dist, "v1")
    versions.snapshot(apps, pid, src, dist, note="Fungerande")
    _skriv(src, dist, "v2-trasig")
    versions.snapshot(apps, pid, src, dist, note="Modellen förstörde den")

    res = versions.restore(apps, pid, 1, src, dist, author="a@b.se")
    assert res["ok"] and res["restored_from"] == 1

    # Både källkoden och det serverade bygget ska vara tillbaka på v1.
    assert (tmp_path / pid / "_build" / "src" / "App.jsx").read_text(encoding="utf-8") == "v1"
    assert (tmp_path / pid / "dist" / "index.html").read_text(encoding="utf-8") == "<h1>v1</h1>"
    # Bygg-cachen får inte ha rensats bort på vägen.
    assert (tmp_path / pid / "_build" / "node_modules" / "react" / "index.js").exists()

    # Historiken är additiv: v2 finns kvar och återgången ligger överst som v3.
    vs = versions.list_versions(apps, pid)
    assert [v["version"] for v in vs] == [3, 2, 1]
    assert vs[0]["note"] == "Återställd från version 1" and vs[0]["current"] is True
    # …vilket betyder att ångringen själv går att ångra:
    assert versions.restore(apps, pid, 2, src, dist)["ok"]
    assert (tmp_path / pid / "dist" / "index.html").read_text(encoding="utf-8") == "<h1>v2-trasig</h1>"


def test_restore_av_okand_version_ar_ett_fel_inte_en_tom_app(tmp_path):
    apps, pid, src, dist = _app(tmp_path)
    _skriv(src, dist, "v1")
    versions.snapshot(apps, pid, src, dist)
    res = versions.restore(apps, pid, 99, src, dist)
    assert res["ok"] is False and "99" in res["error"]
    # Appen ska stå kvar orörd — en misslyckad återgång får inte tömma dist/.
    assert (tmp_path / pid / "dist" / "index.html").read_text(encoding="utf-8") == "<h1>v1</h1>"


def test_gallring_behaller_de_senaste(tmp_path):
    apps, pid, src, dist = _app(tmp_path)
    for i in range(versions.MAX_VERSIONS + 3):
        _skriv(src, dist, f"v{i}")
        versions.snapshot(apps, pid, src, dist, note=f"bygge {i}")
    vs = versions.list_versions(apps, pid)
    assert len(vs) == versions.MAX_VERSIONS
    assert vs[0]["version"] == versions.MAX_VERSIONS + 3   # nyast först
    assert vs[-1]["version"] == 4                          # de tre äldsta gallrade
    # Numren återanvänds aldrig, så en gammal länk pekar aldrig på fel kod.
    assert (tmp_path / pid / "versions" / "1").exists() is False


def test_for_stor_app_far_ingen_version(tmp_path, monkeypatch):
    apps, pid, src, dist = _app(tmp_path)
    _skriv(src, dist, "stor")
    monkeypatch.setattr(versions, "MAX_SNAPSHOT_BYTES", 1)
    res = versions.snapshot(apps, pid, src, dist)
    assert "för stor" in res.get("skipped", "")


# ---- Endpoints: /apps/{id}/versions + /apps/{id}/revert ---------------------

from fastapi.testclient import TestClient  # noqa: E402

from app import main as m  # noqa: E402
from app import policy_client  # noqa: E402
from app._common import settings  # noqa: E402

ADMIN = {"X-Admin-Key": "test-admin"}
ANNA = {"X-Auth-Request-Email": "anna@exempelby.se"}
BJORN = {"X-Auth-Request-Email": "bjorn@exempelby.se"}
client = TestClient(m.app)


def _publicerad_app(monkeypatch, pid):
    """Registrera appen med Anna som ägare och lägg två versioner på disk."""
    async def fake_provision(project_id):
        return {"project_id": project_id, "project_key": "pk"}
    monkeypatch.setattr(m.hd, "provision", fake_provision)
    assert client.post(f"/apps/{pid}", json={"title": pid}, headers={**ADMIN, **ANNA}).status_code == 200

    src = os.path.join(settings.apps_dir, pid, "_build")
    dist = os.path.join(settings.apps_dir, pid, "dist")
    os.makedirs(os.path.join(src, "src"), exist_ok=True)
    os.makedirs(dist, exist_ok=True)
    _skriv(src, dist, "v1")
    versions.snapshot(settings.apps_dir, pid, src, dist, note="Fungerande")
    _skriv(src, dist, "v2-trasig")
    versions.snapshot(settings.apps_dir, pid, src, dist, note="Trasig")
    return src, dist


def _admins(monkeypatch, *emails):
    async def fake_is_admin(email):
        return (email or "").strip().lower() in {e.lower() for e in emails}
    monkeypatch.setattr(policy_client, "is_admin", fake_is_admin)


def test_agaren_ser_historiken_och_kan_ga_tillbaka(monkeypatch):
    src, dist = _publicerad_app(monkeypatch, "hist-a")
    _admins(monkeypatch)

    r = client.get("/apps/hist-a/versions", headers={**ADMIN, **ANNA})
    assert r.status_code == 200
    assert [v["version"] for v in r.json()["versions"]] == [2, 1]

    # Utkastläget (2026-10-12): återgången hamnar i UTKASTET — live är orört tills
    # ägaren publicerar.
    r = client.post("/apps/hist-a/revert", json={"version": 1}, headers={**ADMIN, **ANNA})
    assert r.status_code == 200 and r.json()["restored_from"] == 1
    assert r.json()["url"].endswith("/hist-a/_utkast/")
    utkast_index = os.path.join(settings.apps_dir, "hist-a", "_utkast", "index.html")
    with open(utkast_index, encoding="utf-8") as fh:
        assert fh.read() == "<h1>v1</h1>"
    with open(os.path.join(dist, "index.html"), encoding="utf-8") as fh:
        assert fh.read() == "<h1>v2-trasig</h1>"

    r = client.post("/apps/hist-a/publicera", headers={**ADMIN, **ANNA})
    assert r.status_code == 200 and r.json()["ok"]
    with open(os.path.join(dist, "index.html"), encoding="utf-8") as fh:
        assert fh.read() == "<h1>v1</h1>"
    st = client.get("/apps/hist-a/utkast", headers={**ADMIN, **ANNA}).json()
    assert st["opublicerat"] is False and st["live_version"] == st["utkast_version"]
    vs = client.get("/apps/hist-a/versions", headers={**ADMIN, **ANNA}).json()["versions"]
    assert vs[0]["live"] is True


def test_annan_anvandare_far_inte_publicera(monkeypatch):
    _publicerad_app(monkeypatch, "hist-p")
    _admins(monkeypatch)
    assert client.post("/apps/hist-p/publicera", headers={**ADMIN, **BJORN}).status_code == 403


def test_annan_anvandare_far_varken_se_eller_aterstalla(monkeypatch):
    _publicerad_app(monkeypatch, "hist-b")
    _admins(monkeypatch)  # Björn är inte admin — och inte ägare
    assert client.get("/apps/hist-b/versions", headers={**ADMIN, **BJORN}).status_code == 403
    assert client.post("/apps/hist-b/revert", json={"version": 1},
                       headers={**ADMIN, **BJORN}).status_code == 403


def test_okand_version_ger_404(monkeypatch):
    _publicerad_app(monkeypatch, "hist-c")
    _admins(monkeypatch)
    r = client.post("/apps/hist-c/revert", json={"version": 42}, headers={**ADMIN, **ANNA})
    assert r.status_code == 404


def test_app_utan_bygghistorik_ger_tom_lista(monkeypatch):
    async def fake_provision(project_id):
        return {"project_id": project_id, "project_key": "pk"}
    monkeypatch.setattr(m.hd, "provision", fake_provision)
    client.post("/apps/hist-d", json={"title": "d"}, headers={**ADMIN, **ANNA})
    _admins(monkeypatch)
    r = client.get("/apps/hist-d/versions", headers={**ADMIN, **ANNA})
    assert r.status_code == 200 and r.json()["count"] == 0


# ---- Sparade versioner (2026-10-12) -------------------------------------------
# Autobygget + lagningsförsöken gav så många versioner att den goda gallrades bort innan
# användaren hann tillbaka till den. En sparad version gallras aldrig.

def test_sparad_version_overlever_gallringen(tmp_path):
    apps, pid, src, dist = _app(tmp_path)
    _skriv(src, dist, "bra")
    versions.snapshot(apps, pid, src, dist, note="Lägg till startsida")
    assert versions.markera(apps, pid, 1, True, "Fungerande innan frågorna")["ok"]
    for i in range(versions.MAX_VERSIONS + 5):
        _skriv(src, dist, f"v{i}")
        versions.snapshot(apps, pid, src, dist, note=f"bygge {i}")
    vs = versions.list_versions(apps, pid)
    sparad = [v for v in vs if v["version"] == 1]
    assert sparad and sparad[0]["sparad"] is True and sparad[0]["namn"] == "Fungerande innan frågorna"
    # Gallringen räknar bara osparade: fortfarande MAX_VERSIONS av dem kvar.
    assert len([v for v in vs if not v.get("sparad")]) == versions.MAX_VERSIONS
    # …och den sparade går att återställa.
    assert versions.restore(apps, pid, 1, src, dist)["ok"]
    assert (tmp_path / pid / "dist" / "index.html").read_text(encoding="utf-8") == "<h1>bra</h1>"


def test_slappt_version_gallras_som_vanligt(tmp_path):
    apps, pid, src, dist = _app(tmp_path)
    _skriv(src, dist, "x")
    versions.snapshot(apps, pid, src, dist)
    versions.markera(apps, pid, 1, True)
    assert versions.markera(apps, pid, 1, False)["sparad"] is False
    for i in range(versions.MAX_VERSIONS + 1):
        versions.snapshot(apps, pid, src, dist)
    assert 1 not in [v["version"] for v in versions.list_versions(apps, pid)]


def test_tak_for_sparade_versioner(tmp_path):
    apps, pid, src, dist = _app(tmp_path)
    _skriv(src, dist, "x")
    for i in range(versions.MAX_SPARADE + 1):
        versions.snapshot(apps, pid, src, dist)
    for n in range(1, versions.MAX_SPARADE + 1):
        assert versions.markera(apps, pid, n, True)["ok"]
    res = versions.markera(apps, pid, versions.MAX_SPARADE + 1, True)
    assert res["ok"] is False and "högst" in res["error"]


def test_okand_version_kan_inte_sparas(tmp_path):
    apps, pid, _, _ = _app(tmp_path)
    assert versions.markera(apps, pid, 42, True)["ok"] is False
