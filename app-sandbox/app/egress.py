"""Egress-allowlist för Skapa (öppen lane) — EN sanningskälla.

Importeras av:
  * main.py      — bygger app-CSP:n (APP_CSP_OPEN) för öppen-klassade appar.
  * appcheck.py  — släpper igenom embeds mot dessa domäner i öppen lane (blockerar övriga).

Designprincip (PLAN_Skapa_oppen_lane.md): ENDAST låg-risk-direktiv öppnas
(frame/img/media/font/style). script-src + connect-src förblir 'self' i BÅDA lanes → ingen
extern kod kan köras, ingen data kan exfiltreras. En inbäddad sida kan inte läsa appens DOM
eller skicka appens data vidare.

Listan = BASELINE (kuraterad i koden nedan) ± DS-Admin-OVERRIDE (`_egress_override.json` i
apps-volymen, redigeras via admin-sidan). Override:n hot-reloadas (mtime-cache) så ändringar
slår igenom utan kod-deploy. Effektiv lista = (baseline ∪ added) − removed.

Två sorters baseline-poster:
  EMBED_HOSTS     = EXAKTA värdnamn.
  EMBED_SUFFIXES  = domän-suffix → apex + alla subdomäner (t.ex. "vimeo.com" → player.vimeo.com).
DS-Admin-tillägg lagras som suffix (täcker apex+subdomäner).

OBS (jurist): poster märkta "INSAMLING"/"SPÅRNING" kan samla in/spåra besökaren. Säkra för
PLATTFORMEN (når ej appens data) men ska vägas mot dataskydd.
"""
from __future__ import annotations

import json
import os
import re
from urllib.parse import urlparse

from .config import settings

# ---- EXAKTA värdar (mest Google, där apex-suffix vore för brett) -------------
EMBED_HOSTS: frozenset[str] = frozenset({
    "www.google.com", "maps.google.com", "calendar.google.com",
    "docs.google.com", "drive.google.com",
    "lookerstudio.google.com", "datastudio.google.com",
    "sway.cloud.microsoft", "sway.office.com",
    "www.bing.com", "www.hitta.se",
})

# ---- DOMÄN-SUFFIX (apex + alla subdomäner) -----------------------------------
EMBED_SUFFIXES: frozenset[str] = frozenset({
    # Video
    "youtube.com", "youtube-nocookie.com", "youtu.be", "vimeo.com", "dailymotion.com",
    "wistia.com", "wistia.net", "twitch.tv", "ted.com", "loom.com", "brightcove.net",
    "mediaflowpro.com", "screen9.com",
    # Ljud / podd
    "spotify.com", "soundcloud.com", "bandcamp.com", "podbean.com", "acast.com",
    "libsyn.com", "buzzsprout.com",
    # Kartor
    "openstreetmap.org",
    # Matematik (tillagt 2026-09-09 på DS-admins beslut — pilotens lärare bäddar in dessa).
    # OBS: bara IFRAME-inbäddning fungerar. GeoGebras deployggb.js och Desmos calculator.js
    # är JS-API:er och stoppas fortfarande av script-src 'self' — det är avsiktligt.
    "geogebra.org", "desmos.com",
    # Dokument / design / whiteboard
    "figma.com", "canva.com", "miro.com", "prezi.com", "genially.com", "genial.ly",
    "padlet.com",
    # Kod / data-visualisering
    "codepen.io", "codesandbox.io", "jsfiddle.net", "observablehq.com", "stackblitz.com",
    "datawrapper.dwcdn.net", "flourish.studio", "flo.uri.sh",
    # Interaktion / enkät (INSAMLING)
    "mentimeter.com", "menti.com", "sli.do",
    # Socialt (SPÅRNING)
    "twitter.com", "x.com", "twitframe.com", "instagram.com", "facebook.com", "linkedin.com",
})

_STYLE_SRC_HOSTS = (
    "fonts.googleapis.com", "cdn.jsdelivr.net", "cdnjs.cloudflare.com",
    "unpkg.com", "use.typekit.net",
)
_FONT_SRC_HOSTS = (
    "fonts.gstatic.com", "cdn.jsdelivr.net", "cdnjs.cloudflare.com",
    "use.fontawesome.com", "ka-f.fontawesome.com", "use.typekit.net", "p.typekit.net",
)

# Giltigt domännamn (ingen scheme/path/wildcard/port). Lowercase.
_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")


def validate_domain(d: str) -> str | None:
    """Returnerar en normaliserad domän, eller None om ogiltig. Tar bort ev. scheme/path/'*.'."""
    if not isinstance(d, str):
        return None
    s = d.strip().lower()
    s = re.sub(r"^https?://", "", s)
    s = s.split("/")[0].split(":")[0]
    s = re.sub(r"^\*\.", "", s)  # '*.x.com' -> 'x.com'
    return s if _DOMAIN_RE.match(s) else None


# ---- DS-Admin-override (hot-reload via mtime) --------------------------------
def _override_path() -> str:
    return os.path.join(settings.apps_dir, "_egress_override.json")


_CACHE: dict = {"key": None, "added": frozenset(), "removed": frozenset()}


def _load_override() -> tuple[frozenset, frozenset]:
    """(added, removed) ur override-filen, mtime-cachat. Tom/trasig → inget override."""
    p = _override_path()
    key = os.path.getmtime(p) if os.path.exists(p) else 0
    if _CACHE["key"] == key:
        return _CACHE["added"], _CACHE["removed"]
    added: set[str] = set()
    removed: set[str] = set()
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        added = {x for x in (validate_domain(v) for v in d.get("added", [])) if x}
        removed = {x for x in (validate_domain(v) for v in d.get("removed", [])) if x}
    except Exception:  # noqa: BLE001 — saknad/trasig override → bara baseline
        added, removed = set(), set()
    _CACHE.update(key=key, added=frozenset(added), removed=frozenset(removed))
    return _CACHE["added"], _CACHE["removed"]


def effective_hosts() -> frozenset[str]:
    _, removed = _load_override()
    return frozenset(EMBED_HOSTS - removed)


def effective_suffixes() -> frozenset[str]:
    added, removed = _load_override()
    return frozenset((EMBED_SUFFIXES | added) - removed)


def _frame_src() -> str:
    parts = ["https://" + h for h in sorted(effective_hosts())]
    for s in sorted(effective_suffixes()):
        parts.append("https://" + s)
        parts.append("https://*." + s)
    return " ".join(parts)


def app_csp_open() -> str:
    """Öppen-lane-CSP. Låg-risk-direktiv öppnas; script-src + connect-src låsta till 'self'."""
    return (
        "default-src 'self' data: blob:; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "   # OFÖRÄNDRAT — ingen extern kod
        "connect-src 'self'; "                                  # OFÖRÄNDRAT — ingen exfiltrering
        f"style-src 'self' 'unsafe-inline' {' '.join('https://' + h for h in _STYLE_SRC_HOSTS)}; "
        f"font-src 'self' data: {' '.join('https://' + h for h in _FONT_SRC_HOSTS)}; "
        "img-src 'self' data: blob: https:; "
        "media-src 'self' data: blob: https:; "
        f"frame-src {_frame_src()}; "
        "frame-ancestors 'self'"
    )


def host_allowed(url: str) -> bool:
    """True om en extern embed-URL pekar på en allowlistad värd (öppen lane). Matchar exakt
    värd ELLER ett tillåtet domän-suffix (apex/subdomän). Effektiv lista = baseline ± override."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return False
    if not host:
        return False
    if host in effective_hosts():
        return True
    return any(host == s or host.endswith("." + s) for s in effective_suffixes())


def example_domains() -> str:
    """Kort, representativ lista för bygg-systemprompten (inte fullständig)."""
    return ("youtube.com, vimeo.com, open.spotify.com, soundcloud.com, Google Maps, "
            "openstreetmap.org, mediaflowpro.com, figma.com, canva.com, miro.com, "
            "datawrapper, flourish, mentimeter.com, padlet.com, geogebra.org, desmos.com")


# ---- Admin-API (DS-Admin redigerar via admin-sidan) --------------------------
def get_config() -> dict:
    """Effektiv lista + override för admin-UI:t."""
    added, removed = _load_override()
    return {
        "baseline_hosts": sorted(EMBED_HOSTS),
        "baseline_suffixes": sorted(EMBED_SUFFIXES),
        "added": sorted(added),
        "removed": sorted(removed),
        "effective": sorted(set(effective_hosts()) | set(effective_suffixes())),
        "style_cdn": list(_STYLE_SRC_HOSTS),
        "font_cdn": list(_FONT_SRC_HOSTS),
    }


def _write_override(added: set[str], removed: set[str]) -> None:
    p = _override_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"added": sorted(added), "removed": sorted(removed)}, fh, ensure_ascii=False)
    os.replace(tmp, p)
    _CACHE["key"] = None  # tvinga omläsning


def add_domain(domain: str) -> dict:
    """Lägg till en domän i allowlisten (som suffix → apex+subdomäner). Idempotent."""
    d = validate_domain(domain)
    if not d:
        return {"ok": False, "error": "Ogiltigt domännamn (ange t.ex. example.com)."}
    added, removed = (set(x) for x in _load_override())
    removed.discard(d)            # om den var bortplockad → återinför
    if d not in EMBED_HOSTS and d not in EMBED_SUFFIXES:
        added.add(d)
    _write_override(added, removed)
    return {"ok": True}


def remove_domain(domain: str) -> dict:
    """Ta bort en domän ur allowlisten (baseline ELLER tidigare tillagd)."""
    d = validate_domain(domain)
    if not d:
        return {"ok": False, "error": "Ogiltigt domännamn."}
    added, removed = (set(x) for x in _load_override())
    added.discard(d)
    if d in EMBED_HOSTS or d in EMBED_SUFFIXES:
        removed.add(d)            # baseline → markera bortplockad
    _write_override(added, removed)
    return {"ok": True}
