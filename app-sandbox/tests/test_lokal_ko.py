"""Kö framför den lokala modellen.

Organisationens egen modell betjänar EN förfrågan i taget — i hela ollama-loggen förekommer bara
slot `id 0`, och modellen tar 20,4 av L4:ans 23 GB, så det finns inget VRAM till ett
andra spår. Utan kö står användare nummer två framför en tyst skärm i flera minuter
medan ollama i tysthet betar av nummer ett. Det var den sista tysta väntan i kedjan.

Testerna nedan låser de fyra sätt kön kan svika: den kan släppa igenom för många, den
kan tiga (och då dör SSE-strömmen i nginx), den kan låsa sig när någon lägger på, och
den kan ljuga för molnmodellerna som inte har något GPU-tak alls.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from app import generate


@pytest.fixture(autouse=True)
def _rent_kolage(monkeypatch):
    monkeypatch.setattr(generate, "_lokala_slots", None)
    monkeypatch.setattr(generate, "_lokal_ko", [])
    monkeypatch.setattr(generate, "_gentider", generate.collections.deque(maxlen=10))
    yield


def _handelser(sse_rader: list[str]) -> list[dict]:
    ut = []
    for rad in sse_rader:
        for bit in rad.split("\n"):
            if bit.startswith("data:"):
                ut.append(json.loads(bit[5:].strip()))
    return ut


def test_forsta_slipper_fram_utan_kohandelser():
    """Den som är ensam ska INTE få en köruta — då hade vi lärt användarna att alltid
    vänta, och budskapet slutat betyda något."""
    async def main():
        return [ev async for ev in generate._vanta_pa_lokal_modell("a")]
    assert _handelser(asyncio.run(main())) == []


def test_den_som_vantar_far_plats_och_eta():
    async def main():
        sem = generate._lokal_semafor()
        await sem.acquire()                     # någon annan bygger redan
        rader: list[str] = []

        async def vanta():
            async for ev in generate._vanta_pa_lokal_modell("b"):
                rader.append(ev)

        t = asyncio.create_task(vanta())
        await asyncio.sleep(3.4)                # en köhändelse skickas var 3:e sekund
        sem.release()
        await asyncio.wait_for(t, timeout=5)
        return rader

    evs = _handelser(asyncio.run(main()))
    assert evs, "kön tego helt — en SSE-ström som tiger i minuter dödas av nginx"
    assert evs[0]["type"] == "queue"
    assert evs[0]["position"] == 1
    assert evs[0]["eta_sec"] > 0
    assert "kön" in evs[0]["message"]


def test_kon_upprepar_sig_sa_strommen_halls_vid_liv():
    """Ett enda meddelande räcker inte: håller väntan i tre minuter måste det komma
    trafik på strömmen hela tiden, annars kopplar nginx/Cloudflare ner den."""
    async def main():
        sem = generate._lokal_semafor()
        await sem.acquire()
        rader: list[str] = []

        async def vanta():
            async for ev in generate._vanta_pa_lokal_modell("c"):
                rader.append(ev)

        t = asyncio.create_task(vanta())
        await asyncio.sleep(6.5)                # ska ge minst två händelser
        sem.release()
        await asyncio.wait_for(t, timeout=5)
        return rader

    assert len(_handelser(asyncio.run(main()))) >= 2


def test_avbruten_vantan_lamnar_ingen_spokplats():
    """Lägger klienten på mitt i väntan måste platsen bort ur kön. En spökplats hade
    gjort ALLAS köplats fel för resten av processens livstid."""
    async def main():
        sem = generate._lokal_semafor()
        await sem.acquire()

        async def vanta():
            async for _ev in generate._vanta_pa_lokal_modell("d"):
                pass

        t = asyncio.create_task(vanta())
        await asyncio.sleep(0.2)
        assert generate._lokal_ko == ["d"]
        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass
        await asyncio.sleep(0)
        return list(generate._lokal_ko)

    assert asyncio.run(main()) == [], "köplatsen låg kvar efter avbrott"


def test_taket_slapper_bara_igenom_en():
    async def main():
        samtidiga = {"nu": 0, "max": 0}

        async def en(namn):
            async for _ in generate._vanta_pa_lokal_modell(namn):
                pass
            samtidiga["nu"] += 1
            samtidiga["max"] = max(samtidiga["max"], samtidiga["nu"])
            await asyncio.sleep(0.05)
            samtidiga["nu"] -= 1
            generate._lokal_semafor().release()

        await asyncio.gather(*[en(f"n{i}") for i in range(4)])
        return samtidiga["max"]

    assert asyncio.run(main()) == 1


def test_snittet_ersatter_gissningen_nar_vi_mott():
    assert generate._snitt_gentid() == generate._FALLBACK_GENTID
    generate._gentider.extend([100.0, 200.0])
    assert generate._snitt_gentid() == 150.0


def test_ko_lage_for_health():
    lage = generate.lokal_ko_lage()
    assert lage["tak"] == generate.LOKAL_SAMTIDIGHET
    assert lage["vantar"] == 0
    assert lage["matta_genereringar"] == 0
