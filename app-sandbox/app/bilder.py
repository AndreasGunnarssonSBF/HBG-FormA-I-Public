"""Bilder i appar — loggor, foton och illustrationer som ska SYNAS i appen (2026-10-05).

Önskat av en pilotanvändare ("finns det någon möjlighet att infoga bilder?"). Beslut:
bara i den ÖPPNA delen, högst 5 MB per bild, och en påminnelse vid uppladdningen —
"Inga bilder på personer eller ur ärenden". Klassningen läser text, inte bilder: ett
ansikte eller en skärmbild av ett ärende syns inte för den. Bilder SOM UNDERLAG till AI:n
(skärmbild → "gör så här") är ett eget, senare beslut.

Varför bilderna bor UTANFÖR källkoden (`<app>/_bilder/`): varje bygge ersätter hela
`_build/` med det webbläsaren skickar, och "Öppna & fortsätt redigera" läser bara tillbaka
textfiler. En bild i källkoden hade alltså försvunnit vid nästa bygge eller nästa
öppning. Här laddas den upp EN gång och kopieras in i `public/bilder/` vid varje bygge;
Vite lägger den då i dist och appen når den på `./bilder/<namn>`. Modellen får bara
veta VILKA bilder som finns — den ser aldrig bildernas innehåll.
"""
from __future__ import annotations

import os
import re
import shutil

from .config import settings

MAX_BYTES = 5 * 1024 * 1024          # beslut 2026-10-05: cirka 5 MB per bild
MAX_ANTAL = 20
TYPER = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".gif": "image/gif", ".webp": "image/webp", ".svg": "image/svg+xml"}
PUBLIK = "public/bilder"          # inne i källkoden; Vite kopierar public/ till dist/

# En SVG är kod, inte bara en bild. I en <img> körs den aldrig, men öppnas filen direkt
# är den ett dokument på appens egen adress. Vi tar därför bara emot "ren" SVG.
_SVG_FARLIGT = re.compile(
    r"<script|<foreignObject|\bon[a-z]+\s*=|javascript:|<iframe|<embed|<object"
    r"|(?:xlink:)?href\s*=\s*[\"']\s*(?:https?:|data:|//)",
    re.I)


def katalog(project_id: str) -> str:
    from ._common import safe_name   # sen import: _common läser settings vid import
    return os.path.join(settings.apps_dir, safe_name(project_id), "_bilder")


def rent_namn(filnamn: str) -> str:
    """'Min Logga (2).PNG' → 'min-logga-2.png'. Kastar ValueError för fel filtyp."""
    bas, ext = os.path.splitext(os.path.basename(filnamn or "").strip())
    ext = ext.lower()
    if ext not in TYPER:
        raise ValueError("Bara PNG, JPG, GIF, WebP och SVG kan läggas i appen.")
    bas = re.sub(r"[^a-z0-9]+", "-", bas.lower().translate(str.maketrans("åäöéü", "aaoeu"))).strip("-")[:50]
    return f"{bas or 'bild'}{'.jpg' if ext == '.jpeg' else ext}"


def _ar_bild(namn: str, data: bytes) -> bool:
    """Innehållet måste stämma med filändelsen — en .png som egentligen är HTML nekas."""
    ext = os.path.splitext(namn)[1]
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".jpg":
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".gif":
        return data[:6] in (b"GIF87a", b"GIF89a")
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".svg":
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return "<svg" in text.lower() and not _SVG_FARLIGT.search(text)
    return False


def lista(project_id: str) -> list[dict]:
    k = katalog(project_id)
    if not os.path.isdir(k):
        return []
    ut = []
    for namn in sorted(os.listdir(k)):
        p = os.path.join(k, namn)
        if os.path.isfile(p) and os.path.splitext(namn)[1] in TYPER:
            ut.append({"namn": namn, "sokvag": f"./bilder/{namn}", "bytes": os.path.getsize(p),
                       "typ": TYPER[os.path.splitext(namn)[1]]})
    return ut


def spara(project_id: str, filnamn: str, data: bytes) -> dict:
    """Validera och spara en bild. Samma namn = ersätt. Kastar ValueError med besked."""
    namn = rent_namn(filnamn)
    if not data:
        raise ValueError("Bilden är tom.")
    if len(data) > MAX_BYTES:
        raise ValueError(f"Bilden är för stor ({len(data) / 1024 / 1024:.1f} MB) — högst 5 MB. "
                         "Spara den i lägre upplösning eller som JPG och försök igen.")
    if not _ar_bild(namn, data):
        raise ValueError("Filen är inte en giltig bild"
                         + (" (SVG får inte innehålla skript, länkar eller inbäddat innehåll)." if namn.endswith(".svg") else "."))
    befintliga = {b["namn"] for b in lista(project_id)}
    if namn not in befintliga and len(befintliga) >= MAX_ANTAL:
        raise ValueError(f"Appen har redan {MAX_ANTAL} bilder. Ta bort någon först.")
    k = katalog(project_id)
    os.makedirs(k, exist_ok=True)
    tmp = os.path.join(k, f".{namn}.tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, os.path.join(k, namn))
    return next(b for b in lista(project_id) if b["namn"] == namn)


def ta_bort(project_id: str, namn: str) -> bool:
    try:
        namn = rent_namn(namn)
    except ValueError:
        return False
    p = os.path.join(katalog(project_id), namn)
    if not os.path.isfile(p):
        return False
    os.remove(p)
    return True


def kopiera_in(project_id: str, kallkod_rot: str) -> int:
    """Lägg appens bilder i `public/bilder/` i källkoden inför bygget. Returnerar antal."""
    bilder = lista(project_id)
    mal = os.path.join(kallkod_rot, PUBLIK)
    if os.path.isdir(mal):
        shutil.rmtree(mal, ignore_errors=True)
    if not bilder:
        return 0
    os.makedirs(mal, exist_ok=True)
    for b in bilder:
        shutil.copyfile(os.path.join(katalog(project_id), b["namn"]), os.path.join(mal, b["namn"]))
    return len(bilder)
