"""OCR av foton: normalisering före tesseract.

Bakgrund 2026-09-08: samtliga 6 foton på SharePoint-sajten föll ur indexet med
`TypeError: Unsupported image format/type`. Felet såg ut som trasiga filer men var
ett FORMATNAMN — mobilfoton från iPhone är MPO (Multi-Picture Object), en
JPEG-behållare med flera bildrutor. Pillow öppnar dem utan problem; pytesseract
vägrar allt utanför sin egen formatlista.

Testerna kontrollerar det som faktiskt gick fel: att bilden normaliseras INNAN den
når pytesseract. De kräver inte att tesseract är installerat — anropet fångas upp.
"""
from __future__ import annotations

import io

import pytest

from app import ingest

Image = pytest.importorskip("PIL.Image", reason="Pillow krävs för bildtesterna")
from PIL import Image as PILImage  # noqa: E402


def _bild(mode: str = "RGB", storlek=(60, 40), format_namn: str | None = None):
    img = PILImage.new(mode, storlek, color=1 if mode == "P" else "white")
    if format_namn:
        img.format = format_namn      # härma t.ex. MPO utan att bygga en riktig sådan
    return img


@pytest.fixture()
def fangad(monkeypatch):
    """Fånga bilden som skickas till pytesseract i stället för att köra OCR."""
    if ingest.pytesseract is None:
        pytest.skip("pytesseract saknas i miljön")
    fangst = {}

    def fejk(img, lang=None, **kw):
        fangst["img"] = img
        fangst["lang"] = lang
        return "text ur bilden"

    monkeypatch.setattr(ingest.pytesseract, "image_to_string", fejk)
    return fangst


# --- kärnan: MPO ska inte längre stoppa oss -----------------------------------

def test_mpo_normaliseras_innan_ocr(fangad):
    """⚠️ REGRESSIONSTEST. Går det här sönder faller mobilfoton ur indexet igen."""
    ut = ingest._ocr_image(_bild(format_namn="MPO"))
    assert ut == "text ur bilden"
    skickad = fangad["img"]
    assert skickad.format is None, "formatetiketten måste bort — det var den som sa nej"
    assert skickad.mode == "RGB"


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "P", "CMYK", "I;16"])
def test_alla_fargmodeller_blir_rgb(fangad, mode):
    """Palett, gråskala, CMYK och 16-bitars ska också gå igenom."""
    try:
        img = _bild(mode=mode)
    except (ValueError, KeyError):
        pytest.skip(f"Pillow stödjer inte {mode} här")
    ingest._ocr_image(img)
    assert fangad["img"].mode == "RGB"


# --- rotation och storlek -----------------------------------------------------

def test_stora_bilder_skalas_ner(fangad):
    """Ett mobilfoto är ~4032x3024. Nedskalning sparar tid utan att tappa text."""
    ingest._ocr_image(_bild(storlek=(4032, 3024)))
    assert max(fangad["img"].size) <= ingest.OCR_MAX_SIDA


def test_sma_bilder_ror_vi_inte(fangad):
    ingest._ocr_image(_bild(storlek=(300, 200)))
    assert fangad["img"].size == (300, 200)


def test_trasig_exif_stoppar_inte_ocr(fangad, monkeypatch):
    """EXIF-rotationen är en bonus, inte ett krav — ett fel där får inte fälla OCR."""
    def spräng(_img):
        raise ValueError("trasig exif")
    monkeypatch.setattr(ingest.ImageOps, "exif_transpose", spräng)
    assert ingest._ocr_image(_bild()) == "text ur bilden"


# --- hela vägen genom extract_text --------------------------------------------

def test_extract_text_laser_en_jpeg(fangad):
    """Samma väg som SharePoint-indexeringen tar."""
    if not ingest.ocr_available():
        pytest.skip("tesseract saknas i miljön")
    buf = io.BytesIO()
    _bild(storlek=(200, 100)).save(buf, format="JPEG")
    res = ingest.extract_text(buf.getvalue(), "IMG_2359.jpg")
    assert res["method"] == "ocr"
    assert res["text"] == "text ur bilden"
    assert fangad["img"].mode == "RGB"
