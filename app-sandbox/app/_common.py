"""Delade byggstenar för app-sandbox-routrarna: registret (singleton), gränser,
admin-grind och små hjälpare. Bröts ut ur main.py när endpoints delades upp i
APIRouter-moduler (ren refaktor — logiken är oförändrad)."""
from __future__ import annotations

import os
import re

import httpx
from fastapi import HTTPException

from .config import settings
from .registry import Registry, safe_name

# Gränser för publicering (skydd mot missbruk/diskfyllnad). Justera vid behov.
MAX_FILES = 2000
MAX_TOTAL_BYTES = 60 * 1024 * 1024  # 60 MB byggd app

# Registret (SQLite) — EN instans delas av alla routrar (samma objekt som main.reg).
reg = Registry(settings.registry_db or os.path.join(settings.apps_dir, "_registry.db"))

# Dataklass-raden i en app:s project.md (sätts vid bygget av auto-klassningen).
_DATAKLASS_RE = re.compile(r"(?im)^[ \t>*_-]*dataklass\s*[:：]\s*([^\n<]+)")


def _check_admin(key: str | None) -> None:
    if settings.master_key and key != settings.master_key:
        raise HTTPException(status_code=401, detail="Ogiltig admin-nyckel.")


async def _require_admin_user(key: str | None, email: str | None) -> None:
    """Admin-grind med DJUPFÖRSVAR (säkerhetsgranskning 2026-08-28, fynd #2).

    Master-nyckeln är gateway-grinden precis som förr. MEN: nginx injicerar den per
    URL-väg för ALLA inloggade, så nyckeln ensam räcker inte som admin-bevis. Om ett
    användar-e-post finns (alla webbläsaranrop bär den Cloudflare Access-verifierade
    identiteten via nginx — kan inte spoofas) kräver vi DESSUTOM att användaren är admin.
    Rena interna service-anrop (utan e-post) släpps på nyckeln ensam (app-sandbox:8090
    exponeras aldrig externt). Fail-closed: policy-fel → is_admin=False → nekas."""
    _check_admin(key)
    mail = _norm_email(email)
    if mail:
        from . import policy_client  # lazy import → undvik importcykel
        if not await policy_client.is_admin(mail):
            raise HTTPException(status_code=403, detail="Kräver admin-behörighet.")


async def _require_owner_or_admin(key: str | None, email: str | None, project_id: str) -> None:
    """Per-app rapport-endpoints (codereview/depscan/a11y): appens ÄGARE eller en admin.

    Blockerar tvär-läsning mellan användare (fynd #2) men låter ägaren se sin EGEN apps
    rapporter — annars kan inte en byggare se sin kodgranskning. Internt nyckel-anrop utan
    identitet släpps. Fail-closed via is_admin (policy-fel → nekas för icke-ägare)."""
    _check_admin(key)
    mail = _norm_email(email)
    if not mail:
        return  # internt service-anrop (ingen webbläsaridentitet)
    owner = _norm_email((reg.get(project_id) or {}).get("owner_email"))
    if owner and mail == owner:
        return
    from . import policy_client  # lazy import → undvik importcykel
    if not await policy_client.is_admin(mail):
        raise HTTPException(status_code=403, detail="Kräver admin eller appens ägare.")


def _public(a: dict) -> dict:
    keys = ("project_id", "title", "status", "created_at", "last_seen", "owner_email")
    return {k: a.get(k) for k in keys}


def _norm_email(v: str | None) -> str:
    return (v or "").strip().lower()


async def _email_ur_sso_session(cookie: str | None) -> str:
    """Slå upp den inloggades e-post ur SSO-sessionscookien.

    ⚠️ Varför detta behövs: routern `apps` (Host forma.formai.example + PathPrefix `/app/`)
    har BARA app-access@docker som middleware — inte sso/sso-headers. Traefik sätter
    därför ALDRIG X-Auth-Request-Email på något under /app/, och varje endpoint som
    läste headern såg en inloggad användare som anonym. Två skarpa fel 2026-09-09:
    åtkomstgrinden loopade evigt till inloggningen, och ägaren fick 403 på sin egen
    "Dela"-knapp.

    Vi frågar oauth2-proxy direkt med användarens egen cookie — exakt samma endpoint
    och kontrakt som middlewaren sso-headers använder (compose.sso.yml). Fail-closed:
    allt utom ett 202 med e-post ger tom sträng (= inte inloggad).
    """
    if not cookie or not settings.sso_auth_url:
        return ""
    try:
        async with httpx.AsyncClient(timeout=4.0) as c:
            r = await c.get(settings.sso_auth_url, headers={"Cookie": cookie})
    except Exception:  # noqa: BLE001 — oauth2-proxy nere → behandla som utloggad
        return ""
    if r.status_code != 202:
        return ""
    return _norm_email(r.headers.get("X-Auth-Request-Email"))


async def _identitet(
    x_auth_request_email: str | None,
    cf_access_authenticated_user_email: str | None = None,
    cookie: str | None = None,
) -> str:
    """Vem är inloggad? Headern först (routrar som HAR sso-middlewaren), annars uppslag
    mot SSO-sessionen. Använd den här i ALLA endpoints under /app/ — headern finns inte
    där. Returnerar tom sträng när ingen är inloggad.

    ⚠️ Cf-Access-headern läses INTE längre (kodgenomgången 2026-11-21, F-SAK-01).
    Cloudflare Access används inte sedan 2026-09-04, så headern kan bara komma från
    klienten själv. Parametern finns kvar för att anroparna inte ska behöva ändras.
    X-Auth-Request-Email är bara pålitlig för att Traefik-middlewaren `strip-identity`
    tömmer den först på varje router (även `apps`, som saknar SSO) — under /app/ är den
    därför tom och identiteten kommer från SSO-cookien. Ta aldrig bort strip-identity."""
    del cf_access_authenticated_user_email
    email = _norm_email(x_auth_request_email)
    return email or await _email_ur_sso_session(cookie)


_TESTDATA_RAD_RE = re.compile(r"(?im)^[ \t>*_-]*testdata\s*:\s*ja\b")


def _ar_testdata_app(project_id: str) -> bool:
    """Byggd med "Bygg med testdata" (raden 'Testdata: ja' i project.md, satt av policy).
    Samma mönster som policy classification._TESTDATA_RAD_RE."""
    p = os.path.join(settings.apps_dir, safe_name(project_id), "project.md")
    try:
        with open(p, encoding="utf-8") as fh:
            return bool(_TESTDATA_RAD_RE.search(fh.read()))
    except OSError:
        return False


def _dataklass(project_id: str) -> str | None:
    """Appens dataklass ur project.md, eller None om filen saknas/inte är klassad.

    Läses lokalt (samma fil som CSP-valet i runtime.py läser) i stället för att fråga
    policy per app — /apps listar många appar och ett nätanrop per rad hade gjort
    "Mina appar" långsam. VARFÖR appen fick sin klass äger policy; det hämtas separat
    när användaren vill veta."""
    p = os.path.join(settings.apps_dir, safe_name(project_id), "project.md")
    try:
        with open(p, encoding="utf-8") as fh:
            m = _DATAKLASS_RE.search(fh.read())
    except OSError:
        return None
    if not m:
        return None
    val = m.group(1).strip().lower()
    # Platshållaren i mallen ("<fyll i>", "TBD" m.m.) är inte en klassning.
    return val if val in ("öppen", "oppen", "intern", "personuppgift", "känslig", "kanslig") else None


def _far_vara_publik(project_id: str) -> bool:
    """Bara öppen klass får ligga ute utan inloggning. Saknad klass räknas inte som öppen."""
    return _dataklass(project_id) in ("öppen", "oppen")


reg.far_vara_publik = _far_vara_publik


def _app_root(project_id: str) -> str:
    return os.path.join(settings.apps_dir, safe_name(project_id), "dist")


def _src_dir(project_id: str) -> str:
    """Källkodskatalog för server-side bygge (node_modules cachas här mellan ombygg)."""
    return os.path.join(settings.apps_dir, safe_name(project_id), "_build")
