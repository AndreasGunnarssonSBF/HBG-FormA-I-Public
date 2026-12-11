"""Hantering/administration av appar: publicering, server-side bygge, generering
(SSE), listning, kodgranskning, livscykel (arkivera/återuppta/radera), egress-
allowlist (öppen lane, DS-Admin), samt hälsa och observability-loggning."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import adresser
from .. import (accessreview, bilder, builder, codereview, depscan, egress, filgallring, generate, rum, utkast,
                kallsignaler, larm, obslog, policy_client, versions)
from .. import formaidata_client as hd
from .._common import (
    MAX_FILES,
    MAX_TOTAL_BYTES,
    _app_root,
    _check_admin,
    _DATAKLASS_RE,
    _norm_email,
    _public,
    _require_admin_user,
    _require_owner_or_admin,
    _src_dir,
    reg,
    safe_name,
    settings,
    _dataklass,
)

router = APIRouter()

# Vad ett bygge BEGÄR för icke-admins, i båda lanes. Pilotbeslut 2026-09-30: OpenAI GPT-5.5.
# Klassningsgrinden i generate_sse byter ned till lokalt för allt som inte är öppet.
OPPEN_STANDARD = settings.ai_standard_model


@router.get("/health")
async def health() -> dict:
    # Byggkön syns här så drift kan se om det står folk och väntar UTAN att öppna
    # gränssnittet. En kö som bara syns för den som redan väntar hjälper ingen som
    # ska avgöra om servern behöver skalas upp.
    return {"status": "ok", "byggko": builder.ko_lage(),
            "lokal_modell_ko": generate.lokal_ko_lage()}


# ---- Hantering (admin) -----------------------------------------------------

@router.post("/apps/{project_id}")
async def deploy(
    project_id: str,
    title: str = Body(default="", embed=True),
    owner_email: str = Body(default="", embed=True),
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Publicera/registrera en app och provisionera dess datalager (formai-data).

    F-43: ägaren registreras (body `owner_email`, annars SSO-headern) — det är
    ägaren som sedan kan begära delningar."""
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    prov = await hd.provision(project_id)
    rec = reg.upsert(project_id, title or project_id, prov.get("project_key"),
                     owner_email=_agare_vid_bygge(project_id, await _begard_agare(
                         project_id, owner_email, x_auth_request_email)))
    return {"app": _public(rec), "url": f"{settings.base_path}/{rec['project_id']}/"}


# ---- Publicering: ta emot byggda filer från byggaren (F-40 "Kör på server") -

class PublishFile(BaseModel):
    path: str                       # relativ sökväg, t.ex. "index.html" eller "assets/app.js"
    content: str                    # text (utf8) eller base64 om encoding="base64"
    encoding: str = "utf8"          # "utf8" | "base64"


class PublishReq(BaseModel):
    title: str = ""
    owner_email: str = ""
    # F-11: kort beskrivning (helst användarens prompt) → policyns auto-klassning.
    description: str = ""
    # Bolts bygg-summary (om tillgänglig) → project.md:s '## Översikt'. Saknas den
    # genererar app-sandbox en översikt server-side från källkoden (byggvägen).
    summary: str = ""
    # Versionsetikett: ändringen som ledde till det här bygget ("Lägg till fråga X").
    # Bara för historiken — påverkar INTE klassningen (den läser description). Utan den
    # fick alla versioner appens namn som etikett och gick inte att skilja åt.
    note: str = ""
    # Skapa öppen lane: användarens lane-val. Hedras bara om klassningen säger 'öppen'.
    open_lane: bool = False
    # Importera kod ("Lägg in den som den är"): koden har ingen prompt, och beskrivningen är
    # bara appens namn. Då läses källkodens personfält in i klassningen (kallsignaler.py).
    importerad: bool = False
    files: list[PublishFile]
    # Versionen arbetsytan utgick från (2026-10-21). Ett bygge skickar HELA källkoden
    # som fliken har — en gammal flik skrev därför tyst över en nyare version som supporten
    # lagt in. Skickas fältet och historiken har en nyare topp → 409. Saknas fältet (interna
    # anrop, supportens byggen) görs ingen kontroll. None = "det fanns inga versioner".
    bas_version: int | None = None


def _for_gammal_bas(project_id: str, body: "PublishReq") -> str | None:
    """Felmeddelande om fliken bygger på en äldre version än den senaste — annars None."""
    if "bas_version" not in body.model_fields_set:
        return None
    nums = versions._existing_numbers(settings.apps_dir, safe_name(project_id))
    topp = nums[-1] if nums else None
    if topp == body.bas_version:
        return None
    return (f"Appen har ändrats sedan du öppnade den (nu finns version {topp}, du utgick från "
            f"version {body.bas_version}). Ändringen sparades inte, så att den nyare versionen inte "
            "skrivs över. Öppna appen på nytt från Mina appar och be om ändringen igen.")


def _write_build(project_id: str, files: list[PublishFile]) -> tuple[int, bool]:
    """Skriv de inkomna filerna till <apps_dir>/<id>/dist/ (ersätter ev. tidigare
    bygge). Returnerar (antal filer, har_index_html). Skyddar mot path traversal
    och storleksmissbruk."""
    if not files:
        raise HTTPException(status_code=422, detail="Inga filer att publicera.")
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=422, detail=f"För många filer (max {MAX_FILES}).")

    root = os.path.join(settings.apps_dir, safe_name(project_id), "dist")
    root_abs = os.path.abspath(root)

    # Materialisera + validera allt FÖRE vi rör disken (annars halvskrivet bygge).
    staged: list[tuple[str, bytes]] = []
    total = 0
    has_index = False
    for f in files:
        rel = os.path.normpath(f.path.replace("\\", "/")).lstrip("/")
        if not rel or rel.startswith("..") or os.path.isabs(f.path):
            raise HTTPException(status_code=422, detail=f"Ogiltig sökväg: {f.path}")
        dest_abs = os.path.abspath(os.path.join(root_abs, rel))
        if dest_abs != root_abs and not dest_abs.startswith(root_abs + os.sep):
            raise HTTPException(status_code=422, detail=f"Sökväg utanför projektet: {f.path}")
        try:
            data = base64.b64decode(f.content) if f.encoding == "base64" else f.content.encode("utf-8")
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=422, detail=f"Kunde inte avkoda {f.path}: {e}") from e
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(status_code=422, detail="Bygget är för stort.")
        if rel.lower() == "index.html":
            has_index = True
        staged.append((dest_abs, data))

    # Ersätt tidigare bygge atomiskt nog för piloten: töm dist/ och skriv nytt.
    if os.path.isdir(root_abs):
        shutil.rmtree(root_abs)
    os.makedirs(root_abs, exist_ok=True)
    for dest_abs, data in staged:
        os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
        with open(dest_abs, "wb") as fh:
            fh.write(data)
    return len(staged), has_index


def _write_source(project_id: str, files: list[PublishFile]) -> int:
    """Skriv inkommen KÄLLKOD till _build/ inför server-side bygge. Behåller
    node_modules (cache) men ersätter all annan källkod. Samma skydd mot path
    traversal/storlek som _write_build."""
    if not files:
        raise HTTPException(status_code=422, detail="Ingen källkod att bygga.")
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=422, detail=f"För många filer (max {MAX_FILES}).")

    root = _src_dir(project_id)
    root_abs = os.path.abspath(root)

    staged: list[tuple[str, bytes]] = []
    total = 0
    for f in files:
        rel = os.path.normpath(f.path.replace("\\", "/")).lstrip("/")
        if not rel or rel.startswith("..") or os.path.isabs(f.path):
            raise HTTPException(status_code=400, detail=f"Ogiltig sökväg: {f.path}")
        # Appens bilder kommer från servern (bilder.kopiera_in nedan), aldrig från klienten.
        if rel.replace(os.sep, "/").startswith(bilder.PUBLIK + "/"):
            continue
        # Ta aldrig emot node_modules/dist från klienten — byggs/installeras här.
        if rel.split("/", 1)[0] in ("node_modules", "dist", "build", "out", ".git"):
            continue
        dest_abs = os.path.abspath(os.path.join(root, rel))
        if not dest_abs.startswith(root_abs + os.sep):
            raise HTTPException(status_code=400, detail=f"Sökväg utanför projektet: {f.path}")
        if f.encoding == "base64":
            data = base64.b64decode(f.content or "")
        else:
            data = (f.content or "").encode("utf-8")
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(status_code=422, detail="Källkoden är för stor.")
        staged.append((dest_abs, data))

    # ⚠️ (2026-10-21) Bygget ersätter källkoden med det fliken skickar. Men fliken har
    # aldrig fått filer som "fortsätt redigera" hoppar över — hennes arenden.json (515 kB,
    # alla ärenden) var 3,6 kB över gränsen. Första ändringen raderade den, appen fick 404,
    # och lagningsloopen "rättade" det med en tom fil. Sådana filer behålls nu.
    os.makedirs(root, exist_ok=True)
    behall = _osynliga_filer(root)
    skickade = {d for d, _ in staged}
    # En datafil som krymper till en bråkdel skrivs inte över — modellen kan inte ha sett den.
    skyddade = []
    for i, (dest_abs, data) in enumerate(staged):
        if dest_abs.lower().endswith(_DATAFIL_EXT) and os.path.isfile(dest_abs):
            gammal = os.path.getsize(dest_abs)
            if gammal > 20_000 and len(data) < gammal * 0.2:
                with open(dest_abs, "rb") as fh:
                    staged[i] = (dest_abs, fh.read())
                skyddade.append(os.path.relpath(dest_abs, root_abs).replace(os.sep, "/"))
    if skyddade:
        obslog.log_event("build", level="warn", app_id=project_id, stage="datafil-skyddad",
                         message=f"datafiler behölls (nya versionen < 20 %): {', '.join(skyddade)}")

    # Ett bygge av appen som står i förkontrollen granskar då om sin kopia (builder.py).
    builder.kalla_skriven(project_id)
    # Rensa allt UTOM node_modules (cache), skriv sedan ny källkod.
    for name in os.listdir(root):
        if name == "node_modules":
            continue
        p = os.path.join(root, name)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        else:
            try:
                os.remove(p)
            except OSError:
                pass
    for dest_abs, data in staged:
        os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
        with open(dest_abs, "wb") as fh:
            fh.write(data)
    for dest_abs, data in behall.items():
        if dest_abs in skickade:
            continue                      # fliken skickade en egen version — den gäller
        os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
        with open(dest_abs, "wb") as fh:
            fh.write(data)
    # Bilderna bor utanför källkoden (överlever rensningen ovan) och läggs in vid varje bygge.
    bilder.kopiera_in(project_id, root)
    return len(staged)


# "Öppna & fortsätt redigera": läs tillbaka en publicerad app:s REDIGERBARA källkod.
_SRC_TEXT_EXT = (".html", ".htm", ".css", ".js", ".jsx", ".ts", ".tsx", ".json",
                 ".md", ".txt", ".svg", ".vue", ".mjs", ".cjs")
_SRC_SKIP_DIRS = {"node_modules", "dist", "build", "out", ".git", ".cache"}
_SRC_SKIP_FILES = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock"}
_SRC_MAX_FIL = 512_000          # större filer lämnas inte ut till webbläsaren (_read_source)
_DATAFIL_EXT = (".json", ".csv", ".geojson", ".tsv")


def _osynliga_filer(root: str) -> dict[str, bytes]:
    """Källfiler som "fortsätt redigera" aldrig lämnar ut till webbläsaren: för stora, eller
    inte text (typsnitt, bilder i ett importerat projekt). Fliken kan inte skicka tillbaka dem,
    så att radera dem för att den inte gjorde det vore att radera något ingen sett."""
    ut: dict[str, bytes] = {}
    if not os.path.isdir(root):
        return ut
    for dirpath, dirnames, filenames in os.walk(os.path.abspath(root)):
        dirnames[:] = [d for d in dirnames if d not in _SRC_SKIP_DIRS]
        for fn in filenames:
            if fn in _SRC_SKIP_FILES:
                continue
            ap = os.path.join(dirpath, fn)
            rel = os.path.relpath(ap, os.path.abspath(root)).replace(os.sep, "/")
            if rel.startswith((bilder.PUBLIK + "/", "bilder/")):
                continue                  # bilderna läggs in av servern (bilder.kopiera_in)
            try:
                stor = os.path.getsize(ap) > _SRC_MAX_FIL
                if stor or os.path.splitext(fn)[1].lower() not in _SRC_TEXT_EXT:
                    with open(ap, "rb") as fh:
                        ut[ap] = fh.read()
            except OSError:
                continue
    return ut


def _read_source(project_id: str) -> list[dict]:
    """Läs tillbaka appens källkod från _build/ (faller tillbaka till dist/ om _build
    saknas, t.ex. äldre/statiska appar). Hoppar node_modules/dist/binärt/lås-filer och
    enorma filer. Underlag för 'fortsätt redigera' — modellen får dessa som kontext."""
    base = _src_dir(project_id)
    if not os.path.isdir(base):
        base = os.path.join(settings.apps_dir, safe_name(project_id), "dist")
    if not os.path.isdir(base):
        return []
    base_abs = os.path.abspath(base)
    out: list[dict] = []
    total = 0
    for dirpath, dirnames, filenames in os.walk(base_abs):
        dirnames[:] = [d for d in dirnames if d not in _SRC_SKIP_DIRS]
        for fn in sorted(filenames):
            if fn in _SRC_SKIP_FILES or os.path.splitext(fn)[1].lower() not in _SRC_TEXT_EXT:
                continue
            ap = os.path.join(dirpath, fn)
            rel = os.path.relpath(ap, base_abs).replace(os.sep, "/")
            # Uppladdade bilder (SVG räknas annars som text) hör inte till källkoden: de
            # bor i <app>/_bilder och läggs in av servern vid varje bygge (bilder.py).
            if rel.startswith((bilder.PUBLIK + "/", "bilder/")):
                continue
            try:
                if os.path.getsize(ap) > _SRC_MAX_FIL:
                    continue
                with open(ap, encoding="utf-8") as fh:
                    content = fh.read()
            except (OSError, UnicodeDecodeError):
                continue
            total += len(content)
            if total > MAX_TOTAL_BYTES:
                return out
            out.append({"path": rel, "content": content})
    return out


def _app_is_open_lane(project_id: str) -> bool:
    """Härled appens lane ur klassningen i project.md (samma rad som _csp_for läser).
    'öppen' → öppna lanen; allt annat/fel → säker. Så att redigering behåller rätt lane."""
    p = os.path.join(settings.apps_dir, safe_name(project_id), "project.md")
    try:
        with open(p, encoding="utf-8") as fh:
            m = _DATAKLASS_RE.search(fh.read())
    except Exception:  # noqa: BLE001 — saknad/oläsbar project.md → säker lane
        return False
    if m:
        val = m.group(1).strip().lower()
        return "öppen" in val or "oppen" in val
    return False


@router.get("/apps/{project_id}/source")
async def get_app_source(
    project_id: str,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Läs tillbaka en app:s källkod + lane för 'Öppna & fortsätt redigera' (forma-ui
    laddar in filerna i Workspace och fortsätter chatten ovanpå dem)."""
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    files = _read_source(project_id)
    rec = reg.get(project_id)
    return {
        "files": files,
        "count": len(files),
        "title": (rec or {}).get("title") if rec else None,
        "open_lane": _app_is_open_lane(project_id),
    }


# ---- Bilder i appen (öppen lane) — se bilder.py --------------------------------------

async def _krav_agarratt(key: str | None, email: str | None, project_id: str) -> None:
    """forma-ui:s nyckel krävs. Har appen en ägare: ägaren eller en admin (samma regel
    som rapporterna). En app som ännu inte är byggd har ingen ägare — då är det den som
    bygger den just nu.

    Gäller allt som läser källkoden, ändrar eller raderar appen. nginx lägger på nyckeln åt
    alla inloggade, så utan den här kollen kunde vem som helst med ett app-id radera, skriva
    över eller ta över en annans app med ett direktanrop (upptäckt 2026-11-02)."""
    _check_admin(key)
    post = reg.get(project_id)
    if (post or {}).get("owner_email"):
        await _require_owner_or_admin(key, email, project_id)
    elif post:
        # Kodgenomgången 2026-11-21 (F-SAK-09): en BEFINTLIG app utan ägare (äldre appar,
        # ~54 st) var öppen för alla inloggade – nyckeln ensam räckte för att läsa källkod,
        # bygga om, skriva över eller radera. Nu krävs admin tills appen fått en ägare.
        # En app som inte finns i registret än (första bygget) påverkas inte.
        await _require_admin_user(key, email)


def _agare_vid_bygge(project_id: str, onskad: str | None) -> str | None:
    """Ägaren ändras inte av ett bygge. None behåller den som står i registret, annars hade en
    administratörs supportbygge tyst gjort administratören till ägare."""
    return None if (reg.get(project_id) or {}).get("owner_email") else onskad


async def _begard_agare(project_id: str, begard: str | None, inloggad: str | None) -> str | None:
    """Vem en NY app får som ägare: den inloggade. Ett annat `owner_email` i kroppen godtas
    bara från en admin (stödbygge åt en kollega). Annars ignoreras det tyst och loggas, så
    att anropet inte bryts. Utan kontrollen kunde vem som helst skapa en app med en annans
    e-post som ägare och få den att synas i den personens Mina appar (2026-12-11).

    Utan identitet i headern (internt service-anrop med nyckeln) gäller kroppen som förr.
    En befintlig app med ägare påverkas inte – `_agare_vid_bygge` behåller den ändå."""
    mail = _norm_email(inloggad)
    onskad = _norm_email(begard)
    if not mail or not onskad or onskad == mail:
        return begard or inloggad
    if (reg.get(project_id) or {}).get("owner_email"):
        return begard  # ägaren står kvar oavsett; ingen admin-fråga behövs
    if await policy_client.is_admin(mail):
        return begard
    obslog.log_event("build", level="warn", app_id=project_id, user=mail, stage="agare-ignorerad",
                     message="owner_email i anropet skilde sig från den inloggade; "
                             "den inloggade blev ägare")
    return inloggad


def _titel_vid_bygge(project_id: str, onskad: str | None) -> str:
    """Namnet ändras inte av ett bygge när appen redan har ett. Namnet byts med
    PUT /apps/{id}/title (Byt namn i Mina appar). Annars skrev en Bygg-flik som öppnades
    före namnbytet tillbaka det gamla namnet vid nästa bygge. En app som saknar namn,
    eller bara har sitt id som namn, får det namn bygget skickar.

    Reservnamnet sparas rått (`title or project_id`), medan registret lagrar id:t genom
    safe_name – båda formerna räknas därför som "inget riktigt namn"."""
    nu = ((reg.get(project_id) or {}).get("title") or "").strip()
    if nu and nu not in (project_id, safe_name(project_id)):
        return nu
    return onskad or project_id


TITEL_MAX = 80


def _rensa_titel(titel: str) -> str:
    """Blanksteg i början och slutet bort, radbrytningar och tabbar till mellanslag."""
    return " ".join((titel or "").split())


class TitelIn(BaseModel):
    title: str


@router.put("/apps/{project_id}/title")
async def byt_namn(
    project_id: str,
    body: TitelIn,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Byt namn på appen (det som syns i Mina appar). Bara ägaren eller en admin.

    Ändrar BARA namnet i registret: inte datalagret, ägaren, nivån, delningarna eller
    appens kod. `<title>` och rubriker i appen ändras i Bygg som vanligt."""
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    titel = _rensa_titel(body.title)
    if not titel:
        raise HTTPException(status_code=422, detail="Skriv ett namn på appen.")
    if len(titel) > TITEL_MAX:
        raise HTTPException(status_code=422, detail=f"Namnet får vara högst {TITEL_MAX} tecken.")
    if not reg.set_title(project_id, titel):
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    # Själva namnet loggas inte: det är fritext och kan innehålla personnamn.
    obslog.log_event("namnbyte", level="info", app_id=project_id, user=x_auth_request_email,
                     stage="bytt", message=f"namnet bytt ({len(titel)} tecken)")
    return {"app": _public(reg.get(project_id))}


class BildUpp(BaseModel):
    namn: str
    data_base64: str
    open_lane: bool = False


@router.get("/apps/{project_id}/bilder")
async def lista_bilder(project_id: str, x_admin_key: str | None = Header(default=None),
                       x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    return {"bilder": bilder.lista(project_id), "max_bytes": bilder.MAX_BYTES, "max_antal": bilder.MAX_ANTAL}


@router.post("/apps/{project_id}/bilder")
async def ladda_upp_bild(project_id: str, body: BildUpp, x_admin_key: str | None = Header(default=None),
                         x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Bara i den ÖPPNA delen. Är appen redan klassad gäller klassen; annars (ny app,
    inte byggd än) måste användaren bygga i öppna läget."""
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    klass = _dataklass(project_id)
    oppen = (klass in ("öppen", "oppen")) if klass else body.open_lane
    if not oppen:
        raise HTTPException(status_code=403, detail="Bilder kan bara läggas i appar i öppna läget.")
    if len(body.data_base64) > bilder.MAX_BYTES * 4 // 3 + 1024:
        raise HTTPException(status_code=413, detail="Bilden är för stor — högst 5 MB.")
    try:
        data = base64.b64decode(body.data_base64, validate=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=422, detail="Bilden kunde inte läsas.") from e
    try:
        b = bilder.spara(project_id, body.namn, data)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    obslog.log_event("bild", level="info", app_id=project_id, user=x_auth_request_email,
                     stage="uppladdad", message=f"{b['namn']} ({b['bytes']} byte)")
    return {"bild": b, "bilder": bilder.lista(project_id)}


@router.delete("/apps/{project_id}/bilder/{namn}")
async def ta_bort_bild(project_id: str, namn: str, x_admin_key: str | None = Header(default=None),
                       x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    if not bilder.ta_bort(project_id, namn):
        raise HTTPException(status_code=404, detail="Bilden finns inte.")
    return {"bilder": bilder.lista(project_id)}


class ChefsbekraftelseIn(BaseModel):
    bekraftad: str
    version: str = "1"


@router.post("/apps/{project_id}/chefsbekraftelse")
async def logga_chefsbekraftelse(
    project_id: str,
    body: ChefsbekraftelseIn,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Medarbetarens eget intygande om att bygget är förankrat med chefen (nya onboardingen).

    Det är en LOGG, inte ett tillstånd: inget i plattformen läser filen för att avgöra om
    något får göras. Spärren framför bygget sitter i webbläsaren, och raden här är det som
    går att gå tillbaka till i efterhand.

    Utan identitet sparas ingenting. En rad som inte kan knytas till en person duger inte
    som intygande, men ser i efterhand ut som ett ändå — värre än ingen rad.
    """
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    if not x_auth_request_email:
        raise HTTPException(status_code=401, detail="Inloggning krävs.")
    rad = {
        "app_id": project_id,
        "user": x_auth_request_email,
        # Klientens tid är användarens egen klocka och går att ställa om. Serverns tid är
        # den som gäller; klientens sparas BREDVID den, inte i stället för.
        "bekraftad": body.bekraftad[:40],
        "version": body.version[:20],
        "tid": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    os.makedirs(settings.apps_dir, exist_ok=True)
    # Ligger utanför app-mapparna: raden ska finnas kvar även om appen raderas, och den
    # ska inte följa med när källkoden läses eller paketeras.
    with open(os.path.join(settings.apps_dir, "_chefsbekraftelser.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rad, ensure_ascii=False) + "\n")
    obslog.log_event("chefsbekraftelse", level="info", app_id=project_id,
                     user=x_auth_request_email, stage="loggad", message=f"version {rad['version']}")
    return {"ok": True}


@router.post("/apps/{project_id}/files")
async def publish_files(
    project_id: str,
    body: PublishReq,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Ta emot en byggd app (statiska filer) från byggaren och publicera den.

    Byggaren bygger appen i webbläsarens sandlåda och skickar resultatet hit;
    vi skriver filerna till dist/, provisionerar datalager och registrerar appen.
    Därmed körs appen på VÅR server (app-sandbox) — oberoende av extern preview."""
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    # Den här vägen skriver rakt till det publicerade, förbi utkastet. Samma spärr gäller.
    with tempfile.TemporaryDirectory() as tmp:
        for i, f in enumerate(body.files):
            if f.encoding != "base64":
                namn = os.path.basename(f.path.replace("\\", "/"))
                with open(os.path.join(tmp, f"{i}-{namn}"), "w", encoding="utf-8") as fh:
                    fh.write(f.content)
        await _kodsparr(project_id, tmp, x_auth_request_email)
    n, has_index = _write_build(project_id, body.files)

    # Provisionera datalager (ofarligt även för appar utan data) — men låt inte
    # ett formai-data-fel kasta bort ett redan skrivet bygge.
    project_key = None
    try:
        prov = await hd.provision(project_id)
        project_key = prov.get("project_key")
    except Exception:  # noqa: BLE001
        project_key = None
    titel = _titel_vid_bygge(project_id, body.title)
    rec = reg.upsert(project_id, titel, project_key,
                     owner_email=_agare_vid_bygge(project_id, await _begard_agare(
                         project_id, body.owner_email, x_auth_request_email)))
    # F-11: tvinga fram dataklassning + '## Översikt' serverside (best-effort, blockerar aldrig).
    await policy_client.classify_app(project_id, titel, body.description, body.summary)
    return {
        "app": _public(rec),
        "url": f"{settings.base_path}/{rec['project_id']}/",
        "files_written": n,
        "has_index_html": has_index,
        "warning": None if has_index else "Ingen index.html i bygget — appen kanske inte visas.",
    }


@router.post("/apps/{project_id}/build")
async def build_app_endpoint(
    project_id: str,
    body: PublishReq,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Ta emot KÄLLKOD och bygg appen på SERVERN (npm install + vite build --base=./).
    Bygget körs asynkront; klienten pollar /apps/{id}/build/status. Resultatet
    kopieras till dist/ och appen registreras + provisioneras precis som /files."""
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    gammal = _for_gammal_bas(project_id, body)
    if gammal:
        obslog.log_event("build", level="warn", app_id=project_id, stage="gammal-bas",
                         message=f"bygge från äldre version nekat (bas {body.bas_version})")
        raise HTTPException(status_code=409, detail=gammal)
    # Importerad kod går hit utan att passera genereringen — samma röda linjer gäller.
    rod_linje = await policy_client.rod_linje(body.description or "", project_id)
    if rod_linje:
        obslog.log_event("build", level="warn", app_id=project_id, stage="rod-linje",
                         message="bygge stoppat av röd linje")
        raise HTTPException(status_code=422, detail=rod_linje)
    n = _write_source(project_id, body.files)
    title = _titel_vid_bygge(project_id, body.title)
    owner = await _begard_agare(project_id, body.owner_email, x_auth_request_email)
    # Skapa öppen lane: avgör SERVERSIDE om appen faktiskt är öppen (klassningsgrinden
    # bouncar persondata tillbaka). Styr både förkontrollen (släpper allowlistade embeds)
    # och project.md-klassen (som i sin tur avgör app-CSP:n vid servering). Fail-safe → säker.
    requested_class = "öppen" if body.open_lane else None
    # IMPORT (LOGG #227): namnet säger inget om datan. Planner-förberedaren tog namn och e-post
    # till handläggare men klassades öppen, och appens ./ai/chat hade gått till molnet.
    # Personfälten i koden går med till klassningen; de kan bara höja klassen.
    kallkod_falt = kallsignaler.personfalt(body.files) if body.importerad else []
    if kallkod_falt:
        obslog.log_event("build", level="info", app_id=project_id, stage="import-personfalt",
                         message="personfält i importerad kod: " + ", ".join(kallkod_falt))
    # Öppen lane kräver att klassningen säger öppen. Personfält gör att den inte gör det
    # (asymmetriska regeln), så frågan behöver inte ställas.
    open_lane = False if kallkod_falt else await policy_client.resolve_open_lane(
        body.description, body.open_lane)

    async def on_done(out_dir: str) -> str:
        # UTKASTLÄGE (2026-10-12): bygget går till utkastet, inte till den publicerade
        # appen. Kollegorna ser oförändrad app tills ägaren trycker Publicera.
        utkast_dir = await asyncio.to_thread(
            utkast.skriv_utkast, settings.apps_dir, safe_name(project_id), out_dir)
        project_key = None
        try:
            prov = await hd.provision(project_id)
            project_key = prov.get("project_key")
        except Exception:  # noqa: BLE001
            project_key = None
        # Namnet läses om här: ett namnbyte medan bygget pågick ska stå kvar, både i
        # registret och i översikten/klassningen nedan.
        titel = _titel_vid_bygge(project_id, title)
        reg.upsert(project_id, titel, project_key, owner_email=_agare_vid_bygge(project_id, owner))
        # F-11: dataklassning + '## Översikt' (best-effort). Använd bolts summary om
        # den finns, annars generera server-side från källkoden (lokala modellen).
        ov = body.summary or await policy_client.gen_overview(titel, body.description, body.files)
        await policy_client.classify_app(project_id, titel, body.description, ov, requested_class,
                                         kallkod_falt=kallkod_falt)
        # Versionshistorik: spara källkod + bygge som en återställningspunkt. Filkopiering
        # är blockerande → egen tråd. Bäst-ansträngning: ett bygge som lyckats får aldrig
        # falla på att historiken inte kunde skrivas.
        try:
            res = await asyncio.to_thread(
                versions.snapshot, settings.apps_dir, safe_name(project_id),
                _src_dir(project_id), utkast_dir,
                body.note or body.description or title, owner or "",
            )
            if res.get("skipped"):
                obslog.log_event("build", level="warn", app_id=project_id, stage="version",
                                 message=f"versionshistorik hoppades över: {res.get('skipped')}")
        except Exception as e:  # noqa: BLE001
            obslog.log_event("build", level="warn", app_id=project_id, stage="version",
                             message=f"versionshistorik misslyckades: {e}")
        return f"{settings.base_path}/{project_id}/{utkast.UTKAST}/"

    # Serverfunktioner (2026-11-22): påslagna för appens ägare (befintlig, annars byggaren)?
    # Avgör om server/ kontrolleras, granskas och följer med bygget. Fail-closed i policy_client.
    from .. import serverfn
    agare = (reg.get(project_id) or {}).get("owner_email") or owner
    serverfn_pa = await policy_client.har_funktion(serverfn.FLAGGA, agare)
    job = builder.start_build(project_id, _src_dir(project_id), on_done, open_lane=open_lane,
                              serverfunktioner=serverfn_pa)
    return {"status": job.get("status"), "files_received": n,
            "poll": f"/apps/{project_id}/build/status"}


@router.post("/apps/{project_id}/generate")
async def generate_app(
    project_id: str,
    payload: dict = Body(default={}),
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> StreamingResponse:
    """B2 (spår B): strömmande bygg-generering (SSE) — systemprompt + modell-backstop
    + LiteLLM-stream + fil-parsning. Konsumeras av forma-ui. Skyddas av admin-nyckeln."""
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)  # modellen kan få appens kod
    prompt = str(payload.get("prompt") or "").strip()
    model = str(payload.get("model") or settings.ai_chat_model)
    _msgs = payload.get("messages")
    messages = _msgs if isinstance(_msgs, list) else None
    if not prompt and not messages:
        raise HTTPException(status_code=400, detail="prompt saknas")
    # S3 (GENOMGANG, rättad): icke-admins är låsta till lanens standardmodell; endast
    # LLM-admins byter fritt.
    # Modellväljaren är UI-gated, men nginx injicerar admin-nyckeln åt alla → denna server-
    # grind hindrar en icke-admin från att posta en annan modell direkt. Guard-model
    # (känslig→lokal formai-coder) körs ändå ovanpå i generate_sse (oavsett admin).
    user = _norm_email(x_auth_request_email)
    open_lane = bool(payload.get("open_lane"))  # Skapa öppen lane (resolveras i generate_sse)
    # PILOTBESLUT 2026-09-30: allt som klassas ÖPPET byggs med OpenAI GPT-5.5 (formai-cloud),
    # i BÅDA lanes. Förut var säkra lanen låst till formai-coder för icke-admins — även när
    # innehållet var öppet. Det gav appar märkta "Dataklass: öppen" som ändå byggdes lokalt,
    # tog 6–7 min och höll GPU:n så att chatt, intranät och transkript stod i kö.
    #
    # Säkerheten ligger kvar i klassningsgrinden, inte här: generate_sse kör guard-model
    # ovanpå och byter ned till formai-coder så fort klassen inte är öppen (intern, person-
    # uppgift, känslig — se config/klassning.yaml). Därför får båda lanes BEGÄRA molnet.
    # formai-frontier (Claude Opus) och formai-coder finns kvar som admin-val. Icke-admins begär
    # ALLTID standardmodellen — även en gammal flik som skickar formai-coder, annars hade öppet
    # innehåll fortsatt byggas lokalt för den som inte laddat om sidan.
    if model != OPPEN_STANDARD and not await policy_client.is_admin(user):
        model = OPPEN_STANDARD
    # project.md (byggdagboken) skapas så fort bygget STARTAR — inte först vid publicering.
    # Bara på första turen (ny app), idempotent serverside, icke-blockerande (bg-task).
    _user_turns = sum(1 for m in (messages or []) if isinstance(m, dict) and m.get("role") == "user")
    if not messages or _user_turns <= 1:
        _title = (prompt or "").strip()[:80] or project_id
        asyncio.create_task(policy_client.ensure_project_md(project_id, _title))
    return StreamingResponse(
        generate.generate_sse(prompt=prompt, model=model, messages=messages,
                              app_id=project_id, user=user, open_lane=open_lane,
                              etiketter=payload.get("etiketter"),
                              skarmdumpar=payload.get("skarmdumpar"),
                              filer=_steg_filer(payload.get("filer"))),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _steg_filer(varde) -> list[str] | None:
    """Flytta in i steg: bara de här filerna ur appen följer med till modellen (högst 200)."""
    if not isinstance(varde, list):
        return None
    filer = [str(p)[:300] for p in varde if isinstance(p, str) and p.strip()][:200]
    return filer or None


@router.get("/apps/{project_id}/flytta-in")
async def flytta_in_plan(
    project_id: str,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Flytta in backend i steg (2026-11-24): vad som återstår att flytta, räknat ur källkoden.
    Gränssnittet frågar efter varje bygge och föreslår nästa steg tills listan är tom."""
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)  # läser källkoden
    from .. import flytta_in
    return flytta_in.plan_for_app(project_id, str((reg.get(project_id) or {}).get("title") or ""))


@router.post("/apps/{project_id}/flytta-in/grund")
async def flytta_in_grund(
    project_id: str,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Grunden utan AI: de deterministiska ändringarna (Base44-klienten, AuthContext, paket,
    datamodell, bilder). Skriver INGENTING: gränssnittet lägger filerna i arbetsytan och
    bygger som vanligt, så att utkast, klassning, granskning och versioner gäller som förut."""
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    from .. import flytta_in
    filer = flytta_in.grund_for_app(project_id, str((reg.get(project_id) or {}).get("title") or ""))
    return {"filer": [{"path": p, "content": t} for p, t in sorted(filer.items())]}


@router.post("/apps/{project_id}/improve-prompt")
async def improve_prompt_endpoint(
    project_id: str,
    payload: dict = Body(default={}),
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Prompt-hjälp: skriver om användarens utkast till en tydligare, mer komplett bygg-
    beskrivning. SAMMA klassningsgrind som bygget (guard-model) → ett känsligt/personuppgifts-
    utkast bearbetas av den LOKALA modellen och lämnar aldrig servern. Icke-strömmande;
    project_id används inte (utkastet hör ännu inte till en app). Skyddas av admin-nyckeln
    OCH kräver en inloggad identitet (kodgenomgången 2026-11-21, F-SAK-09): nginx ger
    nyckeln till alla, så nyckeln ensam gav fria AI-anrop utan spårbarhet."""
    _check_admin(x_admin_key)
    if not (x_auth_request_email or "").strip():
        raise HTTPException(status_code=401, detail="Ingen inloggad användare.")
    draft = str(payload.get("prompt") or "").strip()
    if not draft:
        return {"ok": False, "reason": "Skriv ett utkast först."}
    if len(draft) > 8000:
        return {"ok": False, "reason": "Utkastet är för långt — korta ner det först."}
    from .. import ai_client
    open_lane = bool(payload.get("open_lane"))
    user = _norm_email(x_auth_request_email)
    # Klassa utkastet och välj modell precis som bygget: känsligt/personuppgift → lokal formai-coder.
    requested = OPPEN_STANDARD          # pilotbeslut 2026-09-30: öppet → GPT-5.5 i båda lanes
    requested_class = "öppen" if open_lane else None
    effective, klass = await generate._effective_model(draft, requested, requested_class)
    system = (
        adresser.fyll("Du hjälper en medarbetare i [[ORG_NAMN]] att skriva en tydlig och komplett "
        "beskrivning av appen de vill bygga i FormA(I). Skriv om och komplettera användarens "
        "utkast till EN sammanhängande beskrivning på svenska, 2–5 meningar. Ta med vad appen ska "
        "göra, vem som använder den och vilka fält/uppgifter som behövs. Behåll användarens "
        "intention och hitta INTE på krav de inte antytt. Svara ENBART med den förbättrade "
        "beskrivningen — ingen inledning, inga rubriker, inga punktlistor.")
    )
    messages = [{"role": "system", "content": system}, {"role": "user", "content": draft}]
    try:
        status, data = await ai_client.chat(messages, effective, 0.4, 700, user_email=user)
    except Exception as e:  # noqa: BLE001 — vänligt fel, aldrig stacktrace mot användaren
        return {"ok": False, "reason": f"Kunde inte förbättra just nu ({type(e).__name__})."}
    if status != 200:
        return {"ok": False, "reason": "Kunde inte förbättra just nu."}
    try:
        improved = str(data["choices"][0]["message"]["content"]).strip()
    except Exception:  # noqa: BLE001
        return {"ok": False, "reason": "Oväntat svar från AI:n."}
    if not improved:
        return {"ok": False, "reason": "AI:n gav inget svar."}
    return {"ok": True, "improved": improved, "model": effective, "klass": klass}


@router.get("/apps/{project_id}/build/status")
async def build_status_endpoint(
    project_id: str,
    x_admin_key: str | None = Header(default=None),
) -> dict:
    _check_admin(x_admin_key)
    st = builder.job_status(project_id)
    if not st:
        raise HTTPException(status_code=404, detail="Inget bygge hittades för appen.")
    return st


@router.post("/clientlog")
async def clientlog(
    payload: dict = Body(default={}),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """B8-observability: forma-ui POST:ar frontend-fel hit (annars försvinner de spårlöst).
    Bakom Cloudflare Access; ingen admin-nyckel (det är bara loggning). Returnerar fel-id
    så UI:t kan visa det för användaren ('fel-id: …'). Truncering/maskning sker i obslog."""
    eid = obslog.log_event(
        "client",
        level=str(payload.get("level") or "error"),
        user=_norm_email(x_auth_request_email),
        app_id=(str(payload.get("app_id")) if payload.get("app_id") else None),
        stage=str(payload.get("context") or "frontend"),
        message=str(payload.get("message") or ""),
        url=str(payload.get("url") or ""),
        stack=str(payload.get("stack") or ""),
    )
    return {"ok": True, "error_id": eid}


@router.get("/obs/recent")
async def obs_recent(
    limit: int = 50,
    level: str | None = None,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Admin-överblick över de senaste fel-händelserna (utan SSH). Kräver admin-behörighet
    (master-nyckel + admin-roll för inloggade — fynd #2). Felloggar kan innehålla känsliga
    fragment, så detta får inte vara åtkomligt för alla inloggade."""
    await _require_admin_user(x_admin_key, x_auth_request_email)
    return {"events": obslog.recent(limit=limit, level=level)}


class FilgallringReq(BaseModel):
    dagar: int
    torrkorning: bool = True


@router.post("/admin/filgallring")
async def admin_filgallring(
    body: FilgallringReq,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Gallra underlag som laddats upp i appar (./files) enligt beslutad frist.

    ⚠️ Fristen beslutas INTE här. Policyns gallringsmotor läser `config/gallring.yaml`
    (uppgiftsslaget `appfiler`) och anropar den här endpointen; står `frist_dagar: null`
    där sker ingenting alls. Torrkörning är standard.

    Grinden är admin + admin-roll: en lista över vilka underlag som finns i vilka appar
    är i sig känslig, och radering ska aldrig kunna utlösas av en vanlig inloggad."""
    await _require_admin_user(x_admin_key, x_auth_request_email)
    if body.dagar < 1:
        raise HTTPException(status_code=422, detail="Fristen måste vara minst 1 dygn.")
    rapport = await filgallring.gallra(body.dagar, body.torrkorning)
    obslog.log_event(
        "gallring", app_id=None, user=x_auth_request_email,
        message=(f"appfiler: {len(rapport['gamla'])} över fristen ({body.dagar} d), "
                 f"{rapport.get('raderade', 0)} raderade"
                 f"{' (torrkörning)' if body.torrkorning else ''}"),
    )
    return rapport


@router.get("/apps")
async def list_apps(
    status: str | None = None,
    mine: bool = False,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lista appar. Säkerhetsgranskning 2026-08-28 (fynd #2): en icke-admin får ALDRIG
    hela listan (nginx injicerar master-nyckeln för alla → nyckeln räcker inte som
    admin-bevis). Regel: ?mine=1 → egna appar. Utan mine → hela listan, men BARA om den
    inloggade är admin; annars faller vi tillbaka på anroparens egna appar (fail-closed).
    Rena interna anrop utan identitet + giltig nyckel → hela listan (oförändrat för bolt)."""
    _check_admin(x_admin_key)
    mail = _norm_email(x_auth_request_email)
    if mine:
        owner = mail
    elif mail:
        # Identitet finns (webbläsare via nginx): hela listan kräver admin-roll.
        owner = None if await policy_client.is_admin(mail) else mail
    else:
        owner = None  # ingen identitet + giltig nyckel = internt service-anrop
    if (mine or (mail and owner == mail)) and not owner:
        # scoping begärd/påtvingad men ingen identitet → tom lista (exponera ej allas appar)
        return {"apps": []}
    appar = reg.list(status, owner=owner)
    # Appar som DELATS med mig hör hemma i min lista. Utan dem gav en godkänd delning
    # bara rätten att öppna en länk någon annan måste skicka — appen fanns ingenstans
    # att hitta (rapporterat i drift 2026-09-21). Bara vid ägar-scopad lista: en admin
    # som hämtar allt har dem redan.
    delade_ids: set[str] = set()
    if owner:
        for a in reg.list_delade_med(owner, status):
            delade_ids.add(str(a.get("project_id") or ""))
            appar.append(a)
        # EN lista sorterad på senaste aktivitet, inte egna först och delade sist.
        # Rapporterat 2026-11-12: en nyss delad app hamnade på plats 12 av 15, under elva
        # egna appar som ingen rört sedan september — mottagaren trodde att delningen
        # inte fungerat. För en delad app räknas också när delningen godkändes, så att
        # en gammal app som just delats syns överst.
        def _senast(a: dict) -> str:
            return max(str(a.get("last_seen") or ""), str(a.get("delad_tid") or ""))
        appar.sort(key=_senast, reverse=True)
    out = []
    antal = reg.antal_delningar()
    for a in appar:
        p = _public(a)
        pid = str(a.get("project_id") or "")
        # "Delad med 2" på kortet (2026-10-16). Ägaren kunde inte se vem appen var delad
        # med — och därmed inte att en ombyggd app saknade delningen den gamla hade.
        if pid not in delade_ids:
            p["delningar"] = antal.get(pid, {"aktiva": 0, "vantar": 0})
        # Gränssnittet ska visa "Delad med dig" och dölja ägarknapparna. Servern
        # nekar dem redan (403), men en knapp som alltid misslyckas är ett löfte
        # plattformen inte kan hålla.
        p["delad_med_mig"] = pid in delade_ids
        cr = codereview.load(settings.apps_dir, pid)
        p["codereview"] = (cr or {}).get("verdict")  # GODKÄND/ANMÄRKNING/AVVISAD/None
        p["depscan"] = (depscan.load(settings.apps_dir, pid) or {}).get("verdict")
        p["a11y"] = (accessreview.load(settings.apps_dir, pid) or {}).get("verdict")
        # Dataklassen ur project.md (beställarbeslut 2026-09-09: Mina appar ska visa
        # grön/gul/röd per app). Vi läser bara VILKEN klass det är — motiveringen
        # ligger hos policy, som äger klassningsreglerna, och hämtas per app när
        # användaren fällt ut "Varför?". Att göra det tvärtom hade dubblerat reglerna.
        p["dataklass"] = _dataklass(pid)
        # Synlighet och publiceringsstatus. Utan dem föll Mina appar alltid tillbaka på
        # "Intern" och visade "Begär publicering" även för en app där begäran redan låg
        # och väntade — ägaren fick ingen kvittens på att hen tryckt (rapporterat i drift
        # 2026-09-09). Vyn kunde redan rendera båda lägena; fälten nådde den bara aldrig.
        # Nivån som GÄLLER (2026-10-13): en utgången period visas som intern, inte som
        # det som råkar stå i kolumnen. atkomst_till = slutdatum (None = ingen gräns).
        p["visibility"] = reg.atkomstniva(pid)
        p["publik_stoppad"] = reg.publik_stoppad(pid)
        p["atkomst_till"] = a.get("atkomst_till") if p["visibility"] != "intern" else None
        p["publish_status"] = a.get("publish_status")
        p["publish_level"] = a.get("publish_level")
        p["publish_months"] = a.get("publish_months")
        out.append(p)
    return {"apps": out}


# ---- Skapa: DS-Admin redigerar egress-allowlisten (öppen lane) --------------
# Registreras FÖRE /apps/{project_id} så "_egress" inte fångas som ett app-id.
# Dubbel grind: master-nyckel (nginx injicerar → proxy-förtroende) + DS-Admin-roll.
class EgressUpdateReq(BaseModel):
    action: str          # "add" | "remove"
    domain: str


async def _require_data_admin(x_admin_key: str | None, email: str | None) -> None:
    _check_admin(x_admin_key)
    if not await policy_client.is_data_admin(_norm_email(email)):
        raise HTTPException(status_code=403, detail="Kräver dataskydds-admin (DS-Admin).")


@router.get("/apps/_chefsbekraftelser")
async def chefsbekraftelser_lista(x_admin_key: str | None = Header(default=None),
                                  x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Admin: alla intyganden om chefssamtal, nyast först, med appens namn om den finns kvar.
    Kräver en namngiven admin: listan säger vem som lovat vad, och ett anrop med bara
    nyckeln (som nginx lägger på åt alla) räcker inte. Står före `/apps/{project_id}`."""
    if not _norm_email(x_auth_request_email):
        raise HTTPException(status_code=403, detail="Kräver inloggad admin.")
    await _require_admin_user(x_admin_key, x_auth_request_email)
    rader = []
    try:
        with open(os.path.join(settings.apps_dir, "_chefsbekraftelser.jsonl"), encoding="utf-8") as f:
            for rad in f:
                try:
                    rader.append(json.loads(rad))
                except ValueError:
                    continue      # en trasig rad ska inte dölja de andra
    except FileNotFoundError:
        pass
    for r in rader:
        app = reg.get(r.get("app_id", "")) or {}
        r["app_titel"] = app.get("title")
        r["app_finns"] = bool(app)
    rader.sort(key=lambda r: r.get("tid", ""), reverse=True)
    return {"rader": rader}


@router.get("/apps/_pii_larm")
async def pii_larm_lista(x_admin_key: str | None = Header(default=None),
                         x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Appar som skickat personuppgifter trots att de är klassade öppen/intern.

    Det här är listan som gör beställarens *"stäng om vi ser att appen gör något
    konstigt"* möjlig — förut byggde den på att någon råkade titta. Bara typer och
    antal lagras, aldrig värdena (se larm.py).

    ⚠️ MÅSTE stå före `/apps/{project_id}` — annars läses "_pii_larm" som ett projekt-id
    och svaret blir 404 "Appen finns inte". Samma fälla som `/app/_vendor/`. Grannen
    `/apps/_egress` nedan ligger här av exakt samma skäl.
    """
    await _require_admin_user(x_admin_key, x_auth_request_email)
    return {"larm": larm.flaggade(settings.apps_dir),
            "troskel": larm.TROSKEL, "auto_arkivera": larm.AUTO_ARKIVERA}


@router.get("/apps/_egress")
async def egress_get(
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Hämta egress-allowlisten (baseline + override) för admin-sidan."""
    await _require_data_admin(x_admin_key, x_auth_request_email)
    return egress.get_config()


@router.put("/apps/_egress")
async def egress_put(
    body: EgressUpdateReq,
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lägg till eller ta bort en domän i egress-allowlisten (DS-Admin)."""
    await _require_data_admin(x_admin_key, x_auth_request_email)
    if body.action == "add":
        res = egress.add_domain(body.domain)
    elif body.action == "remove":
        res = egress.remove_domain(body.domain)
    else:
        raise HTTPException(status_code=400, detail="Okänd åtgärd (add/remove).")
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "Ogiltig domän.")
    return {"ok": True, "config": egress.get_config()}


@router.get("/apps/_kodgranskning")
async def kod_att_granska(x_admin_key: str | None = Header(default=None),
                          x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Admin: appar som stoppats av kodgranskningen, med de allvarliga fynden."""
    await _require_admin_user(x_admin_key, x_auth_request_email)
    ut = []
    for pid, rapport in codereview.vantar_pa_granskning(settings.apps_dir):
        a = reg.get(pid)
        if not a:
            continue      # appen är raderad, rapporten ligger kvar
        ut.append({"project_id": pid, "title": a.get("title"), "owner_email": a.get("owner_email"),
                   "begard": rapport.get("begard"), "summary": rapport.get("summary"),
                   "findings": [f for f in rapport.get("findings", []) if f.get("severity") == "HÖG"]})
    return {"appar": ut}


@router.get("/apps/{project_id}")
async def app_status(project_id: str, x_admin_key: str | None = Header(default=None)) -> dict:
    _check_admin(x_admin_key)
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    return _public(a)


@router.get("/apps/{project_id}/codereview")
async def app_codereview(project_id: str, x_admin_key: str | None = Header(default=None),
                         x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Auditbar automatisk kodgranskning per app (juridik/säkerhet). Admin-behörighet (fynd #2)."""
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    cr = codereview.load(settings.apps_dir, project_id)
    if cr is None:
        return {"verdict": "EJ GRANSKAD", "counts": {},
                "summary": "Ingen automatisk kodgranskning körd än — bygg om appen.", "findings": []}
    return cr


@router.get("/apps/{project_id}/depscan")
async def app_depscan(project_id: str, x_admin_key: str | None = Header(default=None),
                      x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Auditbar sårbarhetsskanning av beroenden per app (risk 5). Admin-behörighet (fynd #2)."""
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    ds = depscan.load(settings.apps_dir, project_id)
    if ds is None:
        return {"verdict": "EJ GRANSKAD", "counts": {},
                "summary": "Ingen sårbarhetsskanning körd än — bygg om appen.", "findings": []}
    return ds


@router.get("/apps/{project_id}/a11y")
async def app_a11y(project_id: str, x_admin_key: str | None = Header(default=None),
                   x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Auditbar tillgänglighetsgranskning (WCAG) per app (risk 13). Admin-behörighet (fynd #2)."""
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    ar = accessreview.load(settings.apps_dir, project_id)
    if ar is None:
        return {"verdict": "EJ GRANSKAD", "counts": {},
                "summary": "Ingen tillgänglighetsgranskning körd än — bygg om appen.", "findings": []}
    return ar


@router.get("/apps/{project_id}/versions")
async def app_versions(project_id: str, x_admin_key: str | None = Header(default=None),
                       x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Appens versionshistorik, nyast först. Den översta är den som är live nu.

    Ägare eller admin — historiken röjer appens innehåll och får inte läsas tvärs
    över användare (samma gräns som kodgranskningen)."""
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    vs = versions.list_versions(settings.apps_dir, safe_name(project_id))
    # Utkastläget: den ÖVERSTA versionen är utkastet; LIVE är den senast publicerade.
    st = utkast.status(settings.apps_dir, safe_name(project_id))
    for v in vs:
        v["live"] = v.get("version") == st["live_version"]
        v["utkast"] = bool(v.get("current")) and st["har_utkast"]
    return {"versions": vs, "count": len(vs), "max": versions.MAX_VERSIONS, "utkast": st,
            "max_sparade": versions.MAX_SPARADE}


@router.post("/apps/{project_id}/versions/{version}/spara")
async def app_version_spara(project_id: str, version: int, sparad: bool = Body(True, embed=True),
                            namn: str = Body("", embed=True),
                            x_admin_key: str | None = Header(default=None),
                            x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Spara en version så att den aldrig gallras (eller släpp den). Samma gräns som
    historiken i övrigt: ägare eller admin."""
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    res = versions.markera(settings.apps_dir, safe_name(project_id), version, sparad, namn)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "Gick inte att spara.")
    return res


@router.post("/apps/{project_id}/revert")
async def app_revert(project_id: str, version: int = Body(embed=True),
                     x_admin_key: str | None = Header(default=None),
                     x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Återgå till en tidigare version. Kopierar tillbaka både källkod och bygge till
    UTKASTET (sedan 2026-10-12) — ägaren ser den direkt i förhandsvisningen, och den blir
    live först när hen publicerar. Ingen ombyggnad.

    Ingenting raderas: den återställda koden läggs överst som en ny version, så att
    även återgången går att ångra."""
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    if builder.job_status(project_id) and (builder.job_status(project_id) or {}).get("status") == "building":
        raise HTTPException(status_code=409, detail="Ett bygge pågår — vänta tills det är klart.")
    res = await asyncio.to_thread(
        versions.restore, settings.apps_dir, safe_name(project_id), int(version),
        _src_dir(project_id), utkast.utkast_dir(settings.apps_dir, safe_name(project_id)),
        _norm_email(x_auth_request_email),
    )
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=res.get("error") or "Versionen finns inte.")
    return {**res, "url": f"{settings.base_path}/{project_id}/{utkast.UTKAST}/"}


@router.get("/apps/{project_id}/utkast")
async def app_utkast_status(project_id: str, x_admin_key: str | None = Header(default=None),
                            x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Finns opublicerade ändringar? Vilken version är live? (Ägare eller admin.)"""
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    return utkast.status(settings.apps_dir, safe_name(project_id))


@router.post("/apps/{project_id}/utkast/slang")
async def app_slang_utkast(project_id: str, x_admin_key: str | None = Header(default=None),
                           x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Släng utkastet — tillbaka till den publicerade versionen (källkod + förhandsvisning).
    Historiken behålls, så det slängda går att hämta tillbaka. (Ägare eller admin.)"""
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    if (builder.job_status(project_id) or {}).get("status") == "building":
        raise HTTPException(status_code=409, detail="Ett bygge pågår — vänta tills det är klart.")
    res = await asyncio.to_thread(utkast.slang, settings.apps_dir, safe_name(project_id),
                                  _src_dir(project_id))
    if not res.get("ok"):
        raise HTTPException(status_code=409, detail=res.get("error") or "Gick inte att slänga utkastet.")
    obslog.log_event("build", level="info", app_id=project_id, stage="utkast-slangt",
                     message=f"utkastet slängt, tillbaka på version {res.get('version')}")
    return {**res, "url": f"{settings.base_path}/{project_id}/{utkast.UTKAST}/"}


def _kalla_for_utkast(project_id: str) -> str:
    """Koden bakom utkastet: översta versionen i historiken (ett "Återgå hit" lägger sig
    också där). Saknas den tas källkoden, och i sista hand själva bygget."""
    pid = safe_name(project_id)
    nums = versions._existing_numbers(settings.apps_dir, pid)
    if nums:
        v_src = os.path.join(versions._version_dir(settings.apps_dir, pid, nums[-1]), "src")
        if os.path.isdir(v_src):
            return v_src
    src = _src_dir(project_id)
    return src if os.path.isdir(src) else utkast.utkast_dir(settings.apps_dir, pid)


async def _kodsparr(project_id: str, kalla: str, av: str | None) -> None:
    """409 om koden har allvarliga fynd som ingen admin granskat. Kan granskningen inte
    köras alls släpps inget igenom."""
    try:
        rapport = await asyncio.to_thread(codereview.prova, settings.apps_dir, safe_name(project_id),
                                          kalla, _norm_email(av))
    except Exception as e:  # noqa: BLE001
        obslog.log_event("build", level="error", app_id=project_id, stage="kodsparr",
                         message=f"kodgranskningen kunde inte köras: {e}")
        raise HTTPException(status_code=409, detail="Kodgranskningen kunde inte köras, så appen "
                            "publicerades inte. Försök igen om en stund.") from e
    if rapport:
        obslog.log_event("build", level="warn", app_id=project_id, stage="kodsparr",
                         message=f"publicering stoppad: {rapport.get('counts', {}).get('HÖG')} HÖG-fynd")
        raise HTTPException(status_code=409, detail=codereview.sparrbesked(rapport))


@router.post("/apps/{project_id}/codereview/godkann")
async def app_codereview_godkann(project_id: str, motivering: str = Body(embed=True),
                                 x_admin_key: str | None = Header(default=None),
                                 x_auth_request_email: str | None = Header(default=None)) -> dict:
    """En admin har granskat fynden och släpper appen, med namn och motivering. Gäller just
    de här fynden: ett nytt allvarligt fynd stoppar publiceringen igen."""
    await _require_admin_user(x_admin_key, x_auth_request_email)
    av = _norm_email(x_auth_request_email)
    if not av:
        raise HTTPException(status_code=403, detail="Granskningen måste göras av en namngiven admin.")
    if len((motivering or "").strip()) < 10:
        raise HTTPException(status_code=422, detail="Skriv varför fynden är godtagbara (minst 10 tecken).")
    rapport = codereview.godkann(settings.apps_dir, project_id, av, motivering)
    if not rapport:
        raise HTTPException(status_code=404, detail="Appen har inga fynd att granska.")
    obslog.log_event("build", level="info", app_id=project_id, user=av, stage="kod-granskad",
                     message=f"{av} släppte {rapport.get('counts', {}).get('HÖG')} HÖG-fynd: {motivering.strip()[:300]}")
    return {"ok": True, "manniskogranskning": rapport["manniskogranskning"]}


@router.post("/apps/{project_id}/publicera")
async def app_publicera(project_id: str, x_admin_key: str | None = Header(default=None),
                        x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Gör utkastet live — det kollegorna ser på /app/<id>/. (Ägare eller admin.)

    Skiljer sig från /apps/{id}/publish, som begär att en app görs PUBLIK (öppen utan
    inloggning) och kräver admin-godkännande. Det här byter bara VILKEN version som körs."""
    await _require_owner_or_admin(x_admin_key, x_auth_request_email, project_id)
    if (builder.job_status(project_id) or {}).get("status") == "building":
        raise HTTPException(status_code=409, detail="Ett bygge pågår — vänta tills det är klart.")
    await _kodsparr(project_id, _kalla_for_utkast(project_id), x_auth_request_email)
    res = await asyncio.to_thread(utkast.publicera, settings.apps_dir, safe_name(project_id),
                                  _norm_email(x_auth_request_email))
    if not res.get("ok"):
        raise HTTPException(status_code=409, detail=res.get("error") or "Gick inte att publicera.")
    obslog.log_event("build", level="info", app_id=project_id, stage="publicerad",
                     message=f"utkastet publicerat (version {res.get('version')})")
    return {**res, "url": f"{settings.base_path}/{project_id}/"}


@router.delete("/apps/{project_id}/pii_larm")
async def pii_larm_rensa(project_id: str, x_admin_key: str | None = Header(default=None),
                         x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Kvittera ett larm efter att en människa bedömt appen som ofarlig."""
    await _require_admin_user(x_admin_key, x_auth_request_email)
    return {"rensad": larm.rensa(settings.apps_dir, project_id)}


@router.post("/apps/{project_id}/archive")
async def archive(project_id: str, x_admin_key: str | None = Header(default=None),
                  x_auth_request_email: str | None = Header(default=None)) -> dict:
    # Fynd #2: arkivering (avpublicering) är en admin-åtgärd — får inte kunna utföras av
    # vilken inloggad användare som helst bara för att nginx injicerar master-nyckeln.
    await _require_admin_user(x_admin_key, x_auth_request_email)
    if not reg.set_status(project_id, "archived"):
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    return {"status": "archived"}


@router.post("/apps/{project_id}/resume")
async def resume(project_id: str, x_admin_key: str | None = Header(default=None),
                 x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    if not reg.set_status(project_id, "active"):
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    return {"status": "active"}


@router.delete("/apps/{project_id}")
async def delete_app(project_id: str, x_admin_key: str | None = Header(default=None),
                     x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _krav_agarratt(x_admin_key, x_auth_request_email, project_id)
    deleted = reg.delete(project_id)
    rum.radera_appens_rum(safe_name(project_id))   # appens ./rum försvinner med appen
    # Ta även bort appens filer på disk (dist/ + ev. tillstånd), inte bara
    # registerposten — annars ligger en "spök-app" kvar på volymen.
    app_dir = os.path.join(settings.apps_dir, safe_name(project_id))
    removed_files = False
    if os.path.isdir(app_dir):
        try:
            shutil.rmtree(app_dir)
            removed_files = True
        except Exception:  # noqa: BLE001 — låt registret-borttagningen ändå räknas
            removed_files = False
    return {"deleted": deleted, "files_removed": removed_files}


@router.post("/maintenance/sweep")
async def sweep(x_admin_key: str | None = Header(default=None)) -> dict:
    """Arkivera inaktiva appar (kör t.ex. via schemalagt jobb)."""
    _check_admin(x_admin_key)
    return {"archived": reg.sweep_idle(settings.idle_ttl_hours), "ttl_hours": settings.idle_ttl_hours}
