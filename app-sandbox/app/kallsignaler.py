"""Personfält i importerad källkod – underlag till klassningen.

Bakgrund (LOGG #227): "Lägg in den som den är" under Importera kod har ingen prompt. Bygget
fick bara appens namn som beskrivning, och klassningen sa `öppen` om en app som tar namn och
e-post till handläggare. Då gick appens `./ai/chat` till molnet.

Den här modulen läser källkoden och letar efter FÄLT för personuppgifter: inmatningsfält
(`type="email"`, `autocomplete="tel"`), datanycklar (`firstName:`, `telefon:`) och korta
etiketter ("E-post", "Förnamn", "Personnummer"). Svaret är en lista med kategorier som
policy lägger till klassningsunderlaget. Klassningen kan bara höjas av den.

Det är medvetet INTE en ordsökning i hela koden. Att SKRIVA OM personuppgifter är inte att
HANTERA dem (samma regel som för iterationer, se policy/app/classification.py): en rapport
om dataskydd säger "personnummer" i varje stycke men har inget fält för det. Uppmätt mot
apparna i drift 2026-12-08: en ordsökning hade höjt fyra öppna rapport- och demoappar.

Ren funktion utan nät och utan modell: samma kod ger alltid samma svar.
"""
from __future__ import annotations

import re

# Kategorierna är ord ur policyns signallista (config/klassning.yaml, `personal`). Policy tar
# bara emot ord ur den här mängden (`KALLKOD_FALT` i policy/app/routers/classification.py).
KATEGORIER = ("personnummer", "namn", "e-post", "telefon", "hemadress", "födelsedatum")

_KOD_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".html", ".htm")
_HOPPA = ("/node_modules/", "/dist/", "/build/", "/vendor/", "/public/assets/", ".min.", ".map")
_MAX_FIL = 400_000
_MAX_TOTAL = 3_000_000
# En byggd/minifierad fil har mycket långa rader. Den är inte appens egen kod.
_MINIFIERAD_RAD = 2_000

# 1. Inmatningsfält: HTML-typen eller autocomplete säger vad som matas in.
_INPUT = {
    "e-post": re.compile(r"""\b(?:type|autoComplete|autocomplete|inputMode|inputmode)\s*=\s*\{?\s*["']email["']""", re.I),
    "telefon": re.compile(r"""\b(?:type|autoComplete|autocomplete|inputMode|inputmode)\s*=\s*\{?\s*["']tel(?:-national)?["']""", re.I),
    "namn": re.compile(r"""\b(?:autoComplete|autocomplete)\s*=\s*\{?\s*["'](?:name|given-name|family-name)["']""", re.I),
    "hemadress": re.compile(r"""\b(?:autoComplete|autocomplete)\s*=\s*\{?\s*["'](?:street-address|address-line1|postal-code)["']""", re.I),
    "födelsedatum": re.compile(r"""\b(?:autoComplete|autocomplete)\s*=\s*\{?\s*["']bday["']""", re.I),
}

# 2. Datanycklar: en nyckel i ett objekt, ett fält i en typ eller en kolumn i ett schema.
#    `name`, `namn` och `address` ensamma räknas inte: de är appens, filens eller
#    produktens namn och webbadresser lika ofta som en persons. `mobile`, `tel` och
#    `postnummer` är brytpunkter, förkortningar och öppna data lika ofta som fält.
#    Nyckeln ska stå först på raden eller efter `{`/`,` – annars är det en mening i en
#    sträng ("sökandens namn och personnummer: …").
#    Den inloggades egna uppgifter (`email: me?.email`, `{ name: null, email: null }` från
#    `./me`) räknas inte: varje app får veta vem som använder den, och det gör inte appen till
#    en app om andra personer.
_NYCKEL_FORE = r"""(?:^[ \t]*|[{,][ \t]*)["']?"""
_NYCKEL_EFTER = (r"""["']?[ \t]*\??[ \t]*:(?!:)"""
                 r"""(?![ \t]*(?:null\b|undefined\b|(?:me|jag|user|anvandare|användare|inloggad|"""
                 r"""currentUser|profil|profile|session|auth)\b))""")
_NYCKLAR = {
    "personnummer": r"personnummer|personnr|person_nummer|personalNumber|personalIdentityNumber|"
                    r"samordningsnummer|socialSecurityNumber|ssn|pnr",
    "namn": r"firstName|first_name|lastName|last_name|fullName|full_name|givenName|given_name|"
            r"familyName|family_name|surname|f[öo]rnamn|efternamn|fullst[äa]ndigtNamn",
    "e-post": r"e_?post|ePost|epostadress|e_?mail|eMail|emailAddress|email_address|mejl|mejladress",
    "telefon": r"phone|phoneNumber|phone_number|mobileNumber|mobile_number|telefon|telefonnummer|"
               r"mobilnummer",
    "hemadress": r"hemadress|gatuadress|bostadsadress|streetAddress|street_address|homeAddress|home_address",
    "födelsedatum": r"f[öo]delsedatum|birthDate|birth_date|dateOfBirth|date_of_birth|birthday",
}
_NYCKEL = {k: re.compile(_NYCKEL_FORE + r"(?:" + v + r")\b" + _NYCKEL_EFTER, re.I | re.M)
           for k, v in _NYCKLAR.items()}
# En fil som läser `./me` packar gärna om svaret (`{ name: j.name, email: j.email }`). Där
# räknas inte nycklarna för namn och e-post; inmatningsfält och etiketter räknas som vanligt.
_LASER_ME = re.compile(r"""["'`]\.?/me["'`?]""")
_ME_NYCKLAR = ("namn", "e-post")

# 3. Korta etiketter: en sträng eller en JSX-text som ÄR fältets namn, inte en mening om det.
_ETIKETT = {
    "personnummer": re.compile(r"(?:ditt\s+|elevens\s+|barnets\s+|sökandes\s+)?(?:personnummer|personnr|"
                               r"samordningsnummer)(?:\s*\(.{0,20}\))?", re.I),
    "namn": re.compile(r"(?:ditt\s+)?(?:förnamn|efternamn|för-\s*och\s*efternamn|förnamn\s+och\s+efternamn|"
                       r"fullständigt\s+namn|ditt\s+namn|ert\s+namn|"
                       r"(?:elevens|barnets|sökandes|deltagarens|personens|kundens|vårdnadshavarens)\s+namn)", re.I),
    "e-post": re.compile(r"(?:din\s+|ny\s+)?(?:e-?post(?:adress)?|e-?mail(?:adress)?|mejl(?:adress)?)", re.I),
    "telefon": re.compile(r"(?:ditt\s+)?(?:telefon(?:nummer)?|mobil(?:nummer|telefon)?|tel\.?|telefon\s*/\s*mobil)", re.I),
    # "Adress" och "Postnummer" ensamma är fastigheters och verksamheters lika ofta.
    "hemadress": re.compile(r"(?:din\s+)?(?:hemadress|gatuadress|bostadsadress|folkbokföringsadress)|"
                            r"din\s+adress", re.I),
    "födelsedatum": re.compile(r"(?:ditt\s+)?(?:födelsedatum|födelsedag)", re.I),
}
_STRANG = re.compile(r"""(["'`])([^"'`\n<>{}]{2,40})\1""")
_JSX_TEXT = re.compile(r""">\s*([^<>{}\n]{2,40}?)\s*<""")
_ATTR = re.compile(r"""\b(?:placeholder|aria-label|label|title|header|headerName|rubrik)\s*=\s*\{?\s*["']([^"'\n]{2,40})["']""", re.I)
_SLUT = re.compile(r"""[\s*:：?!.]+$""")


def _ar_kodfil(path: str) -> bool:
    p = "/" + path.replace("\\", "/").lower().lstrip("./")
    return p.endswith(_KOD_EXT) and not any(h in p for h in _HOPPA)


def _minifierad(text: str) -> bool:
    return any(len(rad) > _MINIFIERAD_RAD for rad in text.splitlines()[:200])


def _etiketter(text: str):
    for m in _STRANG.finditer(text):
        yield m.group(2)
    for m in _JSX_TEXT.finditer(text):
        yield m.group(1)
    for m in _ATTR.finditer(text):
        yield m.group(1)


def personfalt_i_text(text: str) -> set[str]:
    """Kategorierna som en enskild källfil har fält för."""
    hittat: set[str] = set()
    for kat, rx in _INPUT.items():
        if rx.search(text):
            hittat.add(kat)
    laser_me = bool(_LASER_ME.search(text))
    for kat, rx in _NYCKEL.items():
        if laser_me and kat in _ME_NYCKLAR:
            continue
        if kat not in hittat and rx.search(text):
            hittat.add(kat)
    kvar = [k for k in KATEGORIER if k not in hittat]
    if kvar:
        for s in _etiketter(text):
            s = _SLUT.sub("", s.strip())
            # En etikett i ett gränssnitt börjar med versal ("E-post"). Gemena 'email' och
            # 'mejl' är kodord: en typ, en nyckel, ett kanalnamn.
            if not s[:1].isupper():
                continue
            for kat in list(kvar):
                if _ETIKETT[kat].fullmatch(s):
                    hittat.add(kat)
                    kvar.remove(kat)
            if not kvar:
                break
    return hittat


def personfalt(files) -> list[str]:
    """Personfälten i en uppsättning källfiler (PublishFile eller dict), i fast ordning.

    Tom lista = inga fält hittades. Det säger inget om att appen är ofarlig; det är bara
    beskrivningen som får avgöra då, precis som före den här modulen."""
    hittat: set[str] = set()
    total = 0
    for f in files or []:
        path = str(getattr(f, "path", None) or (f.get("path") if isinstance(f, dict) else "") or "")
        enc = getattr(f, "encoding", None) or (f.get("encoding") if isinstance(f, dict) else "") or "utf8"
        text = getattr(f, "content", None)
        if text is None and isinstance(f, dict):
            text = f.get("content")
        if enc == "base64" or not text or not _ar_kodfil(path):
            continue
        text = text[:_MAX_FIL]
        if _minifierad(text):
            continue
        total += len(text)
        if total > _MAX_TOTAL:
            break
        hittat |= personfalt_i_text(text)
        if len(hittat) == len(KATEGORIER):
            break
    return [k for k in KATEGORIER if k in hittat]
