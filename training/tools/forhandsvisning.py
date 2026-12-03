"""Renderar hela utbildningen till EN fristående HTML-fil för granskning.

Syftet: kunna läsa igenom innehållet (och testfrågorna, med rätt svar markerade)
utan att driftsätta något. Filen är självbärande — dubbelklicka den.

Kör från training/:
    python tools/forhandsvisning.py ../FormAI_Utbildning_forhandsvisning.html
    python tools/forhandsvisning.py --deltagare ../FormAI_Utbildning_deltagare.html

`--deltagare` (2026-10-08): samma innehåll men UTAN facit — kunskapstestet beskrivs bara
(antal frågor, godkäntgräns). Det är den versionen som får skickas till kursdeltagare
(t.ex. som PDF); facitversionen är bara för den som granskar utbildningen.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("STORE_PATH", os.path.join(os.path.dirname(__file__), "_preview.json"))

from app import content, quiz  # noqa: E402
from app.store import TRAINING_VERSION  # noqa: E402


def _quiz_block(track: str) -> str:
    """Testfrågorna med rätt svar markerade — bara för granskaren av utbildningen."""
    rows = []
    for n, q in enumerate(quiz.questions(track), start=1):
        tag = '<span class="tag">VIKTIG</span>' if q.kritisk else ""
        alts = "".join(
            f'<label>{"✅" if i == q.correct else "◻"} <span>{opt}</span></label>'
            for i, opt in enumerate(q.options)
        )
        rows.append(f'<div class="q"><div class="qh">{n}. {q.fraga}{tag}</div>{alts}'
                    f'<div class="fb">{q.forklaring}</div></div>')
    kravs = quiz.required_correct(track)
    total = len(quiz.questions(track))
    return (f'<h2>Kunskapstest — {content.TRACKS[track]["namn"]}</h2>'
            f'<p class="count">{total} frågor · minst {kravs} rätt · alla VIKTIG-frågor '
            f'måste vara rätt. (Rätt svar är markerade här — de visas aldrig för '
            f'kursdeltagaren.)</p>{"".join(rows)}')


def _quiz_deltagare(track: str) -> str:
    """Bara formen på testet — aldrig frågorna med svar."""
    kravs = quiz.required_correct(track)
    total = len(quiz.questions(track))
    return (f'<h2>Kunskapstest — {content.TRACKS[track]["namn"]}</h2>'
            f'<p class="count">Spåret avslutas med ett kunskapstest: {total} frågor, minst '
            f'{kravs} rätt, och alla frågor märkta VIKTIG måste vara rätt. Testet görs i '
            f'utbildningen på https://utbildning.formai.example.</p>')


# Utskrift (PDF): bara figurer och testfrågor hålls ihop — att hålla ihop hela moduler
# lämnade halvtomma sidor. Spår 2 börjar på ny sida, spår 1 direkt under rubriken.
_PRINT_CSS = ("@media print{header{border:none}.fig,.q{break-inside:avoid}"
              "h1,h2,h3,.kapmeta{break-after:avoid}"
              "main>h1{break-before:page}main>h1:first-child{break-before:auto}}"
              "@page{size:A4;margin:16mm 14mm}")


def render(deltagare: bool = False) -> str:
    delar = []
    for track in content.track_ids():
        t = content.TRACKS[track]
        delar.append(f'<h1 style="margin-top:48px">{t["namn"]}-spåret</h1>'
                     f'<p class="count">{t["ingress"]}</p>')
        for k_i, ch in enumerate(content.chapters(track), start=1):
            delar.append(f'<div class="kapmeta">Kapitel {k_i}</div>'
                         f'<h2 style="margin:6px 0 4px">{ch["titel"]}</h2>'
                         f'<p class="count" style="margin:0 0 20px">{ch["ingress"]}</p>')
            for m_i, mod in enumerate(ch["moduler"], start=1):
                fig = f'<div class="fig">{mod["svg"]}</div>' if mod.get("svg") else ""
                delar.append(f'<div class="module">{fig}'
                             f'<h3>{k_i}.{m_i} {mod["t"]}</h3>'
                             f'<div class="body">{mod["b"]}</div></div>')
        delar.append(_quiz_deltagare(track) if deltagare else _quiz_block(track))

    if deltagare:
        titel = "FormA(I) Utbildning — deltagarversion"
        huvud = ("<header><h1>FormA(I) — Utbildning</h1>"
                 f'<div class="sub">Version {TRAINING_VERSION} · hela utbildningen att läsa '
                 "igenom. Kunskapstestet görs på https://utbildning.formai.example.</div>")
    else:
        titel = "FormA(I) Utbildning — förhandsvisning"
        huvud = ("<header><h1>FormA(I) — Utbildning, förhandsvisning</h1>"
                 f'<div class="sub">Version {TRAINING_VERSION} · hela innehållet i en fil, '
                 "inklusive testfrågor med rätt svar. Deltagaren ser ett kapitel i taget.</div>")
    return (
        '<!DOCTYPE html><html lang="sv"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{titel}</title>"
        f"<style>{content._STYLE}{_PRINT_CSS}</style></head><body>"
        + huvud + "</header><main>" + "".join(delar) + "</main></body></html>"
    )


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--deltagare"]
    deltagare = "--deltagare" in sys.argv[1:]
    ut = args[0] if args else "forhandsvisning.html"
    html = render(deltagare)
    with open(ut, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Skrev {ut} ({len(html) // 1024} kB)")
