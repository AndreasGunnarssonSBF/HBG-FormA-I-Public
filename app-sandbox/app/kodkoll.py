"""Kodkoll för genererade React-appar – snabb, deterministisk och helt lokal.

Domarna hittade samma slags buggar gång på gång i den lokala kodmodellens appar: "dagens datum" via
toISOString() (fel dygn i svensk tid före 01/02), ljud som skickas som rå body till ./ai/transcribe,
en canvas med ref som renderas villkorligt och ritas i en effekt, komponenter och funktioner som används
men aldrig definieras, importer av filer eller paket som inte finns. Den här modulen hittar dem med
reguljära uttryck och en enkel tokenisering (ren Python – app-sandbox har ingen Node), så att den
lokala modellen kan rätta dem i granskningsrundan innan appen levereras. Ingen kod lämnar maskinen.

Hög precision går före täckning: en regel flaggar bara det som nästan säkert är fel. Regler som gav för
många falsklarm på riktiga appar (provet 2026-12-11) är borttagna – se kommentaren vid REGLER.

  granska(filer, ovriga=None) -> [{regel, fil, rad, utdrag, rad_text}]
      filer:  [{"path", "content"}] – appens filer (vid en ändring: de filer modellen skrev).
      ovriga: övriga filer i projektet (vid en ändring), så att importer mot dem inte flaggas.
  som_granskningstext(fynd) -> str   (tom sträng när inget hittades)
"""
from __future__ import annotations

import json
import posixpath
import re

KOD_FILER = (".js", ".jsx", ".ts", ".tsx", ".mjs")
SKIPPA_FIL = re.compile(r"(^|/)(node_modules|dist|build|server)/|\.d\.ts$|\.(test|spec)\.[jt]sx?$")
UPPLOSNING = ("", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".json", "/index.js", "/index.jsx",
              "/index.ts", "/index.tsx")

# Regel -> förklaring till modellen (kort, med rättningen).
REGLER = {
    "datum-iso": "toISOString() ger UTC-tid: dagens datum blir gårdagens i svensk tid före kl. 01/02, och ett "
                 "lokalt datum (new Date(år, mån, dag)) blir alltid dagen före. Bygg 'YYYY-MM-DD' av "
                 "getFullYear(), getMonth()+1 och getDate().",
    "ref-villkorlig": "Elementet med ref renderas villkorligt men används i en useEffect som inte körs om när "
                      "villkoret ändras – ref.current är då null. Rendera elementet alltid (dölj med CSS) "
                      "eller lägg villkoret i effektens beroendelista.",
    "transcribe-body": "./ai/transcribe och ./ai/dokument tar multipart/form-data: const fd = new FormData(); "
                       "fd.append('file', fil); fetch('./ai/transcribe', { method: 'POST', body: fd }).",
    "transcribe-falt": "Fältet i FormData måste heta 'file': fd.append('file', fil).",
    "multipart-header": "Sätt inte Content-Type själv när body är FormData – webbläsaren måste lägga till "
                        "boundary. Ta bort headern.",
    "files-formdata": "./files tar filen som RÅ body, inte FormData: fetch('./files', { method: 'POST', "
                      "headers: { 'X-Filename': fil.name, 'Content-Type': fil.type }, body: fil }).",
    "odefinierad": "Används men definieras eller importeras aldrig i filen.",
    "namn-med-mellanslag": "Ett namn i koden innehåller ett mellanslag (t.ex. 'hanteraFra ga') – det är ett "
                           "syntaxfel och bygget stoppas. Skriv namnet som ett ord, helst på engelska "
                           "(handleQuestion), och samma stavning överallt där det används.",
    "komponent-odefinierad": "JSX-komponenten definieras eller importeras aldrig i filen.",
    "import-fil-saknas": "Importen pekar på en fil som inte finns bland appens filer.",
    "export-saknas": "Filen som importeras exporterar inte det namnet.",
    "paket-saknas": "Paketet importeras men står inte i package.json (dependencies) – bygget misslyckas.",
    "package-json-trasig": "package.json är inte giltig JSON – npm install misslyckas.",
}
# Släppta efter mätningen på 146 appar från Qwen4 och Qwen3.8 (2026-12-11):
#   tom-app (listan börjar tom och ingen exempeldata finns): 28 appar flaggades, ingen av dem där
#     beställningen bad om testdata – dokument-Q&A, enkäter och formulär ska börja tomma. Kräver
#     beställningen för att bli träffsäker; granskningsinstruktionen frågar redan efter testdata.
#   datum-jamforelse (Date mot sträng via enkel typgissning per fil): 0 träffar, och namnen återanvänds
#     mellan scope – risk för falsklarm utan nytta.
#   medlemsrot-odefinierad (x.y där x saknas): JSX-text som "t.ex." ser ut som kod.
#   Obalanserade parenteser som syntaxkontroll: kräver en riktig JSX-parser (Node finns inte här).
# Anrop i JSX-text ("FormA(I)") gav 8 falsklarm för odefinierad i första mätningen – därför _utan_jsx_text.

NYCKELORD = set("""
break case catch class const continue debugger default delete do else export extends finally for function
if import in instanceof let new return super switch this throw try typeof var void while with yield await
async of static get set from as true false null undefined NaN Infinity arguments constructor
""".split())

GLOBALA = set("""
fetch setTimeout clearTimeout setInterval clearInterval requestAnimationFrame cancelAnimationFrame
requestIdleCallback cancelIdleCallback queueMicrotask structuredClone parseInt parseFloat isNaN isFinite
encodeURIComponent decodeURIComponent encodeURI decodeURI escape unescape alert confirm prompt atob btoa
Number String Boolean Array Object Date Math JSON Promise Map Set WeakMap WeakSet WeakRef Symbol Proxy
Reflect Error TypeError RangeError SyntaxError ReferenceError EvalError URIError AggregateError RegExp Intl
BigInt Function URL URLSearchParams Blob File FileReader FileList FormData Headers Request Response
AbortController AbortSignal TextEncoder TextDecoder Image Audio Option MediaRecorder MediaStream
Notification WebSocket EventSource Worker SharedWorker BroadcastChannel getComputedStyle matchMedia require
print scrollTo scrollBy open close focus blur postMessage ResizeObserver IntersectionObserver
MutationObserver PerformanceObserver CustomEvent Event KeyboardEvent MouseEvent DOMParser XMLSerializer
XMLHttpRequest Uint8Array Uint8ClampedArray Uint16Array Uint32Array Int8Array Int16Array Int32Array
Float32Array Float64Array BigInt64Array BigUint64Array ArrayBuffer SharedArrayBuffer DataView
DOMException DOMRect Path2D OffscreenCanvas ImageData ImageBitmap createImageBitmap AudioContext
webkitAudioContext OfflineAudioContext SpeechSynthesisUtterance SpeechRecognition webkitSpeechRecognition
ClipboardItem Selection Range Node Element HTMLElement HTMLCanvasElement HTMLInputElement
HTMLImageElement HTMLVideoElement HTMLAudioElement Document Window Location History Storage Crypto
crypto navigator window document console localStorage sessionStorage location history performance
screen globalThis self process module exports __dirname __filename defineConfig
""".split())

# Paket som inte behöver stå i package.json (Node-inbyggda i konfigfiler, Vites virtuella moduler).
NODE_INBYGGDA = set("""
assert buffer child_process crypto events fs http https module net os path process querystring stream
string_decoder timers tls url util vm worker_threads zlib
""".split())

_ID = r"[A-Za-z_$][\w$]*"


# --- Tokenisering ---------------------------------------------------------------------------------

def _rensa(kod: str) -> tuple[str, str]:
    """(utan_kommentarer, bara_kod). Båda har samma längd och radbrytningar som originalet.

    utan_kommentarer: kommentarerna blankade. bara_kod: dessutom innehållet i strängar, mallsträngars
    fasta delar och reguljära uttryck blankade (uttrycken i ${...} står kvar). Ett ostängt '…' eller "…"
    slutar vid radslutet, så en apostrof i JSX-text inte äter resten av filen.
    """
    n = len(kod)
    uk = list(kod)
    bk = list(kod)

    def blanka(lista, a, b):
        for i in range(a, b):
            if lista[i] != "\n":
                lista[i] = " "

    i = 0
    mall_stack: list[int] = []  # klammerdjup per öppen ${ i en mallsträng
    djup = 0
    forra = ""  # senaste tecken som inte är blanktecken (i koden)
    forra_ord = ""
    while i < n:
        c = kod[i]
        if c == "/" and i + 1 < n and kod[i + 1] == "/":
            j = kod.find("\n", i)
            j = n if j < 0 else j
            blanka(uk, i, j)
            blanka(bk, i, j)
            i = j
            continue
        if c == "/" and i + 1 < n and kod[i + 1] == "*":
            j = kod.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blanka(uk, i, j)
            blanka(bk, i, j)
            i = j
            continue
        if c in "'\"":
            j = i + 1
            while j < n and kod[j] != c and kod[j] != "\n":
                j += 2 if kod[j] == "\\" else 1
            blanka(bk, i + 1, min(j, n))
            i = min(j + 1, n)
            forra = c
            continue
        if c == "`" or (c == "}" and mall_stack and mall_stack[-1] == djup):
            if c == "}":
                mall_stack.pop()
            j = i + 1
            while j < n and kod[j] != "`":
                if kod[j] == "\\":
                    j += 2
                    continue
                if kod[j] == "$" and j + 1 < n and kod[j + 1] == "{":
                    break
                j += 1
            blanka(bk, i + 1, min(j, n))
            if j < n and kod[j] == "$":
                mall_stack.append(djup)
                i = j + 2
            else:
                i = j + 1
            forra = "`"
            continue
        if c == "/" and (forra in "(,=:[!&|?{};+-*%~^" or forra == "" or
                         forra_ord in ("return", "typeof", "case", "do", "else", "in", "of", "yield")):
            # reguljärt uttryck
            j = i + 1
            i_klass = False
            while j < n and kod[j] != "\n":
                if kod[j] == "\\":
                    j += 2
                    continue
                if kod[j] == "[":
                    i_klass = True
                elif kod[j] == "]":
                    i_klass = False
                elif kod[j] == "/" and not i_klass:
                    break
                j += 1
            if j < n and kod[j] == "/":
                blanka(bk, i + 1, j)
                i = j + 1
                forra = "/"
                continue
        if c == "{":
            djup += 1
        elif c == "}":
            djup -= 1
        if not c.isspace():
            if c.isalnum() or c in "_$":
                m = re.match(r"[\w$]+", kod[i:i + 40])
                forra_ord = m.group(0)
                forra = forra_ord[-1]
                i += len(forra_ord)
                continue
            forra, forra_ord = c, ""
        i += 1
    return "".join(uk), "".join(bk)


def _para(text: str, start: int, oppna: str = "(", stang: str = ")") -> int:
    """Index för parentesen som stänger den vid start (i bara_kod). -1 om den inte stängs."""
    d = 0
    for i in range(start, len(text)):
        if text[i] == oppna:
            d += 1
        elif text[i] == stang:
            d -= 1
            if d == 0:
                return i
    return -1


def _rad(kod: str, pos: int) -> int:
    return kod.count("\n", 0, pos) + 1


def _fynd(regel: str, fil: str, kod: str, pos: int, utdrag: str) -> dict:
    rad = _rad(kod, pos)
    rad_text = kod.splitlines()[rad - 1].strip() if kod else ""
    return {"regel": regel, "fil": fil, "rad": rad, "utdrag": utdrag.strip()[:120],
            "rad_text": rad_text[:160]}


# --- Datum ----------------------------------------------------------------------------------------

# Datumdelen av toISOString(): .slice(0, n) / .substring(0, n) / .substr(0, n) / .split('T')[0].
_ISO_DATUM = re.compile(
    r"\.\s*(?:toISOString|toJSON)\(\)\s*\.\s*(?:(?:slice|substring|substr)\(\s*0\s*,"
    r"|split\(\s*['\"`]T['\"`]\s*\)\s*\[\s*0\s*\])")
# Undantag: new Date(<ett argument>) – en 'YYYY-MM-DD'-sträng tolkas som UTC, och då är
# toISOString().slice(0, 10) samma dag. Allt annat (new Date(), new Date(år, mån, dag), ett datum som
# räknats fram med setDate/setHours) är lokal tid och hamnar på fel dygn.
_ETT_ARGUMENT = re.compile(r"new\s+Date\(\s*(?!Date\.now)[^(),]+\)\s*$")


def _datum(fil: str, kod: str, uk: str) -> list[dict]:
    ut, sett = [], set()
    for m in _ISO_DATUM.finditer(uk):
        radstart = uk.rfind("\n", 0, m.start()) + 1
        radslut = uk.find("\n", m.end())
        fore, rad_hel = uk[radstart:m.start()], uk[radstart:radslut if radslut >= 0 else None]
        if _ETT_ARGUMENT.search(fore) or "getTimezoneOffset" in rad_hel:
            continue
        rad = _rad(kod, m.start())
        if rad in sett:
            continue
        sett.add(rad)
        mottagare = re.search(r"(new\s+Date\([^;]*\)|[\w$.\]\)]+)\s*$", fore)
        ut.append(_fynd("datum-iso", fil, kod, m.start(),
                        (mottagare.group(1) if mottagare else "") + m.group(0).replace(" ", "") + "…"))
    return ut


# --- Villkorligt renderad ref som används i en effekt ----------------------------------------------

def _klammerpar(bk: str) -> list[tuple[int, int]]:
    par, stack = [], []
    for i, c in enumerate(bk):
        if c == "{":
            stack.append(i)
        elif c == "}" and stack:
            par.append((stack.pop(), i))
    return par


_VILLKOR = re.compile(r"\{([^{};]*?)(?:&&|\?)\s*\(?\s*<")


def _anrop_med_beroenden(bk: str, monster: str) -> list[tuple[str, set[str] | None, int]]:
    """(innehåll, beroenden eller None, position) för varje anrop som matchar monster( … , [deps])."""
    ut = []
    for m in re.finditer(monster, bk):
        a = m.end() - 1
        b = _para(bk, a)
        if b < 0:
            continue
        inne = bk[a + 1:b]
        dm = re.search(r",\s*\[([^\[\]]*)\]\s*$", inne)
        ut.append((inne, set(re.findall(_ID, dm.group(1))) if dm else None, m.start()))
    return ut


def _ref_villkorlig(fil: str, kod: str, bk: str) -> list[dict]:
    refs = list(re.finditer(rf"\bref=\{{\s*({_ID})\s*\}}", bk))
    if not refs:
        return []
    par = _klammerpar(bk)
    # useCallback-funktioner: en effekt som anropar dem använder det de använder
    callbacks = {}
    for m in re.finditer(rf"\b(?:const|let)\s+({_ID})\s*=\s*useCallback\(", bk):
        for inne, beroenden, _ in _anrop_med_beroenden(bk[m.end() - len("useCallback("):], r"useCallback\("):
            callbacks[m.group(1)] = (inne, beroenden or set())
            break
    effekter = []
    for inne, beroenden, _ in _anrop_med_beroenden(bk, r"\buse(?:Layout)?Effect\("):
        if beroenden is not None:
            for namn, (cb_inne, cb_ber) in callbacks.items():
                if re.search(rf"(?<![\w$.]){re.escape(namn)}\b", inne):
                    inne += "\n" + cb_inne
                    beroenden = beroenden | cb_ber
        effekter.append((inne, beroenden))
    ut, sett = [], set()
    for r in refs:
        namn = r.group(1)
        if namn in sett:
            continue
        villkor = None
        for a, b in par:
            if a < r.start() < b:
                vm = _VILLKOR.match(bk, a)
                if vm and vm.end() <= r.start():
                    villkor = vm.group(1)
                    break
        if villkor is None:
            continue
        villkorsnamn = set(re.findall(_ID, villkor)) - NYCKELORD
        for inne, beroenden in effekter:
            if not re.search(rf"(?<![\w$.]){re.escape(namn)}\.current\b", inne):
                continue
            if beroenden is None or beroenden & villkorsnamn:
                continue  # körs varje rendering, eller om när villkoret ändras
            sett.add(namn)
            ut.append(_fynd("ref-villkorlig", fil, kod, r.start(),
                            f"ref={{{namn}}} inuti {{{' '.join(villkor.split())} …}}"))
            break
    return ut


# --- ./ai/transcribe, ./ai/dokument och ./files ---------------------------------------------------

def _fetch_anrop(uk: str, bk: str):
    """(url_text, alternativtext, position) för varje fetch-anrop med en strängadress eller en
    variabel som tilldelats en sträng i filen."""
    konstanter = {m.group(1): m.group(2) for m in
                  re.finditer(rf"\b(?:const|let|var)\s+({_ID})\s*=\s*[`'\"]([^`'\"\n]*)[`'\"]", uk)}
    for m in re.finditer(r"(?<![\w$.])fetch\(", bk):
        a = m.end() - 1
        b = _para(bk, a)
        if b < 0:
            continue
        args = uk[a + 1:b]
        um = re.match(r"\s*[`'\"]([^`'\"]*)[`'\"]", args)
        if um:
            url = um.group(1)
        else:
            vm = re.match(rf"\s*({_ID})\s*[,)]?", args + ")")
            url = konstanter.get(vm.group(1), "") if vm else ""
        komma = bk[a + 1:b]
        # alternativen = allt efter första kommatecknet på djup 0
        d, k = 0, -1
        for i, c in enumerate(komma):
            if c in "([{":
                d += 1
            elif c in ")]}":
                d -= 1
            elif c == "," and d == 0:
                k = i
                break
        alt = args[k + 1:] if k >= 0 else ""
        yield url, alt, m.start()


def _body_uttryck(alt: str, uk: str) -> str | None:
    bm = re.search(r"(?<![\w$])body\s*(?::\s*([^,}\n]+)|(?=[,}\s]))", alt)
    if not bm:
        # alternativen kan vara en variabel: fetch(url, opts)
        vm = re.match(rf"\s*({_ID})\s*$", alt)
        if vm:
            dm = re.search(rf"\b{re.escape(vm.group(1))}\s*=\s*\{{([^;]*)", uk)
            if dm:
                return _body_uttryck(dm.group(1), uk)
        return None
    return (bm.group(1) or "body").strip()


def _ar_formdata(uttryck: str, uk: str) -> bool | None:
    """True/False när det går att avgöra, None annars."""
    if "FormData" in uttryck:
        return True
    namn = re.match(rf"({_ID})$", uttryck)
    if not namn:
        return None
    dm = re.search(rf"\b{re.escape(namn.group(1))}\s*=\s*([^;\n]+)", uk)
    if dm:
        if "FormData" in dm.group(1):
            return True
        return False
    # parameter till en funktion e.d.: avgör bara om filen inte innehåller FormData alls
    return False if "FormData" not in uk else None


def _uppladdning(fil: str, kod: str, uk: str, bk: str) -> list[dict]:
    ut = []
    for url, alt, pos in _fetch_anrop(uk, bk):
        ai = re.search(r"ai/(transcribe|dokument)\b", url)
        filer = re.search(r"(^|/)files/?$", url)
        if not (ai or filer):
            continue
        if not re.search(r"method\s*:\s*['\"`]POST", alt, re.I) and not ai:
            continue
        body = _body_uttryck(alt, uk)
        if ai:
            if re.search(r"['\"]?content-type['\"]?\s*:\s*['\"`]multipart", alt, re.I):
                ut.append(_fynd("multipart-header", fil, kod, pos, "'Content-Type': 'multipart/form-data'"))
            if body is not None and _ar_formdata(body, uk) is False:
                ut.append(_fynd("transcribe-body", fil, kod, pos, f"fetch('{url}', {{ body: {body} }})"))
                continue
            falt = re.findall(r"\.append\(\s*['\"`]([^'\"`]+)['\"`]", uk)
            if falt and "file" not in falt and "FormData" in uk:
                fm = re.search(r"\.append\(\s*['\"`]([^'\"`]+)['\"`]", uk)
                ut.append(_fynd("transcribe-falt", fil, kod, fm.start(), fm.group(0) + "…"))
        elif filer and body is not None and _ar_formdata(body, uk) is True:
            ut.append(_fynd("files-formdata", fil, kod, pos, f"fetch('{url}', {{ body: {body} }})"))
    return ut


# --- Odefinierade namn ----------------------------------------------------------------------------

def _identifierare(text: str) -> set[str]:
    return set(re.findall(_ID, text))


def _bindningar(uk: str, bk: str) -> set[str]:
    """Alla namn som kan vara bundna någonstans i filen (generöst: hellre ett missat fel än ett falsklarm)."""
    b: set[str] = set()
    # importer
    for m in re.finditer(r"\bimport\s+([^;]*?)\s+from\s+['\"`]", uk, re.S):
        b |= _identifierare(re.sub(r"\b(type|as)\b", " ", m.group(1)))
    for m in re.finditer(r"\bimport\s*\{", bk):
        b |= _identifierare(bk[m.end():bk.find("}", m.end())])
    # const/let/var med mönster
    for m in re.finditer(r"\b(?:const|let|var)\s+", bk):
        i = m.end()
        if i < len(bk) and bk[i] in "{[":
            j = _para(bk, i, bk[i], "}" if bk[i] == "{" else "]")
            b |= _identifierare(bk[i:j + 1] if j > 0 else bk[i:i + 200])
        else:
            nm = re.match(_ID, bk[i:])
            if nm:
                b.add(nm.group(0))
    # funktioner, klasser och deras parametrar
    for m in re.finditer(rf"\b(?:function\s*\*?\s*({_ID})?|class\s+({_ID}))", bk):
        b |= {g for g in m.groups() if g}
    for m in re.finditer(rf"\bfunction\s*\*?\s*(?:{_ID})?\s*\(", bk):
        j = _para(bk, m.end() - 1)
        if j > 0:
            b |= _identifierare(bk[m.end():j])
    for m in re.finditer(r"=>", bk):
        # parametrar före pilen: x => eller ( … ) =>
        k = m.start() - 1
        while k >= 0 and bk[k].isspace():
            k -= 1
        if k >= 0 and bk[k] == ")":
            d = 0
            for s in range(k, -1, -1):
                if bk[s] == ")":
                    d += 1
                elif bk[s] == "(":
                    d -= 1
                    if d == 0:
                        b |= _identifierare(bk[s:k + 1])
                        break
        else:
            pm = re.search(rf"({_ID})\s*$", bk[max(0, k - 60):k + 1])
            if pm:
                b.add(pm.group(1))
    # metoder (name(args) {), catch-parametrar, tilldelningar, for-in/of-variabler
    for m in re.finditer(rf"({_ID})\s*\([^()]*\)\s*\{{", bk):
        b.add(m.group(1))
    for m in re.finditer(rf"\bcatch\s*\(\s*({_ID})", bk):
        b.add(m.group(1))
    for m in re.finditer(rf"(?<![\w$.])({_ID})\s*=(?![=>])", bk):
        b.add(m.group(1))
    return b


_JSX_TAGG = re.compile(r"<(?:[A-Za-z][\w.:-]*(?:\s[^<>]*?)?|/[A-Za-z][\w.:-]*\s*|)/?>")


def _utan_jsx_text(bk: str) -> str:
    """Blankar '(' i JSX-text (texten mellan en tagg och nästa <, { eller }), t.ex. "FormA(I)" i <p>…</p>."""
    ut = list(bk)
    for m in _JSX_TAGG.finditer(bk):
        j = m.end()
        while j < len(bk) and bk[j] not in "<{}":
            j += 1
        text = bk[m.end():j]
        if ";" in text or "=>" in text or "=" in text.replace("==", ""):
            continue  # ser ut som kod, inte text
        for i in range(m.end(), j):
            if ut[i] == "(":
                ut[i] = " "  # bara parenteserna: "namn(" i text ska inte se ut som ett anrop
    return "".join(ut)


_NAMN_MELLANSLAG = re.compile(r"\b(?:const|let|var|function)\s+([A-Za-z_$][\w$]*\s+[A-Za-z_$][\w$]*)\s*(?:=(?!=)|\()")


def _namn_med_mellanslag(fil: str, kod: str, bk: str) -> list[dict]:
    """const hanteraFra ga = … – modellen delar ibland ett svenskt namn mitt i (å/ä/ö-gränsen)."""
    ut = []
    for m in _NAMN_MELLANSLAG.finditer(bk):
        if m.group(1).split()[1] in ("of", "in"):
            continue
        ut.append(_fynd("namn-med-mellanslag", fil, kod, m.start(1), m.group(1)))
    return ut


def _odefinierade(fil: str, kod: str, uk: str, bk: str) -> list[dict]:
    bundna = _bindningar(uk, bk) | NYCKELORD | GLOBALA
    bk = _utan_jsx_text(bk)
    ut, sett = [], set()
    # anrop: namn( – utan blanksteg (så att JSX-text som "Spara (utkast)" inte räknas)
    for m in re.finditer(rf"(?<![\w$.#@])({_ID})\((?!\s*\))?", bk):
        namn = m.group(1)
        if namn in bundna or namn in sett:
            continue
        fore = bk[max(0, m.start() - 12):m.start()]
        if re.search(r"(function\s*\*?\s*|\?\.\s*|\.\s*)$", fore):
            continue
        sett.add(namn)
        ut.append(_fynd("odefinierad", fil, kod, m.start(), namn + "(…)"))
    # händelsehanterare: onClick={namn} – en felstavad hanterare (rensra i stället för rensa) kraschar
    # appen först när sidan ritas, efter ett lyckat bygge
    for m in re.finditer(rf"\bon[A-Z]\w*\s*=\s*\{{\s*({_ID})\s*\}}", bk):
        namn = m.group(1)
        if namn in bundna or namn in sett:
            continue
        sett.add(namn)
        ut.append(_fynd("odefinierad", fil, kod, m.start(1), "{" + namn + "}"))
    # JSX-komponenter: <Namn  (men inte TypeScript-generik som Array<Namn>)
    for m in re.finditer(r"(?<![\w$.\]\)])<\s*([A-Z][\w$]*)(?=[\s/>.])", bk):
        namn = m.group(1)
        if namn in bundna or namn in sett:
            continue
        sett.add(namn)
        ut.append(_fynd("komponent-odefinierad", fil, kod, m.start(), f"<{namn}"))
    return ut


# --- Importer -------------------------------------------------------------------------------------

_IMPORT = re.compile(
    r"\bimport\s+(?:(?P<vad>[^;'\"`]*?)\s+from\s+)?['\"](?P<kalla>[^'\"]+)['\"]"
    r"|\bimport\(\s*['\"](?P<dyn>[^'\"]+)['\"]\s*\)"
    r"|\bexport\s+(?:\*|\{[^}]*\})\s+from\s+['\"](?P<re>[^'\"]+)['\"]")


def _paketnamn(kalla: str) -> str:
    delar = kalla.split("/")
    return "/".join(delar[:2]) if kalla.startswith("@") else delar[0]


def _losa(fran: str, kalla: str, sokvagar: set[str]) -> str | None:
    if kalla.startswith("/"):
        bas = posixpath.normpath(kalla.lstrip("/"))
    else:
        bas = posixpath.normpath(posixpath.join(posixpath.dirname(fran), kalla))
    bas = bas.split("?")[0]
    for s in UPPLOSNING:
        if bas + s in sokvagar:
            return bas + s
    if not kalla.startswith("/"):
        # Vite löser /src/... från projektroten; prova även public/ för tillgångar
        if "public/" + bas in sokvagar:
            return "public/" + bas
    return None


def _exporter(kod: str) -> set[str] | None:
    """Exporterade namn ('default' för standardexport). None om filen exporterar allt från en annan."""
    uk, bk = _rensa(kod)
    if re.search(r"\bexport\s+\*\s+from", uk) or "module.exports" in bk:
        return None
    ut = set()
    if re.search(r"\bexport\s+default\b", bk):
        ut.add("default")
    for m in re.finditer(rf"\bexport\s+(?:async\s+)?(?:function\s*\*?|class|const|let|var)\s+({_ID})", bk):
        ut.add(m.group(1))
    for m in re.finditer(r"\bexport\s+(?:const|let|var)\s+\{([^}]*)\}", bk):
        ut |= _identifierare(re.sub(rf"{_ID}\s*:", " ", m.group(1)))
    for m in re.finditer(r"\bexport\s*\{([^}]*)\}", bk):
        for del_ in m.group(1).split(","):
            del_ = del_.strip()
            if not del_:
                continue
            am = re.match(rf"({_ID})\s+as\s+({_ID})", del_)
            ut.add(am.group(2) if am else re.sub(r"^type\s+", "", del_).split()[0])
    return ut


def _importerade_namn(vad: str) -> list[str]:
    """Namnen som hämtas från modulen: 'default' för standardimport, annars de namngivna."""
    if not vad or vad.strip().startswith("type ") or "* as" in vad:
        return []
    ut = []
    m = re.match(rf"\s*({_ID})\s*(?:,|$)", vad)
    if m:
        ut.append("default")
    k = re.search(r"\{([^}]*)\}", vad)
    if k:
        for del_ in k.group(1).split(","):
            del_ = del_.strip()
            if not del_ or del_.startswith("type "):
                continue
            ut.append(re.split(r"\s+as\s+", del_)[0].strip())
    return ut


def _importer(fil: str, kod: str, uk: str, alla: dict[str, str], paket: set[str] | None) -> list[dict]:
    ut = []
    sokvagar = set(alla)
    for m in _IMPORT.finditer(uk):
        kalla = m.group("kalla") or m.group("dyn") or m.group("re")
        if kalla.startswith((".", "/")):
            if kalla.startswith(("http", "//")):
                continue
            mal = _losa(fil, kalla, sokvagar)
            if mal is None:
                if re.search(r"\?(raw|url|worker|inline)$", kalla) or kalla.startswith("/@"):
                    continue
                ut.append(_fynd("import-fil-saknas", fil, kod, m.start(), m.group(0)))
                continue
            if not mal.endswith(KOD_FILER) or not m.group("vad"):
                continue
            exp = _exporter(alla[mal])
            if exp is None:
                continue
            for namn in _importerade_namn(m.group("vad")):
                if namn not in exp:
                    visning = "standardexport (export default)" if namn == "default" else namn
                    ut.append(_fynd("export-saknas", fil, kod, m.start(), f"{visning} från {kalla}"))
        elif paket is not None:
            if re.match(r"^(@/|~|#|virtual:|node:|data:|https?:)", kalla):
                continue
            namn = _paketnamn(kalla)
            if namn in paket or namn in NODE_INBYGGDA:
                continue
            ut.append(_fynd("paket-saknas", fil, kod, m.start(), f"'{namn}'"))
    return ut


# --- Ingång ---------------------------------------------------------------------------------------

def _paket(alla: dict[str, str]) -> tuple[set[str] | None, dict | None]:
    pj = alla.get("package.json")
    if pj is None:
        return None, None
    try:
        data = json.loads(pj)
    except ValueError as e:
        return None, _fynd("package-json-trasig", "package.json", pj, 0, str(e)[:100])
    if not isinstance(data, dict):
        return None, None
    ut = set()
    for nyckel in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        if isinstance(data.get(nyckel), dict):
            ut |= set(data[nyckel])
    return ut, None


def _norm_sokvag(p: str | None) -> str:
    p = (p or "").replace("\\", "/")
    while p.startswith(("./", "/")):
        p = p[2:] if p.startswith("./") else p[1:]
    return p


def granska(filer: list[dict], ovriga: list[dict] | None = None) -> list[dict]:
    """Kontrollerar appens kodfiler. Returnerar [{regel, fil, rad, utdrag, rad_text}]."""
    alla = {}
    for f in (ovriga or []) + list(filer or []):
        alla[_norm_sokvag(f.get("path"))] = f.get("content") or ""
    paket, pj_fel = _paket(alla)
    ut = [pj_fel] if pj_fel else []
    for f in filer or []:
        fil = _norm_sokvag(f.get("path"))
        kod = f.get("content") or ""
        if not fil.endswith(KOD_FILER) or SKIPPA_FIL.search(fil):
            continue
        try:
            uk, bk = _rensa(kod)
            ut += _datum(fil, kod, uk)
            ut += _ref_villkorlig(fil, kod, bk)
            ut += _uppladdning(fil, kod, uk, bk)
            ut += _odefinierade(fil, kod, uk, bk)
            ut += _namn_med_mellanslag(fil, kod, bk)
            ut += _importer(fil, kod, uk, alla, paket)
        except Exception:  # noqa: BLE001 – en kontroll som kraschar får aldrig fälla bygget
            continue
    return ut


def som_granskningstext(fynd: list[dict], max_antal: int = 20) -> str:
    """Kort text att lägga till i granskningssteget (lokal_lyft.GRANSKNING_INSTRUKTION)."""
    if not fynd:
        return ""
    rader, regler = [], []
    for f in fynd[:max_antal]:
        rader.append(f'- {f["fil"]} rad {f["rad"]}: {f["utdrag"]} [{f["regel"]}]')
        if f["regel"] not in regler:
            regler.append(f["regel"])
    forklaring = "\n".join(f"  {r}: {REGLER[r]}" for r in regler if r in REGLER)
    return ("Kodkollen (lokal kontroll) hittade troliga fel. Rätta dem, och skriv om hela filerna du ändrar:\n"
            + "\n".join(rader) + "\nSå rättar du:\n" + forklaring)
