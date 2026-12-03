"""Bilagor i felanmälan: en fil som inte är en "vanlig bild" får aldrig stoppa anmälan.

Bakgrund 2026-11-20: ett felmejl från Outlook laddades upp som PDF, skickades som bild och
AI:n svarade "Could not process image" — hela anmälan avbröts.
"""
from __future__ import annotations

import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("FIXER_DATA", tempfile.mkdtemp(prefix="fixer-test-"))
os.environ.setdefault("FIXER_WORKTREES_DIR", tempfile.mkdtemp(prefix="fixer-wt-"))

import pytest  # noqa: E402

from app import bilaga, runner  # noqa: E402
from app.gateway import GatewayError  # noqa: E402


def _fil(data: bytes, namn: str) -> str:
    p = os.path.join(tempfile.mkdtemp(), namn)
    with open(p, "wb") as f:
        f.write(data)
    return p


def _bild(fmt: str, storlek=(40, 30)) -> bytes:
    from PIL import Image
    ut = io.BytesIO()
    Image.new("RGB", storlek, (200, 30, 60)).save(ut, format=fmt)
    return ut.getvalue()


def test_png_med_fel_andelse_skickas_som_png():
    b = bilaga.forbered(_fil(_bild("PNG"), "felet.jpg"))
    assert b.mime == "image/png" and b.bild and not b.text


def test_jpeg_far_jpeg_typ():
    assert bilaga.forbered(_fil(_bild("JPEG"), "x.png")).mime == "image/jpeg"


def test_bmp_gors_om_till_png():
    b = bilaga.forbered(_fil(_bild("BMP"), "skarm.bmp"))
    assert b.mime == "image/png" and b.bild.startswith(b"\x89PNG")


def test_jattebild_skalas_ner():
    b = bilaga.forbered(_fil(_bild("PNG", (9000, 200)), "bred.png"))
    from PIL import Image
    assert max(Image.open(io.BytesIO(b.bild)).size) <= bilaga.MAX_SIDA_PX


def _pdf(*rader: str) -> bytes:
    """En riktig PDF med textlager (Helvetica), byggd för hand utan PDF-bibliotek. Utan
    rader blir sidan tom, som en inskannad sida utan textlager."""
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    ops = "BT /F1 12 Tf 14 TL 72 720 Td " + " ".join(f"({esc(r)}) Tj T*" for r in rader) + " ET"
    objekt = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream",
    ]
    ut = b"%PDF-1.4\n"
    pos = []
    for i, o in enumerate(objekt, 1):
        pos.append(len(ut))
        ut += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(ut)
    ut += f"xref\n0 {len(objekt) + 1}\n0000000000 65535 f \n".encode()
    ut += b"".join(f"{p:010d} 00000 n \n".encode() for p in pos)
    ut += f"trailer\n<< /Size {len(objekt) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return ut


def test_pdf_med_text_blir_text_i_beskrivningen():
    pytest.importorskip("pypdfium2")
    b = bilaga.forbered(_fil(_pdf("Omvarldsbevakningen: utskicket misslyckades (fel 500)"), "felmejl.pdf"))
    assert b.bild is None
    assert "utskicket misslyckades" in b.text and "felmejl.pdf" in b.text
    assert "\r" not in b.text


def test_pdf_utan_text_skickar_forsta_sidan_som_bild():
    pytest.importorskip("pypdfium2")
    b = bilaga.forbered(_fil(_pdf(), "skannad.pdf"))
    assert b.mime == "image/png" and b.bild
    assert b.bild.startswith(b"\x89PNG")


def test_trasig_pdf_stoppar_inte_anmalan():
    pytest.importorskip("pypdfium2")
    b = bilaga.forbered(_fil(b"%PDF-1.4 ingen riktig pdf", "trasig.pdf"))
    assert b.bild is None and "gick inte att öppna" in b.notis


def test_textfil_laggs_till():
    b = bilaga.forbered(_fil("Från: noreply\nÄmne: Fel i bevakningen".encode("utf-8"), "mejl.eml"))
    assert "Fel i bevakningen" in b.text and b.bild is None


def test_okand_binarfil_hoppas_over_men_stoppar_inget():
    b = bilaga.forbered(_fil(b"\x00\x01\x02\xd0\xcf\x11\xe0" * 50, "mejl.msg"))
    assert b.bild is None and not b.text and "hoppades över" in b.notis


def test_agenten_fortsatter_utan_bild_nar_ai_inte_kan_lasa_den(monkeypatch):
    anrop = []

    def chat(messages, tools=None, user_email=None, **_kw):
        anrop.append(messages[1]["content"])
        if isinstance(messages[1]["content"], list):
            raise GatewayError('gateway 400: {"message":"Could not process image"}')
        return {"choices": [{"message": {"role": "assistant",
                                         "content": "VERDIKT: INTE_ETT_FEL\nFÖRKLARING: ok"}}],
                "usage": {"total_tokens": 10}}

    monkeypatch.setattr(runner, "chat", chat)
    logg = []
    ut = runner._agent_loop(tempfile.mkdtemp(), "Felet", b"\x89PNG...", lambda **k: logg.append(k),
                            mime="image/png")
    assert ut.startswith("VERDIKT: INTE_ETT_FEL")
    assert isinstance(anrop[0], list) and isinstance(anrop[1], str)
    assert any("Fortsätter utan bilden" in (k.get("log_line") or "") for k in logg)
