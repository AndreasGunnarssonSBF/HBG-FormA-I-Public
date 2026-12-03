"""Revisionslogg för det publika API:et — S1 i PLAN_Publikt_API_FormAI.md.

En rad per anrop mot `/v1/*`: vem ringde, vilken scope, vilken endpoint, vad svaret blev,
hur lång tid det tog och (när det är känt) vad det kostade. Det är detta som gör att
frågan "vem gjorde vad, och när?" går att besvara i efterhand — kravet från
säkerhetsgranskningen och förutsättningen för att alls släppa ut en publik yta.

## Vad som INTE loggas — och varför det är ett designbeslut, inte en glömska

Aldrig: prompter, svar, filinnehåll, request-body, query-strängar med innehåll,
Authorization-headern eller nyckeln i klartext. Ett API-anrop kan bära personuppgifter i
kroppen, och en revisionslogg är fel plats för dem (den lever länge och läses av admins).
Vi loggar **metadata om anropet**, inte anropets innehåll.

Nyckeln identifieras med `key_id` + det synliga `prefix`et. Aldrig hashen: den går inte
att härleda något ur, men en hash i en läsbar logg är en offline-gissningsyta vi inte
behöver ge bort.

Nekade försök loggas också (401/403/429) — det är där ett missbruksmönster syns först.

## Gallring

`purge_older_than()` städar efter `api_audit_retention_days` (default 365). Den anropas
av gallringsjobbet i S2; funktionen finns här så att uppgiftsslaget kan pekas ut i
gallringspolicyn på samma sätt som övriga slag.

Delar SQLite-fil (och `connect()`) med `api_keys.py` — ett schema per modul.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .api_keys import connect
from .config import settings

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS api_audit (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        ts           TEXT NOT NULL,
        request_id   TEXT NOT NULL,
        key_id       TEXT,               -- NULL = anropet kom aldrig förbi nyckelkollen
        prefix       TEXT,
        consumer     TEXT,
        klass        TEXT,
        scope        TEXT,               -- scopen endpointen krävde
        method       TEXT NOT NULL,
        path         TEXT NOT NULL,      -- utan query-sträng (kan bära innehåll)
        status       INTEGER NOT NULL,
        outcome      TEXT,               -- ok | missing | malformed | unknown | revoked |
                                         -- expired | forbidden | rate_limited | error
        duration_ms  INTEGER,
        cost_usd     REAL,
        ip           TEXT,
        user_agent   TEXT,
        detail       TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_api_audit_ts ON api_audit (ts)",
    "CREATE INDEX IF NOT EXISTS ix_api_audit_key ON api_audit (key_id, ts)",
    "CREATE INDEX IF NOT EXISTS ix_api_audit_req ON api_audit (request_id)",
)


def init_db() -> None:
    """Skapa audit-schemat om det saknas. Idempotent."""
    with connect() as conn:
        for stmt in _SCHEMA:
            conn.execute(stmt)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(
    *,
    request_id: str,
    method: str,
    path: str,
    status: int,
    outcome: str,
    key_id: str | None = None,
    prefix: str | None = None,
    consumer: str | None = None,
    klass: str | None = None,
    scope: str | None = None,
    duration_ms: int | None = None,
    cost_usd: float | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    detail: str = "",
) -> None:
    """Skriv en rad. Keyword-only — en audit-rad ska aldrig bli fel av argumentordning.

    Sväljer sina egna fel med flit: en trasig revisionslogg får sakta ner och larma, men
    aldrig ta ner API:et för konsumenterna. Ett tappat skriv syns som ett hål i loggen
    (och i tjänstens felutskrift), vilket är illa — men mindre illa än ett 500-svar på
    ett i övrigt korrekt anrop.
    """
    try:
        init_db()
        with connect() as conn:
            conn.execute(
                "INSERT INTO api_audit (ts, request_id, key_id, prefix, consumer, klass, scope, "
                "method, path, status, outcome, duration_ms, cost_usd, ip, user_agent, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (_now(), request_id, key_id, prefix, consumer, klass, scope,
                 (method or "").upper(), (path or "").split("?")[0], int(status), outcome,
                 duration_ms, cost_usd, ip, (user_agent or "")[:200], detail or ""),
            )
    except Exception as exc:  # noqa: BLE001 — se docstring: loggen får aldrig fälla API:et
        import logging
        logging.getLogger(__name__).error("api_audit: kunde inte skriva rad: %s", exc)


def list_events(
    key_id: str | None = None,
    limit: int = 100,
    since: str | None = None,
    outcome: str | None = None,
) -> list[dict]:
    """Senaste händelserna, nyast först. Filtrera på nyckel, tid och utfall."""
    init_db()
    sql = "SELECT * FROM api_audit"
    where, params = [], []
    if key_id:
        where.append("key_id = ?")
        params.append(key_id)
    if since:
        where.append("ts >= ?")
        params.append(since)
    if outcome:
        where.append("outcome = ?")
        params.append(outcome)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(int(limit), 5000)))
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def summary_for_key(key_id: str, days: int = 30) -> dict:
    """Sammanfattning per nyckel: antal anrop, fel, kostnad — för ägarens egen vy.

    Kostnaden här är vad VI hunnit registrera per anrop. Sanningen om spend ligger i
    gatewayen (LiteLLM) per virtuell nyckel; detta är en snabb, lokal indikation och ska
    inte användas som faktureringsunderlag.
    """
    init_db()
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS anrop, "
            "       SUM(CASE WHEN status >= 400 THEN 1 ELSE 0 END) AS fel, "
            "       COALESCE(SUM(cost_usd), 0) AS kostnad_usd, "
            "       MAX(ts) AS senast "
            "FROM api_audit WHERE key_id = ? AND ts >= ?",
            (key_id, since),
        ).fetchone()
    return {
        "key_id": key_id,
        "dagar": days,
        "anrop": row["anrop"] or 0,
        "fel": row["fel"] or 0,
        "kostnad_usd": round(row["kostnad_usd"] or 0.0, 4),
        "senast": row["senast"],
    }


def counts(days: int = 7) -> dict:
    """Utfall grupperat för admin-översikten (ser någon hamra på en spärrad nyckel?)."""
    init_db()
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with connect() as conn:
        rows = conn.execute(
            "SELECT outcome, COUNT(*) AS n FROM api_audit WHERE ts >= ? GROUP BY outcome",
            (since,),
        ).fetchall()
    out = {r["outcome"] or "okänt": r["n"] for r in rows}
    out["total"] = sum(out.values())
    out["dagar"] = days
    return out


def purge_older_than(days: int | None = None) -> int:
    """Radera rader äldre än `days` (default `api_audit_retention_days`). Antal borttagna.

    `days <= 0` betyder "spara för alltid" och gör ingenting — ett medvetet val ska
    krävas för att radera, och ett tomt/nollställt konfigvärde ska inte tömma loggen.
    """
    d = settings.api_audit_retention_days if days is None else int(days)
    if d <= 0:
        return 0
    init_db()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=d)).isoformat(timespec="seconds")
    with connect() as conn:
        cur = conn.execute("DELETE FROM api_audit WHERE ts < ?", (cutoff,))
        return cur.rowcount or 0
