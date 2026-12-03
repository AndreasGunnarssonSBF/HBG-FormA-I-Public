"""Larm när en app gör något som motsäger sin egen klassning.

Beställarens inriktning 2026-09-10: *"använd öppna lanen så mycket som möjligt, och
stäng om vi ser att appen gör något konstigt."* Verktyget för att stänga fanns redan
(`POST /apps/{id}/archive`) — det som saknades var att någon **ser** det. Det byggde på
att en människa råkade titta.

Signalen vi larmar på är avsiktligt smal: **en motsägelse.** Appen är klassad `öppen`
eller `intern` — alltså "inga personuppgifter" — men dess trafik mot molnet innehåller
personuppgifter. Det är inte en gissning om att appen är "konstig"; det är skillnaden
mellan vad den påstod och vad den gör.

⚠️ Vi lagrar bara TYPER och ANTAL, aldrig värdena. Ett larm om personuppgifter får inte
självt bli ett register över personuppgifter.

⚠️ ARKIVERAR INTE av sig självt som standard. `APP_AUTO_ARCHIVE_ON_PII=true` slår på
det. Skälet står i `project_ai_felfixare`-mönstret: automatik som ändrar drift ska vara
avstängd tills någon medvetet vill ha den. En falsk positiv skulle här släcka en app en
lärare står och använder.
"""
from __future__ import annotations

import json
import os
import time

_FIL = "_pii_larm.json"
# Hur många träffar innan appen föreslås/arkiveras. 1 räcker för att LARMA; tröskeln
# gäller den automatiska åtgärden, så ett enstaka klipp-och-klistra inte släcker appen.
TROSKEL = max(1, int(os.environ.get("APP_PII_ARCHIVE_THRESHOLD", "3")))
AUTO_ARKIVERA = os.environ.get("APP_AUTO_ARCHIVE_ON_PII", "").strip().lower() in (
    "1", "true", "ja", "yes")


def _sokvag(apps_dir: str) -> str:
    return os.path.join(apps_dir, _FIL)


def _las_allt(apps_dir: str) -> dict:
    try:
        with open(_sokvag(apps_dir), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001 — saknad/trasig fil → tomt läge, aldrig krasch
        return {}


def _skriv_allt(apps_dir: str, data: dict) -> None:
    p = _sokvag(apps_dir)
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, p)          # atomiskt: en halvskriven fil skulle nolla historiken


def registrera(apps_dir: str, project_id: str, dataklass: str | None,
               entiteter: dict[str, int]) -> dict:
    """Bokför ett fynd. Returnerar postens nya läge, inklusive `bor_arkiveras`."""
    if not entiteter:
        return {}
    allt = _las_allt(apps_dir)
    post = allt.get(project_id) or {"traffar": 0, "typer": {}, "forsta": None, "senaste": None}
    post["traffar"] = int(post.get("traffar", 0)) + 1
    typer = post.get("typer") or {}
    for typ, antal in entiteter.items():
        typer[typ] = int(typer.get(typ, 0)) + int(antal)
    post["typer"] = typer
    nu = time.time()
    post["forsta"] = post.get("forsta") or nu
    post["senaste"] = nu
    post["dataklass"] = dataklass
    post["bor_arkiveras"] = post["traffar"] >= TROSKEL
    allt[project_id] = post
    _skriv_allt(apps_dir, allt)
    return post


def flaggade(apps_dir: str) -> list[dict]:
    """Alla appar med fynd, nyast först — underlaget för admin-sidan."""
    allt = _las_allt(apps_dir)
    ut = [{"project_id": pid, **(post or {})} for pid, post in allt.items()]
    ut.sort(key=lambda p: p.get("senaste") or 0, reverse=True)
    return ut


def rensa(apps_dir: str, project_id: str) -> bool:
    """Nolla en app (efter att en människa tittat och bedömt den som ofarlig)."""
    allt = _las_allt(apps_dir)
    if project_id not in allt:
        return False
    del allt[project_id]
    _skriv_allt(apps_dir, allt)
    return True


def klass_lovar_inga_personuppgifter(dataklass: str | None) -> bool:
    """`öppen`/`intern` betyder 'inga personuppgifter'. Är appen redan klassad
    personuppgift/känslig är PII i trafiken förväntat och inget att larma om.

    None är inte 'ja' — en app utan klass har inte lovat något alls. Vad vi GÖR med det
    avgörs av `bor_larma` nedan."""
    return (dataklass or "").strip().lower() in ("öppen", "oppen", "intern")


def bor_larma(dataklass: str | None) -> bool:
    """Ska PII i den här appens trafik larma?

    Ja när klassen lovar inga personuppgifter — och ja när klassen är **okänd**.

    ⚠️ Att tiga om oklassade appar hade varit den farligaste tolkningen: en app som
    aldrig fick en klass kunde då skicka personuppgifter i evighet utan ett ljud, och
    det är precis det larmet finns för att fånga. Larmet BLOCKERAR ingenting, så priset
    för en onödig träff är en rad i en lista — priset för en missad är en läcka.
    """
    if dataklass is None or not str(dataklass).strip():
        return True
    return klass_lovar_inga_personuppgifter(dataklass)
