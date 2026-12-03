"""Kö och tak på samtidiga byggen.

Bakgrund: varje bygge startade direkt och build-runner spawnade en container per jobb
utan tak. Servern har 6 vCPU och varje byggcontainer tar 2 — vid fyra samtidiga byggen
blev allt långsammare samtidigt tills byggets 600 s-timeout slog till. Användaren fick
alltså ett FEL i stället för att få vänta, och en pilotanvändare fick "gateway time-out
504" (ANALYS_Samtidiga_anvandare.md).

Det som testas här är inte att kön "finns" utan de tre sätt den kan gå sönder på:
taket kan läcka, en köplats kan bli kvar som spöke, och väntan kan vara osynlig.
"""
from __future__ import annotations

import asyncio

import pytest

from app import builder


@pytest.fixture(autouse=True)
def _rent_ko_lage(monkeypatch):
    """Varje test får en egen semafor och tom kö — annars läcker tillstånd mellan dem."""
    monkeypatch.setattr(builder, "_slots", None)
    monkeypatch.setattr(builder, "_kolapp", [])
    monkeypatch.setattr(builder, "_byggtider", builder.collections.deque(maxlen=10))
    builder._jobs.clear()
    yield
    builder._jobs.clear()


async def _ok_preflight(*_a, **_kw):
    class Rep:
        errors: list[str] = []

        def ok(self):
            return True

        def text(self):
            return ""
    return Rep()


def _kor(project_ids, bygg, tak=2, monkeypatch=None):
    """Kör _do_build för flera appar samtidigt med ett stubbat bygge."""
    monkeypatch.setattr(builder, "BUILD_CONCURRENCY", tak)
    monkeypatch.setattr(builder.appcheck, "preflight", _ok_preflight)
    monkeypatch.setattr(builder, "_bygg", bygg)

    async def main():
        for pid in project_ids:
            builder._jobs[pid] = {"status": "building", "started": 0, "log": ""}
        await asyncio.gather(*[
            builder._do_build(pid, "/tmp/finns-inte", None, False) for pid in project_ids
        ])
    asyncio.run(main())


def test_taket_slapper_aldrig_igenom_fler_an_tva(monkeypatch):
    samtidiga = {"nu": 0, "max": 0}

    async def bygg(job, pid, *_a, **_kw):
        samtidiga["nu"] += 1
        samtidiga["max"] = max(samtidiga["max"], samtidiga["nu"])
        await asyncio.sleep(0.05)
        samtidiga["nu"] -= 1

    _kor([f"app{i}" for i in range(6)], bygg, tak=2, monkeypatch=monkeypatch)
    assert samtidiga["max"] == 2, "taket höll inte — fler byggen kördes samtidigt än tillåtet"


def test_ett_bygge_som_kastar_slapper_sin_plats(monkeypatch):
    """Utan `finally` runt release() skulle ett kraschat bygge äta en plats för alltid,
    och efter två krascher hade INGET bygge kunnat starta igen."""
    kord = {"antal": 0}

    async def bygg(job, pid, *_a, **_kw):
        kord["antal"] += 1
        raise RuntimeError("bygget sprack")

    monkeypatch.setattr(builder, "BUILD_CONCURRENCY", 2)
    monkeypatch.setattr(builder.appcheck, "preflight", _ok_preflight)
    monkeypatch.setattr(builder, "_bygg", bygg)

    async def main():
        for pid in ("a", "b", "c", "d"):
            builder._jobs[pid] = {"status": "building", "started": 0, "log": ""}
        res = await asyncio.gather(
            *[builder._do_build(p, "/x", None, False) for p in ("a", "b", "c", "d")],
            return_exceptions=True,
        )
        return res

    asyncio.run(main())
    assert kord["antal"] == 4, "senare byggen kom aldrig fram — platser läckte"
    assert builder._kolapp == [], "kön lämnades inte tom"


def test_koplats_syns_i_status_medan_man_vantar(monkeypatch):
    """Det HÄR är hela poängen: väntan ska gå att se, annars ser den ut som en hängning."""
    sedd = {}

    async def bygg(job, pid, *_a, **_kw):
        if pid == "forst":
            await asyncio.sleep(0.15)
            # Medan 'forst' bygger ska 'sen' stå i kö med en plats och en ETA.
        return None

    monkeypatch.setattr(builder, "BUILD_CONCURRENCY", 1)
    monkeypatch.setattr(builder.appcheck, "preflight", _ok_preflight)
    monkeypatch.setattr(builder, "_bygg", bygg)

    async def main():
        for pid in ("forst", "sen"):
            builder._jobs[pid] = {"status": "building", "started": 0, "log": ""}
        t1 = asyncio.create_task(builder._do_build("forst", "/x", None, False))
        await asyncio.sleep(0.01)
        t2 = asyncio.create_task(builder._do_build("sen", "/x", None, False))
        await asyncio.sleep(0.05)
        sedd.update(builder.job_status("sen") or {})
        await asyncio.gather(t1, t2)

    asyncio.run(main())
    assert sedd.get("queue_position") == 1, "den som väntar fick ingen köplats"
    assert sedd.get("queue_total") == 1
    assert sedd.get("queue_eta_sec") and sedd["queue_eta_sec"] > 0, "ingen uppskattad väntetan"
    assert sedd.get("status") == "building", "status-kontraktet mot e2e/klienter ändrades"


def test_den_som_bygger_har_ingen_koplats(monkeypatch):
    """plats=None betyder 'bygger nu'. Skulle den vara 0 eller 1 hade gränssnittet
    sagt 'du står i kö' till någon vars bygge faktiskt är igång."""
    sedd = {}

    async def bygg(job, pid, *_a, **_kw):
        sedd.update(builder.job_status(pid) or {})
        await asyncio.sleep(0)

    _kor(["ensam"], bygg, tak=2, monkeypatch=monkeypatch)
    assert sedd.get("queue_position") is None


def test_eta_vaxer_med_platsen_och_delas_pa_taket(monkeypatch):
    monkeypatch.setattr(builder, "BUILD_CONCURRENCY", 2)
    monkeypatch.setattr(builder, "_kolapp", ["a", "b", "c", "d"])
    monkeypatch.setattr(builder, "_byggtider", builder.collections.deque([60.0], maxlen=10))
    builder._jobs["c"] = {"status": "building", "started": 0, "log": ""}
    builder._jobs["a"] = {"status": "building", "started": 0, "log": ""}
    # plats 1-2 -> en byggomgång (60 s), plats 3-4 -> två omgångar (120 s)
    assert builder.job_status("a")["queue_eta_sec"] == 60
    assert builder.job_status("c")["queue_eta_sec"] == 120


def test_snittet_anvands_nar_det_finns_matningar(monkeypatch):
    monkeypatch.setattr(builder, "_byggtider", builder.collections.deque([], maxlen=10))
    assert builder._snitt_byggtid() == builder._FALLBACK_BYGGTID
    monkeypatch.setattr(builder, "_byggtider", builder.collections.deque([40.0, 80.0], maxlen=10))
    assert builder._snitt_byggtid() == 60.0


def test_forkontrollen_kor_utanfor_kon(monkeypatch):
    """En app som underkänns ska falla direkt, inte belägga en plats i fyra minuter
    för att sedan underkännas ändå."""
    bygg_kord = {"ja": False}

    async def trasig_preflight(*_a, **_kw):
        class Rep:
            errors = ["nej"]

            def ok(self):
                return False

            def text(self):
                return "nej"
        return Rep()

    async def bygg(*_a, **_kw):
        bygg_kord["ja"] = True

    monkeypatch.setattr(builder, "BUILD_CONCURRENCY", 1)
    monkeypatch.setattr(builder.appcheck, "preflight", trasig_preflight)
    monkeypatch.setattr(builder, "_bygg", bygg)
    builder._jobs["trasig"] = {"status": "building", "started": 0, "log": ""}
    asyncio.run(builder._do_build("trasig", "/x", None, False))

    assert bygg_kord["ja"] is False
    assert builder._kolapp == [], "en underkänd app tog en köplats"
    assert builder._jobs["trasig"]["status"] == "error"
