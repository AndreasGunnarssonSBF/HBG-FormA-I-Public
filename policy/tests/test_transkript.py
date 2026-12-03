"""Tester för FormA(I) — Transkript (inspelning + transkribering + anteckningar)
och för att /transcribe tar emot DOKUMENT (Word/text) utan att gå till Whisper.

Varför: en Word-fil har inget tal att känna igen. Innan den här ändringen gick
den ändå till KB-Whisper, som svarade med ett obegripligt fel — nu läses texten
lokalt i stället. Testerna låser fast båda grenarna."""
from __future__ import annotations

import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from app import ingest, transkript
from app.main import app

# Mötesverktygen ligger bakom mötesgruppen sedan 2026-09-09. Testerna nedan granskar
# FUNKTIONEN och kör därför som medlem; att grinden håller testas i test_motesgrupp.py.
I_GRUPPEN = {"X-Auth-Request-Email": "medlem@exempelby.se"}

@pytest.fixture(autouse=True)
def _medlem_i_motesgruppen(monkeypatch):
    """Gör I_GRUPPEN till medlem. Testerna här granskar funktionen, inte grinden."""
    from app import lyssnagrupp
    monkeypatch.setattr(lyssnagrupp, "_seed", lambda: {"medlem@exempelby.se"})


client = TestClient(app)

_W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _docx(paragraphs: list[str]) -> bytes:
    """Minimal men äkta .docx: en zip med word/document.xml."""
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = f'<?xml version="1.0"?><w:document {_W_NS}><w:body>{body}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


# --- Textextraktion ---------------------------------------------------------

def test_docx_text_extraheras_med_radbrytningar():
    data = _docx(["Mötesanteckningar", "Deltagare: Anna, Bo"])
    result = ingest.extract_text(data, "moten.docx")
    assert result["method"] == "docx"
    assert "Mötesanteckningar" in result["text"]
    assert "Deltagare: Anna, Bo" in result["text"]


def test_gammalt_doc_format_ger_begripligt_fel():
    try:
        ingest.extract_text(b"inte en zip", "gammal.doc")
    except ValueError as e:
        assert ".docx" in str(e)   # talar om vad användaren ska göra
    else:
        raise AssertionError("Förväntade ValueError för .doc")


def test_skadad_docx_ger_valueerror():
    try:
        ingest.extract_text(b"inte en zip", "trasig.docx")
    except ValueError:
        pass
    else:
        raise AssertionError("Förväntade ValueError för skadad .docx")


# --- HTTP-kontraktet -------------------------------------------------------

def test_transcribe_laser_worddokument_utan_whisper():
    """Dokumentgrenen får ALDRIG röra Whisper — testet körs utan whisper-container."""
    files = {"file": ("protokoll.docx", _docx(["Beslut: vi kör vidare."]),
                      "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
    r = client.post("/transcribe", files=files, headers=I_GRUPPEN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["method"] == "docx"
    assert "Beslut: vi kör vidare." in body["text"]


def test_transcribe_laser_textfil():
    files = {"file": ("noteringar.txt", "Punkt 1\nPunkt 2".encode(), "text/plain")}
    r = client.post("/transcribe", files=files, headers=I_GRUPPEN)
    assert r.status_code == 200
    assert "Punkt 2" in r.json()["text"]


def test_transcribe_tom_docx_ger_422():
    files = {"file": ("tom.docx", _docx([""]), "application/octet-stream")}
    r = client.post("/transcribe", files=files, headers=I_GRUPPEN)
    assert r.status_code == 422


def test_transkript_sidan_svarar():
    r = client.get("/transkript", headers=I_GRUPPEN)
    assert r.status_code == 200
    assert "Transkript" in r.text
    assert "/transcribe" in r.text          # sidan postar till transkriberingen
    assert "getDisplayMedia" in r.text      # mötesljud från Teams-fönstret


def test_transkript_sidan_ar_mobilhardad():
    """Låser fast fixarna från GRANSKNING_transkript_i_mobilen_2026-09-08.md.

    Varje rad här motsvarar ett fel som annars går TYST på en iPhone: skärmen
    slocknar och inspelningen dör, sidan göms och luckan ser ut som tystnad,
    ljudgrafen är suspenderad och spelar in ingenting, eller ett nätglapp kastar
    två minuter samtal. Tas något av det här bort ska testet falla."""
    t = client.get("/transkript", headers=I_GRUPPEN).text
    assert "wakeLock" in t                                  # skärmen måste hållas vaken
    assert "visibilitychange" in t and "LUCKA" in t          # bakgrundslucka markeras
    assert "createGain" in t and "ctx.destination" in t      # annars tyst inspelning på iOS
    assert "ctx.resume()" in t                               # AudioContext startar suspended
    assert "createAnalyser" in t                             # nivåvakt varnar om inget hörs
    assert "indexedDB" in t                                  # segment kastas aldrig vid nätfel
    assert "clipboard" in t                                  # execCommand är opålitligt i Safari
    assert "HAR_SKARMDELNING" in t                           # getDisplayMedia saknas på iOS
    assert "IS_MOBIL ? 30000 : 120000" in t                  # kortare segment på mobil


def test_summarize_gar_till_lokal_modell(monkeypatch):
    """Anteckningarna får bara skrivas av den LOKALA modellen (persondata i text)."""
    sedd = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sedd["url"] = str(request.url)
        sedd["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "## Sammanfattning\nKort."}}]})

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient

    class Patched(orig):  # type: ignore[misc,valid-type]
        def __init__(self, *a, **kw):
            kw["transport"] = transport
            super().__init__(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", Patched)
    r = client.post("/transkript/summarize", json={"text": "Vi beslutade att köra vidare."}, headers=I_GRUPPEN)
    assert r.status_code == 200, r.text
    assert r.json()["summary"].startswith("## Sammanfattning")
    assert sedd["url"].endswith("/chat/completions")
    assert sedd["payload"]["model"] == "formai-coder"      # lokal modell, aldrig moln


def test_summarize_kraver_text():
    assert client.post("/transkript/summarize", json={"text": "   "}, headers=I_GRUPPEN).status_code == 422


def test_summarize_anvander_lokal_modell_i_configen():
    from app.config import settings
    assert settings.transcript_model == "formai-coder"   # lokal Ollama-modell
