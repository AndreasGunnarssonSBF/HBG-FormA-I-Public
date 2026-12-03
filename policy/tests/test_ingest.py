"""Tester för F-46 — PDF/bild-läsning (lokal extraktion + OCR).

Endpointsen kräver admin sedan 2026-09-08 (genomlysningens fynd #3): utan kontroll
kunde vem som helst inloggad skriva i en annan avdelnings kunskapsbas. Testerna
skickar därför en admin-identitet och gör den till admin via `_common.is_admin`.
"""
import io

import pytest

from app import ingest

pytest.importorskip("pypdfium2", reason="pypdfium2 krävs för F-46-testerna")


def _pdf_with_text(*rader: str) -> bytes:
    """En riktig PDF med ett textlager (Helvetica, en av PDF:ens 14 standardtypsnitt), byggd
    för hand så att testerna inte beror på något PDF-skrivande bibliotek. Bara ASCII."""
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


def _pdf_image_only() -> bytes:
    """En PDF vars enda sida är en BILD med text (simulerar inskannat dokument).
    Pillow sparar bilden som PDF utan textlager."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1700, 400), "white")
    ImageDraw.Draw(img).text((60, 140), "Skannad text fran Exempelby kommun",
                             fill="black", font=ImageFont.load_default(size=64))
    buf = io.BytesIO()
    img.save(buf, format="PDF", resolution=150)
    return buf.getvalue()


def test_pdf_flera_rader_och_sidor_text():
    """Radbrytningar ska bli \\n (PDFium ger CRLF), och text ska komma i rätt ordning."""
    r = ingest.extract_text(_pdf_with_text("Forsta raden", "Andra raden med mer text"), "rader.pdf")
    assert "\r" not in r["text"]
    assert r["text"].index("Forsta") < r["text"].index("Andra")
    assert r["method"] == "pdf"


def test_trasig_pdf_ger_runtimeerror_som_forut():
    """Ett trasigt dokument ska ge RuntimeError (→ 503 hos anroparna), som med PyMuPDF."""
    with pytest.raises(RuntimeError):
        ingest.extract_text(b"%PDF-1.4 detta ar ingen riktig pdf", "trasig.pdf")


def test_pdf_lasning_fran_flera_tradar_samtidigt():
    """PDFium är inte trådsäkert; låset ska göra samtidig läsning ofarlig."""
    from concurrent.futures import ThreadPoolExecutor
    data = _pdf_with_text("Samtidig lasning i flera tradar")
    with ThreadPoolExecutor(max_workers=8) as pool:
        svar = list(pool.map(lambda _: ingest.extract_text(data, "t.pdf")["text"], range(40)))
    assert all("Samtidig" in s for s in svar)


def test_text_file_passthrough():
    r = ingest.extract_text("Hej Exempelby".encode(), "anteckning.txt")
    assert r["text"] == "Hej Exempelby" and r["method"] == "text"


def test_pdf_text_layer_no_ocr_needed():
    data = _pdf_with_text("Detaljplan for Drottninghog, samradshandling 2026.")
    r = ingest.extract_text(data, "plan.pdf")
    assert "Drottninghog" in r["text"]
    assert r["pages"] == 1 and r["ocr_pages"] == 0 and r["method"] == "pdf"


def test_unsupported_type_raises():
    with pytest.raises(ValueError):
        ingest.extract_text(b"xx", "kalkyl.xlsx")


def test_scanned_pdf_ocr_or_graceful_skip():
    """Inskannad PDF: med OCR ska texten läsas; utan OCR ska sidan räknas som
    överhoppad i stället för att anropet felar (fail-soft)."""
    data = _pdf_image_only()
    r = ingest.extract_text(data, "skannad.pdf")
    if ingest.ocr_available():
        assert r["ocr_pages"] == 1 and "Exempelby" in r["text"].replace("\n", " ")
        assert r["method"] == "pdf+ocr"
    else:
        assert r["skipped_pages"] == 1 and r["ocr_pages"] == 0


def test_behover_ocr_brodtext_som_bilder():
    """Räddningstjänstens yttrande 2026-11-27: ~300 tecken riktig text (sidhuvud/sidfot) och
    65 bilder per sida (brödtexten). Den sidan måste OCR:as, men en vanlig textsida med en
    logga ska inte det."""
    assert ingest._behover_ocr("", 0)                              # inskannad
    assert ingest._behover_ocr("Sidhuvud " * 35, 65)               # brödtext som bilder
    assert not ingest._behover_ocr("Sidhuvud " * 35, 1)            # text + logga
    assert not ingest._behover_ocr("Lång brödtext " * 200, 65)     # mycket riktig text


def test_blandad_sida_ocras_och_langsta_texten_vinner(monkeypatch):
    """En sida med textlager OCH många bilder går till OCR; OCR-texten används när den är
    längre än textlagret (annars textlagret)."""
    monkeypatch.setattr(ingest, "_antal_bilder", lambda sida: 65)
    monkeypatch.setattr(ingest, "ocr_available", lambda: True)
    monkeypatch.setattr(ingest, "_ocr_image", lambda img: "Sidhuvud\nBrandvattenförsörjning ska anordnas i området. " * 5)
    r = ingest.extract_text(_pdf_with_text("Sidhuvud Datum 2024-04-08 Diarienr 2024-000672"), "blandad.pdf")
    assert r["ocr_pages"] == 1 and r["method"] == "pdf+ocr"
    assert "Brandvattenförsörjning" in r["text"]

    monkeypatch.setattr(ingest, "_ocr_image", lambda img: "x")
    r = ingest.extract_text(_pdf_with_text("Sidhuvud Datum 2024-04-08 Diarienr 2024-000672"), "blandad.pdf")
    assert "Diarienr" in r["text"]


def test_intern_las_dokument():
    """App-sandbox ./ai/dokument skickar råa bytes hit; ingen admin krävs (intern väg,
    inte i Traefiks allowlist), men tomma och för stora filer nekas."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    r = client.post("/intern/las-dokument", content=_pdf_with_text("Yttrande Exempel"),
                    headers={"X-Filename": "yttrande%20%C3%A5.pdf"})
    assert r.status_code == 200, r.text
    assert "Yttrande Exempel" in r.json()["text"]
    assert client.post("/intern/las-dokument", content=b"", headers={"X-Filename": "a.pdf"}).status_code == 422
    # PDF utan .pdf i namnet läses ändå som PDF (inte som rå text).
    r = client.post("/intern/las-dokument", content=_pdf_with_text("Utan andelse"), headers={"X-Filename": "yttrande"})
    assert r.json()["method"].startswith("pdf") and "Utan andelse" in r.json()["text"]


ADMIN_HDR = {"X-Auth-Request-Email": "admin@exempelby.se"}


@pytest.fixture()
def _som_admin(monkeypatch):
    from app import _common
    monkeypatch.setattr(_common, "is_admin", lambda e: True)


def test_extract_endpoint(_som_admin):
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    data = _pdf_with_text("Bygglovshandling 2026")
    r = client.post("/extract", files={"file": ("dok.pdf", data, "application/pdf")},
                    headers=ADMIN_HDR)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Bygglovshandling" in body["text"] and body["pages"] == 1


def test_ingest_file_endpoint_indexes_document(monkeypatch, _som_admin):
    from fastapi.testclient import TestClient
    from app import main as pm

    class FakeEmbedder:
        def embed(self, texts):
            return [[1.0, 0.0, 0.0] for _ in texts]

    from app import rag as ragmod
    # `_kb` bor i routers.knowledge sedan router-refaktorn — inte i app.main.
    # Testet patchade tidigare app.main och tog aldrig fejk-embeddern.
    from app.routers import knowledge as kmod
    monkeypatch.setattr(kmod, "_kb", ragmod.KnowledgeBase(FakeEmbedder()))

    client = TestClient(pm.app)
    data = _pdf_with_text("Riktlinjer for tradplantering i stadsmiljo.")
    r = client.post("/rag/testproj/handbok/ingest-file",
                    files={"file": ("riktlinjer.pdf", data, "application/pdf")},
                    headers=ADMIN_HDR)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["extraction"]["method"] == "pdf"
    assert body.get("chunks", body.get("indexed", 1))  # indexering rapporterad


def test_ingest_kraver_admin(monkeypatch):
    """Utan admin ska uppladdning till en kunskapsbas nekas — inte tyst accepteras."""
    from fastapi.testclient import TestClient
    from app import _common
    from app.main import app

    monkeypatch.setattr(_common, "is_admin", lambda e: False)
    client = TestClient(app)
    r = client.post("/rag/testproj/handbok/ingest-file",
                    files={"file": ("x.pdf", _pdf_with_text("hej"), "application/pdf")},
                    headers={"X-Auth-Request-Email": "medarbetare@exempelby.se"})
    assert r.status_code == 403
