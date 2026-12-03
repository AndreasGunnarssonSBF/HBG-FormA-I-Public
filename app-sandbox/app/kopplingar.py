"""Kopplingar — server-side hämtning från externa källor till EN apps ./data (pilot 2026-10-05).

Behovet (en förvaltning i piloten): en panel som visar trafik (Matomo), sök (Google Search Console)
och nyhetsbrev (Ungapped) tillsammans. En FormA(I)-app får inte anropa internet själv
(CSP `connect-src 'self'`) och ska aldrig bära en nyckel. Därför:

    nyckel (servern) → kopplingen hämtar varje natt → appens ./data/<samling> → appen läser

* **Nycklarna** ligger som filer i en skrivskyddad katalog (`kopplingar_hemligheter`,
  monterad från värdens `secrets/kopplingar/`) — aldrig i repo, compose eller webbläsare.
* **Konfigurationen** (`config/kopplingar.yaml`) bestäms av oss i repot: vilken källa, vilken
  app, vems ansvar, vilken dataklass. En koppling landar `aktiv: false`.
* **Bara sammanställd statistik.** Varje post passerar `rensa()`: fält som heter som en
  personuppgift tas bort, och värden som ser ut som e-post eller personnummer skrivs över.
  Det är ett skyddsnät — adaptrarna hämtar ändå bara summor.
* **Klassen följer med.** En koppling med klass `intern` får inte skriva i en app som är
  `öppen` (den kan publiceras utåt). Personuppgift/känslig tas inte emot alls i piloten.
* **Ingen dubblett.** Varje post har ett `nyckel`-fält; finns posten uppdateras den.

Körs av cron på värden: `scripts/kopplingar.sh` → `python -m app.kopplingar_kor`.
"""
from __future__ import annotations

import asyncio
import os
import re
from datetime import date, datetime, timezone

import yaml

from . import formaidata_client as hd
from . import kopplingskallor as kallor
from ._common import _dataklass, reg
from .config import settings

KLASSER = ["öppen", "intern", "personuppgift", "känslig"]
TILLATNA_KLASSER = ("öppen", "intern")        # piloten: bara sammanställd, ej personuppgift
STATUS_SAMLING = "koppling_status"
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
_HEMLIGHET = re.compile(r"^[A-Za-z0-9._-]{1,80}$")

# Skyddsnätet. Fältnamn som betyder en person, och värden som ser ut som en.
_PII_FALT = re.compile(r"(?i)(e-?post|email|mail|namn|name|telefon|phone|personnummer|ssn|"
                       r"\bip\b|ip_?adress|visitor_?id|kund_?id|subscriber|prenumerant|mottagare_?adress|adress)")
_PII_VARDE = [re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), re.compile(r"\b(19|20)?\d{6}[-+]?\d{4}\b")]
_TILLATNA_FALT = {"nyckel", "sida", "sokord", "kalla", "enhet", "kampanj", "kampanjnamn", "amne"}


def las_konfig(sokvag: str | None = None) -> tuple[list[dict], list[str]]:
    """Alla kopplingar, validerade. (giltiga, fel) — en trasig rad stoppar inte de andra."""
    sokvag = sokvag or settings.kopplingar_config
    try:
        with open(sokvag, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except OSError:
        return [], []
    giltiga, fel = [], []
    for i, k in enumerate(data.get("kopplingar") or []):
        try:
            giltiga.append(validera(k))
        except ValueError as e:
            fel.append(f"kopplingar[{i}]: {e}")
    return giltiga, fel


def validera(k) -> dict:
    if not isinstance(k, dict):
        raise ValueError("är inte en mappning")
    fel = []
    kid = str(k.get("id") or "")
    if not _ID.match(kid):
        fel.append("id saknas eller har otillåtna tecken")
    if k.get("typ") not in kallor.KALLOR:
        fel.append(f"typ måste vara en av {', '.join(kallor.KALLOR)}")
    if "@" not in str(k.get("agare") or ""):
        fel.append("agare (e-post) saknas — någon ska ansvara för kopplingen")
    klass = str(k.get("klass") or "")
    if klass not in TILLATNA_KLASSER:
        fel.append(f"klass måste vara {' eller '.join(TILLATNA_KLASSER)} — kopplingar hämtar bara sammanställd statistik")
    if not _HEMLIGHET.match(str(k.get("hemlighet") or "")):
        fel.append("hemlighet (filnamnet i hemlighetskatalogen) saknas")
    aktiv = bool(k.get("aktiv", False))
    if aktiv and not k.get("app"):
        fel.append("en aktiv koppling måste ha en app")
    if fel:
        raise ValueError(f"{kid or '?'}: " + "; ".join(fel))
    return {"id": kid, "typ": k["typ"], "aktiv": aktiv, "app": str(k.get("app") or ""),
            "agare": str(k["agare"]).lower(), "klass": klass, "hemlighet": str(k["hemlighet"]),
            "samling_prefix": str(k.get("samling_prefix") or f"{k['typ']}_"),
            "installningar": dict(k.get("installningar") or {})}


def hemlighet(namn: str) -> str:
    p = os.path.join(settings.kopplingar_hemligheter, namn)
    try:
        with open(p, encoding="utf-8") as fh:
            v = fh.read().strip()
    except OSError as e:
        raise kallor.KallFel(f"hemligheten '{namn}' finns inte i hemlighetskatalogen") from e
    if not v:
        raise kallor.KallFel(f"hemligheten '{namn}' är tom")
    return v


def rensa(post: dict) -> tuple[dict, int]:
    """Skyddsnätet: (tvättad post, antal borttagna/överskrivna fält)."""
    ut, antal = {}, 0
    for k, v in post.items():
        # En summa är ingen person: "antal_prenumeranter: 1200" är just den statistik vi vill ha.
        if k.startswith("antal_") and isinstance(v, (int, float)) and not isinstance(v, bool):
            ut[k] = v
            continue
        if k not in _TILLATNA_FALT and _PII_FALT.search(k):
            antal += 1
            continue
        if isinstance(v, str) and any(m.search(v) for m in _PII_VARDE):
            ut[k] = "[borttaget]"
            antal += 1
            continue
        ut[k] = v
    return ut, antal


def klass_ok(koppling: dict) -> str | None:
    """None = ok, annars ett begripligt fel. Appens klass måste vara minst kopplingens."""
    app_klass = _dataklass(koppling["app"])
    if app_klass in ("oppen",):
        app_klass = "öppen"
    if app_klass in ("kanslig",):
        app_klass = "känslig"
    if not app_klass:
        return f"appen {koppling['app']} är inte klassad än — bygg och klassa den först"
    if KLASSER.index(app_klass) < KLASSER.index(koppling["klass"]):
        return (f"appen är klassad '{app_klass}' men kopplingens data är '{koppling['klass']}' — "
                "en öppen app kan publiceras utåt, så den får inte ta emot intern data")
    return None


async def _skriv(app: dict, samling: str, poster: list[dict], ersatt: bool) -> dict:
    """Uppdatera posten med samma nyckel, skapa annars. Ögonblicksbilder: ta bort det som föll bort."""
    pid, key = app["project_id"], app["project_key"]
    status, svar = await hd.proxy("GET", pid, samling, key, params={"limit": "1000"})
    befintliga = {}
    if status == 200 and isinstance(svar, dict):
        befintliga = {(r.get("data") or {}).get("nyckel"): r["id"] for r in svar.get("records") or []}
    skapade = uppdaterade = borttagna = 0
    for p in poster:
        if p["nyckel"] in befintliga:
            await hd.proxy("PUT", pid, f"{samling}/{befintliga[p['nyckel']]}", key, json_body=p)
            uppdaterade += 1
        else:
            await hd.proxy("POST", pid, samling, key, json_body=p)
            skapade += 1
    if ersatt:
        nya = {p["nyckel"] for p in poster}
        for nyckel, rid in befintliga.items():
            if nyckel not in nya:
                await hd.proxy("DELETE", pid, f"{samling}/{rid}", key)
                borttagna += 1
    return {"skapade": skapade, "uppdaterade": uppdaterade, "borttagna": borttagna}


async def kor(koppling: dict, idag: date | None = None, *, torr: bool = False,
              http: kallor.Http = kallor.standard_http, hamta_hemlighet=hemlighet) -> dict:
    """Kör EN koppling. Returnerar en rapport; kastar aldrig (fel hamnar i rapporten)."""
    idag = idag or date.today()
    rap: dict = {"id": koppling["id"], "typ": koppling["typ"], "app": koppling["app"], "ok": False,
                 "samlingar": {}, "rensade_falt": 0, "fel": "", "torr": torr}
    app = reg.get(koppling["app"]) if koppling["app"] else None
    if not app or not app.get("project_key"):
        rap["fel"] = f"appen {koppling['app'] or '(ingen)'} finns inte eller saknar datalager"
        return rap
    rap["fel"] = klass_ok(koppling) or ""
    if rap["fel"]:
        return rap
    try:
        hemligt = hamta_hemlighet(koppling["hemlighet"])
        data = await asyncio.to_thread(kallor.KALLOR[koppling["typ"]], koppling["installningar"], hemligt, idag, http)
    except kallor.KallFel as e:
        rap["fel"] = str(e)
    except Exception as e:  # noqa: BLE001 — en trasig källa får inte fälla de andra
        rap["fel"] = f"{koppling['typ']}: oväntat fel ({type(e).__name__})"
    if rap["fel"]:
        if not torr:
            await _status(app, koppling, rap)
        return rap
    for namn, poster in data.items():
        tvattade = []
        for p in poster:
            t, n = rensa(p)
            rap["rensade_falt"] += n
            tvattade.append({**t, "koppling": koppling["id"]})
        samling = f"{koppling['samling_prefix']}{namn}"
        rap["samlingar"][samling] = {"poster": len(tvattade)}
        if not torr:
            rap["samlingar"][samling].update(await _skriv(app, samling, tvattade, namn in kallor.ERSATTS))
    rap["ok"] = True
    if not torr:
        await _status(app, koppling, rap)
    return rap


async def _status(app: dict, koppling: dict, rap: dict) -> None:
    """En statuspost per koppling i appens data — så appen kan visa "uppdaterad i natt"
    eller att hämtningen misslyckades, i stället för att visa gamla siffror som nya."""
    post = {"nyckel": koppling["id"], "koppling": koppling["id"], "typ": koppling["typ"],
            "ok": rap["ok"], "fel": rap["fel"][:300],
            "senast": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "samlingar": {k: v.get("poster", 0) for k, v in rap["samlingar"].items()}}
    await _skriv(app, STATUS_SAMLING, [post], ersatt=False)
