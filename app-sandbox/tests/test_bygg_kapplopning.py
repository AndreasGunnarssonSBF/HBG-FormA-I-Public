"""Det som förkontrollen granskar är det som byggs (skanning 2026-12-11).

POST /apps/{id}/build skriver källkoden innan start_build ser att ett bygge redan pågår, och
jobbkopian tas först efter kön. Ett andra POST under förkontrollen eller kön bytte alltså
package.json efter förkontrollen. Det senaste POST:et ska fortfarande byggas (källa och utkast
ska inte glida isär), men har källkoden skrivits om sedan förkontrollen startade granskas
jobbkopian innan den byggs.
"""
from __future__ import annotations

import asyncio
import json
import os

import pytest

from app import builder
from app.config import settings

ON = {"dependencies": {"ond-modul": "1.0.0"}}
SNALL = {"dependencies": {"react": "18.3.1"}}
NY = {"dependencies": {"react": "18.3.1", "zod": "3.24.0"}}


@pytest.fixture(autouse=True)
def _rent(monkeypatch, tmp_path):
    monkeypatch.setattr(builder, "_slots", None)
    monkeypatch.setattr(builder, "_kolapp", [])
    monkeypatch.setattr(builder, "_byggtider", builder.collections.deque(maxlen=10))
    monkeypatch.setattr(builder, "_kallskrivningar", {})
    monkeypatch.setattr(settings, "buildwork_dir", str(tmp_path / "work"))
    builder._jobs.clear()
    yield
    builder._jobs.clear()


def _src(tmp_path, pkg) -> str:
    d = tmp_path / "src"
    d.mkdir(exist_ok=True)
    (d / "package.json").write_text(json.dumps(pkg))
    return str(d)


def _las(katalog: str) -> dict:
    with open(os.path.join(katalog, "package.json"), encoding="utf-8") as fh:
        return json.load(fh)


class _Rep:
    def __init__(self, fel):
        self.errors = fel

    def ok(self):
        return not self.errors

    def text(self):
        return "\n".join(self.errors)


def _skriv_om(pid, src, pkg):
    """Som ett andra POST: _write_source skriver källkoden och räknar upp."""
    def gor():
        with open(os.path.join(src, "package.json"), "w", encoding="utf-8") as fh:
            json.dump(pkg, fh)
        builder.kalla_skriven(pid)
    return gor


def _kor(monkeypatch, pid, src, under_forkontrollen=None, under_kon=None):
    """Kör _do_build med riktig kopiering och ett stubbat build-runner-anrop.
    Förkontrollen underkänner ond-modul. Returnerar (granskade kataloger, det build-runner såg)."""
    granskade: list[str] = []
    byggt: dict = {}

    async def preflight(katalog, **_kw):
        granskade.append(katalog)
        pkg = _las(katalog)
        await asyncio.sleep(0)
        if under_forkontrollen and len(granskade) == 1:
            under_forkontrollen()
        return _Rep(["ond-modul ar inte tillaten"] if "ond-modul" in pkg.get("dependencies", {}) else [])

    class Semafor:
        async def acquire(self):
            if under_kon:
                under_kon()          # ett POST medan bygget väntar på en byggplats
            return True

        def release(self):
            pass

    async def runner(job_id):
        work = os.path.join(settings.buildwork_dir, job_id)
        byggt["pkg"] = _las(work)
        byggt["work"] = work
        return {"rc": 1, "stage": "vite-build", "log": ""}   # stannar efter build-runner

    monkeypatch.setattr(builder.appcheck, "preflight", preflight)
    monkeypatch.setattr(builder, "_semafor", lambda: Semafor())
    monkeypatch.setattr(builder, "_call_build_runner", runner)
    builder._jobs[pid] = {"status": "building", "started": 0, "log": ""}
    asyncio.run(builder._do_build(pid, src, None, False))
    return granskade, byggt


def _jobbkopior():
    d = settings.buildwork_dir
    return os.listdir(d) if os.path.isdir(d) else []


def test_vanligt_bygge_granskas_exakt_en_gang(monkeypatch, tmp_path):
    src = _src(tmp_path, SNALL)
    granskade, byggt = _kor(monkeypatch, "app", src)
    assert granskade == [src], "förkontrollen ska köras en gång, som förut, på källkatalogen"
    assert byggt["pkg"] == SNALL
    assert _jobbkopior() == [], "jobbkopian städas"


def test_post_under_forkontrollen_granskar_kopian_igen(monkeypatch, tmp_path):
    src = _src(tmp_path, SNALL)
    granskade, byggt = _kor(monkeypatch, "app", src, under_forkontrollen=_skriv_om("app", src, NY))
    assert len(granskade) == 2 and granskade[1] == byggt["work"], "kopian granskades inte om"
    assert byggt["pkg"] == NY


def test_post_under_kon_bygger_det_senaste_och_granskar_det(monkeypatch, tmp_path):
    src = _src(tmp_path, SNALL)
    granskade, byggt = _kor(monkeypatch, "app", src, under_kon=_skriv_om("app", src, NY))
    assert byggt["pkg"] == NY, "det senaste POST:et ska byggas"
    assert granskade == [src, byggt["work"]]


@pytest.mark.parametrize("nar", ["forkontrollen", "kon"])
def test_underkand_kopia_faller_och_stadas(monkeypatch, tmp_path, nar):
    src = _src(tmp_path, SNALL)
    post = _skriv_om("app", src, ON)
    granskade, byggt = _kor(monkeypatch, "app", src,
                            **({"under_forkontrollen": post} if nar == "forkontrollen" else {"under_kon": post}))
    assert byggt == {}, "build-runner fick inte anropas"
    assert len(granskade) == 2 and granskade[1].startswith(settings.buildwork_dir)
    job = builder._jobs["app"]
    assert job["status"] == "error" and job["stage"] == "preflight"
    assert "ond-modul" in " ".join(job["errors"])
    assert _jobbkopior() == [], "den underkända kopian ska vara borta"


def test_skrivning_i_annan_app_ger_ingen_extra_granskning(monkeypatch, tmp_path):
    src = _src(tmp_path, SNALL)
    granskade, _ = _kor(monkeypatch, "app", src, under_kon=lambda: builder.kalla_skriven("annan"))
    assert granskade == [src]


def test_write_source_raknar_upp():
    from app.routers import manage
    fore = builder._kallskrivningar.get("kapp-w", 0)
    manage._write_source("kapp-w", [manage.PublishFile(path="index.html", content="<div></div>",
                                                       encoding="utf8")])
    assert builder._kallskrivningar["kapp-w"] == fore + 1
