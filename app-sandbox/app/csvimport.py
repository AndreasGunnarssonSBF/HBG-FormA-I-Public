"""CSV-import till appens ./data (2026-11-23, PLAN_import_andra_plattformar).

När en app flyttas in från en annan plattform ("Flytta in backend") följer datan i den gamla
tjänsten inte med: FormA(I) hämtar aldrig något från Supabase, Base44 eller Replits databas.
Ägaren exporterar i stället en tabell som CSV där och läser in den här. Samma väg fungerar
för en lista ur Excel.

Den här modulen är bara tolkning, utan nätverk och utan sidoeffekter:
- `las_csv`: avgränsaren (`,` `;` eller tabb) gissas; BOM och tomma rader tas bort.
- `forbered`: rubrikerna blir fältnamn och värdena får typer. Typerna kommer från appens
  datamodell när samlingen har en, annars gissas de per kolumn. Posterna kontrolleras mot
  datamodellen (krav, typ, val, min och max) innan något sparas, så att en import blir hel
  eller inte alls.
- `personuppgifter`: e-postadresser och personnummer (med datum- och Luhn-kontroll) i
  värdena. Routern (routers/dataimport.py) stoppar sådana kolumner i en app som inte är
  klassad personuppgift eller känslig: klassningen är golvet.

Plattformarnas egna metadatakolumner tas bort som standard (`created_by` är en e-postadress
hos Base44). Det gamla id:t sparas som `importerat_id`, så att relationer går att följa upp.
"""
from __future__ import annotations

import csv
import io
import json
import re

MAX_BYTE = 6_000_000          # nginx /apps tar 8 MB; JSON-kodningen lägger på lite
MAX_RADER = 20_000
MAX_KOLUMNER = 100
EXEMPEL = 5

# Plattformarnas egna fält: inte appens data. created_by är en e-postadress (Base44).
UTELAMNA = {"created_by", "created_by_id", "is_sample", "updated_date", "updated_at", "user_id"}
ID_RUBRIKER = {"id", "_id"}
ID_FALT = "importerat_id"
SKAPAD_RUBRIKER = ("created_at", "created_date", "skapad")

_TOMT = {"", "null", "NULL", "None", "undefined"}
_SANT = {"true", "t", "1", "ja", "yes", "sant"}
_FALSKT = {"false", "f", "0", "nej", "no", "falskt"}
_BOOL_GISSA = {"true", "false", "t", "f"}
_HELTAL = re.compile(r"^-?(0|[1-9]\d{0,14})$")
_TAL = re.compile(r"^-?\d+([.,]\d+)?([eE][-+]?\d+)?$")
_DATUM = re.compile(r"^\d{4}-\d{2}-\d{2}([T ][0-9:.+\-Z]*)?$")
_EPOST = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PNR = re.compile(r"(?<!\d)(?:19|20)?(\d{2})(\d{2})(\d{2})[-+]?(\d{4})(?!\d)")
_NAMNKOLUMN = re.compile(r"(?i)^(namn|name|full_?name|f[oö]rnamn|efternamn|first_?name|last_?name|"
                         r"e-?post|email|mail|telefon|phone|mobil|personnummer|ssn|adress|address)$")


class CsvFel(ValueError):
    pass


def falt_namn(rubrik: str, nr: int) -> str:
    """Rubrik → fältnamn som datalagret accepterar (a–z, A–Z, 0–9 och _)."""
    s = (rubrik or "").strip()
    for a, b in (("å", "a"), ("ä", "a"), ("ö", "o"), ("Å", "A"), ("Ä", "A"), ("Ö", "O"), ("é", "e"), ("ü", "u")):
        s = s.replace(a, b)
    s = re.sub(r"[\s\-./]+", "_", s)
    s = re.sub(r"[^A-Za-z0-9_]", "", s).strip("_")
    if not s:
        return f"kolumn_{nr}"
    return f"f_{s}" if s[0].isdigit() else s[:64]


def las_csv(text: str) -> tuple[list[str], list[list[str]]]:
    if len(text.encode("utf-8")) > MAX_BYTE:
        raise CsvFel(f"Filen är större än {MAX_BYTE // 1_000_000} MB. Dela upp den.")
    text = text.lstrip("﻿")
    if not text.strip():
        raise CsvFel("Filen är tom.")
    prov = text[:8192]
    try:
        avgr = csv.Sniffer().sniff(prov, delimiters=",;\t").delimiter
    except csv.Error:
        forsta = prov.splitlines()[0] if prov.splitlines() else ""
        avgr = max(",;\t", key=forsta.count)
    rader = [r for r in csv.reader(io.StringIO(text), delimiter=avgr) if any(c.strip() for c in r)]
    if len(rader) < 2:
        raise CsvFel("Filen har ingen rad med data under rubrikraden.")
    rubriker = [r.strip() for r in rader[0]]
    if len(rubriker) > MAX_KOLUMNER:
        raise CsvFel(f"Filen har {len(rubriker)} kolumner; högst {MAX_KOLUMNER}.")
    if len(rader) - 1 > MAX_RADER:
        raise CsvFel(f"Filen har {len(rader) - 1} rader; högst {MAX_RADER} per import. Dela upp den.")
    return rubriker, rader[1:]


def _tal(v: str) -> float | None:
    s = v.replace(" ", "").replace(" ", "")
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def tolka(v: str, typ: str):
    """(ok, värde). Tomt värde → (True, None)."""
    v = (v or "").strip()
    if v in _TOMT:
        return True, None
    if typ in ("text", "valfri"):
        return True, v
    if typ == "heltal":
        if re.fullmatch(r"-?\d{1,15}", v):
            return True, int(v)
        t = _tal(v)
        return (True, int(t)) if t is not None and t.is_integer() else (False, None)
    if typ == "tal":
        t = _tal(v)
        return (True, int(t) if t.is_integer() and "." not in v and "," not in v else t) if t is not None else (False, None)
    if typ == "bool":
        if v.lower() in _SANT:
            return True, True
        if v.lower() in _FALSKT:
            return True, False
        return False, None
    if typ == "datum":
        return (True, v) if _DATUM.match(v) else (False, None)
    if typ in ("lista", "objekt"):
        try:
            x = json.loads(v)
        except ValueError:
            return False, None
        return (True, x) if isinstance(x, list if typ == "lista" else dict) else (False, None)
    return True, v


def gissa_typ(varden: list[str]) -> str:
    ifyllda = [v.strip() for v in varden if (v or "").strip() not in _TOMT]
    if not ifyllda:
        return "text"
    if all(v.lower() in _BOOL_GISSA for v in ifyllda):
        return "bool"
    if all(_HELTAL.match(v) for v in ifyllda):
        return "heltal"
    if all(_TAL.match(v) and not re.match(r"^-?0\d", v) for v in ifyllda) and any("." in v for v in ifyllda):
        return "tal"
    if all(v[:1] in "[{" for v in ifyllda):
        for typ in ("lista", "objekt"):
            if all(tolka(v, typ)[0] for v in ifyllda):
                return typ
    return "text"


def _pnr(m: re.Match) -> bool:
    yy, mm, dd, sista = m.groups()
    manad, dag = int(mm), int(dd)
    if not 1 <= manad <= 12 or not (1 <= dag <= 31 or 61 <= dag <= 91):   # samordningsnummer: dag + 60
        return False
    siffror = [int(c) for c in yy + mm + dd + sista]
    summa = 0
    for i, s in enumerate(siffror):
        x = s * (2 if i % 2 == 0 else 1)
        summa += x - 9 if x > 9 else x
    return summa % 10 == 0


def personuppgifter_i(v) -> list[str]:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else ""
    typer = []
    if _EPOST.search(s):
        typer.append("e-postadress")
    if any(_pnr(m) for m in _PNR.finditer(s)):
        typer.append("personnummer")
    return typer


def forbered(text: str, schema: dict | None = None, valda: list[str] | None = None) -> dict:
    """Tolka filen. `valda` = rubrikerna som ska med (None = standard: allt utom plattformsfält).
    Returnerar kolumner, poster, fel (stoppar importen), varningar och personuppgifter."""
    rubriker, rader = las_csv(text)
    falt_i_modell = (schema or {}).get("falt") or {}
    kolumner, sedda = [], set()
    for i, rubrik in enumerate(rubriker):
        falt = ID_FALT if rubrik.strip().lower() in ID_RUBRIKER else falt_namn(rubrik, i + 1)
        bas, n = falt, 2
        while falt in sedda:
            falt, n = f"{bas}_{n}", n + 1
        sedda.add(falt)
        varden = [r[i] if i < len(r) else "" for r in rader]
        regel = falt_i_modell.get(falt)
        typ = regel["typ"] if regel else gissa_typ(varden)
        standard_med = rubrik.strip().lower() not in UTELAMNA
        med = (rubrik in valda) if valda is not None else standard_med
        kolumner.append({
            "rubrik": rubrik, "falt": falt, "typ": typ, "kalla": "datamodell" if regel else "gissad",
            "med": med, "plattformsfalt": not standard_med,
            "exempel": [v for v in varden if v.strip()][:3],
        })

    fel: list[str] = []
    poster: list[dict] = []
    for nr, r in enumerate(rader, 2):          # rad 1 är rubrikerna
        post: dict = {}
        for i, k in enumerate(kolumner):
            if not k["med"]:
                continue
            ok, v = tolka(r[i] if i < len(r) else "", k["typ"])
            if not ok:
                if len(fel) < 20:
                    fel.append(f"Rad {nr}, {k['rubrik']}: \"{(r[i] or '')[:40]}\" är inte {_TYPNAMN.get(k['typ'], k['typ'])}.")
                continue
            if v is not None:
                post[k["falt"]] = v
        for f, regel in falt_i_modell.items():
            v = post.get(f)
            if v is None:
                if regel.get("krav") and "standard" not in regel and len(fel) < 20:
                    fel.append(f"Rad {nr}: {f} måste fyllas i (datamodellen kräver det).")
                continue
            if "val" in regel and v not in regel["val"] and len(fel) < 20:
                fel.append(f"Rad {nr}: {f} ska vara en av {', '.join(map(str, regel['val']))}, inte \"{v}\".")
            storlek = len(v) if isinstance(v, (str, list)) else v if regel.get("typ") in ("tal", "heltal") else None
            if storlek is not None and not isinstance(storlek, bool):
                if "min" in regel and storlek < regel["min"] and len(fel) < 20:
                    fel.append(f"Rad {nr}: {f} är under minsta värdet {regel['min']}.")
                if "max" in regel and storlek > regel["max"] and len(fel) < 20:
                    fel.append(f"Rad {nr}: {f} är över högsta värdet {regel['max']}.")
        if post:
            poster.append(post)

    # Äldst först, så att postens tid i FormA(I) följer samma ordning som i den gamla tjänsten.
    skapad = next((k["falt"] for k in kolumner if k["med"] and k["rubrik"].strip().lower() in SKAPAD_RUBRIKER), None)
    if skapad:
        poster.sort(key=lambda p: str(p.get(skapad) or ""))

    pii: dict[str, list[str]] = {}
    for k in kolumner:
        if not k["med"]:
            continue
        typer: set[str] = set()
        for p in poster:
            if k["falt"] in p:
                typer.update(personuppgifter_i(p[k["falt"]]))
            if len(typer) == 2:
                break
        if typer:
            pii[k["rubrik"]] = sorted(typer)

    varningar = []
    namnkol = [k["rubrik"] for k in kolumner if k["med"] and _NAMNKOLUMN.match(k["falt"]) and k["rubrik"] not in pii]
    if namnkol:
        varningar.append("Kolumnerna " + ", ".join(namnkol) + " kan innehålla personuppgifter. Kontrollera dem "
                         "innan du läser in, och ta bort dem om appen inte behöver dem.")
    utelamnade = [k["rubrik"] for k in kolumner if not k["med"] and k["plattformsfalt"]]
    if utelamnade and valda is None:
        varningar.append("Den gamla plattformens egna fält tas inte med: " + ", ".join(utelamnade) + ".")
    if any(k["falt"] == ID_FALT and k["med"] for k in kolumner):
        varningar.append(f"Det gamla id:t sparas i fältet {ID_FALT}. Posterna får nya id:n här, så "
                         "kopplingar mellan tabeller behöver göras om.")
    return {"kolumner": kolumner, "poster": poster, "antal": len(poster), "fel": fel,
            "varningar": varningar, "personuppgifter": pii}


_TYPNAMN = {"heltal": "ett heltal", "tal": "ett tal", "bool": "sant eller falskt", "datum": "ett datum (ÅÅÅÅ-MM-DD)",
            "lista": "en lista (JSON)", "objekt": "ett objekt (JSON)"}


def samling_fran_filnamn(namn: str) -> str:
    """Supabase: "rapporter_rows.csv", Base44: "Felanmalan_export.csv" → samlingens namn."""
    s = re.sub(r"\.(csv|tsv|txt)$", "", (namn or "").strip(), flags=re.I)
    s = re.sub(r"(_rows|_export|-export|_data)(\s*\(\d+\))?$", "", s, flags=re.I)
    return falt_namn(s, 1)[:80]
