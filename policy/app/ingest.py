"""F-46 — Dokumentläsning: PDF- och bildtext till de interna modellerna.

Mycket av kommunens dokumentation är PDF, ofta med inskannade sidor (bilder).
Denna modul gör om PDF:er, bilder och textfiler till ren text som de interna
verktygen (LLM via gatewayen, kunskapsmappen/RAG) kan använda — HELT LOKALT
på servern, ingen molntjänst inblandad:

  1. PDF: textlagret läses med pypdfium2/PDFium (snabbt, exakt; Apache-2.0/BSD sedan
     2026-11-21, ersatte PyMuPDF som är AGPL).
  2. Sidor som saknar textlager (inskannade) renderas till bild och OCR:as
     med Tesseract (svenska + engelska).
  3. Bildfiler (PNG/JPG/TIFF/BMP) OCR:as direkt.
  4. TXT/MD/CSV avkodas som de är.

OCR kräver tesseract-binären (installeras i policy-Dockerfilen). Saknas den
fungerar fortfarande PDF-textlager och textfiler; bildsidor markeras då som
olästa i svaret i stället för att hela anropet felar."""
from __future__ import annotations

import io
import re
import shutil
import threading
import zipfile
import xml.etree.ElementTree as ET

# Mjuka beroenden — tjänsten ska starta även om de saknas (t.ex. i smala miljöer).
try:
    import pypdfium2 as pdfium
except Exception:  # noqa: BLE001
    pdfium = None

# PDFium är INTE trådsäkert. policy läser PDF:er både vid uppladdning och i SharePoint-
# indexeringens bakgrundstråd; två samtidiga anrop kan krascha hela processen. Allt som rör
# PDFium går därför genom låset. OCR (tesseract) körs UTANFÖR låset, så att en lång
# inskannad PDF inte blockerar andra uppladdningar.
_PDF_LAS = threading.Lock()


def _sidtext(sida) -> str:
    """Textlagret på en sida. PDFium ger CRLF; vi normaliserar till \\n."""
    tp = sida.get_textpage()
    try:
        return tp.get_text_range().replace("\r\n", "\n").replace("\r", "\n")
    finally:
        tp.close()

try:
    import pytesseract
    from PIL import Image, ImageOps
except Exception:  # noqa: BLE001
    pytesseract = None
    Image = None
    ImageOps = None

# Sidor med färre tecken än så här i textlagret betraktas som inskannade → OCR.
MIN_TEXT_CHARS_PER_PAGE = 20

# Blandade sidor: riktig text i sidhuvud/sidfot men brödtexten inlagd som bilder (en bild
# per rad). Räddningstjänstens yttrande 2026-11-27 hade ~300 tecken text och 65 bilder per
# sida – över tröskeln ovan, så brödtexten försvann. En sida med många bilder och lite text
# OCR:as därför också, och den längsta av textlagret och OCR-texten används.
MIN_BILDER_FOR_OCR = 5
MAX_TEXT_FOR_BILDSIDA = 1500
_BILDOBJEKT = 3   # FPDF_PAGEOBJ_IMAGE


def _antal_bilder(sida) -> int:
    """Antal bildobjekt på sidan (även i formulär-XObjects). Fel → 0."""
    try:
        return sum(1 for o in sida.get_objects(max_depth=3) if o.type == _BILDOBJEKT)
    except Exception:  # noqa: BLE001 — räkningen är en signal, inte ett krav
        return 0


def _behover_ocr(text: str, bilder: int) -> bool:
    if len(text) < MIN_TEXT_CHARS_PER_PAGE:
        return True
    return bilder >= MIN_BILDER_FOR_OCR and len(text) < MAX_TEXT_FOR_BILDSIDA

# OCR-språk: svenska + engelska föredras (tesseract-ocr-swe i Dockerfilen).
# Faller tillbaka på de språk som faktiskt finns installerade.
PREFERRED_LANGS = ["swe", "eng"]
_lang_cache: str | None = None


def _ocr_lang() -> str:
    global _lang_cache
    if _lang_cache is None:
        try:
            available = set(pytesseract.get_languages(config=""))
        except Exception:  # noqa: BLE001
            available = set()
        langs = [l for l in PREFERRED_LANGS if l in available]
        _lang_cache = "+".join(langs) if langs else "eng"
    return _lang_cache

TEXT_EXTS = {"txt", "md", "csv", "json", "yaml", "yml", "log"}
IMAGE_EXTS = {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp"}
# Word/OpenDocument: läses med standardbiblioteket (zip + XML) — inget nytt beroende.
DOC_EXTS = {"docx", "odt"}
# Format vi INTE kan läsa: ge ett begripligt svar i stället för ett generiskt fel.
LEGACY_DOC_EXTS = {"doc", "rtf", "pages", "pptx", "ppt", "xls", "xlsx"}


def ocr_available() -> bool:
    """True om Tesseract-OCR kan användas (bibliotek + binär)."""
    return bool(pytesseract and Image and shutil.which("tesseract"))


# Största kant vi OCR:ar. Ett mobilfoto är ofta 4032×3024; att skala ner till 3000
# px kostar inget i träffsäkerhet för text men sparar mycket tid per bild.
OCR_MAX_SIDA = 3000


def _for_ocr(img):
    """Normalisera en bild så att pytesseract kan läsa den.

    ⚠️ Varför detta behövs: mobilfoton från iPhone är **MPO** (Multi-Picture Object)
    — en JPEG-behållare med flera bilder, för HDR/djup. Pillow öppnar dem galant och
    rapporterar `format='MPO'`, men pytesseract har en egen lista över format den kan
    spara till temporärfil och kastar `TypeError: Unsupported image format/type` för
    allt utanför den. Resultatet var att VARJE foto på SharePoint-sajten föll bort ur
    indexet (6 av 6), med ett fel som såg ut som en trasig fil men var ett formatnamn.

    Tre steg, i den här ordningen:
      1. `exif_transpose` — mobilbilder bär rotationen i EXIF, inte i pixlarna. Utan
         detta OCR:ar vi liggande text som stående och får skräp.
      2. `convert("RGB")` — ger en ny bild utan format-etikett (och utan extra
         bildrutor), vilket är precis vad pytesseract vill ha. Löser MPO, palett,
         CMYK och 16-bitars på en gång.
      3. Nedskalning av mycket stora bilder.
    """
    try:
        img = ImageOps.exif_transpose(img) or img
    except Exception:  # noqa: BLE001 — trasig EXIF får inte stoppa OCR
        pass
    img = img.convert("RGB")
    if max(img.size) > OCR_MAX_SIDA:
        skala = OCR_MAX_SIDA / max(img.size)
        img = img.resize((max(1, int(img.width * skala)), max(1, int(img.height * skala))))
    return img


def _ocr_image(img) -> str:
    return pytesseract.image_to_string(_for_ocr(img), lang=_ocr_lang())


def _ext(filename: str) -> str:
    return (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""


_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_ODT_TEXT_NS = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def _docx_text(data: bytes) -> str:
    """Text ur .docx/.odt med standardbiblioteket: zip → XML → stycken.

    Ett .docx är en zip med word/document.xml; ett .odt har content.xml. Vi läser
    varje stycke (w:p / text:p) och slår ihop dess text-noder, så att radbrytningar
    bevaras. Ingen extern parser behövs (python-docx skulle bara vara ett beroende
    till — och läsa exakt samma XML)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValueError("Filen är skadad eller inte ett riktigt Word-/ODT-dokument.") from e
    with zf:
        names = set(zf.namelist())
        if "word/document.xml" in names:
            xml, para_tag = zf.read("word/document.xml"), _W_NS + "p"
        elif "content.xml" in names:
            xml, para_tag = zf.read("content.xml"), _ODT_TEXT_NS + "p"
        else:
            raise ValueError("Hittade inget dokumentinnehåll i filen.")
    root = ET.fromstring(xml)
    paras: list[str] = []
    for p in root.iter(para_tag):
        text = "".join(t for t in p.itertext())
        paras.append(text.strip())
    # Slå ihop långa tomrum men behåll enkla radbrytningar mellan avsnitt.
    out = "\n".join(paras)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def extract_text(data: bytes, filename: str) -> dict:
    """Extrahera text ur ett dokument (PDF/bild/text).

    Returnerar {text, pages, ocr_pages, skipped_pages, method}:
      - pages: antal sidor (PDF) eller 1
      - ocr_pages: hur många sidor som OCR:ades
      - skipped_pages: bildsidor som INTE kunde läsas (OCR saknas)
      - method: 'pdf', 'pdf+ocr', 'ocr', 'text'
    """
    ext = _ext(filename)

    if ext in TEXT_EXTS or not ext:
        return {"text": data.decode("utf-8", errors="replace"), "pages": 1,
                "ocr_pages": 0, "skipped_pages": 0, "method": "text"}

    if ext in DOC_EXTS:
        return {"text": _docx_text(data), "pages": 1, "ocr_pages": 0,
                "skipped_pages": 0, "method": "docx"}

    if ext in LEGACY_DOC_EXTS:
        raise ValueError(
            f"Filtypen '.{ext}' kan inte läsas. Spara om som .docx, PDF eller vanlig text (.txt)."
        )

    if ext in IMAGE_EXTS:
        if not ocr_available():
            raise RuntimeError("OCR (tesseract) är inte installerat — kan inte läsa bildfiler.")
        img = Image.open(io.BytesIO(data))
        return {"text": _ocr_image(img), "pages": 1, "ocr_pages": 1,
                "skipped_pages": 0, "method": "ocr"}

    if ext == "pdf":
        if pdfium is None:
            raise RuntimeError("pypdfium2 saknas — kan inte läsa PDF.")
        # Ett trasigt dokument ger PdfiumError, som är en RuntimeError — samma som PyMuPDF:s
        # FileDataError tidigare, så anroparna svarar likadant (503).
        with _PDF_LAS:
            doc = pdfium.PdfDocument(data)
            n = len(doc)
        parts: list[str] = []
        ocr_pages = 0
        skipped = 0
        kan_ocr = ocr_available()
        try:
            for i in range(n):
                img = None
                with _PDF_LAS:                      # bara PDFium-anropen under låset
                    page = doc[i]
                    try:
                        text = _sidtext(page).strip()
                        behover = _behover_ocr(text, _antal_bilder(page))
                        if behover and kan_ocr:
                            img = page.render(scale=200 / 72).to_pil()   # 200 dpi, som förut
                    finally:
                        page.close()
                if not behover:
                    parts.append(text)
                    continue
                # Inskannad sida eller brödtext som bilder → OCR (om möjligt), utanför låset
                if img is not None:
                    ocr_text = _ocr_image(img).strip()
                    parts.append(ocr_text if len(ocr_text) > len(text) else text)
                    ocr_pages += 1
                else:
                    parts.append(text)  # det lilla som fanns
                    skipped += 1
        finally:
            with _PDF_LAS:
                doc.close()
        return {"text": "\n\n".join(parts).strip(), "pages": n, "ocr_pages": ocr_pages,
                "skipped_pages": skipped,
                "method": "pdf+ocr" if ocr_pages else "pdf"}

    raise ValueError(
        f"Filtypen '.{ext}' stöds inte (Word/.docx, PDF, bild eller text).")
