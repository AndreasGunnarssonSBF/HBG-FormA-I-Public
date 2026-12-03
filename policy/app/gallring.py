"""Gallring — verkställer beslutade gallringsfrister automatiskt.

Regelverket ligger i `config/gallring.yaml` (vad som sparas, hur länge, och var
det ligger). Den här modulen läser det, inventerar vad som faktiskt finns, och
raderar det som passerat sin frist.

TRE SPÄRRAR, alla fail-closed — motorn raderar bara när ALLA tre är uppfyllda:
  1. `aktiverad: true` i konfigurationen (huvudströmbrytare, default false).
  2. `frist_dagar` är satt för uppgiftsslaget (null = beslut saknas → rör inget).
  3. Anroparen begär verkställighet (`torrkorning=False`).
Utan dem inventerar och rapporterar motorn bara. Det är avsiktligt: arkivlagen
gör felaktig radering värre än utebliven radering, och fristerna är
dataskyddssamordnarens beslut — inte utvecklarens.

Poster med tidsstämpel som inte går att tolka BEHÅLLS och räknas separat. En
trasig tidsstämpel får aldrig se ut som "gammal nog att radera".

Körs av scripts/gallring.sh (cron på värden). Varje körning sparas i
<projects_dir>/_gallring.json så att DS-admin kan visa vad som hänt — det är
också dokumentationen till konsekvensbedömningen att gallring sker.
"""
from __future__ import annotations

import fnmatch
import json
import os
import shutil
from datetime import datetime, timedelta, timezone

import httpx
import yaml

from .config import settings

_DEFAULT_POLICY = {
    "version": "0",
    "aktiverad": False,
    "historik_max": 60,
    "uppgiftsslag": [],
}

# Filer i projekt-volymen som ALDRIG får röras av katalog-gallringen, oavsett
# vad som står i konfigurationen. Plattformens egna register ligger här.
_ALLTID_SKYDDAD = ("_*.json", "_*.yaml", "_*.yml")


def _baseline() -> dict:
    """config/gallring.yaml — versionshanterad, read-only i containern."""
    path = os.path.join(settings.config_dir, "gallring.yaml")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            if isinstance(data.get("uppgiftsslag"), list):
                return {**_DEFAULT_POLICY, **data}
        except Exception:  # noqa: BLE001
            pass
    return _DEFAULT_POLICY


def _override_path() -> str:
    """DS-Admins ändringar (<projekt>/_gallring_policy.yaml). Skrivbart."""
    return os.path.join(settings.projects_dir, "_gallring_policy.yaml")


def las_override() -> dict:
    path = _override_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}      # trasigt override → baseline gäller (gallrar inget)


def load_policy() -> dict:
    """Effektiv policy = baseline + DS-Admins override.

    Overriden bär bara BESLUTEN (huvudströmbrytare, frist per uppgiftsslag och
    diarienummer på gallringsbeslutet). Beskrivningar, källor och arkivlags-
    bedömningar ligger kvar i den versionshanterade baseline:en — de är
    dokumentation och ska granskas i en pull request, inte i ett webbformulär."""
    policy = dict(_baseline())
    over = las_override()
    if not over:
        return policy

    if isinstance(over.get("aktiverad"), bool):
        policy["aktiverad"] = over["aktiverad"]

    frister = over.get("frister") if isinstance(over.get("frister"), dict) else {}
    beslut = over.get("arkivbeslut") if isinstance(over.get("arkivbeslut"), dict) else {}
    slag = []
    for s in policy.get("uppgiftsslag") or []:
        s = dict(s)
        sid = s.get("id")
        if sid in frister:
            s["frist_dagar"] = frister[sid]
        if beslut.get(sid):
            s["arkivbeslut"] = beslut[sid]
        slag.append(s)
    policy["uppgiftsslag"] = slag
    policy["_override"] = {"av": over.get("_updated_by"), "tid": over.get("_updated_at")}
    return policy


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_tid(varde) -> datetime | None:
    """Tolka en ISO-tidsstämpel. Returnerar None om den inte går att tolka —
    anroparen ska då BEHÅLLA posten."""
    if not isinstance(varde, str) or not varde.strip():
        return None
    text = varde.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _projekt_fil(namn: str) -> str:
    return os.path.join(settings.projects_dir, namn)


def _senaste_mtime(sokvag: str) -> float:
    """Nyaste ändringstid i ett träd. För en projektkatalog är katalogens egen
    mtime missvisande — en app kan ha ändrats djupt inne utan att roten rörts."""
    senaste = os.path.getmtime(sokvag)
    if os.path.isdir(sokvag):
        for rot, _kataloger, filer in os.walk(sokvag):
            for namn in (*_kataloger, *filer):
                try:
                    senaste = max(senaste, os.path.getmtime(os.path.join(rot, namn)))
                except OSError:
                    continue
    return senaste


def _skyddad(namn: str, monster: list[str]) -> bool:
    return any(fnmatch.fnmatch(namn, m) for m in (*_ALLTID_SKYDDAD, *monster))


# --- de olika källorna -------------------------------------------------------

def _las_json(path: str):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _skriv_json(path: str, data) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _dela_poster(poster: list, tidsfalt: str, grans: datetime | None) -> tuple[list, list, int, str | None]:
    """Dela en lista i (behåll, gallra, antal_okand_tid, äldsta_tid).
    grans=None → inget gallras (frist saknas), allt hamnar i behåll."""
    behall, gallra, okand, aldsta = [], [], 0, None
    for post in poster:
        tid = _parse_tid(post.get(tidsfalt) if isinstance(post, dict) else None)
        if tid is None:
            okand += 1
            behall.append(post)
            continue
        if aldsta is None or tid < aldsta:
            aldsta = tid
        if grans is not None and tid < grans:
            gallra.append(post)
        else:
            behall.append(post)
    return behall, gallra, okand, (aldsta.isoformat(timespec="seconds") if aldsta else None)


def _hantera_json(slag: dict, grans: datetime | None, torrkorning: bool) -> dict:
    """json_lista och json_objekt_lista — samma logik, olika omslag."""
    path = _projekt_fil(slag.get("fil") or "")
    nyckel = slag.get("nyckel")
    rot = _las_json(path)
    if rot is None:
        return {"status": "inget_att_gallra", "antal": 0, "antal_over_frist": 0}

    poster = rot.get(nyckel) if nyckel else rot
    if not isinstance(poster, list):
        return {"status": "fel", "fel": f"{os.path.basename(path)}: förväntade en lista"}

    behall, gallra, okand, aldsta = _dela_poster(poster, slag.get("tidsfalt") or "", grans)
    resultat = {
        "antal": len(poster),
        "antal_over_frist": len(gallra),
        "antal_okand_tid": okand,
        "aldsta": aldsta,
    }
    if grans is None:
        resultat["status"] = "frist_saknas"
    elif not gallra:
        resultat["status"] = "inget_att_gallra"
    elif torrkorning:
        resultat["status"] = "torrkorning"
    else:
        if nyckel:
            rot[nyckel] = behall
            _skriv_json(path, rot)
        else:
            _skriv_json(path, behall)
        resultat["status"] = "gallrad"
        resultat["raderade"] = len(gallra)
    return resultat


def _hantera_katalog(slag: dict, grans: datetime | None, torrkorning: bool) -> dict:
    katalog = slag.get("katalog") or settings.projects_dir
    if not os.path.isdir(katalog):
        return {"status": "inget_att_gallra", "antal": 0, "antal_over_frist": 0}

    skydda = list(slag.get("skydda") or [])
    poster, over_frist, aldsta = 0, [], None
    for namn in sorted(os.listdir(katalog)):
        if _skyddad(namn, skydda):
            continue
        sokvag = os.path.join(katalog, namn)
        poster += 1
        try:
            andrad = datetime.fromtimestamp(_senaste_mtime(sokvag), timezone.utc)
        except OSError:
            continue
        if aldsta is None or andrad < aldsta:
            aldsta = andrad
        if grans is not None and andrad < grans:
            over_frist.append(sokvag)

    resultat = {
        "antal": poster,
        "antal_over_frist": len(over_frist),
        "aldsta": aldsta.isoformat(timespec="seconds") if aldsta else None,
    }
    if grans is None:
        resultat["status"] = "frist_saknas"
    elif not over_frist:
        resultat["status"] = "inget_att_gallra"
    elif torrkorning:
        resultat["status"] = "torrkorning"
        resultat["exempel"] = [os.path.basename(p) for p in over_frist[:5]]
    else:
        raderade = 0
        for sokvag in over_frist:
            try:
                if os.path.isdir(sokvag):
                    shutil.rmtree(sokvag)
                else:
                    os.remove(sokvag)
                raderade += 1
            except OSError:
                continue
        resultat["status"] = "gallrad"
        resultat["raderade"] = raderade
    return resultat


def _hantera_extern(slag: dict, grans: datetime | None,
                    externa_fakta: dict | None) -> dict:
    """Uppgifter som gallras av en ANNAN tjänst (gatewayens databas, n8n, appdata).
    Motorn raderar inget här — den kontrollerar att inställningen finns när en
    frist väl är beslutad. Utan den kontrollen kan en beslutad frist stå på
    papperet i åratal utan att någon gallring sker.

    externa_fakta=None betyder att ingen HAR kunnat kontrollera (t.ex. en
    torrkörning från webbsidan — bara värden ser driftens inställningar). Det är
    inte samma sak som att inställningen saknas, och ska inte larma."""
    if externa_fakta is None:
        return {"status": "extern", "drift_installning": None,
                "notis_kontroll": "kontrolleras av nattkörningen på servern"}
    fakta = externa_fakta.get(slag.get("id") or "")
    resultat = {"status": "extern", "drift_installning": fakta}
    if grans is None:
        resultat["status"] = "frist_saknas"
    elif not fakta:
        resultat["status"] = "atgard_saknas"
        resultat["fel"] = ("frist beslutad men ingen gallringsinställning hittad i "
                           "driften — se `notis` för uppgiftsslaget")
    return resultat


# --- körningen ---------------------------------------------------------------

def _hantera_appfiler(slag: dict, grans: datetime | None, torrkorning: bool) -> dict:
    """Underlag som laddats upp i byggda appar (./files).

    Filerna ligger i datatjänsten, inte i policyns volym, så gallringen beställs av
    app-sandbox (`POST /admin/filgallring`). Beslutet stannar HÄR: fristen kommer ur
    gallring.yaml och torrkörningen ur de tre spärrarna, precis som för allt annat.

    Rapporten ska gå att läsa av en dataskyddssamordnare — därför samma fält som de
    andra källorna, inte app-sandbox råa svar."""
    if grans is None:
        return {"status": "ingen_frist", "antal_over_frist": 0}
    dagar = max(1, int((_now() - grans).total_seconds() // 86400))
    url = (settings.app_sandbox_url or "http://app-sandbox:8090").rstrip("/") + "/admin/filgallring"
    nyckel = settings.app_sandbox_master_key or ""
    try:
        r = httpx.post(url, json={"dagar": dagar, "torrkorning": bool(torrkorning)},
                       headers={"X-Admin-Key": nyckel}, timeout=120)
    except Exception as e:  # noqa: BLE001 — app-sandbox nere får inte fälla körningen
        return {"status": "fel", "fel": f"kunde inte nå app-sandbox: {type(e).__name__}"}
    if r.status_code != 200:
        return {"status": "fel", "fel": f"app-sandbox svarade {r.status_code}"}
    d = r.json()
    return {
        "status": "gallrat" if not torrkorning else "torrkorning",
        "antal_over_frist": len(d.get("gamla") or []),
        "raderade": d.get("raderade", 0),
        "appar_genomsokta": d.get("appar_genomsokta", 0),
        "behallna_otolkbar_tid": d.get("behallna_otolkbar_tid", 0),
        "tak_traffat": d.get("tak_traffat", False),
    }


def _bedom(slag: dict, aktiverad: bool, torrkorning: bool,
           externa_fakta: dict | None) -> dict:
    frist = slag.get("frist_dagar")
    grans = None
    if isinstance(frist, (int, float)) and frist > 0:
        grans = _now() - timedelta(days=float(frist))

    rad = {
        "id": slag.get("id"),
        "namn": slag.get("namn"),
        "kalla": slag.get("kalla"),
        "frist_dagar": frist,
        "atgard": slag.get("atgard") or "ingen",
        "notis": slag.get("notis"),
        "arkivbeslut": slag.get("arkivbeslut"),
    }

    kalla = slag.get("kalla")
    # Spärr 1 + 3: utan huvudströmbrytare eller med torrkörning raderas inget.
    torr = torrkorning or not aktiverad
    if rad["atgard"] != "radera":
        grans = None   # anonymisera/ingen åtgärd är inte byggt — rör aldrig data

    try:
        if kalla == "ingen_lagring":
            rad.update({"status": "ingen_lagring", "antal": 0, "antal_over_frist": 0})
        elif kalla == "extern":
            rad.update(_hantera_extern(slag, grans, externa_fakta))
        elif kalla in ("json_lista", "json_objekt_lista"):
            rad.update(_hantera_json(slag, grans, torr))
        elif kalla == "katalog":
            rad.update(_hantera_katalog(slag, grans, torr))
        elif kalla == "app_filer":
            rad.update(_hantera_appfiler(slag, grans, torr))
        else:
            rad.update({"status": "fel", "fel": f"okänd källa: {kalla!r}"})
    except Exception as e:  # noqa: BLE001 — en trasig post får inte stoppa resten
        rad.update({"status": "fel", "fel": str(e)})
    return rad


def kor(torrkorning: bool = True, externa_fakta: dict | None = None,
        spara: bool = True) -> dict:
    """Inventera (och ev. verkställ) gallring. Returnerar körningsrapporten."""
    policy = load_policy()
    aktiverad = bool(policy.get("aktiverad"))
    rader = [_bedom(s, aktiverad, torrkorning, externa_fakta)
             for s in policy.get("uppgiftsslag") or []]

    korning = {
        "tid": _now().isoformat(timespec="seconds"),
        "version": policy.get("version"),
        "aktiverad": aktiverad,
        "torrkorning": torrkorning or not aktiverad,
        "uppgiftsslag": rader,
        "antal_raderade": sum(int(r.get("raderade") or 0) for r in rader),
        "antal_utan_frist": sum(1 for r in rader if r.get("status") == "frist_saknas"),
        "avvikelser": [r["id"] for r in rader
                       if r.get("status") in ("fel", "atgard_saknas")],
    }
    if spara:
        _spara_korning(korning, int(policy.get("historik_max") or 60))
    return korning


def inventera(externa_fakta: dict | None = None) -> dict:
    """Torrkörning — rapporterar utan att röra data och utan att spara körningen."""
    return kor(torrkorning=True, externa_fakta=externa_fakta, spara=False)


def _store_path() -> str:
    path = os.path.join(settings.projects_dir, "_gallring.json")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return path


def _spara_korning(korning: dict, historik_max: int) -> None:
    path = _store_path()
    try:
        data = _las_json(path) or {}
    except Exception:  # noqa: BLE001
        data = {}
    if not isinstance(data, dict):
        data = {}
    historik = data.get("korningar")
    data["korningar"] = ([korning] + list(historik or []))[:max(1, historik_max)]
    _skriv_json(path, data)


def senaste_korning() -> dict | None:
    try:
        data = _las_json(_store_path()) or {}
    except Exception:  # noqa: BLE001
        return None
    korningar = data.get("korningar") if isinstance(data, dict) else None
    return korningar[0] if korningar else None


def status() -> dict:
    """Underlag till DS-admin: regelverket, senaste körningen och vad som saknas."""
    policy = load_policy()
    senaste = senaste_korning()
    utan_frist = [s.get("id") for s in policy.get("uppgiftsslag") or []
                  if s.get("frist_dagar") is None and s.get("kalla") != "ingen_lagring"]
    return {
        "aktiverad": bool(policy.get("aktiverad")),
        "version": policy.get("version"),
        "antal_uppgiftsslag": len(policy.get("uppgiftsslag") or []),
        "uppgiftsslag_utan_frist": utan_frist,
        "senaste_korning": senaste,
        "uppgiftsslag": [{k: s.get(k) for k in
                          ("id", "namn", "beskrivning", "kalla", "frist_dagar", "atgard",
                           "arkivlag", "notis", "kraver_arkivbeslut", "arkivbeslut")}
                         for s in policy.get("uppgiftsslag") or []],
        "override": policy.get("_override"),
        "har_override": bool(las_override()),
    }


# --- DS-Admins beslut (override) ---------------------------------------------

MAX_FRIST_DAGAR = 36500     # 100 år — spärr mot en felskriven nolla för mycket


def validate_override(data: dict) -> list[str]:
    """Kontrollera ett beslut INNAN det sparas. Returnerar felmeddelanden.

    Grinden här är dataskyddsgrinden i textform: en frist får bara sättas på ett
    uppgiftsslag som faktiskt lagras, och för de slag som kan vara allmän handling
    krävs ett diarienummer på gallringsbeslutet. Utan det kan en välmenande admin
    råka gallra bort handlingar som ska bevaras."""
    errs: list[str] = []
    kanda = {s.get("id"): s for s in _baseline().get("uppgiftsslag") or []}

    if "aktiverad" in data and not isinstance(data["aktiverad"], bool):
        errs.append("aktiverad måste vara true eller false")

    frister = data.get("frister") or {}
    if not isinstance(frister, dict):
        return errs + ["frister måste vara ett objekt {uppgiftsslag: dagar}"]
    beslut = data.get("arkivbeslut") or {}
    if not isinstance(beslut, dict):
        return errs + ["arkivbeslut måste vara ett objekt {uppgiftsslag: diarienummer}"]

    for sid, varde in frister.items():
        slag = kanda.get(sid)
        if slag is None:
            errs.append(f"okänt uppgiftsslag: {sid}")
            continue
        if varde is None:
            continue                      # nollställer fristen → ingen gallring
        if isinstance(varde, bool) or not isinstance(varde, int) or varde < 1:
            errs.append(f"{sid}: fristen ska vara ett heltal dagar (minst 1) eller tom")
            continue
        if varde > MAX_FRIST_DAGAR:
            errs.append(f"{sid}: fristen är orimligt lång (max {MAX_FRIST_DAGAR} dagar)")
            continue
        if slag.get("kalla") == "ingen_lagring":
            errs.append(f"{sid}: sparas inte alls — en frist är meningslös här")
            continue
        if slag.get("kraver_arkivbeslut") and not str(beslut.get(sid) or "").strip():
            errs.append(f"{sid}: kan vara allmän handling — ange diarienummer på "
                        f"gallringsbeslutet innan fristen sätts")

    for sid in beslut:
        if sid not in kanda:
            errs.append(f"okänt uppgiftsslag i arkivbeslut: {sid}")
    return errs


def save_override(data: dict, updated_by: str | None = None) -> dict:
    """Validera och spara DS-Admins beslut (atomiskt). Lägger till audit-fält."""
    errs = validate_override(data)
    if errs:
        return {"ok": False, "errors": errs}

    payload: dict = {}
    if isinstance(data.get("aktiverad"), bool):
        payload["aktiverad"] = data["aktiverad"]
    payload["frister"] = {k: v for k, v in (data.get("frister") or {}).items()}
    payload["arkivbeslut"] = {k: str(v).strip()
                              for k, v in (data.get("arkivbeslut") or {}).items()
                              if str(v or "").strip()}
    payload["_updated_by"] = (updated_by or "okänd").strip().lower()
    payload["_updated_at"] = _now().isoformat(timespec="seconds")

    path = _override_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, allow_unicode=True, sort_keys=False)
    os.replace(tmp, path)
    return {"ok": True, "status": status()}


def clear_override() -> dict:
    """Ta bort beslutet → tillbaka till versionshanterad baseline (gallrar inget)."""
    path = _override_path()
    if os.path.exists(path):
        os.remove(path)
    return {"ok": True, "status": status()}
