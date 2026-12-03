"""Kvalitetsgrind för OCR-text i SharePoint-indexet (`ser_ut_som_text`).

Bakgrund 2026-09-08: när MPO-fixen fick foton att indexeras visade det sig att
sajtens bilder mest är handskrivna whiteboard-anteckningar. Tesseract läser inte
handstil och gav teckensoppa som ändå blev sökbar kontext — alltså något modellen
kan citera som om det vore en källa. Grinden släpper bara igenom OCR-resultat som
ser ut som riktig text.

Testerna använder ÄKTA utdata från de foton som orsakade fyndet (kopierat ur
containerns logg) plus äkta dokumenttext, så att grinden mäts mot verkligheten
och inte mot påhittade strängar.
"""
from __future__ import annotations

import pytest

from app.sharepoint_live import _build_index, ser_ut_som_text

# --- äkta OCR-utdata från sajtens foton (2026-09-08) --------------------------

SKRAP = [
    "AXtAakelaka ¢",
    'STRVUUTUR | Meme” COR we | EME£ NI KMT = een Pe viker RQ Bete SPER',
    "|| | | ~ 4 ¢ ~~ = |",
    "",
    "   \n\n  ",
    # IMG_2375.jpg — den som SLANK IGENOM första versionen av grinden, i drift.
    # 484 tecken handskriven whiteboard. Den passerade på de korta engelska
    # funktionsorden 'as', 'at' och 'on', som uppstår ur brus hela tiden.
    "T) onile Meta\n= Vie'\n\n- Wat (as e\n\n= ya? &\n\n~~ VOw |\n\nINNAN\nPian bry\n\nDocces\n\nTeknik\nD alk Tora\n\nMS\nSharegos nt\n\nTevrh yor\n\n[ENEO\n\nplan fr Sys kamen\nzoe / fro\noe vs cg4el\n\nGV UA\n\nAL AGENT\n\n\\w fv Chm) Tebnish\nOnl th wy Flakiceny\nM 26 System\nPlaxxyor LA\n7 ll\nise ASSIST ENT\nSana gl Scala\n4% cae 3\nee - Wet syjka AT ASSKTEEN\nSee\n— Peka kel PL ATTFORM\n— Vew\nTelinisrd\nPluk korm\nData plata\nON saknad -> yrokoSh Windsurt\nTF ävbn kutuv IDE\n| =a\n| Te luni sl\n| Pilar yoo\nSuEaGey",
]

# --- text som MÅSTE passera ---------------------------------------------------

RIKTIG_TEXT = [
    "Rutin för hantering av avvikelser inom stadsbyggnadsförvaltningen. "
    "Alla avvikelser rapporteras till närmaste chef inom en vecka.",
    "MÖTESANTECKNINGAR 2026-05-12\nNärvarande: Anna, Bertil, Cecilia\n"
    "Beslut: vi går vidare med förslaget om digital ärendehantering.",
    # En skylt/presentationsbild — kort men läsbar.
    "Välkommen till Exempelby kommun. Reception plan två. Vänligen anmäl dig i luckan.",
]


@pytest.mark.parametrize("text", SKRAP)
def test_skrap_stoppas(text):
    """⚠️ REGRESSIONSTEST. Går det här sönder hamnar handstilsbrus i kunskapsbasen igen."""
    assert ser_ut_som_text(text) is False


@pytest.mark.parametrize("text", RIKTIG_TEXT)
def test_riktig_text_slapps_igenom(text):
    assert ser_ut_som_text(text) is True


def test_alla_tre_kraven_maste_uppfyllas():
    """Grinden är en OCH-kedja: antal ord, teckenandel och språk."""
    mening = "Det här är en text som innehåller riktiga ord och vanliga funktionsord."
    assert ser_ut_som_text(mening) is True
    # 1. för få ord
    assert ser_ut_som_text("Det är en text") is False
    # 2. orden drunknar i skräptecken
    assert ser_ut_som_text(mening + "#" * 400) is False
    # 3. rätt form men inget språk — det var precis det som släppte igenom bruset
    assert ser_ut_som_text("Kolli Fanta Bosse Nisse Kalle Palle Rulle Vippa") is False


def test_siffertabell_utan_ord_stoppas():
    """En OCR:ad tabell av bara siffror ger ingen begriplig kontext."""
    assert ser_ut_som_text("12 34 56 78 90 11 22 33 44 55") is False


def test_engelsk_text_slapps_igenom():
    """Funktionsordslistan täcker båda språken — engelska dokument ska inte falla."""
    assert ser_ut_som_text(
        "This is the routine for reporting incidents to the manager within one week."
    ) is True


# --- grinden i sitt sammanhang: _build_index ----------------------------------


class _FejkKlient:
    """Minimal Graph-klient: två filer, ett foto med brus och ett riktigt dokument."""

    def __init__(self, filer):
        self._filer = filer

    def get_site_id(self):
        return "site-1"

    def list_documents(self, site_id):
        return [
            {"name": n, "id": n, "site_id": site_id, "size": 100, "url": f"https://sp/{n}"}
            for n in self._filer
        ]

    def download_bytes(self, d):
        return b"x"


class _FejkEmbedder:
    def embed(self, texter):
        return [[0.1, 0.2, 0.3] for _ in texter]


@pytest.fixture()
def fejkad_extraktion(monkeypatch):
    """Låt filnamnet styra vad extract_text returnerar — ingen tesseract behövs."""
    from app import sharepoint_live

    def fejk(data, name):
        if name.endswith(".jpg"):
            return {"text": SKRAP[1], "method": "ocr"}
        return {"text": RIKTIG_TEXT[0], "method": "docx"}

    monkeypatch.setattr(sharepoint_live, "extract_text", fejk)
    monkeypatch.setattr(sharepoint_live, "ocr_available", lambda: True)


def test_build_index_hoppar_over_brusiga_foton(fejkad_extraktion):
    """Fotot faller bort, dokumentet stannar — och doc-räknaren följer med."""
    index = _build_index(_FejkKlient(["IMG_2372.jpg", "rutin.docx"]), _FejkEmbedder())
    assert index["docs"] == 1
    kallor = {it["doc"] for it in index["items"]}
    assert kallor == {"https://sp/rutin.docx"}


def test_bra_ocr_text_stannar_kvar(monkeypatch):
    """Grinden gäller kvaliteten, inte metoden: läsbar OCR ska fortfarande indexeras."""
    from app import sharepoint_live

    monkeypatch.setattr(
        sharepoint_live, "extract_text",
        lambda data, name: {"text": RIKTIG_TEXT[0], "method": "ocr"},
    )
    monkeypatch.setattr(sharepoint_live, "ocr_available", lambda: True)
    index = _build_index(_FejkKlient(["skylt.jpg"]), _FejkEmbedder())
    assert index["docs"] == 1


def test_dokumenttext_gar_aldrig_genom_grinden(monkeypatch):
    """Word/PDF släpps igenom oförändrat — även kort text, t.ex. en enradig PM."""
    from app import sharepoint_live

    monkeypatch.setattr(
        sharepoint_live, "extract_text",
        lambda data, name: {"text": "Se bilaga.", "method": "docx"},
    )
    index = _build_index(_FejkKlient(["kort.docx"]), _FejkEmbedder())
    assert index["docs"] == 1, "grinden får inte råka gälla dokument"
