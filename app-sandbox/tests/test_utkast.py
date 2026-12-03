"""Utkastläget (2026-10-12): bygget går till utkastet, publicera gör det live.

Det som MÅSTE hålla:
  * ett bygge rör aldrig den publicerade appen (kollegorna ser samma app tills ägaren publicerar),
  * publicera byter in utkastet och märker rätt version i historiken,
  * utkastet visas bara för ägaren/admin — även för en publik app,
  * utkastets ./data, ./ai m.m. når SAMMA endpoints som den publicerade appen,
  * en äldre app utan utkast fungerar som förut.
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app import utkast, versions


def _bygg(tmp_path, text):
    out = tmp_path / f"out-{text}"
    out.mkdir()
    (out / "index.html").write_text(f"<html><body>{text}</body></html>", encoding="utf-8")
    return str(out)


def _src(apps, pid):
    s = os.path.join(apps, pid, "_build")
    os.makedirs(os.path.join(s, "src"), exist_ok=True)
    return s


def test_bygge_ror_inte_den_publicerade_appen(tmp_path):
    apps, pid = str(tmp_path), "app-1"
    live = utkast.live_dir(apps, pid)
    os.makedirs(live)
    open(os.path.join(live, "index.html"), "w").write("LIVE")
    utkast.skriv_utkast(apps, pid, _bygg(tmp_path, "UTKAST"))
    assert open(os.path.join(live, "index.html")).read() == "LIVE"
    assert "UTKAST" in open(os.path.join(utkast.utkast_dir(apps, pid), "index.html")).read()


def test_publicera_byter_in_och_markerar_versionen(tmp_path):
    apps, pid = str(tmp_path), "app-1"
    d = utkast.skriv_utkast(apps, pid, _bygg(tmp_path, "v1"))
    versions.snapshot(apps, pid, _src(apps, pid), d, note="Första")
    st = utkast.status(apps, pid)
    assert st["opublicerat"] is True and st["har_live"] is False and st["live_version"] is None

    res = utkast.publicera(apps, pid, "agare@exempelby.se")
    assert res["ok"] and res["version"] == 1
    assert "v1" in open(os.path.join(utkast.live_dir(apps, pid), "index.html")).read()
    st = utkast.status(apps, pid)
    assert st == {"har_utkast": True, "har_live": True, "opublicerat": False,
                  "utkast_version": 1, "live_version": 1}

    # Ett nytt bygge → opublicerade ändringar igen, men live är kvar på v1.
    d = utkast.skriv_utkast(apps, pid, _bygg(tmp_path, "v2"))
    versions.snapshot(apps, pid, _src(apps, pid), d, note="Andra")
    st = utkast.status(apps, pid)
    assert st["opublicerat"] is True and st["live_version"] == 1 and st["utkast_version"] == 2
    assert "v1" in open(os.path.join(utkast.live_dir(apps, pid), "index.html")).read()


def test_aterstallning_hamnar_i_utkastet_inte_live(tmp_path):
    apps, pid = str(tmp_path), "app-1"
    for t in ("bra", "trasig"):
        d = utkast.skriv_utkast(apps, pid, _bygg(tmp_path, t))
        versions.snapshot(apps, pid, _src(apps, pid), d)
        if t == "bra":
            utkast.publicera(apps, pid)
    utkast.publicera(apps, pid)                                   # den trasiga blev live
    versions.restore(apps, pid, 1, _src(apps, pid), utkast.utkast_dir(apps, pid))
    assert "bra" in open(os.path.join(utkast.utkast_dir(apps, pid), "index.html")).read()
    assert "trasig" in open(os.path.join(utkast.live_dir(apps, pid), "index.html")).read()
    assert utkast.status(apps, pid)["opublicerat"] is True       # återgången väntar på publicering


def test_inget_utkast_inget_att_publicera(tmp_path):
    res = utkast.publicera(str(tmp_path), "app-tom")
    assert res["ok"] is False and "inget utkast" in res["error"]


def test_aldre_app_utan_utkast_har_inga_opublicerade_andringar(tmp_path):
    apps, pid = str(tmp_path), "app-gammal"
    os.makedirs(utkast.live_dir(apps, pid))
    open(os.path.join(utkast.live_dir(apps, pid), "index.html"), "w").write("x")
    st = utkast.status(apps, pid)
    assert st["har_live"] and not st["har_utkast"] and not st["opublicerat"]


# ---- Servering och omskrivning ------------------------------------------------

@pytest.fixture()
def klient(tmp_path, monkeypatch):
    from app import main, policy_client
    from app._common import reg, settings
    monkeypatch.setattr(settings, "apps_dir", str(tmp_path))
    monkeypatch.setattr(reg, "get", lambda pid: {"project_id": pid, "owner_email": "agare@exempelby.se"}
                        if pid == "app-1" else None)
    monkeypatch.setattr(reg, "touch", lambda pid: None)

    async def _admin(e):
        return e == "admin@exempelby.se"
    monkeypatch.setattr(policy_client, "is_admin", _admin)
    os.makedirs(utkast.live_dir(str(tmp_path), "app-1"))
    open(os.path.join(utkast.live_dir(str(tmp_path), "app-1"), "index.html"), "w").write(
        "<html><body>LIVE</body></html>")
    utkast.skriv_utkast(str(tmp_path), "app-1", _bygg(tmp_path, "UTKAST"))
    return TestClient(main.app)


def H(e):
    return {"X-Auth-Request-Email": e}


def test_live_adressen_visar_det_publicerade(klient):
    r = klient.get("/app/app-1/")
    assert "LIVE" in r.text and "UTKAST" not in r.text


def test_agaren_ser_utkastet_med_marke(klient):
    r = klient.get("/app/app-1/_utkast/", headers=H("agare@exempelby.se"))
    assert r.status_code == 200 and "UTKAST" in r.text and "bara du ser detta" in r.text
    assert r.headers.get("cache-control") == "no-store"


def test_admin_ser_utkastet(klient):
    assert klient.get("/app/app-1/_utkast/", headers=H("admin@exempelby.se")).status_code == 200


@pytest.mark.parametrize("vem", ["annan@exempelby.se", ""])
def test_andra_ser_inte_utkastet(klient, vem):
    r = klient.get("/app/app-1/_utkast/", headers=H(vem) if vem else {})
    assert r.status_code == 403 and "UTKAST" not in r.text


def test_utkastets_api_anrop_skrivs_om_till_vanliga_sokvagar():
    from app.main import UtkastOmskrivning
    sett = {}

    async def inre(scope, receive, send):
        sett["path"] = scope["path"]

    import asyncio
    mw = UtkastOmskrivning(inre)
    for fore, efter in [
        ("/app/app-1/_utkast/data/fragor", "/app/app-1/data/fragor"),
        ("/app/app-1/_utkast/ai/chat", "/app/app-1/ai/chat"),
        ("/app/app-1/_utkast/me", "/app/app-1/me"),
        ("/app/app-1/_utkast/assets/index.js", "/app/app-1/_utkast/assets/index.js"),  # statiskt: orört
        ("/app/app-1/data/x", "/app/app-1/data/x"),                                    # live: orört
    ]:
        asyncio.run(mw({"type": "http", "path": fore, "raw_path": fore.encode()}, None, None))
        assert sett["path"] == efter, fore


# ---- Släng utkastet ---------------------------------------------------------------

def _src_med(apps, pid, kod):
    s = _src(apps, pid)
    open(os.path.join(s, "src", "App.jsx"), "w", encoding="utf-8").write(kod)
    os.makedirs(os.path.join(s, "node_modules", "react"), exist_ok=True)
    open(os.path.join(s, "node_modules", "react", "index.js"), "w").write("cache")
    return s


def test_slang_ger_tillbaka_publicerad_kod_och_tar_bort_utkastet(tmp_path):
    apps, pid = str(tmp_path), "app-1"
    s = _src_med(apps, pid, "PUBLICERAD")
    d = utkast.skriv_utkast(apps, pid, _bygg(tmp_path, "pub"))
    versions.snapshot(apps, pid, s, d)
    utkast.publicera(apps, pid)
    s = _src_med(apps, pid, "UTKAST-KOD")
    d = utkast.skriv_utkast(apps, pid, _bygg(tmp_path, "utk"))
    versions.snapshot(apps, pid, s, d)
    assert utkast.status(apps, pid)["opublicerat"] is True

    res = utkast.slang(apps, pid, s)
    assert res == {"ok": True, "version": 1}
    assert open(os.path.join(s, "src", "App.jsx"), encoding="utf-8").read() == "PUBLICERAD"
    assert os.path.exists(os.path.join(s, "node_modules", "react", "index.js"))   # cachen kvar
    st = utkast.status(apps, pid)
    assert st["har_utkast"] is False and st["opublicerat"] is False
    # Det slängda finns kvar i historiken — man kan ångra sig.
    assert [v["version"] for v in versions.list_versions(apps, pid)] == [2, 1]


def test_slang_hittar_live_aven_utan_markering(tmp_path):
    """Äldre app: publicerad före utkastläget, ingen version är märkt. Fingeravtrycket
    av dist/ pekar ut rätt version."""
    apps, pid = str(tmp_path), "app-gammal"
    s = _src_med(apps, pid, "GAMMAL-LIVE")
    live = utkast.live_dir(apps, pid)
    os.makedirs(live)
    open(os.path.join(live, "index.html"), "w").write("<h1>live</h1>")
    versions.snapshot(apps, pid, s, live)              # som före utkastläget: bygget = live
    s = _src_med(apps, pid, "NYTT-UTKAST")
    d = utkast.skriv_utkast(apps, pid, _bygg(tmp_path, "nytt"))
    versions.snapshot(apps, pid, s, d)

    assert utkast.slang(apps, pid, s)["version"] == 1
    assert open(os.path.join(s, "src", "App.jsx"), encoding="utf-8").read() == "GAMMAL-LIVE"
    assert utkast.status(apps, pid)["live_version"] == 1


def test_slang_utan_publicerad_version_ar_ett_tydligt_fel(tmp_path):
    apps, pid = str(tmp_path), "app-ny"
    s = _src_med(apps, pid, "x")
    utkast.skriv_utkast(apps, pid, _bygg(tmp_path, "x"))
    res = utkast.slang(apps, pid, s)
    assert res["ok"] is False and "inte publicerad" in res["error"]
    assert utkast.har_utkast(apps, pid)                 # inget rördes


def test_slang_utan_utkast(tmp_path):
    assert utkast.slang(str(tmp_path), "app-x", str(tmp_path / "src"))["ok"] is False
