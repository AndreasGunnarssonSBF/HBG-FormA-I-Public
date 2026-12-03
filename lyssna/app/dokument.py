"""Bygger Word-filen med mötesanteckningarna.

Mejlet innehåller TVÅ bilagor, och de svarar på olika frågor:

  · `.txt`  — allt som sades, ordagrant. Sökbart, och det som gäller om någon
              undrar vad som faktiskt yttrades.
  · `.docx` — bearbetade anteckningar: sammanfattning, beslut, åtgärder, öppna
              frågor. Det man faktiskt läser dagen efter.

Anteckningarna skrivs av organisationens LOKALA modell (policy `/transkript/summarize`,
låst till `transcript_model`). De går aldrig till en molnmodell — ett transkript
kan innehålla persondata.

**Modellen kan ha fel.** Därför står det i dokumentet, på första sidan, att
texten är maskinskriven och inte korrekturläst. Ett Word-dokument ser ut som
något någon har skrivit och kontrollerat; det ska inte gå att missta.
"""
from __future__ import annotations

import io
import re


def _ren(rad: str) -> str:
    """Markdown-emfas bort. Rubrikerna blir riktiga Word-rubriker i stället, och
    kvarglömda asterisker ser ut som skrivfel i ett dokument."""
    return re.sub(r"\*\*(.+?)\*\*", r"\1", rad).replace("**", "").strip()


def _ar_tabellrad(rad: str) -> bool:
    r = rad.strip()
    return r.startswith("|") and r.count("|") >= 2


def _celler(rad: str) -> list[str]:
    return [_ren(c) for c in rad.strip().strip("|").split("|")]


def _ar_avskiljare(rad: str) -> bool:
    """Markdowns |---|---|-rad. Den ska bli tabellens kantlinje, inte en cell."""
    return bool(rad.strip()) and set(rad.strip()) <= set("|-: ")


def _skriv_tabell(doc, rader: list[str], start: int) -> int:
    """Bygger en riktig Word-tabell av markdown-raderna. Returnerar index efter
    tabellen."""
    block = []
    i = start
    while i < len(rader) and _ar_tabellrad(rader[i]):
        if not _ar_avskiljare(rader[i]):
            block.append(_celler(rader[i]))
        i += 1
    if not block:
        return i
    kolumner = max(len(r) for r in block)
    tabell = doc.add_table(rows=0, cols=kolumner)
    tabell.style = "Table Grid"
    for n, rad in enumerate(block):
        celler = tabell.add_row().cells
        for k in range(kolumner):
            celler[k].text = rad[k] if k < len(rad) else ""
            if n == 0:
                for stycke in celler[k].paragraphs:
                    for run in stycke.runs:
                        run.bold = True
    doc.add_paragraph()
    return i


def bygg_anteckningar(anteckningar: str, visningsnamn: str, skapad: str,
                      antal_tecken: int) -> bytes:
    """Returnerar en .docx som bytes. Kastar bara om python-docx saknas."""
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    doc.add_heading("Mötesanteckningar", level=0)

    inledning = doc.add_paragraph()
    inledning.add_run(f"Mötet spelades in av {visningsnamn}\n").italic = True
    inledning.add_run(f"Startade {skapad} · transkriptet omfattar "
                      f"{antal_tecken} tecken\n").italic = True

    varning = doc.add_paragraph()
    run = varning.add_run(
        "Anteckningarna är skrivna av organisationens egen språkmodell utifrån en "
        "automatisk transkribering. De är INTE korrekturlästa och kan innehålla "
        "fel — både i vad som hördes och i vad modellen gjorde av det. Läs igenom "
        "dem mot den bifogade ordagranna texten innan du använder dem till något."
    )
    run.bold = True
    run.font.size = Pt(10)

    doc.add_paragraph()

    rader = (anteckningar or "").splitlines()
    i = 0
    while i < len(rader):
        text = rader[i].rstrip()
        if not text.strip():
            i += 1
            continue
        # Modellen svarar ofta med en markdown-TABELL under "Åtgärder". Utan det
        # här blocket hamnade "|---|---|" som vanlig text i dokumentet — det såg
        # trasigt ut i Word, vilket det också var (upptäckt vid provet 2026-09-08).
        if _ar_tabellrad(text):
            i = _skriv_tabell(doc, rader, i)
            continue
        if text.startswith("### "):
            doc.add_heading(_ren(text[4:]), level=3)
        elif text.startswith("## "):
            doc.add_heading(_ren(text[3:]), level=1)
        elif text.startswith("# "):
            doc.add_heading(_ren(text[2:]), level=1)
        elif text.lstrip().startswith(("- ", "* ")):
            doc.add_paragraph(_ren(text.lstrip()[2:]), style="List Bullet")
        elif re.match(r"^\s*\d+[.)]\s+", text):
            doc.add_paragraph(_ren(re.sub(r"^\s*\d+[.)]\s+", "", text)),
                              style="List Number")
        else:
            doc.add_paragraph(_ren(text))
        i += 1

    ut = io.BytesIO()
    doc.save(ut)
    return ut.getvalue()


def filnamn(skapad: str) -> str:
    datum = (skapad or "").split(" ")[0] or "utan-datum"
    return f"motesanteckningar_{datum}.docx"
