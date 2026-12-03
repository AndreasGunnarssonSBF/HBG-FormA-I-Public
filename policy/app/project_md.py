from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from .config import settings

# Obligatoriska rubriker i project.md (byggdagboken). "Datahantering" är medvetet
# obligatorisk — den kopplar bygget till dataklassningen.
REQUIRED_SECTIONS = ["Syfte", "Datahantering", "Beroenden", "Köra lokalt", "Ändringslogg"]

PROJECT_MD_TEMPLATE = """# {title}

## Syfte
<vad appen gör och för vem>

## Datahantering
<dataklass: öppen / intern / personuppgift / känslig>
<vilka datakällor används, var lagras data, förekommer personuppgifter?>

## Beroenden
<bibliotek, API:er, externa tjänster>

## Köra lokalt
<hur appen startas och testas>

## Ändringslogg
- {date}: skapad
"""


@dataclass
class ValidationResult:
    ok: bool
    missing_sections: list[str] = field(default_factory=list)
    empty_sections: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


# app-sandbox kör som appuser (uid 1000) men policy kör som root och DELAR samma
# 'projekt'-volym. I "Skapa"-flödet skapar policy app-katalogen FÖRST (project.md
# vid bygg-START), vilket gör den root-ägd → app-sandbox kan sedan inte skapa
# <id>/_build ("Kör på server" → PermissionError → 500). Vi chownar därför nyskapade
# kataloger till app-sandbox-uid:t så bygget alltid kan skriva. Best-effort: ett
# misslyckande (t.ex. om policy inte kör som root) sväljs tyst.
_APP_UID = int(os.getenv("APP_SANDBOX_UID", "1000"))


def _chown_appuser(path: str) -> None:
    """Ge app-sandbox skrivrätt i en katalog som policy skapat.

    Sedan F-SAK-12 (2026-11-21) kör policy INTE som root, utan som uid 10003 med
    app-sandboxens grupp (1000) som tilläggsgrupp. Då går chown till 1000 inte, men
    chgrp till en egen grupp gör det: katalogen får gruppen 1000, gruppskrivrätt och
    setgid (nya filer i den ärver gruppen). Som root (gamla driften, testerna) blir det
    som förut: chown till app-sandbox."""
    try:
        os.chown(path, _APP_UID, _APP_UID)
        return
    except PermissionError:
        pass
    except Exception:  # noqa: BLE001
        return
    try:
        os.chown(path, -1, _APP_UID)
        os.chmod(path, 0o2775)
    except Exception:  # noqa: BLE001 — best-effort, som förut
        pass


def _project_path(project_id: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", project_id)
    d = os.path.join(settings.projects_dir, safe)
    created = not os.path.isdir(d)
    os.makedirs(d, exist_ok=True)
    if created:
        _chown_appuser(d)
    return os.path.join(d, "project.md")


def write_project_md(project_id: str, content: str) -> str:
    path = _project_path(project_id)
    ny = not os.path.exists(path)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    if ny:
        # Delad fil: både policy och app-sandbox skriver project.md (F-SAK-12).
        try:
            os.chmod(path, 0o664)
        except Exception:  # noqa: BLE001
            pass
    return path


def read_project_md(project_id: str) -> str | None:
    path = _project_path(project_id)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


# --- Översikt (auto från bygget): bolts Summary el. server-genererad ----------
OVERVIEW_HEADER = "## Översikt (auto från FormA(I)-bygget)"
_OVERVIEW_RE = re.compile(r"(?ms)^##\s+Översikt\b.*?(?=^##\s+|\Z)")


def _sanitize_summary(summary: str, max_chars: int = 12000) -> str:
    """Gör en inkommande summary trygg att lägga i project.md:
    - strippa ev. egen '## Datahantering'/'Dataklass:' (klassningen äger den raden),
    - demotera summaryns '#'/'##'-rubriker till '###' så de inte tolkas som
      top-sektioner (skulle annars förvirra validering/klassnings-parsningen),
    - trimma + längdbegränsa."""
    s = (summary or "").strip()
    if not s:
        return ""
    s = re.sub(r"(?im)^[ \t>*_-]*##\s+Datahantering.*$", "", s)
    s = re.sub(r"(?im)^[ \t>*_-]*<?\s*dataklass\s*[:：].*$", "", s)
    s = re.sub(r"(?m)^(#{1,2})\s+", "### ", s)   # # / ## -> ### (nestas under Översikt)
    s = s.strip()
    if len(s) > max_chars:
        s = s[:max_chars].rstrip() + "\n\n…(förkortad)"
    return s


def upsert_overview(project_id: str, summary: str) -> str | None:
    """Lägg/ersätt sektionen '## Översikt' i project.md UTAN att röra andra sektioner
    (särskilt Datahantering/Dataklass). Returnerar sökväg, eller None om project.md
    saknas eller summary blir tom efter sanering."""
    content = read_project_md(project_id)
    if content is None:
        return None
    clean = _sanitize_summary(summary)
    if not clean:
        return None
    block = OVERVIEW_HEADER + "\n\n" + clean + "\n"
    if _OVERVIEW_RE.search(content):
        new_content = _OVERVIEW_RE.sub(block + "\n", content, count=1)
    else:
        m = re.search(r"(?m)^##\s+Ändringslogg\b", content)
        if m:
            new_content = content[: m.start()] + block + "\n" + content[m.start():]
        else:
            new_content = content.rstrip() + "\n\n" + block
    write_project_md(project_id, new_content)
    return _project_path(project_id)


def project_md_path(project_id: str) -> str:
    """Publik åtkomst till project.md-sökvägen (utan att skapa innehåll)."""
    return _project_path(project_id)


def has_project_md(project_id: str) -> bool:
    return os.path.exists(_project_path(project_id))


def ensure_project_md(project_id: str, title: str | None = None) -> str:
    """Skapa en project.md från mallen om den saknas (t.ex. vid första
    publicering/översikt). Returnerar sökvägen. Skriver INTE över en befintlig fil."""
    path = _project_path(project_id)
    if os.path.exists(path):
        return path
    from datetime import date  # lokal import — håller modultoppen ren

    content = PROJECT_MD_TEMPLATE.format(
        title=(title or project_id).strip() or project_id,
        date=date.today().isoformat(),
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


def _sections(content: str) -> dict[str, str]:
    """Dela upp innehållet på '## Rubrik' och returnera {rubrik: brödtext}."""
    out: dict[str, str] = {}
    current: str | None = None
    buf: list[str] = []
    for line in content.splitlines():
        m = re.match(r"^##\s+(.*)$", line.strip())
        if m:
            if current is not None:
                out[current] = "\n".join(buf).strip()
            current = m.group(1).strip()
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        out[current] = "\n".join(buf).strip()
    return out


def validate_structure(content: str) -> ValidationResult:
    """Kontrollera att alla obligatoriska rubriker finns och är ifyllda
    (inte kvarlämnade <platshållare>)."""
    secs = {k.lower(): v for k, v in _sections(content).items()}
    missing, empty = [], []
    for req in REQUIRED_SECTIONS:
        body = secs.get(req.lower())
        if body is None:
            missing.append(req)
        elif not body or body.lstrip().startswith("<"):
            empty.append(req)
    issues = []
    if missing:
        issues.append(f"Saknar rubriker: {', '.join(missing)}")
    if empty:
        issues.append(f"Ej ifyllda (platshållare kvar): {', '.join(empty)}")
    return ValidationResult(
        ok=(not missing and not empty),
        missing_sections=missing,
        empty_sections=empty,
        issues=issues,
    )
