"""Finns paketet/versionen i npm-registret? Via registrets HTTP-API, utan npm (T-2).

Förut körde förkontrollen `npm view <spec> version` i app-sandbox, och därför behövde imagen
Node. Nu frågar vi registret direkt (`GET https://registry.npmjs.org/<paket>`) och matchar
versionen mot npm:s range-regler här. Samma tre svar som förut:

  True  — paketet finns och någon version uppfyller specen,
  False — paketet finns inte (404) eller ingen version uppfyller specen,
  None  — kunde inte avgöras (nätfel, okänd tagg, en range vi inte kan tolka).

False blir ett fel i förkontrollen (reparationsloopen), så det ges bara när vi är säkra.
Allt vi inte förstår blir None, och då fångar `npm install` i byggboxen felet i stället.
Range-reglerna följer node-semver: ^ ~ x-range, hyphen, jämförelser, `||` och mellanslag
(OCH), och förhandsversioner räknas bara när en jämförelse i samma led har en förhands-
version på samma major.minor.patch.
"""
from __future__ import annotations

import re
from urllib.parse import quote

import httpx

REGISTRY = "https://registry.npmjs.org/"
# Förkortad packument (versioner + dist-tags), samma som npm själv hämtar vid install.
_ACCEPT = "application/vnd.npm.install-v1+json; q=1.0, application/json; q=0.8"

# Gamla paket kan ha versaler i namnet (t.ex. JSONStream); registret svarar på dem också.
_NAME_RE = re.compile(r"^(?:@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9._~-][a-z0-9._~-]*$", re.I)
_VER_RE = re.compile(
    r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?$")
# En (ev. partiell) version i en range: 1, 1.2, 1.2.3, 1.x, 1.2.*, *, med ev. förhandsdel.
_PART = r"(?:0|[1-9]\d*|[xX*])"
_PARTIAL_RE = re.compile(
    rf"^v?({_PART})(?:\.({_PART})(?:\.({_PART})"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?)?)?$")
_TAG_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]*$")


class RangeError(ValueError):
    """Specen gick inte att tolka som en npm-range."""


# ---- versioner -----------------------------------------------------------------

def parse_version(v: str):
    """'1.2.3-beta.1' → (1, 2, 3, ('beta', 1)). None om det inte är en fullständig semver."""
    m = _VER_RE.match((v or "").strip())
    if not m:
        return None
    pre = tuple(int(p) if p.isdigit() else p for p in m.group(4).split(".")) if m.group(4) else ()
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), pre)


def _pre_key(pre: tuple):
    # Utan förhandsdel är versionen HÖGRE än alla förhandsversioner av samma tupel.
    if not pre:
        return (1,)
    # Numeriska identifierare sorteras före alfanumeriska; kortare lista först vid lika prefix.
    return (0, tuple((0, p, "") if isinstance(p, int) else (1, 0, p) for p in pre))


def _key(v):
    return (v[0], v[1], v[2], _pre_key(v[3]))


def _cmp(a, b) -> int:
    ka, kb = _key(a), _key(b)
    return (ka > kb) - (ka < kb)


# ---- ranges --------------------------------------------------------------------

_ZERO_PRE = (0,)   # "-0": lägsta tänkbara förhandsversion


def _partial(s: str):
    """'1.2' → (1, 2, None, ()); 'x' → (None, None, None, ())."""
    m = _PARTIAL_RE.match(s)
    if not m:
        raise RangeError(s)
    def num(g):
        return None if g is None or g in ("x", "X", "*") else int(g)
    ma, mi, pa = num(m.group(1)), num(m.group(2)), num(m.group(3))
    if ma is None:
        mi = pa = None
    elif mi is None:
        pa = None
    pre = tuple(int(p) if p.isdigit() else p for p in m.group(4).split(".")) if m.group(4) else ()
    if pre and pa is None:
        raise RangeError(s)
    return ma, mi, pa, pre


def _lower(ma, mi, pa, pre):
    return (ma or 0, mi or 0, pa or 0, pre)


def _x_upper(ma, mi):
    """Övre gräns (exklusiv, '-0') för en partiell version: 1 → <2.0.0-0, 1.2 → <1.3.0-0."""
    if mi is None:
        return (ma + 1, 0, 0, _ZERO_PRE)
    return (ma, mi + 1, 0, _ZERO_PRE)


def _comparators(token: str) -> list:
    """En del av ett led → lista av (op, version). Tom lista = vad som helst."""
    if token in ("", "*", "x", "X", "latest"):
        return []
    if token.startswith("~>"):
        token = "~" + token[2:]
    if token[0] == "^":
        ma, mi, pa, pre = _partial(token[1:])
        if ma is None:
            return []
        lo = _lower(ma, mi, pa, pre)
        if ma > 0 or mi is None:
            hi = (ma + 1, 0, 0, _ZERO_PRE)
        elif mi > 0 or pa is None:
            hi = (0, mi + 1, 0, _ZERO_PRE)
        else:
            hi = (0, 0, pa + 1, _ZERO_PRE)
        return [(">=", lo), ("<", hi)]
    if token[0] == "~":
        ma, mi, pa, pre = _partial(token[1:])
        if ma is None:
            return []
        lo = _lower(ma, mi, pa, pre)
        hi = (ma + 1, 0, 0, _ZERO_PRE) if mi is None else (ma, mi + 1, 0, _ZERO_PRE)
        return [(">=", lo), ("<", hi)]
    m = re.match(r"^(>=|<=|>|<|=)?\s*(.+)$", token)
    op, rest = (m.group(1) or "="), m.group(2)
    ma, mi, pa, pre = _partial(rest)
    full = pa is not None
    if op == "=":
        if ma is None:
            return []
        if full:
            return [("=", (ma, mi, pa, pre))]
        return [(">=", _lower(ma, mi, pa, ())), ("<", _x_upper(ma, mi))]
    if ma is None:                      # >* , <* osv.
        return [] if op in (">=", "<=") else [("<", (0, 0, 0, _ZERO_PRE))]
    if full:
        return [(op, (ma, mi, pa, pre))]
    if op == ">=":
        return [(">=", _lower(ma, mi, pa, ()))]
    if op == ">":                       # >1.2 → >=1.3.0 ; >1 → >=2.0.0
        nxt = _x_upper(ma, mi)
        return [(">=", (nxt[0], nxt[1], nxt[2], ()))]
    if op == "<":                       # <1.2 → <1.2.0-0
        return [("<", (ma, mi or 0, 0, _ZERO_PRE))]
    return [("<", _x_upper(ma, mi))]    # <=1.2 → <1.3.0-0


def parse_range(spec: str) -> list:
    """npm-range → lista av led (ELLER), varje led en lista av jämförelser (OCH)."""
    spec = (spec or "").strip()
    sets = []
    for part in spec.split("||"):
        part = part.strip()
        hy = re.match(r"^(\S+)\s+-\s+(\S+)$", part)
        if hy:
            a, b = _partial(hy.group(1)), _partial(hy.group(2))
            cmps = [] if a[0] is None else [(">=", _lower(*a))]
            if b[0] is not None:
                cmps.append(("<=", b) if b[2] is not None else ("<", _x_upper(b[0], b[1])))
            sets.append(cmps)
            continue
        # "> = 1.2" och ">= 1.2" → ">=1.2"
        part = re.sub(r"(>=|<=|>|<|=|\^|~>|~)\s+", r"\1", part)
        cmps = []
        for tok in part.split():
            cmps.extend(_comparators(tok))
        sets.append(cmps)
    return sets


def _test(op, v, c) -> bool:
    r = _cmp(v, c)
    return {"=": r == 0, ">=": r >= 0, "<=": r <= 0, ">": r > 0, "<": r < 0}[op]


def satisfies(version, sets: list) -> bool:
    for cmps in sets:
        if not all(_test(op, version, c) for op, c in cmps):
            continue
        if version[3]:   # förhandsversion: bara om ett led nämner samma tupel med förhandsdel
            if not any(c[3] and c[3] != _ZERO_PRE and c[:3] == version[:3] for _, c in cmps):
                continue
        return True
    return False


# ---- registret -----------------------------------------------------------------

def split_spec(spec: str) -> tuple[str, str]:
    """'react@^18' → ('react', '^18'); '@scope/x@1' → ('@scope/x', '1'); 'react' → ('react', '')."""
    spec = (spec or "").strip()
    at = spec.find("@", 1)
    return (spec, "") if at < 0 else (spec[:at], spec[at + 1:].strip())


def bedom(want: str, versions: list[str], tags: dict) -> bool | None:
    """Avgör en spec mot registrets versioner och dist-tags (ren funktion, testbar)."""
    want = (want or "").strip()
    if want in ("", "*", "x", "X", "latest"):
        return bool(versions)
    if want in tags:
        return True
    exakt = parse_version(want)
    if exakt is not None:
        return any(parse_version(v) == exakt for v in versions)
    try:
        sets = parse_range(want)
    except RangeError:
        # Ingen range: en tagg som inte finns? npm view gav då ingen tydlig 404 → None.
        return None
    parsed = [p for p in (parse_version(v) for v in versions) if p is not None]
    return any(satisfies(p, sets) for p in parsed)


async def _hamta(name: str, accept: str, timeout: float) -> tuple[int, dict | None]:
    """GET registret för ett paket → (statuskod, json). (0, None) vid nät-/tolkfel."""
    url = REGISTRY + quote(name, safe="@")   # @scope/x → @scope%2Fx
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as c:
            r = await c.get(url, headers={"Accept": accept})
    except Exception:  # noqa: BLE001 — nät/tidsgräns: kan inte avgöra
        return 0, None
    if r.status_code != 200:
        return r.status_code, None
    try:
        return 200, r.json()
    except ValueError:
        return 0, None


async def finns(spec: str, timeout: float = 25) -> bool | None:
    """True=finns, False=finns inte, None=kunde inte avgöra (som `npm view` förut)."""
    name, want = split_spec(spec)
    if not _NAME_RE.match(name):
        return None
    status, data = await _hamta(name, _ACCEPT, timeout)
    if status == 404:
        return False
    if status != 200 or data is None:
        return None
    versions = list((data.get("versions") or {}).keys())
    tags = data.get("dist-tags") or {}
    if not versions:
        return False   # paketet är avpublicerat: inget att installera
    return bedom(want, versions, tags)


async def skapad(name: str, timeout: float = 25) -> str | None:
    """När paketet registrerades i npm (ISO-tid ur `time.created`), eller None om okänt.

    Den förkortade packumenten saknar `time`, så hela hämtas – görs bara för paket utanför
    förkontrollens allowlist (2026-12-11: skydd mot påhittade namn som någon registrerat)."""
    if not _NAME_RE.match(name or ""):
        return None
    status, data = await _hamta(name, "application/json", timeout)
    if status != 200 or data is None:
        return None
    t = (data.get("time") or {}).get("created")
    return t if isinstance(t, str) else None
