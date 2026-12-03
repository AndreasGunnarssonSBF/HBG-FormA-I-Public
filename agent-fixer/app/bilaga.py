"""Bilagan i en felanmälan: gör om det användaren laddat upp till något AI:n kan läsa.

Bakgrund (2026-11-20): en användare laddade upp felmejlet från Outlook som PDF. Felfixaren
skickade filen som "bild" till AI:n, som svarade "Could not process image", och hela
anmälan avbröts. Filtypen avgörs nu av innehållet (inte av filnamnet):

- PNG, JPEG, GIF, WebP: skickas som bild med rätt typ. För stora bilder skalas ner.
- Andra bildformat (BMP, TIFF m.fl.): görs om till PNG.
- PDF: texten tas ut och läggs till i beskrivningen, så att den maskas för personuppgifter
  innan något går till AI:n. Saknar PDF:en text (inskannad), skickas första sidan som bild.
- Textfiler (.txt, .log, .eml): läggs till i beskrivningen.
- Allt annat: hoppas över med ett tydligt besked. Anmälan körs ändå på texten.
"""
from __future__ import annotations

import io
import os
import threading
from dataclasses import dataclass, field

# PDF läses med pypdfium2 (Apache-2.0/BSD) sedan 2026-11-21; pymupdf var AGPL. PDFium är
# INTE trådsäkert: samtidiga anrop från två trådar kan krascha hela processen. Allt som
# rör PDFium går därför genom det här låset.
_PDF_LAS = threading.Lock()

MAX_BILD_BYTES = 4_500_000      # AI-leverantörens gräns är 5 MB per bild (base64 räknas inte här)
MAX_SIDA_PX = 4000              # längsta sida efter nedskalning
MAX_TEXT = 30_000               # tecken från en PDF/textfil
MAX_PDF_SIDOR = 15

_MAGI = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


@dataclass
class Bilaga:
    text: str = ""                       # läggs till i beskrivningen (maskas sedan)
    bild: bytes | None = None
    mime: str = ""
    notis: str = ""                      # visas i loggen
    fler: list = field(default_factory=list)   # fler bilder: [(bytes, mime)] (flera bilagor)

    def bilder(self) -> list[tuple[bytes, str]]:
        return ([(self.bild, self.mime or "image/png")] if self.bild else []) + list(self.fler)


def _bildtyp(b: bytes) -> str:
    for magi, mime in _MAGI:
        if b.startswith(magi):
            return mime
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _till_png(b: bytes) -> bytes | None:
    """Öppna valfritt bildformat Pillow klarar, skala ner vid behov, spara som PNG/JPEG."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(b))
        im.load()
    except Exception:  # noqa: BLE001
        return None
    if max(im.size) > MAX_SIDA_PX:
        im.thumbnail((MAX_SIDA_PX, MAX_SIDA_PX))
    if im.mode not in ("RGB", "RGBA", "L"):
        im = im.convert("RGBA" if "A" in im.mode else "RGB")
    ut = io.BytesIO()
    im.save(ut, format="PNG", optimize=True)
    data = ut.getvalue()
    if len(data) > MAX_BILD_BYTES:                         # foto-liknande: JPEG blir mindre
        ut = io.BytesIO()
        im.convert("RGB").save(ut, format="JPEG", quality=85)
        data = ut.getvalue()
    return data if len(data) <= MAX_BILD_BYTES else None


def _bild(b: bytes, mime: str) -> Bilaga:
    try:
        from PIL import Image
        stor = max(Image.open(io.BytesIO(b)).size) > MAX_SIDA_PX
    except Exception:  # noqa: BLE001
        stor = False
    if len(b) <= MAX_BILD_BYTES and not stor:
        return Bilaga(bild=b, mime=mime)
    ny = _till_png(b)
    if ny is None:
        return Bilaga(notis="Bilden var för stor för att skickas och kunde inte skalas ner.")
    return Bilaga(bild=ny, mime=_bildtyp(ny) or "image/png", notis="Bilden skalades ner.")


def _sidtext(sida) -> str:
    """Textlagret på en sida. PDFium ger CRLF; vi normaliserar till \\n."""
    tp = sida.get_textpage()
    try:
        return tp.get_text_range().replace("\r\n", "\n").replace("\r", "\n")
    finally:
        tp.close()


def _pdf(b: bytes, namn: str) -> Bilaga:
    try:
        import pypdfium2 as pdfium
    except Exception:  # noqa: BLE001
        return Bilaga(notis="PDF:en gick inte att öppna. Anmälan körs på texten.")
    png = None
    with _PDF_LAS:
        try:
            doc = pdfium.PdfDocument(b)
        except Exception:  # noqa: BLE001
            return Bilaga(notis="PDF:en gick inte att öppna. Anmälan körs på texten.")
        try:
            delar = []
            for i in range(min(len(doc), MAX_PDF_SIDOR)):
                sida = doc[i]
                try:
                    delar.append(_sidtext(sida))
                finally:
                    sida.close()
            text = "\n".join(d.strip() for d in delar if d.strip())[:MAX_TEXT]
            if len(text) >= 20:
                return Bilaga(text=f"--- Innehåll i bifogad PDF ({namn}) ---\n{text}",
                              notis=f"Texten i PDF:en togs ut ({len(text)} tecken) och lades till i beskrivningen.")
            try:                                            # inskannad: första sidan som bild
                sida = doc[0]
                try:
                    bild = sida.render(scale=130 / 72).to_pil()
                finally:
                    sida.close()
                buf = io.BytesIO()
                bild.save(buf, format="PNG")
                png = buf.getvalue()
            except Exception:  # noqa: BLE001
                png = None
        finally:
            doc.close()
    if png and len(png) > MAX_BILD_BYTES:
        png = _till_png(png)
    if png:
        return Bilaga(bild=png, mime="image/png",
                      notis="PDF:en saknade text — första sidan skickas som bild.")
    return Bilaga(notis="PDF:en innehöll ingen läsbar text. Anmälan körs på texten.")


def _text(b: bytes, namn: str) -> Bilaga | None:
    if b"\x00" in b[:4096]:
        return None
    for kod in ("utf-8", "cp1252"):
        try:
            t = b.decode(kod)
            break
        except UnicodeDecodeError:
            continue
    else:
        return None
    t = t.strip()[:MAX_TEXT]
    if not t:
        return None
    return Bilaga(text=f"--- Innehåll i bifogad fil ({namn}) ---\n{t}",
                  notis="Textfilens innehåll lades till i beskrivningen.")


MAX_BILDER = 5


def forbered_flera(paths: list[str] | str | None) -> Bilaga:
    """Flera bilagor i ett ärende (supporten samlar ofta flera skärmbilder och ett felmejl).
    Texten från PDF:er och textfiler slås ihop med en rubrik per fil; bilderna följer med
    (högst MAX_BILDER). En enstaka sökväg fungerar som förut."""
    if isinstance(paths, str) or paths is None:
        return forbered(paths)
    delar = [(os.path.basename(p), forbered(p)) for p in paths if p][:MAX_BILDER]
    if len(delar) == 1:
        return delar[0][1]
    ut = Bilaga()
    texter, notiser = [], []
    for namn, b in delar:
        if b.text:
            texter.append(f"--- Bilaga: {namn} ---\n{b.text}")
        if b.bild:
            if ut.bild is None:
                ut.bild, ut.mime = b.bild, b.mime
            else:
                ut.fler.append((b.bild, b.mime or "image/png"))
        if b.notis:
            notiser.append(f"{namn}: {b.notis}")
    ut.text = "\n\n".join(texter)
    ut.notis = " ".join(notiser + [f"{len(delar)} bilagor."])
    return ut


def forbered(path: str | None) -> Bilaga:
    if not path or not os.path.isfile(path):
        return Bilaga()
    with open(path, "rb") as f:
        b = f.read()
    namn = os.path.basename(path)
    mime = _bildtyp(b)
    if mime:
        return _bild(b, mime)
    if b.startswith(b"%PDF"):
        return _pdf(b, namn)
    png = _till_png(b)                                       # BMP, TIFF m.fl.
    if png:
        return Bilaga(bild=png, mime=_bildtyp(png) or "image/png",
                      notis="Bilden gjordes om till PNG.")
    t = _text(b, namn)
    if t:
        return t
    return Bilaga(notis="Bilagan är varken bild, PDF eller text och hoppades över. "
                        "Anmälan körs på texten.")
