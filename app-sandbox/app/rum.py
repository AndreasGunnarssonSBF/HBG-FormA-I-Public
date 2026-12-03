"""Rum: en avgränsad yta i en app där bara INBJUDNA kan läsa och skriva (`./rum`).

Bakgrund (2026-10-20, en pilotanvändare): en retroapp där alla inbjudna skriver lappar från sin
egen dator, lapparna är dolda tills värden visar dem, och allt raderas efter en tid.

Varför det inte går med `./data`: data-proxyn släpper in ALLA som har åtkomst till appen
och skiljer inte på poster. En app som är öppen för hela organisationen hade alltså låtit vem som
helst med stadskonto hämta alla teams lappar — oavsett vad appen visar på skärmen. En
inbjudan eller ett "dolt läge" i appens egen kod är en gardin, inte ett lås. Här är det
SERVERN som avgör:

  * **Medlemskap.** Värden (den som skapar rummet) och de inbjudna. Andra får 404 — vi
    avslöjar inte ens att rummet finns.
  * **Länkläge (2026-11-17, opt-in per rum).** Värden kan skapa rummet med `lank: true`.
    Då får rummet en hemlig `lankkod` (128 bitar), och den som är inloggad, har åtkomst
    till appen OCH har koden kan gå med (`ga_med`) och blir då medlem. Fel kod, stängd
    länk eller utgånget rum ser ut exakt som "finns inte". Värden kan stänga länken
    (befintliga medlemmar finns kvar) eller rotera koden. Bara värden ser koden och
    medlemmarnas adresser — de som gått med via länk ser inte varandra. Varför: en pilotanvändare
    ville dela EN länk i Teams utan att samla in adresser (rummet skapades med tom
    inbjudningslista → alla deltagare fick 404). Plan: PLAN_rum_lanklage.md.
  * **Författare.** Servern stämplar vem som skrev en post. Bara författaren kan ändra den;
    författaren eller värden kan ta bort den.
  * **Anonymitet.** Andra medlemmar ser INTE vem som skrivit en post — bara `egen: true`
    på ens egna. Uppgiftsminimering: en retrolapp behöver inte ett namn för att vara
    användbar, och ärligheten blir större utan.
  * **Dolt läge.** När rummet är `dolt` ser var och en bara sina egna poster (och hur
    många andra som skrivit). Värden byter till `visat` när det är dags.
  * **Gallring.** Varje rum har ett slutdatum (`RUM_GALLRING_DAGAR`, 30). Rummet och allt i
    det raderas då — det finns ingen förlängning. Fristen beslutades 2026-10-20
    och ska bekräftas av dataskyddssamordnaren.

`tillstand` är värdens fält (t.ex. sammanställningen) som alla medlemmar kan läsa.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from .config import settings

LAGEN = ("dolt", "visat")
MAX_INBJUDNA = 100
MAX_POST_TECKEN = 4000
MAX_POSTER = 2000
MAX_TILLSTAND_TECKEN = 60000
MAX_NAMN = 120


class RumFel(ValueError):
    """Användarfel (422). Saknas/inte medlem ger None från uppslagen i stället."""


def _frist_dagar() -> int:
    try:
        return max(1, int(os.environ.get("RUM_GALLRING_DAGAR", "30")))
    except ValueError:
        return 30


def _nu() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d: datetime) -> str:
    return d.isoformat(timespec="seconds")


def _sokvag() -> str:
    return os.path.join(settings.apps_dir, "_rum.db")


def _con() -> sqlite3.Connection:
    con = sqlite3.connect(_sokvag())
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(
        """CREATE TABLE IF NOT EXISTS rum(
               id TEXT PRIMARY KEY, project_id TEXT NOT NULL, namn TEXT NOT NULL,
               vard TEXT NOT NULL, lage TEXT NOT NULL, tillstand TEXT,
               skapad TEXT NOT NULL, raderas TEXT NOT NULL);
           CREATE TABLE IF NOT EXISTS rum_medlem(
               rum_id TEXT NOT NULL REFERENCES rum(id) ON DELETE CASCADE,
               email TEXT NOT NULL, PRIMARY KEY(rum_id, email));
           CREATE TABLE IF NOT EXISTS rum_post(
               id TEXT PRIMARY KEY,
               rum_id TEXT NOT NULL REFERENCES rum(id) ON DELETE CASCADE,
               av TEXT NOT NULL, data TEXT NOT NULL, skapad TEXT NOT NULL, andrad TEXT);
           CREATE INDEX IF NOT EXISTS rum_app ON rum(project_id);
           CREATE INDEX IF NOT EXISTS rum_post_rum ON rum_post(rum_id);"""
    )
    # Länkläget kom 2026-11-17. Rum som fanns innan får NULL = länken av (oförändrade).
    if "lankkod" not in {c["name"] for c in con.execute("PRAGMA table_info(rum)")}:
        con.execute("ALTER TABLE rum ADD COLUMN lankkod TEXT")
        con.commit()
    return con


def _ny_kod() -> str:
    return secrets.token_urlsafe(16)   # 128 bitar — går inte att gissa sig fram till


def _mail(e: str | None) -> str:
    return (e or "").strip().lower()


def _rensa_inbjudna(inbjudna, vard: str) -> list[str]:
    if inbjudna is None:
        return []
    if not isinstance(inbjudna, list):
        raise RumFel("Inbjudna ska vara en lista med e-postadresser.")
    ut: list[str] = []
    for e in inbjudna:
        m = _mail(str(e))
        if not m:
            continue
        if "@" not in m or " " in m:
            raise RumFel(f"Ogiltig e-postadress: {e}")
        if m != vard and m not in ut:
            ut.append(m)
    if len(ut) > MAX_INBJUDNA:
        raise RumFel(f"Högst {MAX_INBJUDNA} inbjudna per rum.")
    return ut


def _json(data, tak: int, vad: str) -> str:
    try:
        s = json.dumps(data, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        raise RumFel(f"{vad} går inte att spara som JSON.") from e
    if len(s) > tak:
        raise RumFel(f"{vad} är för stort (högst {tak} tecken).")
    return s


def _rad_till_rum(con, r, email: str) -> dict:
    medlemmar = [m["email"] for m in con.execute(
        "SELECT email FROM rum_medlem WHERE rum_id=? ORDER BY email", (r["id"],))]
    ar_vard = r["vard"] == email
    return {
        "id": r["id"], "namn": r["namn"], "vard": r["vard"], "ar_vard": ar_vard,
        # Bara värden ser vilka som är med och länkkoden. Annars hade alla som gått med via
        # länk sett varandras e-postadresser — och kunnat dela koden vidare utan att värden vet.
        "inbjudna": medlemmar if ar_vard else [], "antal_medlemmar": len(medlemmar) + 1,
        "lank": r["lankkod"] is not None,
        "lankkod": r["lankkod"] if ar_vard else None,
        "lage": r["lage"],
        "tillstand": json.loads(r["tillstand"]) if r["tillstand"] else None,
        "skapad": r["skapad"], "raderas": r["raderas"],
    }


def _medlemsrad(con, project_id: str, rum_id: str, email: str):
    """Rummet om `email` är värd eller inbjuden och rummet inte gått ut — annars None."""
    if not email:
        return None
    r = con.execute("SELECT * FROM rum WHERE id=? AND project_id=?", (rum_id, project_id)).fetchone()
    if not r or r["raderas"] <= _iso(_nu()):
        return None
    if r["vard"] == email:
        return r
    ok = con.execute("SELECT 1 FROM rum_medlem WHERE rum_id=? AND email=?", (rum_id, email)).fetchone()
    return r if ok else None


# ---- Rummet ----------------------------------------------------------------

def skapa(project_id: str, vard: str, namn: str, inbjudna=None, dolt: bool = True,
          lank: bool = False) -> dict:
    vard = _mail(vard)
    if not vard:
        raise RumFel("Du måste vara inloggad för att skapa ett rum.")
    namn = (namn or "").strip()[:MAX_NAMN] or "Namnlöst rum"
    medlemmar = _rensa_inbjudna(inbjudna, vard)
    nu = _nu()
    rid = uuid.uuid4().hex[:16]
    con = _con()
    with con:
        con.execute("INSERT INTO rum(id,project_id,namn,vard,lage,tillstand,skapad,raderas,lankkod) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (rid, project_id, namn, vard, "dolt" if dolt else "visat", None,
                     _iso(nu), _iso(nu + timedelta(days=_frist_dagar())),
                     _ny_kod() if lank else None))
        con.executemany("INSERT INTO rum_medlem(rum_id,email) VALUES(?,?)",
                        [(rid, m) for m in medlemmar])
        r = con.execute("SELECT * FROM rum WHERE id=?", (rid,)).fetchone()
        ut = _rad_till_rum(con, r, vard)
    con.close()
    return ut


def lista(project_id: str, email: str) -> list[dict]:
    email = _mail(email)
    if not email:
        return []
    con = _con()
    rader = con.execute(
        "SELECT DISTINCT r.* FROM rum r LEFT JOIN rum_medlem m ON m.rum_id = r.id "
        "WHERE r.project_id=? AND r.raderas > ? AND (r.vard=? OR m.email=?) "
        "ORDER BY r.skapad DESC", (project_id, _iso(_nu()), email, email)).fetchall()
    ut = [_rad_till_rum(con, r, email) for r in rader]
    con.close()
    return ut


def hamta(project_id: str, rum_id: str, email: str) -> dict | None:
    email = _mail(email)
    con = _con()
    r = _medlemsrad(con, project_id, rum_id, email)
    ut = _rad_till_rum(con, r, email) if r else None
    con.close()
    return ut


def ga_med(project_id: str, rum_id: str, email: str, kod) -> dict | None:
    """Gå med i ett rum via länken. None (= 404) vid fel kod, stängd länk eller utgånget
    rum — samma svar som "finns inte", så att ingenting går att räkna upp."""
    email = _mail(email)
    if not email or not isinstance(kod, str) or not kod:
        return None
    con = _con()
    r = con.execute("SELECT * FROM rum WHERE id=? AND project_id=?", (rum_id, project_id)).fetchone()
    if (not r or r["raderas"] <= _iso(_nu()) or not r["lankkod"]
            or not secrets.compare_digest(kod.encode(), r["lankkod"].encode())):
        con.close()
        return None
    if r["vard"] != email and not con.execute(
            "SELECT 1 FROM rum_medlem WHERE rum_id=? AND email=?", (rum_id, email)).fetchone():
        antal = con.execute("SELECT COUNT(*) FROM rum_medlem WHERE rum_id=?", (rum_id,)).fetchone()[0]
        if antal >= MAX_INBJUDNA:
            con.close()
            raise RumFel(f"Rummet är fullt (högst {MAX_INBJUDNA} deltagare).")
        with con:
            con.execute("INSERT OR IGNORE INTO rum_medlem(rum_id,email) VALUES(?,?)", (rum_id, email))
    ut = _rad_till_rum(con, r, email)
    con.close()
    return ut


def uppdatera(project_id: str, rum_id: str, email: str, *, namn=None, inbjudna=None,
              lage=None, tillstand=None, satt_tillstand: bool = False,
              lank=None, ny_lank: bool = False) -> dict | None:
    """Bara värden. None = finns inte / inte medlem. RumFel om en medlem som inte är värd försöker.

    `lank=False` stänger länken (de som redan gått med finns kvar), `lank=True` öppnar den,
    `ny_lank=True` byter kod så att den gamla länken slutar släppa in NYA deltagare.
    OBS: `inbjudna` ersätter HELA medlemslistan — även de som gått med via länk."""
    email = _mail(email)
    con = _con()
    r = _medlemsrad(con, project_id, rum_id, email)
    if not r:
        con.close()
        return None
    if r["vard"] != email:
        con.close()
        raise PermissionError("Bara värden kan ändra rummet.")
    with con:
        if namn is not None:
            con.execute("UPDATE rum SET namn=? WHERE id=?",
                        ((str(namn).strip()[:MAX_NAMN] or r["namn"]), rum_id))
        if lage is not None:
            if lage not in LAGEN:
                raise RumFel("Läget ska vara 'dolt' eller 'visat'.")
            con.execute("UPDATE rum SET lage=? WHERE id=?", (lage, rum_id))
        if satt_tillstand:
            con.execute("UPDATE rum SET tillstand=? WHERE id=?",
                        (None if tillstand is None else _json(tillstand, MAX_TILLSTAND_TECKEN, "Tillståndet"),
                         rum_id))
        if inbjudna is not None:
            medlemmar = _rensa_inbjudna(inbjudna, r["vard"])
            con.execute("DELETE FROM rum_medlem WHERE rum_id=?", (rum_id,))
            con.executemany("INSERT INTO rum_medlem(rum_id,email) VALUES(?,?)",
                            [(rum_id, m) for m in medlemmar])
        if lank is False:
            con.execute("UPDATE rum SET lankkod=NULL WHERE id=?", (rum_id,))
        elif ny_lank or (lank is True and not r["lankkod"]):
            con.execute("UPDATE rum SET lankkod=? WHERE id=?", (_ny_kod(), rum_id))
        ny = con.execute("SELECT * FROM rum WHERE id=?", (rum_id,)).fetchone()
        ut = _rad_till_rum(con, ny, email)
    con.close()
    return ut


def radera(project_id: str, rum_id: str, email: str) -> bool | None:
    """Bara värden. Tar bort rummet och ALLT i det. None = finns inte / inte medlem."""
    email = _mail(email)
    con = _con()
    r = _medlemsrad(con, project_id, rum_id, email)
    if not r:
        con.close()
        return None
    if r["vard"] != email:
        con.close()
        raise PermissionError("Bara värden kan ta bort rummet.")
    with con:
        con.execute("DELETE FROM rum WHERE id=?", (rum_id,))
    con.close()
    return True


# ---- Posterna --------------------------------------------------------------

def _post_ut(p, email: str) -> dict:
    # `av` lämnas ALDRIG ut — inte ens till värden. Se modulens docstring.
    return {"id": p["id"], "data": json.loads(p["data"]), "egen": p["av"] == email,
            "skapad": p["skapad"], "andrad": p["andrad"]}


def poster(project_id: str, rum_id: str, email: str) -> dict | None:
    email = _mail(email)
    con = _con()
    r = _medlemsrad(con, project_id, rum_id, email)
    if not r:
        con.close()
        return None
    rader = con.execute("SELECT * FROM rum_post WHERE rum_id=? ORDER BY skapad, id",
                        (rum_id,)).fetchall()
    con.close()
    if r["lage"] == "dolt":
        egna = [_post_ut(p, email) for p in rader if p["av"] == email]
        return {"lage": "dolt", "poster": egna, "dolda": len(rader) - len(egna),
                "skribenter": len({p["av"] for p in rader})}
    return {"lage": "visat", "poster": [_post_ut(p, email) for p in rader], "dolda": 0,
            "skribenter": len({p["av"] for p in rader})}


def lagg_post(project_id: str, rum_id: str, email: str, data) -> dict | None:
    email = _mail(email)
    s = _json(data, MAX_POST_TECKEN, "Posten")
    con = _con()
    r = _medlemsrad(con, project_id, rum_id, email)
    if not r:
        con.close()
        return None
    antal = con.execute("SELECT COUNT(*) FROM rum_post WHERE rum_id=?", (rum_id,)).fetchone()[0]
    if antal >= MAX_POSTER:
        con.close()
        raise RumFel(f"Rummet är fullt ({MAX_POSTER} poster).")
    pid = uuid.uuid4().hex[:16]
    with con:
        con.execute("INSERT INTO rum_post(id,rum_id,av,data,skapad) VALUES(?,?,?,?,?)",
                    (pid, rum_id, email, s, _iso(_nu())))
        p = con.execute("SELECT * FROM rum_post WHERE id=?", (pid,)).fetchone()
    con.close()
    return _post_ut(p, email)


def andra_post(project_id: str, rum_id: str, post_id: str, email: str, data) -> dict | None:
    email = _mail(email)
    s = _json(data, MAX_POST_TECKEN, "Posten")
    con = _con()
    r = _medlemsrad(con, project_id, rum_id, email)
    p = con.execute("SELECT * FROM rum_post WHERE id=? AND rum_id=?", (post_id, rum_id)).fetchone() if r else None
    if not p:
        con.close()
        return None
    if p["av"] != email:
        con.close()
        raise PermissionError("Bara den som skrev posten kan ändra den.")
    with con:
        con.execute("UPDATE rum_post SET data=?, andrad=? WHERE id=?", (s, _iso(_nu()), post_id))
        p = con.execute("SELECT * FROM rum_post WHERE id=?", (post_id,)).fetchone()
    con.close()
    return _post_ut(p, email)


def radera_post(project_id: str, rum_id: str, post_id: str, email: str) -> bool | None:
    email = _mail(email)
    con = _con()
    r = _medlemsrad(con, project_id, rum_id, email)
    p = con.execute("SELECT * FROM rum_post WHERE id=? AND rum_id=?", (post_id, rum_id)).fetchone() if r else None
    if not p:
        con.close()
        return None
    if p["av"] != email and r["vard"] != email:
        con.close()
        raise PermissionError("Bara den som skrev posten eller värden kan ta bort den.")
    with con:
        con.execute("DELETE FROM rum_post WHERE id=?", (post_id,))
    con.close()
    return True


# ---- Gallring --------------------------------------------------------------

def gallra(nu: datetime | None = None, torr: bool = False) -> int:
    """Radera rum (och deras poster) vars slutdatum passerat. Körs av paminnelser_kor.
    `torr=True` räknar bara."""
    if not os.path.exists(_sokvag()):
        return 0
    grans = _iso(nu or _nu())
    con = _con()
    if torr:
        n = con.execute("SELECT COUNT(*) FROM rum WHERE raderas <= ?", (grans,)).fetchone()[0]
    else:
        with con:
            n = con.execute("DELETE FROM rum WHERE raderas <= ?", (grans,)).rowcount
    con.close()
    return n


def radera_appens_rum(project_id: str) -> int:
    """När en app raderas försvinner dess rum också."""
    if not os.path.exists(_sokvag()):
        return 0
    con = _con()
    with con:
        n = con.execute("DELETE FROM rum WHERE project_id=?", (project_id,)).rowcount
    con.close()
    return n
