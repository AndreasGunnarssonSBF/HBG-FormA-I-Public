"""Ansökningar om API-nyckel — kön som admin granskar (S2).

Steg 1–2 i PLAN §5: utvecklaren ansöker, admin godkänner eller ratar. Utfärdandet (steg 3)
ligger i `routers/api_keys.py`, eftersom det kräver ett nätverksanrop till gatewayen.

Fil-backad JSON, som `reviews.py` — och av samma skäl: en ansökan skrivs en gång, läses av
en människa, och volymen är tiotal per år. (Nyckelstatus, som läses på varje API-anrop,
ligger i SQLite — se `api_keys.py`.)

## Varför ansökan inte får bestämma sin egen klass

Fälten som utvecklaren fyller i är **önskemål**: `scopes_onskade`, `klass_uppgiven`,
`giltighet_dagar_onskad`. Vad som faktiskt beviljas står i beslutet, och det är admins
värden som går till `issue_key()`. Skulle någon skicka en manipulerad ansökan är det
fortfarande admin som sätter klass, scopes och tak. Ansökan är underlag, inte fullmakt.

## Statusar

`pending` → `approved` | `rejected` | `needs_info`. `needs_info` går tillbaka till
`pending` när utvecklaren kompletterar (`supplement`), så inget hamnar i limbo: allt som
kräver en admin-blick har status `pending`.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone

from . import api_docs, api_keys
from .config import settings

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_NEEDS_INFO = "needs_info"
VALID_STATUSES = (STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED, STATUS_NEEDS_INFO)


class ApplicationError(ValueError):
    """Ofullständig eller ogiltig ansökan/beslut."""


def _store_path() -> str:
    path = settings.api_applications_path or os.path.join(
        settings.projects_dir, "_api_ansokningar.json"
    )
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return path


def _load() -> list[dict]:
    path = _store_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001 — korrupt/halv fil ska inte krascha tjänsten
        return []


def _save(items: list[dict]) -> None:
    path = _store_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)          # atomiskt byte


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text(value: str | None, falt: str, *, min_langd: int = 0, max_langd: int = 4000) -> str:
    v = (value or "").strip()
    if len(v) < min_langd:
        raise ApplicationError(f"{falt} måste fyllas i (minst {min_langd} tecken).")
    return v[:max_langd]


def validate_scopes_for_grant(scopes: list[str]) -> list[str]:
    """Scopes som FÅR beviljas. Kastar på okänd — och på sådan som inte är byggd ännu.

    Se `api_docs` om `status: "kommer"`: en beviljad behörighet som inte fungerar kostar
    en utvecklare timmar och ger admin en falsk bild av vad som släppts igenom.
    """
    rensade = api_keys.normalize_scopes(scopes)      # okänd scope -> ApiKeyError
    ej_klara = [s for s in rensade if s not in api_docs.grantable_scopes()]
    if ej_klara:
        kommentarer = "; ".join(
            f"{s}: {api_docs.scope_info(s).get('kommer_kommentar', 'ej aktiverad')}"
            for s in ej_klara
        )
        raise ApplicationError(
            "Dessa behörigheter kan inte beviljas ännu — " + kommentarer
        )
    return rensade


def create_application(
    *,
    applicant_email: str,
    consumer: str,
    syfte: str,
    scopes_onskade: list[str],
    klass_uppgiven: str,
    owner_email: str = "",
    volym: str = "",
    app_beskrivning: str = "",
    project_id: str = "",
    giltighet_dagar_onskad: int | None = None,
) -> dict:
    """Ta emot en ansökan. Sätter status `pending` — inget beviljas här.

    Okända scope-namn avvisas redan här (snabb återkoppling till utvecklaren), men
    `status: "kommer"` tillåts i en ANSÖKAN: det är rimligt att anmäla intresse för en
    yta som byggs. Grinden mot att bevilja den sitter i beslutet.
    """
    applicant = _text(applicant_email, "Din e-post", min_langd=5).lower()
    if "@" not in applicant:
        raise ApplicationError("Din e-post måste vara en riktig adress.")
    rec = {
        "id": uuid.uuid4().hex[:12],
        "status": STATUS_PENDING,
        "created_at": _now(),
        "applicant_email": applicant,
        "consumer": _text(consumer, "Namn på appen/systemet", min_langd=2, max_langd=120),
        "syfte": _text(syfte, "Syfte", min_langd=20),
        "app_beskrivning": _text(app_beskrivning, "Beskrivning"),
        "project_id": _text(project_id, "Projekt-id", max_langd=120),
        "scopes_onskade": api_keys.normalize_scopes(scopes_onskade),
        "klass_uppgiven": api_keys.normalize_klass(klass_uppgiven),
        "owner_email": (owner_email or applicant).strip().lower(),
        "volym": _text(volym, "Volym", max_langd=300),
        "giltighet_dagar_onskad": int(giltighet_dagar_onskad or 0) or None,
        # Ifylls vid beslut:
        "decided_at": None,
        "decided_by": None,
        "comment": None,
        "key_id": None,
        "beviljade_scopes": None,
        "beviljad_klass": None,
        "historik": [{"nar": _now(), "vad": "ansökan inkom", "av": applicant}],
    }
    items = _load()
    items.append(rec)
    _save(items)
    return rec


def list_applications(status: str | None = None, applicant_email: str | None = None) -> list[dict]:
    """Ansökningar, nyast först. Filtrera på status och/eller sökande."""
    items = _load()
    if status:
        items = [a for a in items if a.get("status") == status]
    if applicant_email:
        e = applicant_email.strip().lower()
        items = [a for a in items if a.get("applicant_email") == e]
    return sorted(items, key=lambda a: a.get("created_at", ""), reverse=True)


def get_application(app_id: str) -> dict | None:
    return next((a for a in _load() if a.get("id") == app_id), None)


def counts() -> dict:
    items = _load()
    out = {s: sum(1 for a in items if a.get("status") == s) for s in VALID_STATUSES}
    out["total"] = len(items)
    return out


def _update(app_id: str, andringar: dict, handelse: str, av: str) -> dict | None:
    """Skriv om en ansökan och lägg till en historikrad. None om id är okänt."""
    items = _load()
    for a in items:
        if a.get("id") == app_id:
            a.update(andringar)
            a.setdefault("historik", []).append(
                {"nar": _now(), "vad": handelse, "av": (av or "okänd").lower()}
            )
            _save(items)
            return a
    return None


def mark_approved(app_id: str, *, by: str, key_id: str, scopes: list[str], klass: str,
                  comment: str = "") -> dict | None:
    """Markera en ansökan som godkänd. Anropas EFTER att nyckeln faktiskt utfärdats.

    Ordningen är viktig: en ansökan får aldrig stå som godkänd utan en nyckel bakom.
    Misslyckas utfärdandet förblir den `pending` och admin kan försöka igen.
    """
    return _update(
        app_id,
        {"status": STATUS_APPROVED, "decided_at": _now(), "decided_by": (by or "").lower(),
         "comment": comment or "", "key_id": key_id, "beviljade_scopes": list(scopes),
         "beviljad_klass": klass},
        f"godkänd, nyckel {key_id} utfärdad", by,
    )


def reject(app_id: str, *, by: str, comment: str) -> dict | None:
    """Rata en ansökan. Kommentar är obligatorisk — den som får nej ska veta varför."""
    if not (comment or "").strip():
        raise ApplicationError("En motivering krävs när en ansökan ratas.")
    return _update(
        app_id,
        {"status": STATUS_REJECTED, "decided_at": _now(), "decided_by": (by or "").lower(),
         "comment": comment.strip()},
        "ratad", by,
    )


def request_info(app_id: str, *, by: str, comment: str) -> dict | None:
    """Begär komplettering. Frågan är obligatorisk."""
    if not (comment or "").strip():
        raise ApplicationError("Skriv vad som ska kompletteras.")
    return _update(
        app_id,
        {"status": STATUS_NEEDS_INFO, "comment": comment.strip(),
         "decided_by": (by or "").lower()},
        "komplettering begärd", by,
    )


def supplement(app_id: str, *, by: str, text: str) -> dict | None:
    """Utvecklarens komplettering: läggs till i beskrivningen och kön öppnas igen."""
    if not (text or "").strip():
        raise ApplicationError("Skriv din komplettering.")
    a = get_application(app_id)
    if a is None:
        return None
    ny_beskrivning = (a.get("app_beskrivning") or "").strip()
    ny_beskrivning = (ny_beskrivning + "\n\nKomplettering: " + text.strip()).strip()
    return _update(
        app_id,
        {"status": STATUS_PENDING, "app_beskrivning": ny_beskrivning[:4000]},
        "kompletterad av sökanden", by,
    )
