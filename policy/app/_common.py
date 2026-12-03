"""Delade hjälpare för policy-routrarna (auth-identitet, admin-grindar,
granskningsflaggor). Bröts ut ur main.py när endpoints delades upp i
APIRouter-moduler (ren refaktor — funktionskropparna är oförändrade)."""
from __future__ import annotations

from fastapi import HTTPException

from . import bias, classification, reviews, transparency  # noqa: F401  (transparency för typhint)
from .admins import is_admin
from .dataadmins import is_data_admin

_FORBIDDEN_HTML = (
    "<!DOCTYPE html><html lang=\"sv\"><head><meta charset=\"utf-8\">"
    "<title>\u00c5tkomst nekad</title></head><body style=\"font-family:Segoe UI,Arial,sans-serif;"
    "max-width:560px;margin:80px auto;padding:0 24px;color:var(--ink)\">"
    "<h1>\u00c5tkomst nekad</h1><p>Den h\u00e4r sidan \u00e4r endast f\u00f6r administrat\u00f6rer. "
    "Kontakta en admin om du beh\u00f6ver beh\u00f6righet.</p>"
    "<p><a href=\"/\" style=\"color:var(--ink-2)\">\u2190 Tillbaka till FormA(I)</a></p></body></html>"
)


def _current_user(cf_email: str | None, sso_email: str | None) -> str:
    """Identitet för roll-koll: BARA SSO-headern (X-Auth-Request-Email).

    Kodgenomgången 2026-11-21 (F-SAK-02): tidigare vann Cloudflare Access-headern. Access
    används inte sedan 2026-09-04 (Entra-SSO), så `Cf-Access-Authenticated-User-Email` kunde
    bara komma från klienten — en inloggad användare kunde skicka en admins adress och bli
    admin. X-Auth-Request-Email skrivs av Traefik-middlewaren sso-headers efter att
    strip-identity tömt klientens värde. `cf_email` ignoreras men finns kvar i signaturen."""
    del cf_email
    return (sso_email or "").strip()


# Alias: consent-endpoints använde historiskt namnet _user_email (identisk logik).
_user_email = _current_user


def _require_admin(cf_email: str | None, sso_email: str | None) -> None:
    """Kasta 403 om den inloggade användaren inte är admin (för JSON-API:er)."""
    if not is_admin(_current_user(cf_email, sso_email)):
        raise HTTPException(status_code=403, detail="Endast administratörer.")


def _require_data_admin(cf_email: str | None, sso_email: str | None) -> None:
    if not is_data_admin(_current_user(cf_email, sso_email)):
        raise HTTPException(status_code=403, detail="Endast DS-Admins eller administratörer.")


def _ensure_transparency_flag(project_id: str | None, content: str,
                              tr: "transparency.TransparencyResult") -> str | None:
    """Skapa en transparens-flagga i granskningsflödet om ingen pending finns."""
    pid = project_id or "(ej kopplat)"
    for r in reviews.list_reviews("pending"):
        if r.get("project_id") == pid and r.get("kind") == "transparens":
            return r.get("id")
    klass = classification.extract_classification(content)
    rec = reviews.create_review(
        project_id=pid,
        klass=klass.value if klass else "ej klassad",
        kind="transparens",
        rationale=tr.reason,
        signals={"genererande_signaler": tr.signals},
    )
    return rec["id"]


def _ensure_bias_flag(project_id: str | None, content: str,
                      br: "bias.BiasResult") -> str | None:
    """Skapa en bias-flagga i granskningsflödet om ingen pending finns."""
    pid = project_id or "(ej kopplat)"
    for r in reviews.list_reviews("pending"):
        if r.get("project_id") == pid and r.get("kind") == "bias":
            return r.get("id")
    klass = classification.extract_classification(content)
    rec = reviews.create_review(
        project_id=pid,
        klass=klass.value if klass else "ej klassad",
        kind="bias",
        rationale=br.reason,
        signals=br.signals,
    )
    return rec["id"]
