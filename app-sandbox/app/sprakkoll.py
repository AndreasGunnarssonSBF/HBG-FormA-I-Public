"""Språkkoll för gränssnittstexten i genererade appar – helt lokalt.

Domarna hittade stavfel och engelska ord i den lokala kodmodellens appar ("Tyddig", "utrusting",
"infrastructure", "Din namn"). Den här modulen plockar ut den text användaren ser (JSX-text mellan
taggar, placeholder/title/aria-label/alt och strängliteraler som ser ut som UI-text) och slår upp
orden i en svensk Hunspell-ordlista (sv_SE från LibreOffice, Debian-paketet hunspell-sv) med spylls,
en Hunspell-implementation i ren Python. Ord som inte är svenska men finns i en engelsk ordlista
(en_US, hunspell-en-us) flaggas som engelska. Ingen text lämnar maskinen.

Sammansättningar: sv_SE-ordlistan har egna sammansättningsregler (mötesrumsbokning, ärendehantering
godtas direkt); som reserv godtas ord som kan delas i två ordlisteord (med eller utan fog-s).

Saknas spylls eller ordlistorna returnerar granska() en tom lista (släpper igenom; loggar en gång).
Ordlistorna letas i $SPRAKKOLL_ORDLISTOR, /usr/share/hunspell, /usr/share/myspell(/dicts) och
~/.local/share/hunspell (en utvecklardator).
"""
from __future__ import annotations

import itertools
import logging
import os
import re
import time
from functools import lru_cache

log = logging.getLogger(__name__)

UI_FILER = (".jsx", ".tsx", ".js", ".ts", ".mjs", ".html", ".vue", ".svelte")
SKIPPA_FIL = re.compile(r"(^|/)(node_modules|dist|build|public)/|\.config\.|vite-env|\.d\.ts$|"
                        r"(^|/)(main|index)\.(jsx|tsx|js|ts)$|(^|/)tests?/|\.test\.|\.spec\.")

# Ord som är vedertagna i svenskt gränssnitt eller tekniska namn (gemener).
GODKANDA = {
    "app", "appen", "appar", "apparna", "mejl", "mejla", "mejlet", "e-post", "epost", "webb", "chatt",
    "chatten", "dashboard", "dashboarden", "online", "offline", "logga", "inloggning", "utloggning",
    "pdf", "csv", "json", "excel", "word", "teams", "outlook", "sharepoint", "microsoft", "google",
    "react", "vite", "tailwind", "javascript", "github", "wifi", "qr", "url", "api", "id", "ok",
    "forma", "formai", "ai", "chatgpt", "openai", "ollama", "qwen", "markdown", "emoji", "zoom",
    "stad", "admin", "kanban", "todo", "faq", "segoe", "inter",
    "wav", "ogg", "webm", "mp3", "mp4", "png", "jpg", "jpeg", "svg", "docx", "xlsx", "pptx", "txt",
    # månader och veckodagar förkortade
    "jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "sept", "okt", "nov", "dec",
    "mån", "tis", "ons", "tor", "tors", "fre", "lör", "sön",
}
# Kommunens eget namn och ort (kommunprofilen, adresser.py) är egennamn, inte stavfel.
try:
    from . import adresser as _adresser
    for _t in (_adresser.ORG_NAMN, _adresser.ORG_ORT):
        for _o in re.findall(r"[^\W\d_]+", _t.lower()):
            GODKANDA |= {_o, _o + "s"}
except Exception:  # noqa: BLE001 – profilen är en hjälp, aldrig ett hinder
    pass
# Stammar för fackord som används i FormA(I)-appar (godtas med alla böjningar och i sammansättningar).
GODKANDA_STAMMAR = ("dashboard", "transkript", "embedding", "whisper", "triager", "chatbot", "prompt",
                    "token", "pdfjs", "diariser", "diarization", "webbapp", "widget", "mejl")

# Engelska UI-ord som alltid flaggas (även om de råkar finnas i sv-listan), med svenskt förslag.
ENGELSKA_UI = {
    "save": "Spara", "cancel": "Avbryt", "delete": "Ta bort", "edit": "Redigera", "loading": "Laddar",
    "search": "Sök", "settings": "Inställningar", "submit": "Skicka", "close": "Stäng", "next": "Nästa",
    "previous": "Föregående", "upload": "Ladda upp", "download": "Ladda ned", "error": "Fel",
    "name": "Namn", "email": "E-post", "date": "Datum", "login": "Logga in", "logout": "Logga ut",
    "add": "Lägg till", "remove": "Ta bort", "yes": "Ja", "title": "Rubrik", "description": "Beskrivning",
    "message": "Meddelande", "welcome": "Välkommen", "booking": "Bokning", "room": "Rum", "for": "för",
    "the": None, "and": "och", "with": "med", "your": "din/ditt", "home": "Start", "send": "Skicka",
    "reset": "Återställ", "update": "Uppdatera", "create": "Skapa", "view": "Visa",
    "hide": "Dölj", "select": "Välj", "choose": "Välj", "success": "Klart",
}

# Ord som aldrig är efterled i en sammansättning (tyd+dig, ut+rusting skulle annars slinka igenom).
INTE_EFTERLED = {"dig", "mig", "sig", "den", "det", "som", "och", "att", "för", "med", "till", "inte",
                 "han", "hon", "vi", "ni", "de", "dem", "oss", "er", "ett", "en", "var", "vad", "när",
                 "här", "där", "nu", "så", "om", "av", "på", "ur", "vid", "mot", "men", "eller", "dag"}

# Possessiv + substantiv där genus ofta blir fel ("Din namn"). Bara vanliga gränssnittsord.
NEUTRUM = {"namn", "telefonnummer", "nummer", "lösenord", "meddelande", "ärende", "konto", "svar",
           "resultat", "val", "innehåll", "förslag", "schema", "dokument", "protokoll", "mejl",
           "betyg", "användarnamn", "personnummer", "företag", "rum", "möte", "projekt", "datum"}
UTRUM = {"adress", "e-post", "e-postadress", "kommentar", "fråga", "bokning", "avdelning", "roll",
         "beskrivning", "anledning", "tid", "titel", "enhet", "förvaltning", "åsikt", "bedömning",
         "fil", "bild", "text", "rubrik", "signatur", "chef"}
POSSESSIV = {"din": "ditt", "min": "mitt", "ditt": "din", "mitt": "min"}

_BOKSTAV = "A-Za-zÀ-ÖØ-öø-ÿ"
_ORD = re.compile(rf"(?<![\w.@/$#\\-])[{_BOKSTAV}]+(?:-[{_BOKSTAV}]+)*(?![\w@/$\\]|\.\w)")
_UI_ATTR = re.compile(r"""\b(placeholder|title|aria-label|alt|label|helperText|tooltip|subtitle)\s*=\s*"""
                      r"""(?:"([^"\n]*)"|'([^'\n]*)'|\{\s*["'`]([^"'`\n]*)["'`]\s*\})""")
_KOD_ATTR = re.compile(r"""\b(className|class|style|href|src|type|name|id|key|htmlFor|rel|target|method|"""
                       r"""action|role|d|viewBox|fill|stroke|xmlns|for|lang|charset|content|value|accept|"""
                       r"""autoComplete|inputMode|pattern|data-[\w-]+)\s*=\s*(?:"[^"\n]*"|'[^'\n]*'|"""
                       r"""\{\s*`[^`]*`\s*\})""")
_JSX_TEXT = re.compile(r"(?<![=\-])>([^<>{}]+)(?=[<{])|(?<=\})([^<>{}]+)(?=<)")
_STRANG = re.compile(r""""((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)'|`((?:[^`\\]|\\.)*)`""")
# En strängliteral direkt efter de här är kod, inte gränssnittstext: jämförelser, case, CSS-egenskaper
# i style-objekt, HTTP-inställningar, nycklar och datumformatets val.
_KOD_SAMMANHANG_FORE = re.compile(
    r"(===|!==|==|!=|\bcase|\b(width|height|min\w*|max\w*|margin\w*|padding\w*|border\w*|background\w*|"
    r"color|font\w*|display|position|transition|animation\w*|transform\w*|box\w*|grid\w*|flex\w*|align\w*|"
    r"justify\w*|cursor|overflow\w*|text(Align|Decoration|Transform|Overflow)|whiteSpace|zIndex|top|left|"
    r"right|bottom|opacity|outline\w*|lineHeight|letterSpacing|verticalAlign|object\w*|gap|inset|place\w*|"
    r"resize|userSelect|pointerEvents|visibility|wordBreak|filter|method|mode|headers|credentials|cache|"
    r"responseType|type|key|accept|encoding|locale|timeZone|weekday|month|year|day|hour|minute|second|"
    r"era|unit|currency|dateStyle|timeStyle|behavior|block|inline|kind|facingMode)\s*:)\s*$")
_TAILWIND = re.compile(
    r"^(!?[a-z0-9]+:)*-?(p[xytblr]?|m[xytblr]?|[wh]|min|max|text|bg|border|rounded|flex|grid|gap|space|items|"
    r"justify|font|leading|tracking|shadow|ring|col|row|inset|top|left|right|bottom|z|opacity|transition|"
    r"duration|ease|animate|overflow|truncate|whitespace|divide|place|self|content|object|aspect|sr|cursor|"
    r"select|outline|underline|list|order|grow|shrink|basis|backdrop|blur|from|via|to|stroke|fill|"
    r"translate|scale|rotate|hidden|block|inline|relative|absolute|fixed|sticky|container|italic|uppercase|"
    r"lowercase|capitalize|antialiased|transform|pointer|resize|break|line|decoration|accent|caret|"
    r"btn|card|chip|badge|active|disabled|selected|open|error|success|warning|primary|secondary)(-[\w\[\]./%#]+)*$")
_KOD_TECKEN = re.compile(r"[;=]|&&|\|\||=>|\.\w+\(|\breturn\b|\bconst\b|\bfunction\b")


# --- Ordlistor ------------------------------------------------------------------------------------
def _hitta(namn: str) -> str | None:
    kat = [os.environ.get("SPRAKKOLL_ORDLISTOR", ""), "/usr/share/hunspell", "/usr/share/myspell/dicts",
           "/usr/share/myspell", os.path.expanduser("~/.local/share/hunspell")]
    for k in kat:
        if k and os.path.exists(os.path.join(k, namn + ".dic")) and os.path.exists(os.path.join(k, namn + ".aff")):
            return os.path.join(k, namn)
    return None


@lru_cache(maxsize=1)
def _ordlistor():
    """(sv, en) som spylls-ordlistor, eller (None, None) om något saknas."""
    try:
        from spylls.hunspell import Dictionary
    except ImportError:
        log.warning("sprakkoll: spylls saknas – språkkollen hoppas över")
        return None, None
    sv, en = _hitta("sv_SE"), _hitta("en_US")
    if not sv:
        log.warning("sprakkoll: sv_SE-ordlistan saknas – språkkollen hoppas över")
        return None, None
    return Dictionary.from_files(sv), (Dictionary.from_files(en) if en else None)


def tillganglig() -> bool:
    return _ordlistor()[0] is not None


@lru_cache(maxsize=20000)
def _svenskt(w: str) -> bool:
    sv, _ = _ordlistor()
    if sv.lookup(w) or sv.lookup(w.lower()) or _fackord(w.lower()):
        return True
    return _sammansatt(w.lower())


def _fackord(w: str) -> bool:
    return w in GODKANDA or w.startswith(GODKANDA_STAMMAR)


def _ordlisteord(w: str) -> bool:
    return bool(_ordlistor()[0].lookup(w)) or _fackord(w)


MAX_ORDLANGD = 40


@lru_cache(maxsize=50000)
def _sammansatt(w: str) -> bool:
    """Reserv för sammansättningar ordlistan inte känner: två ordlisteord, ev. med fog-s.
    Cachad: utan cache växer tiden exponentiellt med ordets längd (35 tecken tog 28 s). Ord över
    MAX_ORDLANGD prövas inte alls."""
    if len(w) < 7 or len(w) > MAX_ORDLANGD:
        return False
    for i in range(3, len(w) - 2):
        fore, efter = w[:i], w[i:]
        if efter in INTE_EFTERLED or len(efter) < 3:
            continue
        if not (_ordlisteord(efter) or (len(efter) >= 7 and _sammansatt(efter))):
            continue
        if _ordlisteord(fore) or (fore.endswith("s") and len(fore) > 4 and _ordlisteord(fore[:-1])):
            return True
    return False


@lru_cache(maxsize=20000)
def _engelskt(w: str) -> bool:
    _, en = _ordlistor()
    return bool(en and (en.lookup(w) or en.lookup(w.lower())))


@lru_cache(maxsize=2000)
def _forslag(w: str) -> str | None:
    sv, _ = _ordlistor()
    try:
        return next(itertools.islice(sv.suggest(w), 1), None)
    except Exception:  # spylls kan krascha på udda indata; ett förslag är bara en bonus
        return None


# --- Extrahering av användarsynlig text -----------------------------------------------------------
def _ta_bort_kommentarer(kod: str) -> str:
    kod = re.sub(r"/\*.*?\*/", " ", kod, flags=re.S)
    kod = re.sub(r"<!--.*?-->", " ", kod, flags=re.S)
    kod = re.sub(r"(?<![:\"'\w\\])//[^\n]*", " ", kod)
    kod = re.sub(r"<style\b.*?</style>", " ", kod, flags=re.S | re.I)
    kod = re.sub(r"^\s*import\b[^;\n]*(?:;|\n)", " ", kod, flags=re.M)
    kod = re.sub(r"\b(?:require|import)\s*\(\s*['\"][^'\"]*['\"]\s*\)", " ", kod)
    kod = re.sub(r"\bconsole\.\w+\((?:[^()]|\([^()]*\))*\)", " ", kod)
    return kod


def _ser_ut_som_ui(s: str) -> bool:
    s = s.strip()
    if not re.search(f"[{_BOKSTAV}]{{3}}", s):
        return False
    if "://" in s or re.search(r"[{};<>]|=>|var\(--|rgba?\(|\$\{", s):
        return False
    if re.fullmatch(r"[\w.\-]*\.(jsx?|tsx?|css|png|jpe?g|svg|json|csv|pdf|html|txt|md)", s, flags=re.I):
        return False
    if re.fullmatch(r"[YMDHhmsSa:\-/ .,]+", s):  # datumformat
        return False
    if re.search(r"\b\d+(\.\d+)?(px|rem|em|s|ms|vh|vw|fr|deg)\b|#[0-9a-fA-F]{3,8}\b|\b(sans-serif|serif|monospace)\b", s):
        return False  # CSS-värde
    tokens = s.split()
    if " " not in s:
        if "/" in s or s.startswith(("#", ".", "@", "-")):
            return False
        if re.search(r"[a-zåäö][A-Z]|_|\d", s):  # camelCase, snake_case, med siffror
            return False
        # Ensamma ord: bara med stor begynnelsebokstav eller å/ä/ö (gemena engelska ord är oftast nycklar)
        return s[0].isupper() or bool(re.search("[åäöÅÄÖ]", s))
    # Tailwind/CSS-klasslistor: de flesta token har bindestreck/kolon och gemener
    klassiga = sum(1 for t in tokens if _TAILWIND.match(t))
    if klassiga >= max(1, len(tokens) // 2):
        return False
    return True


def extrahera(innehall: str, path: str = "") -> list[str]:
    """Användarsynliga textbitar ur en JSX/JS/HTML-fil."""
    kod = _ta_bort_kommentarer(innehall)
    bitar: list[str] = []

    def ta_attr(m):
        bitar.append(re.sub(r"\$\{[^}]*\}", " ", next(g for g in m.groups()[1:] if g is not None)))
        return " "
    kod = _UI_ATTR.sub(ta_attr, kod)
    kod = _KOD_ATTR.sub(" ", kod)

    def ta_jsx(m):
        t = m.group(1) if m.group(1) is not None else m.group(2)
        if (re.search(f"[{_BOKSTAV}]{{3}}", t) and not _KOD_TECKEN.search(t)
                and t.count("(") == t.count(")") and not t.strip().endswith(("?", ":", "("))
                and not t.strip().startswith(")")):
            bitar.append(t)
            return " "
        return m.group(0)
    if path.endswith((".jsx", ".tsx", ".html", ".vue", ".svelte")) or "<" in kod:
        kod = _JSX_TEXT.sub(ta_jsx, kod)

    for m in _STRANG.finditer(kod):
        fore, efter = kod[max(0, m.start() - 40):m.start()], kod[m.end():m.end() + 6]
        if _KOD_SAMMANHANG_FORE.search(fore) or re.match(r"\s*(===|!==|==|!=|in\b)", efter):
            continue  # jämförelse, case, CSS/HTTP-värde
        if re.search(r"\bclass(Name)?\s*=\s*\{[^}]*$|\b(clsx|classNames|cn|cx)\([^)]*$", fore):
            continue  # klassnamn i ett uttryck: className={aktiv ? 'chip active' : 'chip'}
        if re.search(r"[{,(\[]\s*$", fore) and re.match(r"\s*:", efter) and not re.search(r"\?\s*$", fore):
            continue  # objektnyckel: { 'Content-Type': ... }
        s = next(g for g in m.groups() if g is not None)
        if m.group(3) is not None:  # mall-literal: ersätt ${...} med mellanslag
            s = re.sub(r"\$\{(?:[^{}]|\{[^{}]*\})*\}", " ", s)
        s = re.sub(r"\\[ntr]|&#\d+;|&[a-z]+;", " ", s)  # \n, &#10; och &nbsp; är mellanrum
        if _ser_ut_som_ui(s):
            bitar.append(s)
    return [b.strip() for b in bitar if b.strip()]


# --- Granskning -----------------------------------------------------------------------------------
def _meningar(text: str):
    """Ger (ord, är_första_i_meningen) för varje ord i en textbit."""
    for del_ in re.split(r"(?<=[.!?:•–—|])\s+|\n", text):
        forsta = True
        for m in _ORD.finditer(del_):
            yield m.group(0), forsta
            forsta = False


def _kontrollera_ord(w: str, forsta: bool):
    """None om ordet är ok, annars ('stavning'|'engelska', förslag-nyckel)."""
    lag = w.lower()
    if lag in ENGELSKA_UI:
        return "engelska", ENGELSKA_UI[lag]
    if len(w) < 3 or lag in GODKANDA:
        return None
    if w.isupper() or re.search(r"[a-zåäöé][A-ZÅÄÖ]", w):  # förkortningar, camelCase
        return None
    if "-" in w:
        delar = [d for d in w.split("-") if len(d) >= 3 and not d.isupper()]
        if _svenskt(w) or all(_svenskt(d) or d.lower() in GODKANDA for d in delar):
            return None
        fel = next(d for d in delar if not (_svenskt(d) or d.lower() in GODKANDA))
        return ("engelska", None) if _engelskt(fel) else ("stavning", fel)
    if _svenskt(w):
        return None
    if w[0].isupper() and not forsta:  # troligen egennamn mitt i en mening
        return None
    if _engelskt(w):
        return "engelska", None
    return "stavning", w


def granska_detaljer(filer: list[dict], forslag_budget_s: float = 4.0) -> list[dict]:
    """Som granska(), men med typ ('stavning'|'engelska'|'genus') och textbiten ordet stod i."""
    if not tillganglig():
        return []
    fynd, sett = [], set()
    start_forslag = None
    for f in filer:
        path, innehall = f.get("path", ""), f.get("content") or ""
        if not path.endswith(UI_FILER) or SKIPPA_FIL.search(path):
            continue
        for bit in extrahera(innehall, path):
            for m in re.finditer(r"\b(din|min|ditt|mitt)\s+([\wåäö-]+)", bit, flags=re.I):
                pos, subst = m.group(1), m.group(2).lower()
                fel = (pos.lower() in ("din", "min") and subst in NEUTRUM) or \
                      (pos.lower() in ("ditt", "mitt") and subst in UTRUM)
                if fel and (m.group(0).lower(), path) not in sett:
                    sett.add((m.group(0).lower(), path))
                    ratt = POSSESSIV[pos.lower()]
                    ratt = ratt.capitalize() if pos[0].isupper() else ratt
                    fynd.append({"ord": m.group(0), "forslag": f"{ratt} {m.group(2)}", "fil": path,
                                 "typ": "genus", "text": bit[:120]})
            for w, forsta in _meningar(bit):
                if (w, path) in sett:
                    continue
                res = _kontrollera_ord(w, forsta)
                if not res:
                    continue
                sett.add((w, path))
                typ, nyckel = res
                forslag = None
                if typ == "engelska":
                    forslag = nyckel
                elif nyckel:
                    if start_forslag is None:
                        start_forslag = time.monotonic()
                    if time.monotonic() - start_forslag < forslag_budget_s:
                        forslag = _forslag(nyckel)
                    if forslag and nyckel != w:  # felet satt i en del av ett bindestrecksord
                        forslag = w.replace(nyckel, forslag)
                fynd.append({"ord": w, "forslag": forslag, "fil": path, "typ": typ, "text": bit[:120]})
    return fynd


def granska(filer: list[dict]) -> list[tuple[str, str | None, str]]:
    """Flaggar ord i appens gränssnittstext som inte är svenska eller är felstavade.

    filer: [{"path": ..., "content": ...}]. Returnerar [(ord, förslag eller None, fil)], ett per ord och fil.
    """
    return [(f["ord"], f["forslag"], f["fil"]) for f in granska_detaljer(filer)]


def som_granskningstext(fynd: list[dict], max_antal: int = 25) -> str:
    """Kort text att lägga till i granskningssteget (lokal_lyft.GRANSKNING_INSTRUKTION)."""
    if not fynd:
        return ""
    rader = []
    for f in fynd[:max_antal]:
        typ = {"engelska": "engelskt ord", "genus": "fel genus", "stavning": "felstavat?"}[f["typ"]]
        rad = f'- "{f["ord"]}" ({typ}{", förslag: " + f["forslag"] if f["forslag"] else ""}) i {f["fil"]}'
        rader.append(rad)
    return ("Språkkollen (lokal ordlista) flaggade dessa ord i gränssnittet. Rätta de som är fel; "
            "egennamn och fackord som är rätt låter du stå:\n" + "\n".join(rader))
