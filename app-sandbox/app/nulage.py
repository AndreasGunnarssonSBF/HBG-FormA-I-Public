"""Appens NUVARANDE filer, som en assistent-tur modellen känner igen.

Varför den här finns (2026-09-25): webbläsaren skickar hela chatthistoriken vid varje
iteration, och varje tidigare svar innehåller HELA appen i artefaktform. Efter ett par
timmars arbete är samtalet hundratusentals tecken — medan appen själv är några tiotusen.
En användare fastnade på *"Ditt underlag är för långt (382 086 tecken)"* när hon bad om
en liten ändring. Hennes app var **18 578 tecken**. Det var samtalet som var stort, inte
appen.

Servern har källkoden på disk efter varje bygge. Alltså: när historiken inte ryms
skickar vi appens nuläge i stället för dess historia. En kopia av sanningen slår
tjugo kopior av vägen dit.

Formatet är samma `<boltArtifact>` som modellen själv producerar — samma grepp som
"Öppna & fortsätt redigera" i gränssnittet, som redan är bevisat i drift.
"""
from __future__ import annotations

import os

from ._common import _src_dir

# Kataloger som aldrig är appens källkod.
HOPPA_OVER = {"node_modules", "dist", "build", "out", ".git", ".vite"}
# Filer modellen inte har någon nytta av att läsa (och som är enorma).
HOPPA_FILER = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"}
# Binärt går inte att skicka som text.
BINART = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2",
          ".ttf", ".otf", ".mp3", ".mp4", ".pdf", ".zip")


def las_kallkod(project_id: str) -> list[tuple[str, str]]:
    """Appens källfiler som [(sökväg, innehåll)], minsta först. Tom lista om inget bygge."""
    rot = _src_dir(project_id)
    if not os.path.isdir(rot):
        return []
    ut: list[tuple[str, str]] = []
    for r, kataloger, namn in os.walk(rot):
        kataloger[:] = [k for k in kataloger if k not in HOPPA_OVER]
        for n in namn:
            if n in HOPPA_FILER or n.lower().endswith(BINART):
                continue
            p = os.path.join(r, n)
            rel = os.path.relpath(p, rot).replace(os.sep, "/")
            try:
                with open(p, encoding="utf-8") as f:
                    ut.append((rel, f.read()))
            except (OSError, UnicodeDecodeError):
                continue    # en oläsbar fil får inte fälla hela iterationen
    ut.sort(key=lambda t: len(t[1]))
    return ut


def artefakt(project_id: str, titel: str, tak: int,
             bara: set[str] | None = None) -> tuple[str, int, list[str]]:
    """Bygg en `<boltArtifact>` med så många av appens filer som ryms under `tak`.

    Returnerar (artefakt, antal_med, utelamnade). Minsta filerna först: det är bättre
    att modellen ser tio små filer och saknar en stor än tvärtom — och den stora är
    oftast den som just ändrats, så den nämns explicit i listan över utelämnade.
    `bara` begränsar till de filerna (Flytta in i steg).
    """
    filer = las_kallkod(project_id)
    if bara is not None:
        # Flytta in i steg: bara de filer steget gäller (filer som inte finns ignoreras).
        filer = [(rel, t) for rel, t in filer if rel in bara]
    if not filer:
        return "", 0, []
    huvud = f'<boltArtifact id="app" title="{titel or project_id}">'
    svans = "</boltArtifact>"
    anvant = len(huvud) + len(svans)
    block: list[str] = []
    utelamnade: list[str] = []
    for rel, innehall in filer:
        bit = (f'<boltAction type="file" filePath="{rel}">\n{innehall}\n</boltAction>')
        if anvant + len(bit) > tak:
            utelamnade.append(rel)
            continue
        block.append(bit)
        anvant += len(bit)
    if not block:
        return "", 0, [rel for rel, _ in filer]
    return huvud + "\n" + "\n".join(block) + "\n" + svans, len(block), utelamnade
