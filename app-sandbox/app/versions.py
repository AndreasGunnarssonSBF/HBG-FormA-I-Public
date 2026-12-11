"""Versionshistorik per app — en ögonblicksbild vid varje lyckat bygge, och en väg
tillbaka när modellen förstört något som fungerade.

Varför modulen finns: både källkoden och bygget SKRIVS ÖVER vid varje bygge
(`_write_source` tömmer `_build/`, `on_done` gör rmtree på `dist/`). Utan den här
modulen finns bara senaste versionen — en misslyckad iteration är oåterkallelig.

Vad som sparas per version: `src/` (källkoden som byggdes, utan node_modules) och
`dist/` (det som faktiskt serverades). Att spara BÅDA är poängen — en återgång blir
då en filkopiering i stället för ett nytt bygge, alltså omedelbar och den kan inte
misslyckas i byggsteget. Bara att bygga om src igen hade gett samma osäkerhet som
användaren ville komma undan.

Historiken är additiv: en återgång raderar ingenting utan lägger den återställda
koden överst som en NY version. Man kan därför ångra sin ångring. Numreringen är
strikt växande och återanvänds aldrig.

Bäst-ansträngning: ett fel här får ALDRIG fälla ett bygge som lyckats. Anroparen
loggar och går vidare.
"""
from __future__ import annotations

import json
import os
import shutil
import time

# Behåll de N senaste versionerna per app. Äldre gallras vid varje ny snapshot —
# UTOM de som användaren sparat (se markera()). Höjt från 10 till 30 2026-10-12:
# arbetsytan bygger automatiskt efter varje ändring, plus upp till tre lagningsförsök,
# så tio versioner räckte bara ett par ändringar bakåt (rapporterat av en användare).
MAX_VERSIONS = 30
# Tak för hur många versioner man kan spara. Annars blir "spara" ett sätt att stänga
# av gallringen helt.
MAX_SPARADE = 10

# Tak för en enskild ögonblicksbild (src + dist). Över detta hoppas den över helt —
# hellre ingen version än en halv som inte går att återställa.
MAX_SNAPSHOT_BYTES = 40 * 1024 * 1024

# node_modules cachas i _build/ mellan bygg och är inte källkod; dist-varianterna
# hör inte hemma i en källkodskopia.
_SRC_IGNORE = shutil.ignore_patterns("node_modules", "dist", "build", "out", ".git", ".cache", ".npm-cache")


def ta_bort_lankar(katalog: str) -> int:
    """Ta bort alla symboliska länkar under `katalog` (länkarna själva, aldrig målen).

    Bygget kör appens egen kod (vite.config m.m.) i byggboxen. Den koden kan lägga en länk i
    dist/ som pekar på något i app-sandbox, t.ex. /apps eller /proc/self/environ. Länken är
    ofarlig i byggboxen men löses upp här, där andra appars data och tjänstens hemligheter
    finns. En riktig app behöver aldrig länkar i sitt bygge. Returnerar antalet borttagna."""
    n = 0
    for rot, kataloger, filer in os.walk(katalog):   # followlinks=False: följ aldrig en länk
        for namn in list(kataloger) + filer:
            p = os.path.join(rot, namn)
            if not os.path.islink(p):
                continue
            try:
                os.unlink(p)
            except (IsADirectoryError, PermissionError):
                os.rmdir(p)                           # Windows: katalogkoppling
            if namn in kataloger:
                kataloger.remove(namn)
            n += 1
    return n


def kopiera_utan_lankar(kalla: str, dst: str, ignore=None, dirs_exist_ok: bool = False) -> None:
    """copytree som aldrig följer symboliska länkar: de kopieras som länkar och tas sedan
    bort ur kopian. Standardläget (symlinks=False) kopierar i stället det länken pekar på."""
    shutil.copytree(kalla, dst, symlinks=True, ignore=ignore, dirs_exist_ok=dirs_exist_ok)
    ta_bort_lankar(dst)


def _replace(src: str, dst: str) -> None:
    """os.replace med omförsök. En katalog kan vara tillfälligt låst (indexerare,
    filsynk) — då ska versionen inte tyst utebli, vilket är precis vad ett enda
    försök gav under utveckling."""
    for foersoek in range(3):
        try:
            os.replace(src, dst)
            return
        except OSError:
            if foersoek == 2:
                raise
            time.sleep(0.05 * (foersoek + 1))


def _versions_dir(apps_dir: str, project_id: str) -> str:
    return os.path.join(apps_dir, project_id, "versions")


def _version_dir(apps_dir: str, project_id: str, n: int) -> str:
    return os.path.join(_versions_dir(apps_dir, project_id), str(n))


def _existing_numbers(apps_dir: str, project_id: str) -> list[int]:
    base = _versions_dir(apps_dir, project_id)
    if not os.path.isdir(base):
        return []
    out: list[int] = []
    for name in os.listdir(base):
        if name.isdigit() and os.path.isdir(os.path.join(base, name)):
            out.append(int(name))
    return sorted(out)


def _tree_bytes(path: str) -> int:
    total = 0
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = [d for d in dirnames if d not in ("node_modules", ".git", ".cache", ".npm-cache")]
        for fn in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, fn))
            except OSError:
                continue
    return total


def _count_files(path: str) -> int:
    n = 0
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = [d for d in dirnames if d not in ("node_modules", ".git", ".cache", ".npm-cache")]
        n += len(filenames)
    return n


def _read_meta(apps_dir: str, project_id: str, n: int) -> dict:
    p = os.path.join(_version_dir(apps_dir, project_id, n), "meta.json")
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _prune(apps_dir: str, project_id: str) -> None:
    """Behåll de MAX_VERSIONS senaste. Gallringen är tyst — en app som byggts
    hundra gånger ska inte fylla disken med hundra dist-kopior."""
    nums = [n for n in _existing_numbers(apps_dir, project_id)
            if not _read_meta(apps_dir, project_id, n).get("sparad")]
    for n in nums[:-MAX_VERSIONS] if len(nums) > MAX_VERSIONS else []:
        shutil.rmtree(_version_dir(apps_dir, project_id, n), ignore_errors=True)


def markera(apps_dir: str, project_id: str, n: int, sparad: bool, namn: str = "") -> dict:
    """Spara (eller släpp) en version. En sparad version gallras aldrig och kan få ett
    eget namn ("Fungerande innan jag la till frågor"). Det är användarens sätt att säga
    "den här vill jag kunna komma tillbaka till" — oavsett hur många byggen som följer."""
    p = os.path.join(_version_dir(apps_dir, project_id, n), "meta.json")
    if not os.path.isfile(p):
        return {"ok": False, "error": f"Version {n} finns inte."}
    meta = _read_meta(apps_dir, project_id, n)
    if sparad and not meta.get("sparad"):
        antal = sum(1 for m in _existing_numbers(apps_dir, project_id)
                    if _read_meta(apps_dir, project_id, m).get("sparad"))
        if antal >= MAX_SPARADE:
            return {"ok": False, "error": f"Du kan spara högst {MAX_SPARADE} versioner. "
                                          "Släpp en äldre sparad version först."}
    meta["sparad"] = bool(sparad)
    meta["namn"] = (namn or "").strip()[:80] if sparad else ""
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    _replace(tmp, p)
    return {"ok": True, "version": n, "sparad": meta["sparad"], "namn": meta["namn"]}


def snapshot(apps_dir: str, project_id: str, src_dir: str, dist_dir: str,
             note: str = "", author: str = "") -> dict:
    """Spara källkod + bygge som en ny version. Returnerar versionsposten, eller
    {'skipped': <skäl>} när det inte gick — anroparen ska inte behöva bry sig."""
    if not os.path.isdir(dist_dir):
        return {"skipped": "inget bygge att spara"}

    size = _tree_bytes(dist_dir) + (_tree_bytes(src_dir) if os.path.isdir(src_dir) else 0)
    if size > MAX_SNAPSHOT_BYTES:
        return {"skipped": "appen är för stor för versionshistorik"}

    nums = _existing_numbers(apps_dir, project_id)
    n = (nums[-1] + 1) if nums else 1
    vdir = _version_dir(apps_dir, project_id, n)
    tmp = vdir + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)

    try:
        os.makedirs(tmp, exist_ok=True)
        if os.path.isdir(src_dir):
            kopiera_utan_lankar(src_dir, os.path.join(tmp, "src"), ignore=_SRC_IGNORE)
        kopiera_utan_lankar(dist_dir, os.path.join(tmp, "dist"))
        meta = {
            "version": n,
            "created_at": time.time(),
            "note": (note or "").strip()[:300],
            "author": (author or "").strip().lower()[:200],
            "files": _count_files(os.path.join(tmp, "src")) if os.path.isdir(os.path.join(tmp, "src")) else 0,
            "bytes": size,
        }
        with open(os.path.join(tmp, "meta.json"), "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=2)
        # Byt in katalogen sist: en avbruten kopiering lämnar aldrig en halv version
        # som listningen tror är återställbar.
        _replace(tmp, vdir)
    except OSError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return {"skipped": f"kunde inte spara versionen: {e}"}

    _prune(apps_dir, project_id)
    return meta


def list_versions(apps_dir: str, project_id: str) -> list[dict]:
    """Nyast först. Den översta versionen är den som är live just nu."""
    out: list[dict] = []
    for n in _existing_numbers(apps_dir, project_id):
        meta = _read_meta(apps_dir, project_id, n)
        meta.setdefault("version", n)
        meta["restorable"] = os.path.isdir(os.path.join(_version_dir(apps_dir, project_id, n), "dist"))
        out.append(meta)
    out.sort(key=lambda m: m.get("version", 0), reverse=True)
    if out:
        out[0]["current"] = True
    return out


def restore(apps_dir: str, project_id: str, n: int, src_dir: str, dist_dir: str,
            author: str = "") -> dict:
    """Återställ version n till live. Historiken behålls: den återställda koden
    läggs överst som en ny version, så att återgången själv går att ångra.

    node_modules i src_dir lämnas orört (bygg-cache, inte källkod)."""
    vdir = _version_dir(apps_dir, project_id, n)
    v_src, v_dist = os.path.join(vdir, "src"), os.path.join(vdir, "dist")
    if not os.path.isdir(v_dist):
        return {"ok": False, "error": f"Version {n} går inte att återställa."}

    try:
        # Källkod: rensa allt utom node_modules, lägg tillbaka versionens filer.
        if os.path.isdir(v_src):
            os.makedirs(src_dir, exist_ok=True)
            for name in os.listdir(src_dir):
                if name == "node_modules":
                    continue
                p = os.path.join(src_dir, name)
                shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)
            kopiera_utan_lankar(v_src, src_dir, dirs_exist_ok=True)

        # Bygget: skriv till sidan om och byt in, så appen aldrig står utan dist.
        staging = dist_dir + ".restore"
        shutil.rmtree(staging, ignore_errors=True)
        kopiera_utan_lankar(v_dist, staging)
        old = dist_dir + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if os.path.isdir(dist_dir):
            _replace(dist_dir, old)
        _replace(staging, dist_dir)
        shutil.rmtree(old, ignore_errors=True)
    except OSError as e:
        return {"ok": False, "error": f"Återställningen misslyckades: {e}"}

    meta = snapshot(apps_dir, project_id, src_dir, dist_dir,
                    note=f"Återställd från version {n}", author=author)
    return {"ok": True, "restored_from": n, "version": meta.get("version")}
