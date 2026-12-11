"""Utkastläge — ändringar syns först för byggaren, och blir live när hen publicerar.

Varför (2026-10-12, en pilotanvändare): arbetsytan bygger automatiskt efter varje ändring, och
förut skrev varje bygge rakt över `dist/` — alltså den app som kollegorna använder. Den
som provade sig fram ändrade därmed i en app andra hade öppen, och hade inget sätt att
säga "nu är jag nöjd".

Nu finns två lägen på disken per app:

    <app>/_utkast/   det senaste bygget — förhandsvisningen, bara ägaren ser det
    <app>/dist/      det PUBLICERADE — det alla andra ser på /app/<id>/

Bygget skriver till `_utkast/`. `publicera()` kopierar utkastet till `dist/` (atomiskt,
så appen aldrig står utan bygge) och märker den version i historiken som blev live.

Bakåtkompatibelt: en app utan `_utkast/` (allt som byggdes före utkastläget) visar sin
publicerade version i förhandsvisningen och har inga opublicerade ändringar.
"""
from __future__ import annotations

import json
import os
import shutil
import time

from . import versions

UTKAST = "_utkast"


def utkast_dir(apps_dir: str, project_id: str) -> str:
    return os.path.join(apps_dir, project_id, UTKAST)


def live_dir(apps_dir: str, project_id: str) -> str:
    return os.path.join(apps_dir, project_id, "dist")


def har_utkast(apps_dir: str, project_id: str) -> bool:
    return os.path.isfile(os.path.join(utkast_dir(apps_dir, project_id), "index.html"))


def har_live(apps_dir: str, project_id: str) -> bool:
    return os.path.isfile(os.path.join(live_dir(apps_dir, project_id), "index.html"))


def skriv_utkast(apps_dir: str, project_id: str, out_dir: str) -> str:
    """Lägg ett färdigt bygge i utkastet (byt in atomiskt). Returnerar utkastkatalogen."""
    dst = utkast_dir(apps_dir, project_id)
    _byt_in(out_dir, dst)
    return dst


def _byt_in(kalla: str, dst: str) -> None:
    """Kopiera `kalla` till `dst` utan att `dst` någonsin står tom eller halvskriven."""
    staging = dst + ".ny"
    gammal = dst + ".gammal"
    shutil.rmtree(staging, ignore_errors=True)
    versions.kopiera_utan_lankar(kalla, staging)   # följ aldrig en länk ur bygget
    shutil.rmtree(gammal, ignore_errors=True)
    if os.path.isdir(dst):
        versions._replace(dst, gammal)
    versions._replace(staging, dst)
    shutil.rmtree(gammal, ignore_errors=True)


def _senaste_version(apps_dir: str, project_id: str) -> int | None:
    nums = versions._existing_numbers(apps_dir, project_id)
    return nums[-1] if nums else None


def _markera_publicerad(apps_dir: str, project_id: str, n: int, av: str) -> None:
    p = os.path.join(versions._version_dir(apps_dir, project_id, n), "meta.json")
    if not os.path.isfile(p):
        return
    meta = versions._read_meta(apps_dir, project_id, n)
    meta["publicerad"] = time.time()
    meta["publicerad_av"] = (av or "").strip().lower()[:200]
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    versions._replace(tmp, p)


def publicera(apps_dir: str, project_id: str, av: str = "") -> dict:
    """Gör utkastet live. Den senaste versionen i historiken (= utkastet) märks som publicerad."""
    if not har_utkast(apps_dir, project_id):
        return {"ok": False, "error": "Det finns inget utkast att publicera. Bygg appen först."}
    try:
        _byt_in(utkast_dir(apps_dir, project_id), live_dir(apps_dir, project_id))
    except OSError as e:
        return {"ok": False, "error": f"Publiceringen misslyckades: {e}"}
    n = _senaste_version(apps_dir, project_id)
    if n is not None:
        _markera_publicerad(apps_dir, project_id, n, av)
    return {"ok": True, "version": n}


def status(apps_dir: str, project_id: str) -> dict:
    """Vad ser ägaren, och vad ser alla andra?

    `opublicerat` = det finns ett utkast som inte är publicerat. Utkastet är alltid den
    översta versionen i historiken (varje bygge och varje återgång lägger en ny överst),
    så frågan är om den versionen bär publicerad-märket."""
    utk = har_utkast(apps_dir, project_id)
    live = har_live(apps_dir, project_id)
    nums = versions._existing_numbers(apps_dir, project_id)
    live_version = None
    for n in reversed(nums):
        if versions._read_meta(apps_dir, project_id, n).get("publicerad"):
            live_version = n
            break
    topp = nums[-1] if nums else None
    if not utk:
        opublicerat = False
    elif topp is None:
        opublicerat = True                       # utkast utan historik: aldrig publicerat
    else:
        opublicerat = live_version != topp
    return {
        "har_utkast": utk,
        "har_live": live,
        "opublicerat": opublicerat,
        "utkast_version": topp if utk else None,
        "live_version": live_version,
    }


# ---- Släng utkastet (2026-10-12) ---------------------------------------------------

def _trad_hash(path: str) -> str | None:
    """Fingeravtryck av ett bygge (sökvägar + innehåll). Används för att hitta vilken
    version i historiken som är den publicerade — även för appar som publicerades innan
    versionerna började märkas."""
    import hashlib
    if not os.path.isdir(path):
        return None
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in sorted(os.walk(path)):
        dirnames.sort()
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            h.update(os.path.relpath(full, path).replace(os.sep, "/").encode("utf-8"))
            try:
                with open(full, "rb") as fh:
                    h.update(fh.read())
            except OSError:
                return None
    return h.hexdigest()


def _live_versionen(apps_dir: str, project_id: str) -> int | None:
    """Den version vars bygge ÄR det publicerade. Märkt version först (snabbt), annars den
    nyaste version vars dist/ är identisk med live."""
    nums = versions._existing_numbers(apps_dir, project_id)
    for n in reversed(nums):
        if versions._read_meta(apps_dir, project_id, n).get("publicerad"):
            return n
    live = _trad_hash(live_dir(apps_dir, project_id))
    if live is None:
        return None
    for n in reversed(nums):
        if _trad_hash(os.path.join(versions._version_dir(apps_dir, project_id, n), "dist")) == live:
            return n
    return None


def slang(apps_dir: str, project_id: str, src_dir: str) -> dict:
    """Släng utkastet: förhandsvisningen och källkoden går tillbaka till den publicerade
    versionen. Ingenting raderas ur historiken — det slängda utkastet finns kvar där, så
    man kan ångra sig med "Återgå hit"."""
    if not har_utkast(apps_dir, project_id):
        return {"ok": False, "error": "Det finns inget utkast att slänga."}
    if not har_live(apps_dir, project_id):
        return {"ok": False, "error": "Appen är inte publicerad än, så det finns ingen version att "
                                      "gå tillbaka till. Använd Historik i stället."}
    n = _live_versionen(apps_dir, project_id)
    if n is None:
        return {"ok": False, "error": "Hittar inte källkoden till den publicerade versionen. "
                                      "Använd Historik och \"Återgå hit\" på den version du vill ha."}
    v_src = os.path.join(versions._version_dir(apps_dir, project_id, n), "src")
    try:
        if os.path.isdir(v_src):
            os.makedirs(src_dir, exist_ok=True)
            for name in os.listdir(src_dir):
                if name == "node_modules":          # bygg-cache, inte källkod
                    continue
                p = os.path.join(src_dir, name)
                shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)
            versions.kopiera_utan_lankar(v_src, src_dir, dirs_exist_ok=True)
        # Utan utkast visar förhandsvisningen den publicerade appen (se runtime.serve_utkast).
        shutil.rmtree(utkast_dir(apps_dir, project_id), ignore_errors=True)
    except OSError as e:
        return {"ok": False, "error": f"Det gick inte att slänga utkastet: {e}"}
    if not versions._read_meta(apps_dir, project_id, n).get("publicerad"):
        _markera_publicerad(apps_dir, project_id, n, "")   # äldre app: nu vet vi vilken som är live
    return {"ok": True, "version": n}
