"""Externa API:er för byggda appar (`./extern/<källa>/…`), steg 4 i
PLAN_behorighet_per_post_och_extern_proxy.md, del B.

Appen anropar fortfarande bara sin egen server (`connect-src 'self'` gäller som förut);
servern hämtar åt den. Det här är ingen öppen proxy:

* **Bara källor i katalogen** `config/externa_kallor.yaml` (i repot, granskas som kod) och
  bara sökvägar och frågeparametrar som matchar källans mönster.
* **Bara läsning** (GET), **inga omdirigeringar** följs, **bara JSON**, och svaret har ett tak.
* **Inga personuppgifter ut:** e-post och personnummer stoppas direkt; därefter analyseras
  sökväg och parametrar med Presidio. Träff → stoppas. Analysen nere → stoppas (fail-closed).
* **Nycklar stannar på servern** (`/run/extern/<fil>`); de syns aldrig i svar, cache-nyckel
  eller logg.
* Vem som får använda proxyn (bara appar klassade öppen, beslut 2026-11-20: alla
  öppna appar) avgörs i routern, `routers/extern.py`.
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx
import yaml

from . import adresser
from .config import settings

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
_PARAM = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
# Snabbstopp före Presidio: e-post och svenska personnummer (med eller utan sekel/streck).
_EPOST = re.compile(r"[^@\s/]+@[^@\s/]+\.[A-Za-z]{2,}")
_PNR = re.compile(r"(?<!\d)(?:19|20)?\d{6}[-+]?\d{4}(?!\d)")


@dataclass
class Kalla:
    id: str
    namn: str
    bas: str
    sokvagar: list[re.Pattern]
    parametrar: dict[str, re.Pattern] = field(default_factory=dict)
    hemlighet: dict | None = None        # {"fil": "trafiklab", "header": "X-Key"} eller {"param": "key"}
    cache_sek: int = 900
    max_kb: int = 512
    per_app_per_min: int = 30
    agare: str = ""
    licens: str = ""
    beskrivning: str = ""
    exempel: str = ""
    svar: str = ""                       # svarsformatet, så att AI:n inte gissar ur minnet
    aktiv: bool = True

    def publik(self) -> dict:
        """Det appen och byggprompten får veta om källan (inga nycklar, inga interna fält)."""
        return {"id": self.id, "namn": self.namn, "beskrivning": self.beskrivning,
                "exempel": self.exempel, "svar": self.svar, "licens": self.licens,
                "sokvagar": [p.pattern for p in self.sokvagar],
                "parametrar": {k: v.pattern for k, v in self.parametrar.items()},
                "cache_sek": self.cache_sek}


class Stopp(Exception):
    """Anropet stoppas. `status` blir HTTP-svaret, `meddelande` visas för appen."""

    def __init__(self, status: int, meddelande: str):
        super().__init__(meddelande)
        self.status, self.meddelande = status, meddelande


def validera(k: dict) -> Kalla:
    if not isinstance(k, dict):
        raise ValueError("källan är inte ett objekt")
    kid = str(k.get("id") or "")
    if not _ID.match(kid):
        raise ValueError(f"ogiltigt id: {kid!r}")
    bas = str(k.get("bas") or "").rstrip("/")
    u = urlparse(bas)
    if u.scheme != "https" or not u.hostname or u.path not in ("", "/") or u.query:
        raise ValueError(f"{kid}: bas måste vara https://värd utan sökväg")
    sokvagar = [re.compile(str(s)) for s in (k.get("sokvagar") or [])]
    if not sokvagar:
        raise ValueError(f"{kid}: inga tillåtna sökvägar")
    for s in sokvagar:
        if not (s.pattern.startswith("^") and s.pattern.endswith("$")):
            raise ValueError(f"{kid}: sökvägsmönster måste börja med ^ och sluta med $")
    parametrar = {}
    for namn, rx in (k.get("parametrar") or {}).items():
        if not _PARAM.match(str(namn)):
            raise ValueError(f"{kid}: ogiltigt parameternamn {namn!r}")
        parametrar[str(namn)] = re.compile(str(rx))
    hem = k.get("hemlighet")
    if hem is not None:
        if not (isinstance(hem, dict) and _ID.match(str(hem.get("fil") or ""))
                and (bool(hem.get("header")) ^ bool(hem.get("param")))):
            raise ValueError(f"{kid}: hemlighet = {{fil, header}} eller {{fil, param}}")
    return Kalla(
        id=kid, namn=str(k.get("namn") or kid), bas=bas, sokvagar=sokvagar,
        parametrar=parametrar, hemlighet=hem,
        cache_sek=max(0, int(k.get("cache_sek", 900))),
        max_kb=max(1, min(int(k.get("max_kb", 512)), 4096)),
        per_app_per_min=max(1, int(k.get("per_app_per_min", 30))),
        agare=str(k.get("agare") or ""), licens=str(k.get("licens") or ""),
        beskrivning=str(k.get("beskrivning") or ""), exempel=str(k.get("exempel") or ""),
        svar=" ".join(str(k.get("svar") or "").split()),
        aktiv=k.get("aktiv") is True,
    )


# ---- katalogen (hot-reload på mtime, som egress.py) ----------------------------------
_katalog: dict = {"mtime": None, "sokvag": None, "kallor": {}, "fel": []}


def katalog(sokvag: str | None = None) -> tuple[dict[str, Kalla], list[str]]:
    """(alla giltiga källor per id, fel). En trasig källa stoppar inte de andra."""
    sokvag = sokvag or settings.externa_kallor_config
    try:
        mtime = os.path.getmtime(sokvag)
    except OSError:
        return {}, []
    if _katalog["sokvag"] == sokvag and _katalog["mtime"] == mtime:
        return _katalog["kallor"], _katalog["fel"]
    kallor, fel = {}, []
    try:
        with open(sokvag, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        for i, k in enumerate(data.get("kallor") or []):
            try:
                v = validera(k)
                if v.id in kallor:
                    raise ValueError(f"{v.id}: id finns redan")
                kallor[v.id] = v
            except (ValueError, TypeError, re.error) as e:
                fel.append(f"källa {i + 1}: {e}")
    except (OSError, yaml.YAMLError) as e:
        fel.append(f"katalogen går inte att läsa: {e}")
    _katalog.update(mtime=mtime, sokvag=sokvag, kallor=kallor, fel=fel)
    return kallor, fel


def aktiva() -> list[Kalla]:
    return [k for k in katalog()[0].values() if k.aktiv]


def pa() -> bool:
    """Funktionsflaggan EXTERN_PROXY (standard på; beslut 2026-11-20). "av" stänger allt."""
    return (settings.extern_proxy or "").strip().lower() not in ("av", "off", "0", "false", "nej")


# ---- kontroller -------------------------------------------------------------------
def kontrollera(k: Kalla, sokvag: str, params: dict[str, str]) -> str:
    """Sökväg och parametrar mot källans mönster. Returnerar sökvägen med inledande '/'."""
    sokvag = "/" + sokvag.lstrip("/")
    if ".." in sokvag or "//" in sokvag or not any(p.fullmatch(sokvag) for p in k.sokvagar):
        raise Stopp(403, f"Sökvägen är inte tillåten för källan {k.id}.")
    for namn, varde in params.items():
        rx = k.parametrar.get(namn)
        if rx is None or not rx.fullmatch(varde or ""):
            raise Stopp(403, f"Parametern {namn!r} är inte tillåten för källan {k.id}.")
    text = " ".join([sokvag, *params.values()])
    if _EPOST.search(text) or _PNR.search(text):
        raise Stopp(403, "Anropet innehåller personuppgifter och skickas inte ut.")
    return sokvag


def granska_text(sokvag: str, params: dict[str, str]) -> str:
    """Texten som Presidio ska analysera: sökvägens delar och parametervärdena."""
    return "\n".join([*(d for d in sokvag.split("/") if d), *params.values()])


# ---- hämtning, cache och räknare ----------------------------------------------------
_cache: dict[tuple, tuple[float, int, bytes]] = {}
_CACHE_MAX = 500
_rakna: dict[tuple[str, str], dict[str, int]] = {}   # (dag, källa) → {"anrop", "fel", "stoppade"}


def rakna(kalla: str, vad: str) -> None:
    dag = time.strftime("%Y-%m-%d")
    r = _rakna.setdefault((dag, kalla), {"anrop": 0, "fel": 0, "stoppade": 0, "cache": 0})
    r[vad] = r.get(vad, 0) + 1
    grans = time.strftime("%Y-%m-%d", time.localtime(time.time() - 14 * 86400))
    for nyckel in [n for n in _rakna if n[0] < grans]:   # behåll två veckor
        _rakna.pop(nyckel, None)


def statistik() -> list[dict]:
    return [{"dag": d, "kalla": k, **v} for (d, k), v in sorted(_rakna.items(), reverse=True)]


def ur_cache(k: Kalla, sokvag: str, params: dict[str, str]) -> tuple[int, bytes] | None:
    nyckel = (k.id, sokvag, tuple(sorted(params.items())))
    traff = _cache.get(nyckel)
    if traff and traff[0] > time.monotonic():
        return traff[1], traff[2]
    _cache.pop(nyckel, None)
    return None


def _klientfabrik() -> httpx.AsyncClient:
    """Följer aldrig omdirigeringar: en källa ska inte kunna skicka vidare till en annan värd."""
    return httpx.AsyncClient(timeout=10, follow_redirects=False)


def _hemlighet(k: Kalla) -> str:
    p = os.path.join(settings.extern_hemligheter, str(k.hemlighet["fil"]))
    try:
        with open(p, encoding="utf-8") as fh:
            v = fh.read().strip()
    except OSError:
        v = ""
    if not v:
        raise Stopp(503, f"Källan {k.id} är inte konfigurerad på servern än.")
    return v


async def hamta(k: Kalla, sokvag: str, params: dict[str, str],
                klient: httpx.AsyncClient | None = None) -> tuple[int, bytes]:
    """Hämta från källan. (status, JSON-bytes). Stopp vid allt som inte är rent JSON-svar."""
    url_params, huvuden = dict(params), {"Accept": "application/json",
                                         "User-Agent": adresser.fyll("FormAI-extern/1 ([[ORG_NAMN]])")}
    if k.hemlighet:
        v = _hemlighet(k)
        if k.hemlighet.get("header"):
            huvuden[str(k.hemlighet["header"])] = v
        else:
            url_params[str(k.hemlighet["param"])] = v
    egen = klient is None
    klient = klient or _klientfabrik()
    try:
        async with klient.stream("GET", k.bas + sokvag, params=url_params, headers=huvuden) as r:
            if 300 <= r.status_code < 400:
                raise Stopp(502, f"Källan {k.id} svarade med en omdirigering, som inte följs.")
            if r.status_code == 404:
                raise Stopp(404, f"Källan {k.id} har inget svar på den sökvägen.")
            if r.status_code != 200:
                raise Stopp(502, f"Källan {k.id} svarade {r.status_code}.")
            typ = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
            if typ != "application/json" and not typ.endswith("+json"):
                raise Stopp(502, f"Källan {k.id} svarade inte med JSON.")
            tak, delar, storlek = k.max_kb * 1024, [], 0
            async for bit in r.aiter_bytes():
                storlek += len(bit)
                if storlek > tak:
                    raise Stopp(502, f"Svaret från {k.id} är större än {k.max_kb} KB.")
                delar.append(bit)
    except httpx.HTTPError as e:
        raise Stopp(502, f"Källan {k.id} gick inte att nå ({type(e).__name__}).") from None
    finally:
        if egen:
            await klient.aclose()
    data = b"".join(delar)
    if k.cache_sek:
        if len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[(k.id, sokvag, tuple(sorted(params.items())))] = (time.monotonic() + k.cache_sek, 200, data)
    return 200, data


def nollstall() -> None:
    """För tester."""
    _cache.clear()
    _rakna.clear()
    _katalog.update(mtime=None, sokvag=None, kallor={}, fel=[])
