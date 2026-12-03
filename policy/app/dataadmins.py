"""DS-Admin (data steward) — får redigera klassningsreglerna (/classification).

Separat roll från vanliga admins, men vanliga admins är SUPERSET (får också).
Samma mönster som admins.py: frö-lista från `DS_ADMIN_EMAILS` (permanenta, kan ej
tas bort i UI) + redigerbar lista i projekt-volymen (`_dataadmins.json`).
Identitet kommer från Cloudflare Access / SSO (e-post)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from . import admins
from .config import settings


def _path() -> str:
    p = settings.dataadmins_path or os.path.join(settings.projects_dir, "_dataadmins.json")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


def _norm(email: str | None) -> str:
    return (email or "").strip().lower()


def _seed() -> set[str]:
    raw = settings.ds_admin_emails or ""
    return {_norm(e) for e in raw.split(",") if _norm(e)}


def _load() -> list[dict]:
    p = _path()
    if not os.path.exists(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def _save(items: list[dict]) -> None:
    p = _path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_data_admin(email: str | None) -> bool:
    """True om DS-Admin (frö eller tillagd) ELLER vanlig admin (superset)."""
    e = _norm(email)
    if not e:
        return False
    if e in _seed():
        return True
    if any(_norm(r.get("email")) == e for r in _load()):
        return True
    return admins.is_admin(e)


def list_data_admins() -> list[dict]:
    seed = _seed()
    out: dict[str, dict] = {}
    for e in sorted(seed):
        out[e] = {"email": e, "permanent": True, "added_at": None, "added_by": "konfiguration"}
    for r in _load():
        e = _norm(r.get("email"))
        if not e or e in out:
            continue
        out[e] = {"email": e, "permanent": False, "added_at": r.get("added_at"), "added_by": r.get("added_by")}
    return sorted(out.values(), key=lambda r: (not r["permanent"], r["email"]))


def add_data_admin(email: str, added_by: str | None = None) -> dict:
    e = _norm(email)
    if not e or "@" not in e:
        return {"ok": False, "reason": "Ogiltig e-postadress."}
    if e in _seed():
        return {"ok": False, "reason": "Adressen är redan permanent DS-Admin."}
    items = _load()
    if any(_norm(r.get("email")) == e for r in items):
        return {"ok": False, "reason": "Adressen är redan DS-Admin."}
    items.append({"email": e, "added_at": _now(), "added_by": _norm(added_by) or "okänd"})
    _save(items)
    return {"ok": True, "email": e}


def remove_data_admin(email: str) -> dict:
    e = _norm(email)
    if e in _seed():
        return {"ok": False, "reason": "Permanenta DS-Admins kan inte tas bort här."}
    items = _load()
    new = [r for r in items if _norm(r.get("email")) != e]
    if len(new) == len(items):
        return {"ok": False, "reason": "Adressen fanns inte i listan."}
    _save(new)
    return {"ok": True, "email": e}
