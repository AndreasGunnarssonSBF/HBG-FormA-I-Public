"""Nyckellager för det publika API:et (`formaapi.formai.example`) — S1 i PLAN_Publikt_API_FormAI.md.

Detta är *utgivnings- och uppslagslagret*. Det innehåller medvetet INGA endpoints:
ansökan och admin-godkännande byggs i S2 (`/api/ansok`, `/admin/api-nycklar`) och
anropar `issue_key()` härifrån. Att skilja lagret från gränssnittet är hela
säkerhetspoängen — det finns exakt EN funktion som föder en nyckel, och den kan bara
nås från ett admin-godkännande.

## Vad en nyckel bär

En nyckel är inte bara "får ringa": den bär **vem** (konsument + ägare), **vad**
(scopes), **hur känsligt** (klass → tillåtna modeller via `classification.decide_model`)
och **hur mycket** (rate limit + månadsbudget). Se PLAN §4c: klassen sätts av admin vid
godkännandet, aldrig av den som ansöker, och den styr modellvalet — därför kan en nyckel
för öppen data aldrig råka nå en molnmodell som klassen inte tillåter.

## Hemligheten lagras aldrig i klartext

Vi sparar `sha256(nyckel)` + ett synligt prefix. Klartexten returneras EN gång, av
`issue_key()`, och finns därefter ingenstans i systemet — tappad nyckel betyder ny
nyckel, aldrig "skicka den igen".

*Varför sha256 och inte bcrypt/argon2:* nyckeln är 256 bitar från `secrets`, inte ett
människovalt lösenord. Det finns ingen ordlista att gissa ur, så en långsam hash skulle
bara kosta oss CPU på varje API-anrop. (Ett användarlösenord hade krävt argon2 — den
regeln gäller alltså inte här.)

Prefixet (`formai_live_` + 8 tecken) är avsiktligt läsbart: det får synas i loggar och
admin-listor, det gör en nyckel identifierbar utan att avslöjas, och det gör att läckta
nycklar kan skannas fram i genererad kod och commits (PLAN §8).

## Varför SQLite och inte JSON — och varför inte postgres (avsteg från PLAN §9.6)

Ansökningar kan ligga i JSON som `reviews.py` (läses av en människa, sällan). Nyckel-
status läses på VARJE API-anrop, och `last_used_at` skrivs lika ofta — en läs-hela-filen-
skriv-hela-filen-modell blir både långsam och tävlingsbenägen.

Planen sa postgres. Vi väljer SQLite (stdlib `sqlite3`, WAL, index på hashen) för att
policy-tjänsten i dag inte har någon databasdrivare eller migrationskedja alls
(`DATABASE_URL` skickas in i compose men används inte av någon kodväg), och för att
tjänsten ska kunna starta även när postgres är nere. Uppgraderingsvägen är dokumenterad
i DOC_API_nyckellager_S1.md §7 — schemat nedan är skrivet så att det kan flyttas rakt
över, och all SQL ligger i denna fil.

Filen ligger i projekt-volymen (samma volym som `_reviews.json`), så den följer
befintliga backuper.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterator

from . import classification
from .config import settings

# ---------------------------------------------------------------------------
# Nyckelformat
# ---------------------------------------------------------------------------

# `live` lämnar plats för en framtida `formai_test_`-miljö utan att formatet ändras.
KEY_PREFIX = "formai_live_"
# Så många tecken av hemligheten som får visas/loggas. 8 tecken ur ett urlsafe-alfabet
# (~48 bitar) räcker för att peka ut EN nyckel bland våra hundratal, men är oanvändbart
# för den som vill gissa resten (256 bitar totalt).
PREFIX_VISIBLE_CHARS = 8

# ---------------------------------------------------------------------------
# Scopes — den publika ytan i v1 (PLAN §6)
# ---------------------------------------------------------------------------

#: scope -> (kort beskrivning för admin-gränssnitt och utvecklarportal)
VALID_SCOPES: dict[str, str] = {
    "ai:chat": "Chatt/completions mot organisationens modeller (SSE-stream)",
    "ai:embed": "Embeddings för egen sökning/RAG",
    "ai:image": "Bildgenerering (dyr per anrop — låg kvot)",
    "text:transcribe": "Tal till text (KB-Whisper, lokalt)",
    "portfolio:read": "Läsa AI-register, behovsregister och applista",
    "portfolio:write": "Skriva behov och köra matchning",
    "classify": "Fråga vilken dataklass en text tillhör",
    "mcp": "MCP-verktygen för egna AI-agenter",
}

# Status en nyckel kan ha. `rotating` = ersatt men giltig under övergångsfönstret.
STATUS_ACTIVE = "active"
STATUS_ROTATING = "rotating"
STATUS_REVOKED = "revoked"
STATUS_EXPIRED = "expired"
#: De statusar som får släppas igenom av `verify()` (om giltighetstiden håller).
USABLE_STATUSES = (STATUS_ACTIVE, STATUS_ROTATING)


class ApiKeyError(ValueError):
    """Ogiltig utgivning — fel scope, fel klass, okänd nyckel att rotera osv."""


# ---------------------------------------------------------------------------
# Lagring
# ---------------------------------------------------------------------------

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS api_keys (
        id                  TEXT PRIMARY KEY,
        prefix              TEXT NOT NULL,
        key_hash            TEXT NOT NULL UNIQUE,
        consumer            TEXT NOT NULL,
        owner_email         TEXT NOT NULL,
        klass               TEXT NOT NULL,
        scopes              TEXT NOT NULL,          -- JSON-lista
        rate_limit_per_min  INTEGER NOT NULL,
        monthly_budget_usd  REAL NOT NULL,
        litellm_key_alias   TEXT,                   -- kopplingen till virtuella nyckeln (S2)
        litellm_key_secret  TEXT,                   -- den virtuella nyckeln (se gateway_key_for)
        application_id      TEXT,                   -- ansökan som godkändes
        status              TEXT NOT NULL,
        notes               TEXT NOT NULL DEFAULT '',
        created_at          TEXT NOT NULL,
        created_by          TEXT NOT NULL,          -- admin som godkände
        expires_at          TEXT NOT NULL,
        last_used_at        TEXT,
        revoked_at          TEXT,
        revoked_by          TEXT,
        revoke_reason       TEXT,
        rotated_from        TEXT,                   -- föregående nyckel-id
        rotated_to          TEXT                    -- efterföljande nyckel-id
    )
    """,
    # Uppslaget på varje API-anrop går på hashen — det ska vara ett indexslag.
    "CREATE INDEX IF NOT EXISTS ix_api_keys_hash ON api_keys (key_hash)",
    "CREATE INDEX IF NOT EXISTS ix_api_keys_status ON api_keys (status)",
    "CREATE INDEX IF NOT EXISTS ix_api_keys_owner ON api_keys (owner_email)",
)


def db_path() -> str:
    """Sökväg till nyckeldatabasen. Tom inställning = <projects_dir>/_api_keys.db."""
    path = settings.api_keys_db_path or os.path.join(settings.projects_dir, "_api_keys.db")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Kortlivad anslutning per anrop.

    Medvetet INTE en delad, långlivad connection: FastAPI kör sync-beroenden i en
    trådpool, och en sqlite3-connection får inte delas mellan trådar. En connect per
    anrop är billigt (lokal fil) och tar bort hela klassen av trådbuggar.

    WAL: läsare blockerar inte skrivaren (`last_used_at` skrivs på varje anrop).
    busy_timeout: hellre vänta 5 s än kasta 'database is locked' mot en konsument.

    Delas av `api_audit.py` — samma fil, ett schema per modul.
    """
    conn = sqlite3.connect(db_path(), timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
        conn.commit()
    finally:
        conn.close()


#: Kolumner som lagts till efter att schemat först skrevs. `init_db()` fyller på dem i en
#: befintlig fil — vi har ingen migrationskedja, och en ALTER TABLE per ny kolumn är
#: tillräckligt så länge tabellen bara växer. Radera aldrig en rad härifrån: då slutar
#: äldre databaser att uppgraderas.
_ADDED_COLUMNS = (
    ("litellm_key_secret", "TEXT"),
)


def init_db() -> None:
    """Skapa schemat om det saknas, och fyll på kolumner som tillkommit. Idempotent."""
    with connect() as conn:
        for stmt in _SCHEMA:
            conn.execute(stmt)
        befintliga = {r["name"] for r in conn.execute("PRAGMA table_info(api_keys)")}
        for namn, typ in _ADDED_COLUMNS:
            if namn not in befintliga:
                conn.execute(f"ALTER TABLE api_keys ADD COLUMN {namn} {typ}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse(ts: str | None) -> datetime | None:
    """ISO-sträng -> tz-medveten datetime. Tolererar skräp (returnerar None).

    Naiva tidsstämplar antas vara UTC: allt vi själva skriver är UTC, och ett naivt
    värde från en handredigerad rad ska inte kunna krascha en jämförelse.
    """
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def hash_key(raw_key: str) -> str:
    """sha256-hex av nyckeln — det enda vi lagrar. Se modulens docstring om valet."""
    return hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()


#: Kolumner som ALDRIG följer med ut ur modulen.
#: `key_hash` — posten går vidare till admin-vyer, JSON-svar och audit-loggen, och en hash
#: i en logg är en offline-gissningsyta vi inte behöver ge bort.
#: `litellm_key_secret` — en levande gateway-nyckel. Den hämtas bara av `gateway_key_for()`
#: när ett `/v1/ai/*`-anrop ska proxas, aldrig via en vanlig post.
_HIDDEN_COLUMNS = frozenset({"key_hash", "litellm_key_secret"})


def _row_to_dict(row: sqlite3.Row) -> dict:
    """DB-rad -> dict. `scopes` blir en lista; hemligheterna i `_HIDDEN_COLUMNS` stannar."""
    rec = {k: row[k] for k in row.keys() if k not in _HIDDEN_COLUMNS}
    try:
        rec["scopes"] = json.loads(row["scopes"])
    except (TypeError, ValueError):
        rec["scopes"] = []
    return rec


# ---------------------------------------------------------------------------
# Validering av ett utgivningsbeslut
# ---------------------------------------------------------------------------

def normalize_scopes(scopes: list[str] | tuple[str, ...] | None) -> list[str]:
    """Rensa och validera en scope-lista. Okänd scope = fel, inte tyst bortfall.

    Fail-closed med flit: ett stavfel i admin-gränssnittet ska stoppa utgivningen, inte
    ge en nyckel som *ser* rätt ut men saknar behörigheten.
    """
    cleaned: list[str] = []
    for s in scopes or []:
        s = (s or "").strip().lower()
        if not s:
            continue
        if s not in VALID_SCOPES:
            raise ApiKeyError(
                f"Okänd scope: {s!r}. Tillåtna: {', '.join(sorted(VALID_SCOPES))}"
            )
        if s not in cleaned:
            cleaned.append(s)
    if not cleaned:
        raise ApiKeyError("Minst en scope måste anges.")
    return cleaned


def normalize_klass(klass: str | classification.DataClass | None) -> str:
    """Dataklass -> kanoniskt värde ur `classification.DataClass`.

    Ingen default: en nyckel utan uttalad klass är precis det misstag klassnings-
    arkitekturen finns för att förhindra, så vi kastar hellre fel.
    """
    dc = classification._coerce_class(klass)
    if dc is None:
        raise ApiKeyError(
            "Ogiltig dataklass. Välj en av: "
            + ", ".join(c.value for c in classification.DataClass)
        )
    return dc.value


def allowed_models(klass: str) -> list[str]:
    """Modeller nyckelns klass tillåter — samma källa som resten av plattformen.

    Läser klassningspolicyn (inkl. DS-admins override), så en ändring där gäller
    omedelbart för API-nycklar också. Ingen egen kopia av modellistan.
    """
    return list(classification.decide_model(klass).allowed_models)


# ---------------------------------------------------------------------------
# Utgivning — enda vägen till en ny nyckel
# ---------------------------------------------------------------------------

@dataclass
class IssuedKey:
    """Resultatet av en utgivning. `raw_key` finns bara här, en gång, i minnet."""
    raw_key: str
    record: dict


def issue_key(
    *,
    consumer: str,
    owner_email: str,
    klass: str | classification.DataClass,
    scopes: list[str],
    created_by: str,
    rate_limit_per_min: int | None = None,
    monthly_budget_usd: float | None = None,
    valid_days: int | None = None,
    application_id: str | None = None,
    litellm_key_alias: str | None = None,
    litellm_key_secret: str | None = None,
    notes: str = "",
    rotated_from: str | None = None,
) -> IssuedKey:
    """Ge ut en nyckel. **Anropas bara från ett admin-godkännande** (S2).

    Alla argument är keyword-only med flit: en utgivning ska aldrig kunna bli fel för
    att två strängar bytt plats i ett anrop.

    `created_by` är admin-e-posten ur `Cf-Access-Authenticated-User-Email` — spårbarheten
    för vem som godkände. Tomt värde tillåts inte.

    Returnerar `IssuedKey` där `raw_key` är klartexten. Den ska visas en gång och sedan
    släppas — logga den aldrig, spara den aldrig.
    """
    consumer = (consumer or "").strip()
    owner_email = (owner_email or "").strip().lower()
    created_by = (created_by or "").strip().lower()
    if not consumer:
        raise ApiKeyError("Konsumentnamn måste anges.")
    if "@" not in owner_email:
        raise ApiKeyError("Ägarens e-post måste anges (förvaltare med namn — PLAN §8).")
    if not created_by:
        raise ApiKeyError("created_by (godkännande admin) måste anges.")

    klass_v = normalize_klass(klass)
    scope_list = normalize_scopes(scopes)

    rpm = settings.api_default_rate_limit_per_min if rate_limit_per_min is None else int(rate_limit_per_min)
    budget = settings.api_default_monthly_budget_usd if monthly_budget_usd is None else float(monthly_budget_usd)
    days = settings.api_key_default_valid_days if valid_days is None else int(valid_days)
    if rpm <= 0:
        raise ApiKeyError("rate_limit_per_min måste vara > 0 (obegränsad nyckel ges inte ut).")
    if budget <= 0:
        raise ApiKeyError("monthly_budget_usd måste vara > 0 (nyckel utan tak ges inte ut).")
    if days <= 0 or days > 366:
        raise ApiKeyError("valid_days måste vara 1–366 (utgångsdatum är obligatoriskt — PLAN §5).")

    raw_key = KEY_PREFIX + secrets.token_urlsafe(32)
    now = _now()
    rec = {
        "id": uuid.uuid4().hex[:12],
        "prefix": raw_key[: len(KEY_PREFIX) + PREFIX_VISIBLE_CHARS],
        "key_hash": hash_key(raw_key),
        "consumer": consumer,
        "owner_email": owner_email,
        "klass": klass_v,
        "scopes": json.dumps(scope_list, ensure_ascii=False),
        "rate_limit_per_min": rpm,
        "monthly_budget_usd": budget,
        "litellm_key_alias": litellm_key_alias,
        "litellm_key_secret": litellm_key_secret,
        "application_id": application_id,
        "status": STATUS_ACTIVE,
        "notes": notes or "",
        "created_at": now,
        "created_by": created_by,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds"),
        "last_used_at": None,
        "revoked_at": None,
        "revoked_by": None,
        "revoke_reason": None,
        "rotated_from": rotated_from,
        "rotated_to": None,
    }
    init_db()
    with connect() as conn:
        cols = ", ".join(rec)
        marks = ", ".join(":" + c for c in rec)
        conn.execute(f"INSERT INTO api_keys ({cols}) VALUES ({marks})", rec)
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (rec["id"],)).fetchone()
    return IssuedKey(raw_key=raw_key, record=_row_to_dict(row))


# ---------------------------------------------------------------------------
# Uppslag — körs på varje API-anrop
# ---------------------------------------------------------------------------

@dataclass
class VerifyResult:
    """Utfallet av ett nyckeluppslag. `ok=False` bär ett maskinläsbart `reason`."""
    ok: bool
    record: dict | None = None
    reason: str | None = None      # malformed | unknown | revoked | expired
    prefix: str | None = None      # för audit-loggen även när nyckeln är okänd


def verify(raw_key: str | None, *, touch: bool = True, now: datetime | None = None) -> VerifyResult:
    """Slå upp en nyckel och avgör om den får användas.

    Ordningen är vald för att felmeddelandet aldrig ska avslöja mer än nödvändigt:
    formatfel -> okänd -> spärrad -> utgången. En angripare som gissar får `unknown`
    och vet inget om huruvida prefixet fanns.

    `touch=True` skriver `last_used_at` (en UPDATE per anrop — billigt i WAL, och det är
    detta som gör auto-spärr av oanvända nycklar och "senast använd" i admin möjligt).
    Sätt `touch=False` när uppslaget bara är en kontroll (t.ex. admin-vyer och tester).

    Utgången eller spärrad nyckel får INTE `last_used_at` uppdaterad — försöket
    hamnar i audit-loggen i stället (api_audit.py), där det hör hemma.
    """
    key = (raw_key or "").strip()
    if not key.startswith(KEY_PREFIX) or len(key) <= len(KEY_PREFIX) + PREFIX_VISIBLE_CHARS:
        return VerifyResult(ok=False, reason="malformed")

    visible = key[: len(KEY_PREFIX) + PREFIX_VISIBLE_CHARS]
    init_db()
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM api_keys WHERE key_hash = ?", (hash_key(key),)
        ).fetchone()
        if row is None:
            return VerifyResult(ok=False, reason="unknown", prefix=visible)

        rec = _row_to_dict(row)
        if rec["status"] not in USABLE_STATUSES:
            # Redan markerad expired räknas som utgången, inte spärrad — tydligare
            # felmeddelande för konsumenten som glömt förnya.
            reason = "expired" if rec["status"] == STATUS_EXPIRED else "revoked"
            return VerifyResult(ok=False, record=rec, reason=reason, prefix=rec["prefix"])

        ref = now or datetime.now(timezone.utc)
        exp = _parse(rec["expires_at"])
        if exp is not None and exp <= ref:
            # Lat utgång: statusen skrivs om vid första anropet efter utgångsdatumet,
            # så en nyckel dör på tiden även om svep-jobbet (sweep) inte hunnit köra.
            conn.execute(
                "UPDATE api_keys SET status = ? WHERE id = ? AND status IN (?, ?)",
                (STATUS_EXPIRED, rec["id"], STATUS_ACTIVE, STATUS_ROTATING),
            )
            rec["status"] = STATUS_EXPIRED
            return VerifyResult(ok=False, record=rec, reason="expired", prefix=rec["prefix"])

        if touch:
            stamp = ref.isoformat(timespec="seconds")
            conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (stamp, rec["id"]))
            rec["last_used_at"] = stamp

    return VerifyResult(ok=True, record=rec, prefix=rec["prefix"])


def gateway_key_for(key_id: str) -> str | None:
    """Konsumentens virtuella LiteLLM-nyckel — enda vägen till `litellm_key_secret`.

    Anropas serverside av `/v1/ai/*`-proxyn när ett anrop ska vidare till gatewayen.
    Värdet får ALDRIG hamna i ett HTTP-svar, en logg eller ett felmeddelande.

    *Att den ligger i klartext i vår SQLite-fil är ett medvetet val:* det är en
    capability-token som redan är begränsad till konsumentens modeller och budget, filen
    ligger i projekt-volymen på en server utan öppna portar inåt, och alternativet
    (en delad nyckel för alla konsumenter) hade tagit bort hela budgettaket per konsument.
    Se DOC_API_S2_godkannande.md §7.
    """
    init_db()
    with connect() as conn:
        row = conn.execute(
            "SELECT litellm_key_secret FROM api_keys WHERE id = ?", (key_id,)
        ).fetchone()
    return (row["litellm_key_secret"] or None) if row else None


def set_gateway_key(key_id: str, *, alias: str | None, secret: str | None) -> None:
    """Koppla (eller koppla loss) den virtuella gateway-nyckeln på en API-nyckel."""
    init_db()
    with connect() as conn:
        conn.execute(
            "UPDATE api_keys SET litellm_key_alias = ?, litellm_key_secret = ? WHERE id = ?",
            (alias, secret, key_id),
        )


def has_scope(record: dict | None, scope: str) -> bool:
    """Har nyckeln denna scope? Okänd/tom post = nej (fail-closed)."""
    if not record:
        return False
    return (scope or "").strip().lower() in (record.get("scopes") or [])


# ---------------------------------------------------------------------------
# Förvaltning — admin och ägare
# ---------------------------------------------------------------------------

def get_key(key_id: str) -> dict | None:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
    return _row_to_dict(row) if row else None


def list_keys(status: str | None = None, owner_email: str | None = None) -> list[dict]:
    """Nycklar, nyast först. Filtrera på status och/eller ägare (för ägarens egen vy)."""
    init_db()
    sql = "SELECT * FROM api_keys"
    where, params = [], []
    if status:
        where.append("status = ?")
        params.append(status)
    if owner_email:
        where.append("owner_email = ?")
        params.append(owner_email.strip().lower())
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY created_at DESC"
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def counts() -> dict:
    """Antal per status + totalt — för admin-översikten (jfr `reviews.counts`)."""
    init_db()
    with connect() as conn:
        rows = conn.execute("SELECT status, COUNT(*) AS n FROM api_keys GROUP BY status").fetchall()
    out = {s: 0 for s in (STATUS_ACTIVE, STATUS_ROTATING, STATUS_REVOKED, STATUS_EXPIRED)}
    for r in rows:
        out[r["status"]] = r["n"]
    out["total"] = sum(v for k, v in out.items() if k != "total")
    return out


def revoke_key(key_id: str, *, by: str, reason: str = "") -> dict | None:
    """Spärra en nyckel omedelbart. Idempotent — en redan spärrad post rörs inte.

    Spärr är den enda åtgärden som måste fungera under press (läckt nyckel), så den
    gör en enda UPDATE och kräver inget annat än ett id.
    """
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        if row is None:
            return None
        if row["status"] != STATUS_REVOKED:
            conn.execute(
                "UPDATE api_keys SET status = ?, revoked_at = ?, revoked_by = ?, revoke_reason = ? "
                "WHERE id = ?",
                (STATUS_REVOKED, _now(), (by or "").strip().lower() or "okänd", reason or "", key_id),
            )
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
    return _row_to_dict(row)


def rotate_key(key_id: str, *, by: str, grace_hours: int | None = None) -> IssuedKey:
    """Ge ut en efterföljare och låt den gamla leva i ett övergångsfönster.

    Rotation utan glapp är poängen: konsumenten hinner byta nyckel i sin app innan den
    gamla slutar fungera (PLAN §5.4 — två nycklar giltiga i 24 h). Den gamla får status
    `rotating` och ett nytt, tidigare utgångsdatum; `verify()` släpper igenom `rotating`
    ända till dess.

    Övergångsfönstret kortas aldrig ut över det gamla utgångsdatumet — en nyckel som
    ändå gick ut i morgon får inte förlängas av en rotation.
    """
    old = get_key(key_id)
    if old is None:
        raise ApiKeyError(f"Okänd nyckel: {key_id}")
    if old["status"] not in USABLE_STATUSES:
        raise ApiKeyError(f"Nyckeln kan inte roteras i status {old['status']!r}.")

    hours = settings.api_rotation_grace_hours if grace_hours is None else int(grace_hours)
    hours = max(0, hours)

    # Efterföljaren ärver allt utom hemligheten och behåller kvar-tiden: en rotation är
    # ett nyckelbyte, inte ett nytt beslut om giltighetstid.
    old_exp = _parse(old["expires_at"]) or datetime.now(timezone.utc)
    remaining_days = (old_exp - datetime.now(timezone.utc)).days
    inherited_days = max(1, min(366, remaining_days))   # <1 dygn kvar -> 1 dag, aldrig 0
    issued = issue_key(
        consumer=old["consumer"],
        owner_email=old["owner_email"],
        klass=old["klass"],
        scopes=old["scopes"],
        created_by=by,
        rate_limit_per_min=old["rate_limit_per_min"],
        monthly_budget_usd=old["monthly_budget_usd"],
        valid_days=inherited_days,
        application_id=old["application_id"],
        litellm_key_alias=old["litellm_key_alias"],
        # Den virtuella gateway-nyckeln följer med: det är VÅR nyckel som roteras (t.ex.
        # för att den läckt), och budget/förbrukning i gatewayen ska inte nollas av ett
        # nyckelbyte. Har gateway-nyckeln läckt är det den som ska bytas, i LiteLLM.
        litellm_key_secret=gateway_key_for(old["id"]),
        notes=old["notes"],
        rotated_from=old["id"],
    )

    grace_until = min(
        datetime.now(timezone.utc) + timedelta(hours=hours), old_exp
    ).isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute(
            "UPDATE api_keys SET status = ?, expires_at = ?, rotated_to = ? WHERE id = ?",
            (STATUS_ROTATING, grace_until, issued.record["id"], old["id"]),
        )
    return issued


def sweep(now: datetime | None = None) -> dict:
    """Städjobb: markera utgångna och spärra oanvända. Returnerar vad som hände.

    Två regler ur PLAN §5.5, båda avsedda att köras av ett schemalagt jobb (S2/Fas 2)
    men skrivna så att de är idempotenta och säkra att köra hur ofta som helst:

    1. `expires_at` passerat -> `expired`.
    2. Oanvänd i `api_unused_revoke_days` dagar -> `revoked`. "Oanvänd" räknas från
       `last_used_at`, och för en nyckel som aldrig använts från `created_at` — annars
       skulle en aldrig-hämtad nyckel leva vidare för evigt.

    Sätt `api_unused_revoke_days = 0` för att stänga av regel 2.
    """
    ref = now or datetime.now(timezone.utc)
    stamp = ref.isoformat(timespec="seconds")
    init_db()
    expired: list[str] = []
    unused: list[str] = []
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM api_keys WHERE status IN (?, ?)", (STATUS_ACTIVE, STATUS_ROTATING)
        ).fetchall()
        for row in rows:
            exp = _parse(row["expires_at"])
            if exp is not None and exp <= ref:
                conn.execute("UPDATE api_keys SET status = ? WHERE id = ?", (STATUS_EXPIRED, row["id"]))
                expired.append(row["id"])
                continue
            days = settings.api_unused_revoke_days
            if days and days > 0:
                seen = _parse(row["last_used_at"]) or _parse(row["created_at"])
                if seen is not None and (ref - seen) >= timedelta(days=days):
                    conn.execute(
                        "UPDATE api_keys SET status = ?, revoked_at = ?, revoked_by = ?, "
                        "revoke_reason = ? WHERE id = ?",
                        (STATUS_REVOKED, stamp, "system",
                         f"oanvänd i {days} dagar (auto-spärr)", row["id"]),
                    )
                    unused.append(row["id"])
    return {"expired": expired, "auto_revoked_unused": unused,
            "expired_antal": len(expired), "spärrade_antal": len(unused)}


def expiring_soon(days: int = 30, now: datetime | None = None) -> list[dict]:
    """Nycklar som går ut inom `days` dagar — underlag för påminnelser (PLAN §5.5)."""
    ref = now or datetime.now(timezone.utc)
    limit = ref + timedelta(days=days)
    out = []
    for rec in list_keys():
        if rec["status"] not in USABLE_STATUSES:
            continue
        exp = _parse(rec["expires_at"])
        if exp is not None and ref < exp <= limit:
            rec["dagar_kvar"] = (exp - ref).days
            out.append(rec)
    return sorted(out, key=lambda r: r["expires_at"])
