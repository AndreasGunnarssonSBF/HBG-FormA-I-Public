"""Eget ursprung för varje app (kodgenomgången 2026-11-21, F-SAK-06).

Varför: apparna serverades från plattformens eget ursprung (forma.<domän>/app/<id>/).
En apps JavaScript körde därmed SOM plattformen: med besökarens SSO-cookie kunde den
anropa /admin…, /api/nycklar och andra appars data – och på forma-ui:s värdar
/apps, /shares och /obs, där nginx lägger på master-nyckeln. En CSP-spärr på sökvägen
(connect-src …/app/<id>/) räcker inte: samma ursprung kan öppna ett eget fönster mot
plattformen och använda det fönstrets fetch.

Nu bor varje app på en egen värd: https://<etikett>-app.<domän>/app/<id>/
  • Annat ursprung → webbläsaren släpper inte appen in i plattformens sidor.
  • Värden och sökvägen måste höra ihop (grinden kontrollerar det), annars kunde
    app A läsa app B:s data som "sitt eget" ursprung.
  • Sökvägen /app/<id>/ behålls, så redan byggda appar fungerar utan ombygge.
  • Gamla länkar (forma.…/app/<id>/, förhandsvisningen i Skapa) skickas vidare med 302.

Varför EN nivå (`<id>-app.formai.example`) och inte `<id>.app.formai.example`: zonen har
Cloudflares gratisplan, där certifikatet bara täcker *.formai.example. Två nivåer kräver
Advanced Certificate Manager (kostnad).

Kvarvarande risk (dokumenterad): värdarna är samma *site* som plattformen. SSO-cookien
(domän .formai.example, HttpOnly) skickas med men kan inte läsas, och plattformens värdar
nekar anrop med Origin från en appvärd (Traefik-routern `app-origin-nekad`). Fullt
skydd även mot cookie-tossing kräver en separat registrerbar domän.
"""
from __future__ import annotations

import hashlib
import re

from . import adresser

SUFFIX = "-app"
# DNS-etikett: gemener, siffror, bindestreck; inte först/sist; högst 63 tecken med suffixet.
_DNS_OK = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,57}[a-z0-9])?")
# Hash-formen. Ett id som råkar se ut så hashas också, så två id aldrig får samma värd.
_HASH_FORM = re.compile(r"x[0-9a-f]{20}")


def etikett(project_id: str) -> str:
    """Appens del av värdnamnet. Id som går att använda i DNS används rakt av
    (läsbart: matematikverkstaden-app.formai.example). Övriga – stora bokstäver, `_`,
    för långa (gamla bolt-id:n msg-AbC…) – får 'x' + 20 hex av sha256(id)."""
    pid = project_id or ""
    if _DNS_OK.fullmatch(pid) and not _HASH_FORM.fullmatch(pid):
        return pid
    return "x" + hashlib.sha256(pid.encode("utf-8")).hexdigest()[:20]


def vard(project_id: str) -> str:
    """Appens värdnamn, t.ex. matematikverkstaden-app.formai.example."""
    return f"{etikett(project_id)}{SUFFIX}.{adresser.DOMAN}"


def bas(project_id: str) -> str:
    """https://<appens värd> – utan avslutande snedstreck."""
    return f"https://{vard(project_id)}"


def _utan_port(host: str | None) -> str:
    return (host or "").split(",")[0].strip().split(":")[0].lower()


def ar_appvard(host: str | None) -> bool:
    """Är detta en appvärd (<etikett>-app.<domän>)?"""
    h = _utan_port(host)
    slut = f"{SUFFIX}.{adresser.DOMAN}"
    if not h.endswith(slut):
        return False
    return bool(_DNS_OK.fullmatch(h[: -len(slut)]))


def hor_ihop(host: str | None, project_id: str) -> bool:
    """Får appen <project_id> serveras på värden <host>? Bara på sin egen värd."""
    return ar_appvard(host) and _utan_port(host) == vard(project_id)


def ar_plattformsvard(host: str | None) -> bool:
    """En publik värd under domänen som INTE är en appvärd (forma, skapa, fix …).
    Interna anrop (app-sandbox:8090, localhost, testserver) räknas inte – de ska
    aldrig skickas vidare."""
    h = _utan_port(host)
    return (h == adresser.DOMAN or h.endswith("." + adresser.DOMAN)) and not ar_appvard(h)
