"""App-register för app-sandboxen (F-40, F-43).

Håller reda på de byggda apparna: status (active/archived), projektnyckel (för
data-proxyn), ägare (e-post) och senast sedd (för TTL-städning). Hanterar även
delningar (F-43): ägaren begär delning till en e-postadress, en admin godkänner,
och först därefter får mottagaren åtkomst. SQLite — räcker för piloten."""
from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from . import adresser


def safe_name(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]", "_", name or "")
    return s[:80] or "default"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


class Registry:
    def __init__(self, db_path: str):
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self.db_path = db_path
        con = self._conn()
        con.execute(
            """CREATE TABLE IF NOT EXISTS apps(
                project_id TEXT PRIMARY KEY,
                title TEXT,
                status TEXT NOT NULL,
                project_key TEXT,
                created_at TEXT NOT NULL,
                last_seen TEXT NOT NULL)"""
        )
        # F-43: ägare + delningar. ALTER är idempotent-skyddad (migrering av
        # befintliga register utan owner_email-kolumn).
        try:
            con.execute("ALTER TABLE apps ADD COLUMN owner_email TEXT")
        except sqlite3.OperationalError:
            pass  # kolumnen finns redan
        # F-45: publik/intern per app. Utan flaggan var VARJE appsida läsbar utan
        # inloggning (edge-grinden failade öppet sedan Cloudflare Access togs bort).
        # Default 'intern' — och NOT NULL DEFAULT gör att alla befintliga rader
        # migreras till intern automatiskt. Fail-closed: en app som aldrig fått ett
        # medvetet publiceringsbeslut är intern.
        for ddl in (
            "ALTER TABLE apps ADD COLUMN visibility TEXT NOT NULL DEFAULT 'intern'",
            "ALTER TABLE apps ADD COLUMN publish_status TEXT",   # None / pending / approved / denied
            "ALTER TABLE apps ADD COLUMN publish_requested_by TEXT",
            "ALTER TABLE apps ADD COLUMN publish_requested_at TEXT",
            "ALTER TABLE apps ADD COLUMN publish_decided_by TEXT",
            "ALTER TABLE apps ADD COLUMN publish_decided_at TEXT",
            # Åtkomstnivåer + tidsgräns (2026-10-13). visibility: intern (= Privat),
            # organisationen (alla med stadskonto) eller publik (utan inloggning). Begäran bär
            # önskad nivå och period; ett godkännande sätter atkomst_till. NULL = ingen
            # tidsgräns (bara appar som blev publika före tidsgränsen fanns).
            "ALTER TABLE apps ADD COLUMN publish_level TEXT",
            "ALTER TABLE apps ADD COLUMN publish_months INTEGER",
            "ALTER TABLE apps ADD COLUMN atkomst_till TEXT",
            # Påminnelser om åtkomstperioden: det slutdatum mejlet gällde (atkomstpaminnelse.py).
            "ALTER TABLE apps ADD COLUMN atkomst_paminnd_for TEXT",
            "ALTER TABLE apps ADD COLUMN atkomst_utgang_for TEXT",
        ):
            try:
                con.execute(ddl)
            except sqlite3.OperationalError:
                pass  # kolumnen finns redan
        con.execute(
            """CREATE TABLE IF NOT EXISTS shares(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL,
                email TEXT NOT NULL,
                status TEXT NOT NULL,            -- pending / approved / denied
                requested_by TEXT,
                requested_at TEXT NOT NULL,
                decided_by TEXT,
                decided_at TEXT,
                UNIQUE(project_id, email))"""
        )
        # Delningar som funnits på appar som RADERATS (2026-10-16). Bara mottagaren och
        # vilken app det gällde — så att ägaren kan få förslaget "du har tidigare delat
        # med Kim" när hen bygger om appen. Ger ingen åtkomst till något.
        con.execute(
            """CREATE TABLE IF NOT EXISTS share_history(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_email TEXT,
                email TEXT NOT NULL,
                project_id TEXT NOT NULL,
                title TEXT,
                approved_at TEXT,
                removed_at TEXT NOT NULL,
                reason TEXT)"""
        )
        # Behörighet per post (2026-11-20). Ägaren (eller en admin) sätter en regel per
        # samling och kopplar personer till roller. Ligger i registret, som AI:n aldrig
        # skriver i. Saknas en rad gäller `delad`, alltså samma beteende som före regeln.
        con.execute(
            """CREATE TABLE IF NOT EXISTS samlingsregler(
                project_id TEXT NOT NULL,
                samling TEXT NOT NULL,
                regel TEXT NOT NULL,
                satt_av TEXT,
                satt_at TEXT NOT NULL,
                PRIMARY KEY(project_id, samling))"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS approller(
                project_id TEXT NOT NULL,
                email TEXT NOT NULL,
                roll TEXT NOT NULL,
                se_alla INTEGER NOT NULL DEFAULT 0,
                hantera INTEGER NOT NULL DEFAULT 0,
                satt_av TEXT,
                satt_at TEXT NOT NULL,
                PRIMARY KEY(project_id, email))"""
        )
        con.commit()
        con.close()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        return con

    def upsert(self, project_id: str, title: str, project_key: str | None,
               owner_email: str | None = None) -> dict:
        pid = safe_name(project_id)
        # `_vendor` är sökvägen till de delade biblioteken (`/app/_vendor/...`) och
        # matchas av en route FÖRE app-catch-allen. En app med det id:t hade gått att
        # skapa men aldrig gått att öppna — den hade tyst serverat GeoGebra i stället.
        if pid == "_vendor":
            raise ValueError("Projekt-id '_vendor' är reserverat för delade bibliotek.")
        now = _iso(_now())
        owner = (owner_email or "").strip().lower() or None
        con = self._conn()
        with con:
            exists = con.execute("SELECT 1 FROM apps WHERE project_id=?", (pid,)).fetchone()
            if exists:
                con.execute(
                    "UPDATE apps SET title=?, status='active', "
                    "project_key=COALESCE(?, project_key), "
                    "owner_email=COALESCE(?, owner_email), last_seen=? WHERE project_id=?",
                    (title, project_key, owner, now, pid),
                )
            else:
                con.execute(
                    "INSERT INTO apps(project_id,title,status,project_key,created_at,last_seen,owner_email) "
                    "VALUES(?,?,'active',?,?,?,?)",
                    (pid, title, project_key, now, now, owner),
                )
        con.close()
        return self.get(pid)

    def get(self, project_id: str) -> dict | None:
        con = self._conn()
        row = con.execute("SELECT * FROM apps WHERE project_id=?", (safe_name(project_id),)).fetchone()
        con.close()
        return dict(row) if row else None

    def list(self, status: str | None = None, owner: str | None = None) -> list[dict]:
        # owner: ägar-filter (auth-bryggan). None = alla (oförändrat, bolt-säkert).
        con = self._conn()
        where: list[str] = []
        params: list[str] = []
        if status:
            where.append("status=?")
            params.append(status)
        if owner is not None:
            where.append("owner_email=?")
            params.append((owner or "").strip().lower())
        sql = "SELECT * FROM apps"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY last_seen DESC"
        cur = con.execute(sql, tuple(params))
        out = [dict(r) for r in cur.fetchall()]
        con.close()
        return out

    def touch(self, project_id: str) -> None:
        """Uppdatera last_seen och auto-återuppta en arkiverad app vid åtkomst."""
        con = self._conn()
        with con:
            con.execute(
                "UPDATE apps SET last_seen=?, "
                "status=CASE WHEN status='archived' THEN 'active' ELSE status END "
                "WHERE project_id=?",
                (_iso(_now()), safe_name(project_id)),
            )
        con.close()

    def set_title(self, project_id: str, title: str) -> bool:
        """Byt BARA namnet. Rör inte status, ägare, nyckel eller last_seen (till skillnad
        från upsert, som återupptar en arkiverad app). False om appen inte finns."""
        con = self._conn()
        with con:
            cur = con.execute(
                "UPDATE apps SET title=? WHERE project_id=?", (title, safe_name(project_id))
            )
        ok = cur.rowcount > 0
        con.close()
        return ok

    def set_status(self, project_id: str, status: str) -> bool:
        con = self._conn()
        with con:
            cur = con.execute(
                "UPDATE apps SET status=? WHERE project_id=?", (status, safe_name(project_id))
            )
        ok = cur.rowcount > 0
        con.close()
        return ok

    def delete(self, project_id: str) -> bool:
        """Radera appen OCH dess delningar i samma transaktion.

        ⚠️ Delningarna låg tidigare kvar (upptäckt 2026-10-16). Sara delade sin app
        med en kollega, en admin godkände, och två dagar senare byggde hon om appen som en
        ny och raderade den gamla. Delningen stod kvar som "godkänd" mot ett id som inte
        fanns — kollegan kom inte in, och Sara trodde att allt var klart. Godkända
        delningar flyttas till `share_history` så att ägaren kan få dem föreslagna igen."""
        pid = safe_name(project_id)
        con = self._conn()
        with con:
            app = con.execute("SELECT owner_email, title FROM apps WHERE project_id=?",
                              (pid,)).fetchone()
            if app:
                self._arkivera_delningar(con, pid, app["owner_email"], app["title"], "appen raderad")
            cur = con.execute("DELETE FROM apps WHERE project_id=?", (pid,))
            con.execute("DELETE FROM samlingsregler WHERE project_id=?", (pid,))
            con.execute("DELETE FROM approller WHERE project_id=?", (pid,))
        ok = cur.rowcount > 0
        con.close()
        return ok

    @staticmethod
    def _arkivera_delningar(con, pid: str, agare: str | None, titel: str | None, varfor: str) -> int:
        """Flytta appens godkända delningar till historiken och ta bort alla dess delningar."""
        rader = con.execute("SELECT * FROM shares WHERE project_id=?", (pid,)).fetchall()
        nu = _iso(_now())
        for r in rader:
            if r["status"] == "approved":
                con.execute(
                    "INSERT INTO share_history(owner_email,email,project_id,title,approved_at,"
                    "removed_at,reason) VALUES(?,?,?,?,?,?,?)",
                    ((agare or r["requested_by"] or "").strip().lower() or None, r["email"], pid,
                     titel, r["decided_at"], nu, varfor),
                )
        con.execute("DELETE FROM shares WHERE project_id=?", (pid,))
        return len(rader)

    def foraldralosa_delningar(self) -> list[dict]:
        """Delningar vars app inte längre finns i registret."""
        con = self._conn()
        rader = [dict(r) for r in con.execute(
            "SELECT s.* FROM shares s LEFT JOIN apps a ON a.project_id = s.project_id "
            "WHERE a.project_id IS NULL ORDER BY s.requested_at").fetchall()]
        con.close()
        return rader

    def stada_foraldralosa_delningar(self) -> int:
        """Engångsstädning: flytta föräldralösa delningar till historiken. Ägaren är okänd
        (appen är borta), så den som begärde delningen räknas som ägare."""
        con = self._conn()
        n = 0
        with con:
            for pid in {r["project_id"] for r in con.execute(
                    "SELECT s.project_id FROM shares s LEFT JOIN apps a "
                    "ON a.project_id = s.project_id WHERE a.project_id IS NULL").fetchall()}:
                n += self._arkivera_delningar(con, pid, None, None, "föräldralös, städad")
        con.close()
        return n

    def tidigare_mottagare(self, agare: str | None, utom_app: str | None = None,
                           hoppa_over_befintliga: bool = True) -> list[dict]:
        """Personer som `agare` tidigare fått en delning GODKÄND för — på en annan app,
        nu eller förr. Underlag för förslaget "dela även denna?". Utelämnar ägaren själv
        och den som redan har en delning (oavsett status) på `utom_app`."""
        mail = (agare or "").strip().lower()
        if not mail:
            return []
        pid = safe_name(utom_app) if utom_app else ""
        con = self._conn()
        rader = con.execute(
            "SELECT s.email AS email, a.title AS title, s.decided_at AS senast "
            "FROM shares s JOIN apps a ON a.project_id = s.project_id "
            "WHERE LOWER(COALESCE(a.owner_email,'')) = ? AND s.status = 'approved' "
            "AND s.project_id <> ? "
            "UNION ALL "
            "SELECT email, title, COALESCE(approved_at, removed_at) AS senast FROM share_history "
            "WHERE LOWER(COALESCE(owner_email,'')) = ? AND project_id <> ?",
            (mail, pid, mail, pid)).fetchall()
        redan: set[str] = set()
        if pid and hoppa_over_befintliga:
            redan = {r["email"] for r in con.execute(
                "SELECT email FROM shares WHERE project_id=?", (pid,)).fetchall()}
        con.close()
        per_person: dict[str, dict] = {}
        for r in rader:
            e = (r["email"] or "").strip().lower()
            if not e or e == mail or e in redan:
                continue
            tidigare = per_person.get(e)
            if not tidigare or (r["senast"] or "") > (tidigare["senast"] or ""):
                per_person[e] = {"email": e, "app": r["title"], "senast": r["senast"]}
        return sorted(per_person.values(), key=lambda d: d["senast"] or "", reverse=True)

    def antal_delningar(self) -> dict[str, dict]:
        """{project_id: {'aktiva': n, 'vantar': n}} — för korten i Mina appar."""
        con = self._conn()
        ut: dict[str, dict] = {}
        for r in con.execute("SELECT project_id, status, COUNT(*) AS n FROM shares "
                             "GROUP BY project_id, status").fetchall():
            d = ut.setdefault(r["project_id"], {"aktiva": 0, "vantar": 0})
            if r["status"] == "approved":
                d["aktiva"] = r["n"]
            elif r["status"] == "pending":
                d["vantar"] = r["n"]
        con.close()
        return ut

    def sweep_idle(self, ttl_hours: float) -> list[str]:
        """Arkivera appar som inte setts på ttl_hours. Returnerar arkiverade id:n."""
        cutoff = _iso(_now() - timedelta(hours=ttl_hours))
        con = self._conn()
        rows = con.execute(
            "SELECT project_id FROM apps WHERE status='active' AND last_seen <= ?", (cutoff,)
        ).fetchall()
        with con:
            con.execute(
                "UPDATE apps SET status='archived' WHERE status='active' AND last_seen <= ?",
                (cutoff,),
            )
        con.close()
        return [r["project_id"] for r in rows]

    # ---- F-43: delning med admin-godkännande --------------------------------

    def request_share(self, project_id: str, email: str, requested_by: str | None) -> dict:
        """Ägaren begär att appen delas till `email`. Status = pending tills admin beslutar."""
        pid = safe_name(project_id)
        mail = (email or "").strip().lower()
        if not mail or "@" not in mail:
            raise ValueError("Ogiltig e-postadress.")
        con = self._conn()
        with con:
            con.execute(
                "INSERT INTO shares(project_id,email,status,requested_by,requested_at) "
                "VALUES(?,?,'pending',?,?) "
                "ON CONFLICT(project_id,email) DO UPDATE SET "
                "status='pending', requested_by=excluded.requested_by, "
                "requested_at=excluded.requested_at, decided_by=NULL, decided_at=NULL",
                (pid, mail, (requested_by or "").strip().lower() or None, _iso(_now())),
            )
            row = con.execute(
                "SELECT * FROM shares WHERE project_id=? AND email=?", (pid, mail)
            ).fetchone()
        con.close()
        return dict(row)

    def list_shares(self, project_id: str | None = None, status: str | None = None) -> list[dict]:
        q, args = "SELECT * FROM shares WHERE 1=1", []
        if project_id:
            q += " AND project_id=?"
            args.append(safe_name(project_id))
        if status:
            q += " AND status=?"
            args.append(status)
        con = self._conn()
        out = [dict(r) for r in con.execute(q + " ORDER BY requested_at DESC", args).fetchall()]
        con.close()
        return out

    def overlat(self, project_id: str, ny_agare: str, gammal_agare: str | None) -> dict | None:
        """Flytta ÄGARSKAPET av appen till `ny_agare` — behörigheten, inte bara ansvaret.

        Rapporterat 2026-09-23: en app hade fått ny systemägare i AI-registret, men
        mottagaren kunde fortfarande bara öppna den. Registret bär ANSVARET; det är
        `owner_email` här som bär RÄTTEN att redigera, dela, publicera och radera —
        och den gick inte att flytta alls. Appar kunde skapas men aldrig lämnas över.

        Den tidigare ägaren får en godkänd delning tillbaka: en överlåtelse ska flytta
        ansvaret, inte stänga dörren för den som byggde appen. Vill man verkligen ut,
        tar den nya ägaren bort delningen.
        """
        pid = safe_name(project_id)
        ny = (ny_agare or "").strip().lower()
        if not ny or "@" not in ny:
            raise ValueError("Ogiltig e-postadress.")
        gammal = (gammal_agare or "").strip().lower()
        con = self._conn()
        with con:
            finns = con.execute("SELECT 1 FROM apps WHERE project_id=?", (pid,)).fetchone()
            if not finns:
                con.close()
                return None
            con.execute("UPDATE apps SET owner_email=? WHERE project_id=?", (ny, pid))
            # Den nya ägaren behöver ingen delning längre — den vore bara brus i listan.
            con.execute("DELETE FROM shares WHERE project_id=? AND email=?", (pid, ny))
            if gammal and gammal != ny:
                con.execute(
                    "INSERT INTO shares(project_id,email,status,requested_by,requested_at,"
                    "decided_by,decided_at) VALUES(?,?,'approved',?,?,?,?) "
                    "ON CONFLICT(project_id,email) DO UPDATE SET status='approved', "
                    "decided_by=excluded.decided_by, decided_at=excluded.decided_at",
                    (pid, gammal, gammal, _iso(_now()), gammal, _iso(_now())),
                )
            row = con.execute("SELECT * FROM apps WHERE project_id=?", (pid,)).fetchone()
        con.close()
        return dict(row) if row else None

    def list_delade_med(self, email: str | None, status: str | None = None) -> list[dict]:
        """Appar som är DELADE med `email` (godkända delningar) — inte ens egna.

        Rapporterat 2026-09-21: en app delades, mottagaren godkändes, åtkomsten var
        grön i varje grind — och ändå såg hon ingenting i Mina appar. Orsaken var att
        listan bara frågade efter `owner_email`; en delning gav rätt att ÖPPNA appen,
        men appen fanns ingenstans att öppna ifrån. Man måste ha fått länken skickad
        till sig, vilket gör delningsfunktionen nästan verkningslös."""
        mail = (email or "").strip().lower()
        if not mail:
            return []
        q = ("SELECT a.*, s.decided_at AS delad_tid FROM apps a "
             "JOIN shares s ON s.project_id = a.project_id "
             "WHERE s.email = ? AND s.status = 'approved' "
             "AND LOWER(COALESCE(a.owner_email,'')) <> ?")
        args: list[str] = [mail, mail]
        if status:
            q += " AND a.status = ?"
            args.append(status)
        con = self._conn()
        out = [dict(r) for r in con.execute(q + " ORDER BY a.last_seen DESC", args).fetchall()]
        con.close()
        return out

    def decide_share(self, share_id: int, approve: bool, decided_by: str | None = None) -> dict | None:
        """Admin godkänner/nekar en delningsbegäran."""
        con = self._conn()
        with con:
            con.execute(
                "UPDATE shares SET status=?, decided_by=?, decided_at=? WHERE id=?",
                ("approved" if approve else "denied",
                 (decided_by or "").strip().lower() or "admin", _iso(_now()), share_id),
            )
            row = con.execute("SELECT * FROM shares WHERE id=?", (share_id,)).fetchone()
        con.close()
        return dict(row) if row else None

    def revoke_share(self, project_id: str, email: str) -> bool:
        con = self._conn()
        with con:
            cur = con.execute(
                "DELETE FROM shares WHERE project_id=? AND email=?",
                (safe_name(project_id), (email or "").strip().lower()),
            )
        ok = cur.rowcount > 0
        con.close()
        return ok

    # ---- F-45: publik/intern -------------------------------------------------
    #
    # Att lägga ut något från kommunen öppet på internet är ett publiceringsbeslut,
    # inte en teknisk inställning. Därför samma fyra-ögon-mönster som delning:
    # ägaren begär, en admin godkänner. Först då blir appen läsbar utan inloggning.

    # Åtkomstnivåer (2026-10-13). Ordningen är viktig: en nivå längre till höger släpper
    # in fler. Att HÖJA kräver en admins godkännande och gäller en begränsad period;
    # att SÄNKA får ägaren/admin göra direkt — det kan bara göra appen mer stängd.
    NIVAER = ("intern", "organisationen", "publik")
    PERIODER = (3, 6, 12)   # månader

    # Får appen ligga publikt med sin dataklass? Sätts i _common, som kan läsa project.md.
    far_vara_publik = None

    def atkomstniva(self, project_id: str, nu: datetime | None = None) -> str:
        """Den nivå som GÄLLER just nu: 'intern', 'organisationen' eller 'publik'. Har perioden
        gått ut faller appen tillbaka till intern utan att någon behöver göra något —
        fail-closed. Okänd app eller okänt värde räknas som intern.

        Publik kräver dessutom öppen dataklass (2026-11-03). Ett ombygge kan höja klassen
        långt efter att publiceringen godkänts, och då stängs appen här, på den enda plats
        alla vägar passerar."""
        niva = self._beslutad_niva(project_id, nu)
        if niva == "publik" and self.far_vara_publik and not self.far_vara_publik(project_id):
            return "intern"
        return niva

    def publik_stoppad(self, project_id: str) -> bool:
        """Godkänd som publik och perioden gäller, men dataklassen håller den stängd."""
        return (self._beslutad_niva(project_id) == "publik"
                and self.atkomstniva(project_id) != "publik")

    def _beslutad_niva(self, project_id: str, nu: datetime | None = None) -> str:
        a = self.get(project_id)
        if not a:
            return "intern"
        niva = (a.get("visibility") or "intern").strip().lower()
        if niva not in self.NIVAER:
            return "intern"
        till = a.get("atkomst_till")
        if niva != "intern" and till:
            try:
                if (nu or _now()) > datetime.fromisoformat(till):
                    return "intern"
            except ValueError:
                return "intern"      # otolkbart slutdatum ska aldrig se ut som "för evigt"
        return niva

    def is_public(self, project_id: str) -> bool:
        """Är appen nåbar utan inloggning just nu? Fail-closed."""
        return self.atkomstniva(project_id) == "publik"

    def request_publish(self, project_id: str, requested_by: str | None,
                        niva: str = "publik", manader: int = 12) -> dict | None:
        """Ägaren begär en högre nivå för en period. Ändrar INGEN åtkomst — bara ett önskemål."""
        pid = safe_name(project_id)
        if not self.get(pid):
            return None
        if niva not in ("organisationen", "publik"):
            raise ValueError("Nivån måste vara 'organisationen' eller 'publik'.")
        if manader not in self.PERIODER:
            raise ValueError(f"Perioden måste vara {', '.join(map(str, self.PERIODER))} månader.")
        con = self._conn()
        with con:
            con.execute(
                "UPDATE apps SET publish_status='pending', publish_requested_by=?, "
                "publish_requested_at=?, publish_decided_by=NULL, publish_decided_at=NULL, "
                "publish_level=?, publish_months=? WHERE project_id=?",
                ((requested_by or "").strip().lower() or None, _iso(_now()), niva, manader, pid),
            )
        con.close()
        return self.get(pid)

    def decide_publish(self, project_id: str, approve: bool, decided_by: str | None) -> dict | None:
        """Admin godkänner eller avslår. Godkänt → den begärda nivån, till och med
        slutdatumet. Avslag ELLER återkallande → intern (fail-closed).

        En begäran från före nivåerna (publish_level saknas) tolkas som 'publik' i 12
        månader — så som knappen beskrevs när begäran gjordes."""
        pid = safe_name(project_id)
        a = self.get(pid)
        if not a:
            return None
        if approve:
            niva = a.get("publish_level") or "publik"
            manader = int(a.get("publish_months") or 12)
            till = _iso(_now() + timedelta(days=round(manader * 30.44)))
        else:
            niva, till = "intern", None
        con = self._conn()
        with con:
            con.execute(
                "UPDATE apps SET visibility=?, atkomst_till=?, publish_status=?, publish_decided_by=?, "
                "publish_decided_at=? WHERE project_id=?",
                (niva, till, "approved" if approve else "denied",
                 (decided_by or "").strip().lower() or None, _iso(_now()), pid),
            )
        con.close()
        return self.get(pid)

    def sank_atkomst(self, project_id: str, niva: str, av: str | None) -> dict | None:
        """Sänk nivån direkt (ägare/admin, inget godkännande). Höjning går bara via begäran."""
        pid = safe_name(project_id)
        if not self.get(pid):
            return None
        if niva not in self.NIVAER:
            raise ValueError("Okänd nivå.")
        nu = self.atkomstniva(pid)
        if self.NIVAER.index(niva) >= self.NIVAER.index(nu):
            raise ValueError("Det här kan bara sänka åtkomsten. Begär en högre nivå i stället.")
        con = self._conn()
        with con:
            con.execute(
                "UPDATE apps SET visibility=?, atkomst_till=CASE WHEN ?='intern' THEN NULL "
                "ELSE atkomst_till END, publish_decided_by=?, publish_decided_at=? WHERE project_id=?",
                (niva, niva, (av or "").strip().lower() or None, _iso(_now()), pid),
            )
        con.close()
        return self.get(pid)

    def list_publish_requests(self, status: str | None = "pending") -> list[dict]:
        con = self._conn()
        if status:
            rows = con.execute(
                "SELECT * FROM apps WHERE publish_status=? ORDER BY publish_requested_at DESC",
                (status,)).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM apps WHERE publish_status IS NOT NULL "
                "ORDER BY publish_requested_at DESC").fetchall()
        con.close()
        return [dict(r) for r in rows]

    def has_access(self, project_id: str, email: str | None) -> bool:
        """Åtkomstregel (F-43): appar utan registrerad ägare är öppna för alla
        inloggade (bakåtkompatibelt med F-40-piloten). Har appen en ägare krävs
        att e-posten är ägarens eller en av admin GODKÄND delning (fail-closed)."""
        a = self.get(project_id)
        if not a:
            return False
        owner = (a.get("owner_email") or "").strip().lower()
        if not owner:
            return True
        mail = (email or "").strip().lower()
        if not mail:
            return False
        if mail == owner:
            return True
        # Hela organisationen (2026-10-13): alla inloggade med stadskonto, så länge perioden gäller.
        if adresser.ar_org_mejl(mail) and self.atkomstniva(project_id) in ("organisationen", "publik"):
            return True
        con = self._conn()
        row = con.execute(
            "SELECT 1 FROM shares WHERE project_id=? AND email=? AND status='approved'",
            (safe_name(project_id), mail),
        ).fetchone()
        con.close()
        return bool(row)

    # ---- Behörighet per post (2026-11-20) -------------------------------------------
    def regel_for(self, project_id: str, samling: str) -> str:
        """Regeln för en samling. Ingen rad = `delad`. Ett okänt värde returneras som det
        är; anroparen nekar då (fail-closed)."""
        con = self._conn()
        row = con.execute(
            "SELECT regel FROM samlingsregler WHERE project_id=? AND samling=?",
            (safe_name(project_id), safe_name(samling)),
        ).fetchone()
        con.close()
        return row["regel"] if row else "delad"

    def regler(self, project_id: str) -> dict[str, str]:
        con = self._conn()
        rows = con.execute(
            "SELECT samling, regel FROM samlingsregler WHERE project_id=? ORDER BY samling",
            (safe_name(project_id),),
        ).fetchall()
        con.close()
        return {r["samling"]: r["regel"] for r in rows}

    def satt_regel(self, project_id: str, samling: str, regel: str, av: str | None) -> None:
        """`delad` tar bort raden, så att samlingen beter sig exakt som utan regel."""
        pid, sam = safe_name(project_id), safe_name(samling)
        con = self._conn()
        with con:
            if regel == "delad":
                con.execute("DELETE FROM samlingsregler WHERE project_id=? AND samling=?",
                            (pid, sam))
            else:
                con.execute(
                    "INSERT INTO samlingsregler(project_id,samling,regel,satt_av,satt_at) "
                    "VALUES(?,?,?,?,?) ON CONFLICT(project_id,samling) DO UPDATE SET "
                    "regel=excluded.regel, satt_av=excluded.satt_av, satt_at=excluded.satt_at",
                    (pid, sam, regel, (av or "").strip().lower() or None, _iso(_now())),
                )
        con.close()

    def roller(self, project_id: str) -> list[dict]:
        con = self._conn()
        rows = con.execute(
            "SELECT email, roll, se_alla, hantera FROM approller WHERE project_id=? "
            "ORDER BY roll, email", (safe_name(project_id),),
        ).fetchall()
        con.close()
        return [{"email": r["email"], "roll": r["roll"], "se_alla": bool(r["se_alla"]),
                 "hantera": bool(r["hantera"])} for r in rows]

    def satt_roll(self, project_id: str, email: str, roll: str, se_alla: bool, hantera: bool,
                  av: str | None) -> None:
        con = self._conn()
        with con:
            con.execute(
                "INSERT INTO approller(project_id,email,roll,se_alla,hantera,satt_av,satt_at) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(project_id,email) DO UPDATE SET "
                "roll=excluded.roll, se_alla=excluded.se_alla, hantera=excluded.hantera, "
                "satt_av=excluded.satt_av, satt_at=excluded.satt_at",
                (safe_name(project_id), email.strip().lower(), roll.strip(), int(bool(se_alla)),
                 int(bool(hantera)), (av or "").strip().lower() or None, _iso(_now())),
            )
        con.close()

    def ta_bort_roll(self, project_id: str, email: str) -> bool:
        con = self._conn()
        with con:
            cur = con.execute("DELETE FROM approller WHERE project_id=? AND email=?",
                              (safe_name(project_id), (email or "").strip().lower()))
        con.close()
        return cur.rowcount > 0

    def rattigheter(self, project_id: str, email: str | None) -> dict:
        """Personens rättigheter i appen: ägaren har alltid båda. Admin hanteras av anroparen."""
        mail = (email or "").strip().lower()
        a = self.get(project_id) or {}
        if mail and mail == (a.get("owner_email") or "").strip().lower():
            return {"roller": ["ägare"], "se_alla": True, "hantera": True}
        if not mail:
            return {"roller": [], "se_alla": False, "hantera": False}
        con = self._conn()
        row = con.execute(
            "SELECT roll, se_alla, hantera FROM approller WHERE project_id=? AND email=?",
            (safe_name(project_id), mail),
        ).fetchone()
        con.close()
        if not row:
            return {"roller": [], "se_alla": False, "hantera": False}
        return {"roller": [row["roll"]], "se_alla": bool(row["se_alla"]),
                "hantera": bool(row["hantera"])}
