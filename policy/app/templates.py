from __future__ import annotations

import os
from dataclasses import dataclass

import yaml

from . import classification, project_md
from .config import settings


@dataclass
class Template:
    id: str
    namn: str
    beskrivning: str
    dataklass: str
    startprompt: str
    project_md_path: str
    kategori: str = ""
    ikon: str = ""
    nar: str = ""  # "Välj den här när…" — vägledning i klarspråk (valfri)
    scaffold_path: str = ""  # A4: relativ mapp med körbart kod-skelett (valfritt)
    # Skelettet ÄR den färdiga appen: byggläget bygger det direkt utan modell, så länge
    # startprompten är orörd. Ger samma app varje gång (demomallen Utedagen, 2026-11-22).
    exakt: bool = False


def _mallar_dir() -> str:
    return os.path.join(settings.config_dir, "mallar")


def _index_path() -> str:
    return os.path.join(_mallar_dir(), "index.yaml")


def list_templates() -> list[Template]:
    """Läs mallarnas manifest. Tom lista om mappen/filen saknas."""
    path = _index_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception:  # noqa: BLE001
        return []
    out: list[Template] = []
    for m in data.get("mallar", []):
        out.append(
            Template(
                id=str(m.get("id", "")),
                namn=str(m.get("namn", "")),
                beskrivning=str(m.get("beskrivning", "")).strip(),
                dataklass=str(m.get("dataklass", "")),
                startprompt=str(m.get("startprompt", "")).strip(),
                project_md_path=str(m.get("project_md", "")),
                kategori=str(m.get("kategori", "")),
                ikon=str(m.get("ikon", "")),
                nar=str(m.get("nar", "")).strip(),
                scaffold_path=str(m.get("scaffold", "")),
                exakt=bool(m.get("exakt", False)) and bool(m.get("scaffold")),
            )
        )
    return out


def get_template(template_id: str) -> Template | None:
    for t in list_templates():
        if t.id == template_id:
            return t
    return None


def read_template_project_md(template_id: str) -> str | None:
    t = get_template(template_id)
    if t is None or not t.project_md_path:
        return None
    path = os.path.join(_mallar_dir(), t.project_md_path)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def read_template_scaffold(template_id: str) -> list[dict] | None:
    """A4: läs mallens kod-skelett (om `scaffold`-fält finns) som en lista
    {path, content} med sökvägar relativa skelettroten (t.ex. 'src/App.jsx').
    Returnerar None om mallen saknar skelett, [] om mappen är tom/saknas."""
    t = get_template(template_id)
    if t is None or not t.scaffold_path:
        return None
    root = os.path.normpath(os.path.join(_mallar_dir(), t.scaffold_path))
    base = os.path.normpath(_mallar_dir())
    # Säkerhet: håll oss inom mallar-katalogen.
    if not root.startswith(base + os.sep) or not os.path.isdir(root):
        return []
    files: list[dict] = []
    for dirpath, _dirs, names in os.walk(root):
        for name in sorted(names):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                with open(full, encoding="utf-8") as f:
                    files.append({"path": rel, "content": f.read()})
            except Exception:  # noqa: BLE001 — hoppa över binärt/oläsbart
                continue
    return sorted(files, key=lambda x: x["path"])


def instantiate(project_id: str, template_id: str) -> dict:
    """Skapa ett projekt från en mall: skriver mallens project.md till projektet
    och returnerar tillåtna modeller utifrån mallens dataklass."""
    content = read_template_project_md(template_id)
    if content is None:
        return {"ok": False, "error": f"Okänd mall: {template_id!r}"}
    # Skriv aldrig över en befintlig project.md (kodgenomgången 2026-11-21, F-SAK-10):
    # den bär appens dataklass. Gäller både HTTP-routen och MCP-verktyget.
    if project_md.has_project_md(project_id):
        return {"ok": False, "error": "Projektet har redan en project.md – mallen skriver inte över den."}
    path = project_md.write_project_md(project_id, content)
    klass = classification.extract_classification(content)
    d = classification.decide_model(klass)
    return {
        "ok": True,
        "project_id": project_id,
        "template_id": template_id,
        "path": path,
        "klass": d.klass.value if d.klass else None,
        "allowed_models": d.allowed_models,
        "default_model": d.default_model,
    }
