"""Skärmdumpar som AI:n ser (2026-10-21). Beslut: bara i öppna läget, påminnelse vid
varje bild, bilden följer bara med den aktuella frågan."""
import asyncio

from app import generate, pii

PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


def test_bara_giltiga_bilder_och_hogst_tre():
    ut = generate.rensa_skarmdumpar([PNG, "data:text/html;base64,PGgxPg==", "javascript:alert(1)", 42,
                                     PNG, PNG, PNG])
    assert ut == [PNG, PNG, PNG]
    assert generate.rensa_skarmdumpar(None) == []
    assert generate.rensa_skarmdumpar(["data:image/png;base64," + "A" * 3_000_000]) == []


def test_bilden_hamnar_pa_sista_anvandarturen_utan_att_andra_originalet():
    orig = {"role": "user", "content": "gör heatmappen genomskinligare"}
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "första"},
            {"role": "assistant", "content": "kod"}, orig]
    assert generate.bifoga_skarmdumpar(msgs, [PNG])
    sista = msgs[-1]["content"]
    assert sista[0] == {"type": "text", "text": "gör heatmappen genomskinligare"}
    assert sista[1]["type"] == "image_url" and sista[1]["image_url"]["url"] == PNG
    assert orig["content"] == "gör heatmappen genomskinligare"      # historiken orörd
    assert msgs[1]["content"] == "första"


def test_maskningen_maskar_texten_och_slapper_igenom_bilden(monkeypatch):
    async def maska(text, *a, **k):
        return text.replace("19800101-1234", "<PERSONNUMMER>")
    monkeypatch.setattr(pii, "maskera_text", maska)
    msgs = [{"role": "user", "content": [{"type": "text", "text": "kolla 19800101-1234"},
                                         {"type": "image_url", "image_url": {"url": PNG}}]}]
    ut = asyncio.run(pii.maskera_meddelanden(msgs, "a", "b"))
    assert ut[0]["content"][0]["text"] == "kolla <PERSONNUMMER>"
    assert ut[0]["content"][1]["image_url"]["url"] == PNG
