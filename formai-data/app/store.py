"""Per-app datalager (F-41) — ett isolerat SQLite per projekt.

Designval (se Funktionsgap_byggverkstad.md 8.1): SQLite-fil per projekt ger starkast
isolering (en fil = en apps data), trivial snapshot/radering, och nära noll drift.
Datamodellen är ett enkelt **dokumentlager** (collections av JSON-poster) så att en
AI-byggd app slipper hantera scheman/migrationer.

Del C (2026-11-20, PLAN_behorighet_per_post_och_extern_proxy.md): ett rikare frågespråk
utan Postgres — jämförelser (`fält__gt=`), fritextsökning (FTS5, `q=`), sammanställningar
(`_sammanstall`), schema per samling (frivilligt, skärper bara), och batch (allt eller
inget). Utan de nya parametrarna och utan schema beter sig lagret exakt som förut.
Behörigheten (`bara_skapad_av`/`kraver_skapad_av`) gäller i alla vägar.

Projektnycklar (provision/verify) ligger i en separat `_meta.db` — sandboxen (F-40)
injicerar projektets nyckel så en app bara når sitt eget datalager."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone


def safe_name(name: str) -> str:
    """Gör project_id/collection till ett säkert fil-/tabellnamn."""
    s = re.sub(r"[^a-zA-Z0-9_-]", "_", name or "")
    return s[:80] or "default"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _falt(namn: str) -> str:
    """Bara säkra fältnamn i json-path (samma regel som förut)."""
    return re.sub(r"[^a-zA-Z0-9_]", "", str(namn))


# ---- frågespråket -----------------------------------------------------------------
OPERATORER = ("eq", "ne", "gt", "gte", "lt", "lte", "in", "contains")
# Parametrar som styr listan och aldrig blir fältfilter. `expand` hanteras i app-sandbox.
RESERVERADE = {"limit", "offset", "order", "order_dir", "q", "expand",
               "grupp", "summa", "medel", "min", "max"}
_MAX_IN = 200
_PER = {"dag": 10, "manad": 7, "månad": 7, "ar": 4, "år": 4}


class Fragefel(ValueError):
    """Felaktig fråga — blir 400 med ett begripligt meddelande."""


class Schemafel(ValueError):
    """Posten följer inte samlingens schema — blir 422. `fel` = lista med meddelanden."""

    def __init__(self, fel: list[str]):
        super().__init__("; ".join(fel))
        self.fel = fel


def coerce(v: str):
    """Värde från query-sträng till typ så json_extract-jämförelsen matchar
    (bool/int/float/str). 'true'/'false' → bool; heltal/decimal → tal; annars sträng."""
    low = v.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        return v


def tolka_villkor(qp: dict[str, str]) -> list[tuple[str, str, object]]:
    """Query-parametrar → villkor (fält, operator, värde). `fält__op=v`, annars likhet.
    Ett fält som råkar sluta på `__<okänt>` tolkas som ett vanligt fältnamn (bakåtkompatibelt)."""
    ut = []
    for k, v in qp.items():
        if k in RESERVERADE:
            continue
        falt, op = k, "eq"
        if "__" in k:
            bas, _, cand = k.rpartition("__")
            if cand in OPERATORER and bas:
                falt, op = bas, cand
        if not _falt(falt):
            continue
        if op == "in":
            delar = [coerce(x) for x in str(v).split(",") if x != ""]
            if not delar or len(delar) > _MAX_IN:
                raise Fragefel(f"{k}: ange 1–{_MAX_IN} värden separerade med komma.")
            ut.append((falt, op, delar))
        elif op == "contains":
            ut.append((falt, op, str(v)))
        else:
            ut.append((falt, op, coerce(v)))
    return ut


def _uttryck(falt: str) -> tuple[str, list]:
    f = _falt(falt)
    if f in ("id", "created_at", "updated_at"):
        return f, []
    return "json_extract(data, '$.' || ?)", [f]


def _villkor_sql(villkor: list[tuple[str, str, object]]) -> tuple[list[str], list]:
    where, params = [], []
    for falt, op, varde in villkor:
        ex, ep = _uttryck(falt)
        if op == "eq":
            where.append(f"{ex} = ?"); params += ep + [varde]
        elif op == "ne":
            where.append(f"({ex} IS NULL OR {ex} != ?)"); params += ep + ep + [varde]
        elif op in ("gt", "gte", "lt", "lte"):
            tecken = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[op]
            where.append(f"{ex} {tecken} ?"); params += ep + [varde]
        elif op == "in":
            where.append(f"{ex} IN ({','.join('?' * len(varde))})"); params += ep + list(varde)
        elif op == "contains":
            where.append(f"instr(lower(CAST({ex} AS TEXT)), lower(?)) > 0"); params += ep + [varde]
    return where, params


def _fts_fraga(q: str) -> str:
    """Fritext → FTS5-fråga där varje ord är ett citerat prefix (ingen FTS-syntax från appen)."""
    ord_ = re.findall(r"\w+", q or "")[:10]
    return " ".join('"' + o.replace('"', "") + '"*' for o in ord_)


# ---- schema per samling (C5) -------------------------------------------------------
TYPER = ("text", "tal", "heltal", "bool", "datum", "lista", "objekt", "valfri")
_DATUM = re.compile(r"^\d{4}-\d{2}-\d{2}([T ][0-9:.+\-Z]*)?$")


def validera_schema(schema: dict) -> dict:
    """Kontrollera ett schema innan det sparas. Returnerar en städad kopia."""
    if not isinstance(schema, dict):
        raise Fragefel("Schemat ska vara ett objekt.")
    falt_in = schema.get("falt") or {}
    if not isinstance(falt_in, dict) or len(falt_in) > 100:
        raise Fragefel("`falt` ska vara ett objekt med högst 100 fält.")
    falt = {}
    for namn, regel in falt_in.items():
        f = _falt(namn)
        if not f or f != namn:
            raise Fragefel(f"Ogiltigt fältnamn {namn!r} (bara a–z, A–Z, 0–9 och _).")
        regel = regel if isinstance(regel, dict) else {"typ": regel}
        typ = regel.get("typ", "valfri")
        if typ not in TYPER:
            raise Fragefel(f"{namn}: okänd typ {typ!r}. Välj en av {', '.join(TYPER)}.")
        r = {"typ": typ, "krav": regel.get("krav") is True}
        for nyckel in ("min", "max"):
            if isinstance(regel.get(nyckel), (int, float)) and not isinstance(regel.get(nyckel), bool):
                r[nyckel] = regel[nyckel]
        if isinstance(regel.get("val"), list) and regel["val"]:
            r["val"] = regel["val"][:100]
        if "standard" in regel:
            r["standard"] = regel["standard"]
        falt[namn] = r
    unik = [u for u in (schema.get("unik") or []) if isinstance(u, str)]
    for u in unik:
        if u not in falt:
            raise Fragefel(f"unik: fältet {u!r} finns inte i `falt`.")
    return {"falt": falt, "unik": unik[:10]}


def _typfel(namn: str, typ: str, v) -> str | None:
    ok = {
        "text": isinstance(v, str),
        "tal": isinstance(v, (int, float)) and not isinstance(v, bool),
        "heltal": isinstance(v, int) and not isinstance(v, bool),
        "bool": isinstance(v, bool),
        "datum": isinstance(v, str) and bool(_DATUM.match(v)),
        "lista": isinstance(v, list),
        "objekt": isinstance(v, dict),
        "valfri": True,
    }[typ]
    namn_typ = {"text": "text", "tal": "ett tal", "heltal": "ett heltal", "bool": "true eller false",
                "datum": "ett datum (ÅÅÅÅ-MM-DD)", "lista": "en lista", "objekt": "ett objekt"}
    return None if ok else f"{namn} ska vara {namn_typ.get(typ, typ)}."


def tillampa_schema(schema: dict, data: dict, ny: bool) -> dict:
    """Validera en post mot schemat. Fyller i standardvärden på nya poster. Okända fält
    släpps igenom (schemat skärper, det låser inte appen). Kastar Schemafel."""
    if not isinstance(data, dict):
        raise Schemafel(["Posten ska vara ett JSON-objekt."])
    data = dict(data)
    fel = []
    for namn, r in schema.get("falt", {}).items():
        if ny and namn not in data and "standard" in r:
            data[namn] = r["standard"]
        v = data.get(namn)
        if v is None or v == "":
            if r.get("krav"):
                fel.append(f"{namn} måste fyllas i.")
            continue
        tf = _typfel(namn, r["typ"], v)
        if tf:
            fel.append(tf)
            continue
        if "val" in r and v not in r["val"]:
            fel.append(f"{namn} ska vara en av: {', '.join(map(str, r['val']))}.")
        storlek = len(v) if isinstance(v, (str, list)) else v if r["typ"] in ("tal", "heltal") else None
        if storlek is not None:
            if "min" in r and storlek < r["min"]:
                fel.append(f"{namn} är för {'kort' if isinstance(v, (str, list)) else 'litet'} (minst {r['min']}).")
            if "max" in r and storlek > r["max"]:
                fel.append(f"{namn} är för {'långt' if isinstance(v, (str, list)) else 'stort'} (högst {r['max']}).")
    if fel:
        raise Schemafel(fel)
    return data


class Store:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)

    # ---- datalager (per projekt) --------------------------------------------
    def _db_path(self, project_id: str) -> str:
        return os.path.join(self.data_dir, safe_name(project_id) + ".db")

    def _conn(self, project_id: str) -> sqlite3.Connection:
        con = sqlite3.connect(self._db_path(project_id), timeout=10)
        con.row_factory = sqlite3.Row
        con.execute(
            """CREATE TABLE IF NOT EXISTS records(
                id TEXT PRIMARY KEY,
                collection TEXT NOT NULL,
                data TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL)"""
        )
        con.execute("CREATE INDEX IF NOT EXISTS ix_collection ON records(collection)")
        # Behörighet per post (2026-11-20): vem som skapade posten. Sätts av app-sandbox
        # (aldrig av appen) och lämnas aldrig ut — appen ser bara `egen: true/false`.
        # Gamla poster får NULL = okänd skapare.
        try:
            con.execute("ALTER TABLE records ADD COLUMN skapad_av TEXT")
        except sqlite3.OperationalError:
            pass  # kolumnen finns redan
        con.execute("CREATE INDEX IF NOT EXISTS ix_coll_skapare ON records(collection, skapad_av)")
        # F-Skapa (Fas 3): binär fillagring per app (bilder/dokument) — BLOB i SAMMA isolerade
        # SQLite så delete_project städar även filer. Metadata + blob i en rad.
        con.execute(
            """CREATE TABLE IF NOT EXISTS files(
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                content_type TEXT NOT NULL,
                size INTEGER NOT NULL,
                blob BLOB NOT NULL,
                created_at TEXT NOT NULL)"""
        )
        # Del C5: schema per samling (frivilligt). Sätts av app-sandbox vid bygget.
        con.execute("CREATE TABLE IF NOT EXISTS scheman(collection TEXT PRIMARY KEY, "
                    "schema TEXT NOT NULL, satt_at TEXT NOT NULL)")
        con.commit()
        self._fts(con)
        return con

    @staticmethod
    def _fts(con: sqlite3.Connection) -> None:
        """Del C4: FTS5-index över posterna, hållet i synk av triggers. Skapas en gång per
        databas och fylls med befintliga poster. Utan FTS5 faller sökningen tillbaka på instr."""
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='records_fts'").fetchone():
            return
        try:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='records_fts'").fetchone():
                con.rollback()
                return
            con.execute("CREATE VIRTUAL TABLE records_fts USING fts5(data, content='records', "
                        "content_rowid='rowid', tokenize='unicode61 remove_diacritics 2')")
            con.execute("CREATE TRIGGER records_fts_ai AFTER INSERT ON records BEGIN "
                        "INSERT INTO records_fts(rowid, data) VALUES (new.rowid, new.data); END")
            con.execute("CREATE TRIGGER records_fts_ad AFTER DELETE ON records BEGIN "
                        "INSERT INTO records_fts(records_fts, rowid, data) VALUES('delete', old.rowid, old.data); END")
            con.execute("CREATE TRIGGER records_fts_au AFTER UPDATE OF data ON records BEGIN "
                        "INSERT INTO records_fts(records_fts, rowid, data) VALUES('delete', old.rowid, old.data); "
                        "INSERT INTO records_fts(rowid, data) VALUES (new.rowid, new.data); END")
            con.execute("INSERT INTO records_fts(records_fts) VALUES('rebuild')")
            con.commit()
        except sqlite3.OperationalError:
            con.rollback()   # FTS5 saknas eller en annan anslutning hann före

    @staticmethod
    def _har_fts(con: sqlite3.Connection) -> bool:
        return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='records_fts'").fetchone())

    @staticmethod
    def _from_row(row: sqlite3.Row, vem: str | None = None) -> dict:
        """`vem` anges bara när samlingen har en behörighetsregel. Då får posten `egen`.
        Utan regel ser svaret ut exakt som före behörighet per post."""
        out = {
            "id": row["id"],
            "collection": row["collection"],
            "data": json.loads(row["data"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        if vem is not None:
            out["egen"] = bool(row["skapad_av"]) and row["skapad_av"] == vem
        return out

    # ---- schema -------------------------------------------------------------------
    def _schema(self, con: sqlite3.Connection, collection: str) -> dict | None:
        row = con.execute("SELECT schema FROM scheman WHERE collection=?",
                          (safe_name(collection),)).fetchone()
        return json.loads(row["schema"]) if row else None

    def _kontrollera(self, con, collection: str, data: dict, ny: bool, rid: str | None) -> dict:
        schema = self._schema(con, collection)
        if not schema:
            return data
        data = tillampa_schema(schema, data, ny)
        fel = []
        for u in schema.get("unik") or []:
            v = data.get(u)
            if v is None or v == "":
                continue
            if con.execute(
                "SELECT 1 FROM records WHERE collection=? AND json_extract(data, '$.' || ?) = ? "
                "AND id != ? LIMIT 1", (safe_name(collection), u, v, rid or "")).fetchone():
                fel.append(f"Det finns redan en post med {u} = {v}.")
        if fel:
            raise Schemafel(fel)
        return data

    def scheman(self, project_id: str) -> dict[str, dict]:
        if not os.path.exists(self._db_path(project_id)):
            return {}
        con = self._conn(project_id)
        out = {r["collection"]: json.loads(r["schema"])
               for r in con.execute("SELECT collection, schema FROM scheman ORDER BY collection")}
        con.close()
        return out

    def satt_scheman(self, project_id: str, scheman: dict[str, dict]) -> dict[str, dict]:
        """Ersätt appens alla scheman (det byggda projektets datamodell är hela sanningen)."""
        stadade = {safe_name(k): validera_schema(v) for k, v in (scheman or {}).items()}
        if len(stadade) > 50:
            raise Fragefel("Högst 50 samlingar med schema.")
        con = self._conn(project_id)
        with con:
            con.execute("DELETE FROM scheman")
            for coll, s in stadade.items():
                con.execute("INSERT INTO scheman(collection, schema, satt_at) VALUES(?,?,?)",
                            (coll, json.dumps(s, ensure_ascii=False), _now()))
        con.close()
        return stadade

    # ---- CRUD (interna delar delas med batch) --------------------------------------
    def _skapa(self, con, collection: str, data: dict, skapad_av: str | None) -> tuple[str, str, dict]:
        data = self._kontrollera(con, collection, data, True, None)
        rid, now = uuid.uuid4().hex[:16], _now()
        con.execute(
            "INSERT INTO records(id,collection,data,created_at,updated_at,skapad_av) VALUES(?,?,?,?,?,?)",
            (rid, safe_name(collection), json.dumps(data, ensure_ascii=False), now, now, skapad_av or None),
        )
        return rid, now, data

    def _andra(self, con, collection: str, record_id: str, data: dict,
               kraver_skapad_av: str | None) -> bool:
        extra, extra_p = self._agarvillkor(kraver_skapad_av)
        finns = con.execute("SELECT 1 FROM records WHERE collection=? AND id=?" + extra,
                            (safe_name(collection), record_id, *extra_p)).fetchone()
        if not finns:
            return False
        data = self._kontrollera(con, collection, data, False, record_id)
        cur = con.execute(
            "UPDATE records SET data=?, updated_at=? WHERE collection=? AND id=?" + extra,
            (json.dumps(data, ensure_ascii=False), _now(), safe_name(collection), record_id, *extra_p),
        )
        return cur.rowcount > 0

    def _radera(self, con, collection: str, record_id: str, kraver_skapad_av: str | None) -> bool:
        extra, extra_p = self._agarvillkor(kraver_skapad_av)
        cur = con.execute("DELETE FROM records WHERE collection=? AND id=?" + extra,
                          (safe_name(collection), record_id, *extra_p))
        return cur.rowcount > 0

    def create(self, project_id: str, collection: str, data: dict,
               skapad_av: str | None = None, vem: str | None = None) -> dict:
        con = self._conn(project_id)
        try:
            with con:
                rid, now, data = self._skapa(con, collection, data, skapad_av)
        finally:
            con.close()
        out = {"id": rid, "collection": safe_name(collection), "data": data,
               "created_at": now, "updated_at": now}
        if vem is not None:
            out["egen"] = bool(skapad_av) and skapad_av == vem
        return out

    def _where(self, con, collection: str, bara_skapad_av: str | None, filters: dict | None,
               villkor: list | None, sok: str | None) -> tuple[list[str], list]:
        where = ["collection=?"]
        params: list = [safe_name(collection)]
        if bara_skapad_av is not None:
            where.append("skapad_av=?")
            params.append(bara_skapad_av)
        alla = [(f, "eq", v) for f, v in (filters or {}).items()] + list(villkor or [])
        w, p = _villkor_sql(alla)
        where += w
        params += p
        if sok and sok.strip():
            fraga = _fts_fraga(sok)
            if fraga and self._har_fts(con):
                where.append("rowid IN (SELECT rowid FROM records_fts WHERE records_fts MATCH ?)")
                params.append(fraga)
            elif fraga:
                for o in re.findall(r"\w+", sok)[:10]:
                    where.append("instr(lower(data), lower(?)) > 0")
                    params.append(o)
        return where, params

    def list(self, project_id: str, collection: str, limit: int = 100, offset: int = 0,
             filters: dict | None = None, order_by: str | None = None,
             order_dir: str = "desc", bara_skapad_av: str | None = None,
             vem: str | None = None, villkor: list | None = None, sok: str | None = None) -> list[dict]:
        """Lista poster i en collection. filters = {fält: värde} (likhet), villkor =
        [(fält, operator, värde)], sok = fritext (FTS5). Allt parametriserat → ingen
        SQL-injektion. order_by = data-fält eller created_at/updated_at/id."""
        con = self._conn(project_id)
        where, params = self._where(con, collection, bara_skapad_av, filters, villkor, sok)
        if order_by in ("created_at", "updated_at", "id"):
            order_sql, order_params = order_by, []
        elif order_by:
            order_sql, order_params = "json_extract(data, '$.' || ?)", [_falt(order_by)]
        else:
            order_sql, order_params = "created_at", []
        direction = "ASC" if str(order_dir).lower() == "asc" else "DESC"
        sql = (f"SELECT * FROM records WHERE {' AND '.join(where)} "
               f"ORDER BY {order_sql} {direction}, rowid {direction} LIMIT ? OFFSET ?")
        params = params + order_params + [max(1, min(int(limit), 1000)), max(0, int(offset))]
        try:
            out = [self._from_row(r, vem) for r in con.execute(sql, params).fetchall()]
        finally:
            con.close()
        return out

    def sammanstall(self, project_id: str, collection: str, grupp: str | None = None,
                    matt: dict[str, list[str]] | None = None, bara_skapad_av: str | None = None,
                    filters: dict | None = None, villkor: list | None = None,
                    sok: str | None = None) -> dict:
        """Del C3: GROUP BY med antal och summa/medel/min/max. Behörighetsfiltret gäller
        före sammanställningen, så `egna` bara räknar egna poster."""
        if not os.path.exists(self._db_path(project_id)):
            return {"grupper": [], "totalt": 0}
        con = self._conn(project_id)
        where, params = self._where(con, collection, bara_skapad_av, filters, villkor, sok)
        val, val_p = [], []
        if grupp:
            namn, _, per = grupp.partition(":")
            gex, gp = _uttryck(namn)
            if per:
                if per not in _PER:
                    con.close()
                    raise Fragefel(f"grupp: '{per}' finns inte, välj dag, manad eller ar.")
                gex = f"substr(CAST({gex} AS TEXT), 1, {_PER[per]})"
            val.append(f"{gex} AS g")
            val_p += gp
        else:
            val.append("NULL AS g")
        kolumner = []
        sql_fn = {"summa": "SUM", "medel": "AVG", "min": "MIN", "max": "MAX"}
        for fn, falten in (matt or {}).items():
            for f in falten[:10]:
                ex, ep = _uttryck(f)
                alias = f"m{len(kolumner)}"
                val.append(f"{sql_fn[fn]}({ex}) AS {alias}")
                val_p += ep
                kolumner.append((fn, _falt(f), alias))
        sql = (f"SELECT {', '.join(val)}, COUNT(*) AS antal FROM records WHERE {' AND '.join(where)} "
               f"GROUP BY g ORDER BY antal DESC, g LIMIT 500")
        try:
            rader = con.execute(sql, val_p + params).fetchall()
        finally:
            con.close()
        grupper = []
        for r in rader:
            post = {"grupp": r["g"], "antal": r["antal"]}
            for fn, f, alias in kolumner:
                post.setdefault(fn, {})[f] = r[alias]
            grupper.append(post)
        return {"grupper": grupper, "totalt": sum(g["antal"] for g in grupper)}

    @staticmethod
    def _agarvillkor(kraver_skapad_av: str | None) -> tuple[str, list]:
        """Extra WHERE-villkor när bara skaparens egna poster får röras. En post med
        okänd skapare (NULL) matchar aldrig."""
        if kraver_skapad_av is None:
            return "", []
        return " AND skapad_av=?", [kraver_skapad_av]

    def get(self, project_id: str, collection: str, record_id: str,
            kraver_skapad_av: str | None = None, vem: str | None = None) -> dict | None:
        extra, extra_p = self._agarvillkor(kraver_skapad_av)
        con = self._conn(project_id)
        cur = con.execute(
            "SELECT * FROM records WHERE collection=? AND id=?" + extra,
            (safe_name(collection), record_id, *extra_p),
        )
        row = cur.fetchone()
        con.close()
        return self._from_row(row, vem) if row else None

    def update(self, project_id: str, collection: str, record_id: str, data: dict,
               kraver_skapad_av: str | None = None, vem: str | None = None) -> dict | None:
        con = self._conn(project_id)
        try:
            with con:
                changed = self._andra(con, collection, record_id, data, kraver_skapad_av)
        finally:
            con.close()
        return self.get(project_id, collection, record_id, vem=vem) if changed else None

    def delete(self, project_id: str, collection: str, record_id: str,
               kraver_skapad_av: str | None = None) -> bool:
        con = self._conn(project_id)
        try:
            with con:
                ok = self._radera(con, collection, record_id, kraver_skapad_av)
        finally:
            con.close()
        return ok

    def batch(self, project_id: str, operationer: list[dict], skapad_av: str | None = None) -> list[dict]:
        """Del C6: upp till 100 operationer i EN transaktion — allt lyckas eller inget.
        Varje operation: {op: skapa|andra|radera, samling, id?, data?, kraver_skapad_av?}.
        `kraver_skapad_av` sätts av app-sandbox utifrån samlingens regel, aldrig av appen.
        Kastar Fragefel (400), Schemafel (422) eller LookupError (404) med operationens nummer."""
        if not isinstance(operationer, list) or not 1 <= len(operationer) <= 100:
            raise Fragefel("Ange 1–100 operationer.")
        con = self._conn(project_id)
        resultat = []
        try:
            con.execute("BEGIN IMMEDIATE")
            for i, o in enumerate(operationer, 1):
                op, samling = o.get("op"), str(o.get("samling") or "")
                if not samling or samling.startswith("_"):
                    raise Fragefel(f"Operation {i}: ange en samling.")
                kraver = o.get("kraver_skapad_av")
                try:
                    if op == "skapa":
                        rid, _, _ = self._skapa(con, samling, o.get("data") or {}, skapad_av)
                        resultat.append({"op": op, "samling": safe_name(samling), "id": rid})
                    elif op in ("andra", "radera"):
                        rid = str(o.get("id") or "")
                        ok = (self._andra(con, samling, rid, o.get("data") or {}, kraver) if op == "andra"
                              else self._radera(con, samling, rid, kraver))
                        if not ok:
                            raise LookupError(f"Operation {i}: posten {rid!r} i {samling} finns inte.")
                        resultat.append({"op": op, "samling": safe_name(samling), "id": rid})
                    else:
                        raise Fragefel(f"Operation {i}: op ska vara skapa, andra eller radera.")
                except Schemafel as e:
                    raise Schemafel([f"Operation {i}: {f}" for f in e.fel]) from None
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()
        return resultat

    # ---- binär fillagring (Fas 3) -------------------------------------------
    def save_file(self, project_id: str, name: str, content_type: str, blob: bytes) -> dict:
        rid = uuid.uuid4().hex[:16]
        now = _now()
        con = self._conn(project_id)
        with con:
            con.execute(
                "INSERT INTO files(id,name,content_type,size,blob,created_at) VALUES(?,?,?,?,?,?)",
                (rid, (name or "fil")[:255], content_type or "application/octet-stream", len(blob), blob, now),
            )
        con.close()
        return {"id": rid, "name": name, "content_type": content_type, "size": len(blob), "created_at": now}

    def list_files(self, project_id: str) -> list[dict]:
        if not os.path.exists(self._db_path(project_id)):
            return []
        con = self._conn(project_id)
        cur = con.execute(
            "SELECT id,name,content_type,size,created_at FROM files ORDER BY created_at DESC"
        )
        out = [dict(r) for r in cur.fetchall()]
        con.close()
        return out

    def get_file(self, project_id: str, file_id: str) -> dict | None:
        con = self._conn(project_id)
        cur = con.execute(
            "SELECT id,name,content_type,size,blob FROM files WHERE id=?", (file_id,)
        )
        row = cur.fetchone()
        con.close()
        return dict(row) if row else None

    def delete_file(self, project_id: str, file_id: str) -> bool:
        con = self._conn(project_id)
        with con:
            cur = con.execute("DELETE FROM files WHERE id=?", (file_id,))
        ok = cur.rowcount > 0
        con.close()
        return ok

    def collections(self, project_id: str) -> list[dict]:
        if not os.path.exists(self._db_path(project_id)):
            return []
        con = self._conn(project_id)
        cur = con.execute(
            "SELECT collection, COUNT(*) AS n FROM records GROUP BY collection ORDER BY collection"
        )
        out = [{"collection": r["collection"], "count": r["n"]} for r in cur.fetchall()]
        con.close()
        return out

    # ---- projektnycklar (isolering) -----------------------------------------
    def _meta(self) -> sqlite3.Connection:
        con = sqlite3.connect(os.path.join(self.data_dir, "_meta.db"))
        con.execute(
            """CREATE TABLE IF NOT EXISTS projects(
                project_id TEXT PRIMARY KEY,
                project_key TEXT NOT NULL,
                created_at TEXT NOT NULL)"""
        )
        return con

    def provision(self, project_id: str) -> dict:
        """Skapa (eller hämta befintlig) projektnyckel. Idempotent."""
        pid = safe_name(project_id)
        con = self._meta()
        row = con.execute(
            "SELECT project_key, created_at FROM projects WHERE project_id=?", (pid,)
        ).fetchone()
        if row:
            key, created = row[0], row[1]
        else:
            key, created = "pk_" + uuid.uuid4().hex, _now()
            with con:
                con.execute(
                    "INSERT INTO projects(project_id,project_key,created_at) VALUES(?,?,?)",
                    (pid, key, created),
                )
        con.close()
        return {"project_id": pid, "project_key": key, "created_at": created}

    def verify(self, project_id: str, key: str | None) -> bool:
        if not key:
            return False
        con = self._meta()
        row = con.execute(
            "SELECT project_key FROM projects WHERE project_id=?", (safe_name(project_id),)
        ).fetchone()
        con.close()
        return bool(row) and row[0] == key

    def delete_project(self, project_id: str) -> bool:
        """Radera ett projekts hela datalager + nyckel (per-app radering)."""
        pid = safe_name(project_id)
        db = self._db_path(pid)
        removed = False
        if os.path.exists(db):
            os.remove(db)
            removed = True
        con = self._meta()
        with con:
            con.execute("DELETE FROM projects WHERE project_id=?", (pid,))
        con.close()
        return removed
