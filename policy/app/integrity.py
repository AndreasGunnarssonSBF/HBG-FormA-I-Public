"""Integritetsvakt — "har något ändrats i plattformen sedan i går?"

Idén (2026-08-31): ett skydd mot intrång och manipulation. Två gånger om
dygnet tas ett FINGERAVTRYCK av plattformens kod och konfiguration. Avviker det från
den godkända baslinjen är antingen (a) en driftsättning gjord — då godkänner du den
nya baslinjen — eller (b) något har ändrats som ingen känner till, och då vill du veta
det samma dag.

Arkitektur (medvetet enkel och utan ny attackyta):

  scripts/integritetsvakt.sh (körs av cron på VÄRDEN, 06:00 + 18:00)
      samlar in: git-commit + ospårade/ändrade filer, hashar av compose-/config-filer,
      docker image-digester, containrars Traefik-labels, hash av .env (aldrig innehåll)
          │  JSON på stdin
          ▼
  docker exec -i policy python -m app.integrity_ingest
      → integrity.ingest(): jämför mot baslinjen, sparar historik, mailar VID AVVIKELSE

Varför inte i policy-containern? Den skulle behöva docker.sock för att se images och
labels — och att montera docker.sock i en webbexponerad tjänst är precis den
container-escape-väg vi inte vill ha. Värden har redan den åtkomsten; policy får bara
en färdig rapport via stdin. Ingen ny port, ingen ny nyckel, inget nytt nätverk.

Lagring: <projects_dir>/_integrity.json — {baseline, historik[]}. Fil-backat och
atomiskt skrivet, samma mönster som reviews.py/consent.py.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from . import mail
from .config import settings
from . import adresser

# Hur många körningar som sparas (2/dygn → ~45 dygn).
HISTORY_MAX = 90


def _store_path() -> str:
    path = os.path.join(settings.projects_dir, "_integrity.json")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return path


def _load() -> dict:
    path = _store_path()
    if not os.path.exists(path):
        return {"baseline": None, "historik": []}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"baseline": None, "historik": []}
        data.setdefault("baseline", None)
        data.setdefault("historik", [])
        return data
    except Exception:  # noqa: BLE001 — korrupt fil ska inte fälla tjänsten
        return {"baseline": None, "historik": []}


def _save(data: dict) -> None:
    path = _store_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- jämförelse -------------------------------------------------------------

def diff(baseline: dict | None, rapport: dict) -> list[dict]:
    """Skillnader mellan baslinjen och en ny rapport, post för post.

    Rapportens `poster` är en platt karta {namn: fingeravtryck} — platt med flit:
    då kan vakten på värden utökas med nya kontroller utan att den här koden
    behöver ändras, och en ny kontroll dyker upp som 'tillagd' i stället för att
    tysta ignoreras."""
    if not baseline:
        return []
    gamla = baseline.get("poster") or {}
    nya = rapport.get("poster") or {}
    ut: list[dict] = []
    for namn in sorted(set(gamla) | set(nya)):
        f, t = gamla.get(namn), nya.get(namn)
        if f == t:
            continue
        if f is None:
            ut.append({"post": namn, "typ": "tillagd", "fran": None, "till": t})
        elif t is None:
            ut.append({"post": namn, "typ": "borttagen", "fran": f, "till": None})
        else:
            ut.append({"post": namn, "typ": "ändrad", "fran": f, "till": t})
    return ut


def ingest(rapport: dict) -> dict:
    """Ta emot en körning från vakten: jämför, spara, mejla vid avvikelse.

    Första körningen har ingen baslinje — då SÄTTS den (och det loggas som
    'baslinje satt'), annars vore vakten tyst i väntan på ett manuellt klick."""
    if not isinstance(rapport.get("poster"), dict) or not rapport["poster"]:
        raise ValueError("Rapporten saknar 'poster' (karta namn → fingeravtryck).")

    data = _load()
    baseline = data.get("baseline")
    avvikelser = diff(baseline, rapport)
    forsta = baseline is None

    # PII-larm (2026-09-10): appar som är klassade öppen/intern men skickat
    # personuppgifter mot molnet. Vakten SAMLAR IN dem, men de är INTE en del av
    # baslinjen och ska aldrig kunna "godkännas bort" — ett larm om en app som
    # missköter sig är inte en driftsättning man kvitterar med en ny normal. De ligger
    # därför i körningen som en egen post, och de utlöser mejl på egen hand.
    pii_larm = [p for p in (rapport.get("pii_larm") or []) if isinstance(p, dict)]

    korning = {
        "tid": _now(),
        "kalla": str(rapport.get("kalla") or "okänd"),
        "antal_poster": len(rapport["poster"]),
        "avvikelser": avvikelser,
        "pii_larm": pii_larm,
        "status": "baslinje satt" if forsta else ("avvikelse" if avvikelser else "oförändrat"),
        "mejlat": False,
    }

    if forsta:
        data["baseline"] = {"satt": _now(), "satt_av": "vakten (första körningen)",
                            "poster": rapport["poster"]}

    # Mejla om NÅGOT av det finns. Tidigare krävdes en baslinje-avvikelse; då hade ett
    # PII-larm på en i övrigt orörd plattform inte gett ett enda mejl — alltså precis
    # det tysta läge vakten finns för att undvika.
    if (avvikelser and not forsta) or pii_larm:
        # Baslinjen står kvar: en avvikelse ska ligga kvar som avvikelse tills en
        # människa godkänner den. Annars skulle en angripares ändring bli den nya
        # normalen vid nästa körning ("baseline drift") och larmet tystna av sig självt.
        ok, notis = _mejla(korning)
        korning["mejlat"] = ok
        korning["mejlnotis"] = notis

    data["historik"] = ([korning] + list(data.get("historik") or []))[:HISTORY_MAX]
    _save(data)
    return korning


def godkann_baslinje(av: str, kommentar: str = "") -> dict:
    """Godkänn senaste körningens tillstånd som ny baslinje (efter en driftsättning).

    Vi bygger den nya baslinjen ur baslinjen + senaste avvikelser, eftersom historiken
    sparar skillnaderna och inte hela rapporten (annars växer filen i onödan)."""
    data = _load()
    historik = data.get("historik") or []
    if not historik:
        raise ValueError("Ingen körning att godkänna än.")
    senaste = historik[0]
    poster = dict((data.get("baseline") or {}).get("poster") or {})
    for a in senaste.get("avvikelser") or []:
        if a["typ"] == "borttagen":
            poster.pop(a["post"], None)
        else:
            poster[a["post"]] = a["till"]
    data["baseline"] = {"satt": _now(), "satt_av": av or "okänd",
                        "kommentar": kommentar.strip(), "poster": poster,
                        "godkand_korning": senaste.get("tid")}
    senaste["godkand"] = True
    senaste["godkand_av"] = av
    _save(data)
    return data["baseline"]


def status() -> dict:
    """Läget för admin-sidan: baslinje, senaste körning, öppna avvikelser."""
    data = _load()
    historik = data.get("historik") or []
    senaste = historik[0] if historik else None
    baseline = data.get("baseline") or {}
    return {
        "baslinje": {k: baseline.get(k) for k in ("satt", "satt_av", "kommentar")}
                    if baseline else None,
        "antal_poster": len(baseline.get("poster") or {}),
        "senaste": senaste,
        "oppna_avvikelser": (senaste or {}).get("avvikelser") or [] if senaste
                            and not senaste.get("godkand") else [],
        # PII-larmen visas ALLTID från senaste körningen — de går inte att godkänna bort
        # som en baslinje. Ett larm försvinner bara när någon kvitterar det i app-sandbox
        # (DELETE /apps/<id>/pii_larm) och nästa körning inte längre ser det.
        "pii_larm": (senaste or {}).get("pii_larm") or [],
        "historik": historik[:30],
        "epost_konfigurerad": epost_konfigurerad(),
    }


# --- e-post -----------------------------------------------------------------
# Återanvänder felfixarens SMTP-variabler (samma stads-SMTP, en uppsättning i .env).
# Mottagare: INTEGRITY_MAIL_TO, annars FIXER_MAIL_TO, annars ADMIN_EMAILS.

def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _mottagare() -> str:
    return _env("INTEGRITY_MAIL_TO") or _env("FIXER_MAIL_TO") or _env("ADMIN_EMAILS")


def epost_konfigurerad() -> bool:
    return bool(_env("FIXER_SMTP_HOST") and _mottagare())


def _mejla(korning: dict) -> tuple[bool, str]:
    """Mejla VID AVVIKELSE (aldrig vid oförändrat — då tystnar larmet i brustaket)."""
    if not epost_konfigurerad():
        return False, "e-post ej konfigurerad (FIXER_SMTP_HOST/INTEGRITY_MAIL_TO saknas)"
    host = _env("FIXER_SMTP_HOST")
    port = int(_env("FIXER_SMTP_PORT", "587") or "587")
    user, pw = _env("FIXER_SMTP_USER"), _env("FIXER_SMTP_PASS")
    avsandare = _env("FIXER_MAIL_FROM") or user
    starttls = _env("FIXER_SMTP_STARTTLS", "true").lower() in ("1", "true", "yes")

    avvikelser = korning.get("avvikelser") or []
    larm = korning.get("pii_larm") or []

    delar: list[str] = [f"Tid: {korning['tid']}\nKälla: {korning['kalla']}\n"]

    if avvikelser:
        rader = [f"- {a['typ'].upper()}: {a['post']}" for a in avvikelser[:40]]
        fler = len(avvikelser) - len(rader)
        if fler > 0:
            rader.append(f"... och {fler} till")
        delar.append(
            "AVVIKELSER MOT BASLINJEN (" + str(len(avvikelser)) + ")\n"
            + "\n".join(rader)
            + "\n\nÄr detta en driftsättning du känner till? Godkänn den nya baslinjen på\n"
              f"{adresser.FORMA}/integritet — annars behöver ändringen utredas.\n"
        )

    if larm:
        # Bara typer och antal — aldrig värdena. Ett mejl om personuppgifter får inte
        # självt bli en läcka (samma regel som i app-sandbox larm.py).
        lrader = []
        for p in larm[:20]:
            typer = ",".join(sorted((p.get("typer") or {}).keys())) or "?"
            lrader.append(f"- {p.get('project_id')} (klass {p.get('dataklass')}): "
                          f"{p.get('traffar')} träffar, typer: {typer}"
                          + ("  ← ÖVER TRÖSKELN" if p.get("bor_arkiveras") else ""))
        fler = len(larm) - len(lrader)
        if fler > 0:
            lrader.append(f"... och {fler} till")
        delar.append(
            "APPAR SOM MOTSÄGER SIN KLASSNING (" + str(len(larm)) + ")\n"
            "Appen är klassad öppen/intern — alltså 'inga personuppgifter' — men har\n"
            "skickat personuppgifter mot molnet.\n\n"
            + "\n".join(lrader)
            + f"\n\nTitta på listan: {adresser.FORMA}/admin (eller GET /apps/_pii_larm).\n"
              "Stäng en app med POST /apps/<id>/archive. Kvittera ett ofarligt larm med\n"
              "DELETE /apps/<id>/pii_larm.\n"
        )

    kropp = "Integritetsvakten har något att rapportera.\n\n" + "\n\n".join(delar)

    if avvikelser and larm:
        amne = (f"FormA(I): {len(avvikelser)} avvikelse(r) + {len(larm)} app(ar) med "
                "personuppgifter")
    elif larm:
        amne = f"FormA(I): {len(larm)} app(ar) skickar personuppgifter trots öppen klass"
    else:
        amne = f"FormA(I): {len(avvikelser)} avvikelse(r) i plattformen"

    # SMTP-koden bor i mail.py — plattformens enda utgaende e-postvag. Domankollen
    # star av: mottagaren kommer ur var egen .env, inte over natet, och ett larm som
    # kan slockna av en felskriven adress ar inget larm.
    return mail.skicka(_mottagare(), amne, kropp, kontrollera_doman=False)
