"""Kodkartan: läser FormA(I):s källkod och skriver supportportalens data för 3D-kodmolnet.

Kör från repots rot (läser bara filer som git spårar, aldrig .env eller hemligheter):

    python tools/kodkarta.py

Skriver `Överlämning/support-portal/src/data/kodkarta.json`. Kör om och committa när koden har
ändrats – portalen byggs ur Överlämning/ och kan inte läsa resten av repot vid bygget.

Varje fil får: område, sökväg, typ (kod/test/konfiguration), rader, en beskrivning (modulens
docstring eller inledande kommentar – ord för ord ur koden, inget påhittat), symboler (funktioner,
klasser, HTTP-vägar) och kopplingar (import inom området, anrop till andra tjänster).
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path

ROT = Path(__file__).resolve().parent.parent
UT = ROT / "Överlämning" / "support-portal" / "src" / "data" / "kodkarta.json"

# Områdena i molnet: id, katalog (prefix i git), namn, nivå (lagret i 3D), beskrivning.
# Beskrivningarna är skrivna för supporten; de sammanfattar SUPPORT_UNDERLAG.md §2.
OMRADEN = [
    ("forma-ui", "forma-ui/", "Gränssnittet (forma-ui)", "granssnitt",
     "FormA(I):s webbgränssnitt i React och Vite, serverat av nginx: Bygg, Mina appar, Skapa, Chatt och utbildningen."),
    ("support-portal", "Överlämning/support-portal/", "Supportportalen", "granssnitt",
     "Den här portalen: underlaget, driftläget, 3D-kartorna, kodmolnet och supportassistenten."),
    ("policy", "policy/", "policy", "plattform",
     "Plattformens nav: klassning, chatt, bild, transkribering, admin, register, publikt API, bevakning, "
     "hälso- och integritetsvakt, gallring, intranät och SharePoint, mejl och MCP."),
    ("app-sandbox", "app-sandbox/", "app-sandbox", "plattform",
     "Bygger, versionerar och serverar apparna. Runtime för appar (./ai, ./data, ./extern, ./rum), "
     "kodgranskning, åtkomst, delning och utkastläge."),
    ("formai-data", "formai-data/", "formai-data", "plattform",
     "Apparnas datalager: en SQLite-databas per app, scheman från bygget och behörighet per post."),
    ("training", "training/", "training", "plattform",
     "Utbildning, kunskapstest och förbindelse. /gate är spärren framför hela FormA(I)."),
    ("build-runner", "build-runner/", "build-runner och buildbox", "bygg",
     "Startar en slängbar, härdad byggcontainer (buildbox) per bygge: npm, vite och rök-test i webbläsare."),
    ("docker-vakt", "docker-vakt/", "docker-vakt", "bygg",
     "Vakten framför Docker-API:t: släpper bara build-runners egna anrop; containrar skapas ur en fast mall."),
    ("npm-proxy", "npm-proxy/", "npm-proxy", "bygg",
     "Byggens enda väg ut: släpper bara igenom HTTPS-tunnlar till npm-registret och nekar allt annat."),
    ("agent-fixer", "agent-fixer/", "AI-felfixaren", "ai",
     "fix.formai.example: tar emot ärenden, låter en AI-agent laga fel i en egen worktree och lämnar en PR."),
    ("lyssna", "lyssna/", "Lyssna (mötesbot)", "ai",
     "Mötesboten som går in i Teams-möten som gäst, spelar in ljudet och transkriberar på organisationens server."),
    ("scripts", "scripts/", "Driftskript", "drift",
     "Jobb på servern: backup, integritetsvakt, GPU-vakt, budgetvakt, bevakning, gallring, påminnelser."),
    ("deploy", "deploy/", "Driftsättning", "drift",
     "Compose-tillägg (inloggning, Skapa, felfixaren, Lyssna), Traefik-regler, oauth2-proxy och härdningslager."),
    ("rot", "", "Compose och rotfiler", "drift",
     "docker-compose.yml – hela stackens definition – och övriga filer i repots rot."),
    ("config", "config/", "Konfiguration", "drift",
     "Klassningens signalord, röda linjer, egress-listan, appmallar, externa källor och gallringsfrister."),
    ("litellm", "litellm/", "LiteLLM-gatewayen", "drift",
     "Modellernas konfiguration: alias, dataklasser, guardrails och budget."),
    ("presidio", "presidio/", "Presidio (maskning)", "drift",
     "Igenkännarna för personuppgifter som maskas före varje molnanrop."),
    ("tools", "tools/", "Verktyg", "drift",
     "Hjälpskript för utveckling och drift som körs lokalt, t.ex. den här kodkartan."),
]
NIVAER = [
    ("granssnitt", "Gränssnitt", "Det användare och supporten ser i webbläsaren."),
    ("plattform", "Plattformstjänster", "Tjänsterna bakom gränssnittet: regler, appar, data och utbildning."),
    ("bygg", "Bygge och inneslutning", "Där apparnas kod byggs, isolerat från resten."),
    ("ai", "AI-tjänster", "Fristående AI-tjänster med egna adresser."),
    ("drift", "Drift och konfiguration", "Hur allt startas, skyddas, övervakas och konfigureras."),
]

KOD = {".py", ".ts", ".tsx", ".js", ".mjs", ".jsx", ".sh", ".ps1", ".css", ".html"}
KONFIG = {".yml", ".yaml", ".conf", ".cfg", ".toml", ".ini", ".sql"}
UTESLUT = re.compile(r"(^|/)(node_modules|dist|__pycache__|Arkiv|arkiv|_arbetsanteckningar|tour-audio)(/|$)|\.min\.")
# Tjänstenamn i anrop (http://<namn>:port) → område, eller en extern tjänst utan egen kod här.
VARDAR = {
    "policy": "policy", "app-sandbox": "app-sandbox", "formai-data": "formai-data", "training": "training",
    "build-runner": "build-runner", "docker-socket-proxy": "docker-vakt", "npm-proxy": "npm-proxy",
    "agent-fixer": "agent-fixer",
    "lyssna": "lyssna", "litellm": "litellm", "presidio-analyzer": "presidio", "presidio-anonymizer": "presidio",
    "forma-ui": "forma-ui", "support-portal": "support-portal",
}
EXTERNA = {"ollama": "Ollama (lokal modell)", "whisper": "Whisper (tal till text)", "embeddings": "Embeddings (RAG)",
           "postgres": "Postgres (LiteLLM:s databas)", "oauth2-proxy": "oauth2-proxy (inloggning)",
           "n8n": "n8n (avstängd)"}
VARD_RE = re.compile(r"https?://(" + "|".join(map(re.escape, sorted({**VARDAR, **EXTERNA}, key=len, reverse=True))) + r")[:/]")


def git_filer() -> list[str]:
    ut = subprocess.run(["git", "ls-files", "-z"], cwd=ROT, capture_output=True, check=True).stdout
    return [p for p in ut.decode("utf-8").split("\0") if p]


def omrade_for(sokvag: str) -> str | None:
    for oid, prefix, *_ in OMRADEN:
        if prefix and sokvag.startswith(prefix):
            return oid
    return "rot" if "/" not in sokvag else None


def typ_for(sokvag: str) -> str | None:
    p = Path(sokvag)
    namn, suf = p.name, p.suffix.lower()
    if UTESLUT.search(sokvag) or namn in {"package-lock.json"}:
        return None
    if re.search(r"(^|/)tests?/|(^|/)test_[^/]+$|\.test\.[jt]sx?$|_test\.py$|conftest\.py$", sokvag):
        return "test" if suf in KOD else None
    if namn == "Dockerfile" or namn.startswith("Dockerfile.") or suf in KONFIG or namn == "env.example":
        return "konfig"
    if suf in KOD:
        return "kod"
    return None


def stada(text: str, max_tecken: int = 280) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_tecken:
        return text
    kort = text[:max_tecken]
    punkt = max(kort.rfind(". "), kort.rfind(": "))
    return (kort[: punkt + 1] if punkt > 80 else kort.rsplit(" ", 1)[0] + " …").strip()


def inledande_kommentar(rader: list[str], tecken: str) -> str:
    ut: list[str] = []
    for r in rader[:40]:
        s = r.strip()
        if not ut and (s.startswith("#!") or not s or s.startswith("<!") or s.startswith("<?")):
            continue
        if tecken == "#" and s.startswith("#"):
            ut.append(s.lstrip("#").strip())
        elif tecken == "//" and (s.startswith("//") or s.startswith("/*") or s.startswith("*")):
            ut.append(re.sub(r"^(/\*\*?|\*/?|//)\s?", "", s).rstrip("*/ ").strip())
        elif tecken == "<!--" and (s.startswith("<!--") or (ut and not s.startswith("<"))):
            ut.append(s.replace("<!--", "").replace("-->", "").strip())
            if "-->" in s:
                break
        elif ut:
            break
        else:
            break
    text = " ".join(x for x in ut if x and not re.fullmatch(r"[-=*_#\s]+", x))
    return stada(text)


def python_info(kalla: str) -> tuple[str, list[str], list[str]]:
    try:
        trad = ast.parse(kalla)
    except SyntaxError:
        return "", [], []
    beskr = stada((ast.get_docstring(trad) or "").split("\n\n")[0])
    symboler, importer = [], []
    for n in trad.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for d in getattr(n, "decorator_list", []):
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in {
                        "get", "post", "put", "patch", "delete", "api_route", "websocket"} and d.args \
                        and isinstance(d.args[0], ast.Constant) and isinstance(d.args[0].value, str):
                    symboler.append(f"{d.func.attr.upper().replace('API_ROUTE', 'ROUTE')} {d.args[0].value}")
            if not n.name.startswith("_"):
                symboler.append(("class " if isinstance(n, ast.ClassDef) else "") + n.name)
        if isinstance(n, ast.ImportFrom):
            mod = ("." * n.level) + (n.module or "")
            importer.append(mod)
            importer += [mod.rstrip(".") + "." + a.name if mod.strip(".") else "." * n.level + a.name for a in n.names]
        elif isinstance(n, ast.Import):
            importer += [a.name for a in n.names]
    return beskr, symboler, importer


TS_EXPORT = re.compile(r"^export\s+(?:default\s+)?(?:async\s+)?(?:function|const|class|let|type|interface)\s+([A-Za-z_]\w*)", re.M)
TS_IMPORT = re.compile(r"""(?:import|export)\s[^'"]*?from\s+['"](\.[^'"]+)['"]|import\(\s*['"](\.[^'"]+)['"]\s*\)""")


def lös_python_import(fran: str, imp: str, filer: set[str]) -> str | None:
    """`.x`, `..x`, `app.x` → fil i samma område."""
    katalog = Path(fran).parent
    if imp.startswith("."):
        niva = len(imp) - len(imp.lstrip("."))
        bas = katalog
        for _ in range(niva - 1):
            bas = bas.parent
        delar = [d for d in imp.lstrip(".").split(".") if d]
    elif imp.split(".")[0] == "app":
        # tjänstens paket heter `app` (policy/app, app-sandbox/app …): leta uppåt efter den katalogen
        bas = katalog
        while bas.name != "app" and bas != bas.parent and str(bas) != ".":
            bas = bas.parent
        if bas.name != "app":
            return None
        bas = bas.parent
        delar = imp.split(".")
    else:
        return None
    for n in range(len(delar), 0, -1):
        kandidat = bas.joinpath(*delar[:n]).as_posix()
        for slut in (".py", "/__init__.py"):
            if kandidat + slut in filer and kandidat + slut != fran:
                return kandidat + slut
    return None


def lös_ts_import(fran: str, imp: str, filer: set[str]) -> str | None:
    bas = (Path(fran).parent / imp).as_posix()
    bas = re.sub(r"(^|/)\./", r"\1", bas)
    delar: list[str] = []
    for d in bas.split("/"):
        if d == ".." and delar:
            delar.pop()
        elif d not in {"", "."}:
            delar.append(d)
    bas = "/".join(delar)
    for slut in ("", ".ts", ".tsx", ".js", ".mjs", ".jsx", "/index.ts", "/index.tsx", "/index.js"):
        if bas + slut in filer:
            return bas + slut
    return None


def main() -> None:
    alla = git_filer()
    valda = [(p, omrade_for(p), typ_for(p)) for p in alla]
    valda = [(p, o, t) for p, o, t in valda if o and t]
    mangd = {p for p, _, _ in valda}
    filer, kopplingar, anrop = [], [], Counter()
    testfall = 0
    for sokvag, omr, typ in sorted(valda):
        try:
            kalla = (ROT / sokvag).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rader = kalla.splitlines()
        suf = Path(sokvag).suffix.lower()
        symboler: list[str] = []
        beskr = ""
        if suf == ".py":
            beskr, symboler, importer = python_info(kalla)
            if not beskr:
                beskr = inledande_kommentar(rader, "#")
            for imp in importer:
                mal = lös_python_import(sokvag, imp, mangd)
                if mal:
                    kopplingar.append((sokvag, mal))
            if typ == "test":
                testfall += len(re.findall(r"^\s*(?:async\s+)?def test_", kalla, re.M))
        elif suf in {".ts", ".tsx", ".js", ".mjs", ".jsx"}:
            beskr = inledande_kommentar(rader, "//")
            symboler = TS_EXPORT.findall(kalla)
            for a, b in TS_IMPORT.findall(kalla):
                mal = lös_ts_import(sokvag, a or b, mangd)
                if mal:
                    kopplingar.append((sokvag, mal))
            if typ == "test":
                testfall += len(re.findall(r"\b(?:test|it)\(\s*['\"`]", kalla))
        elif suf == ".html":
            beskr = inledande_kommentar(rader, "<!--")
        elif suf == ".css":
            beskr = inledande_kommentar(rader, "//")
        else:
            beskr = inledande_kommentar(rader, "#")
            if suf in {".sh", ".ps1"}:
                symboler = re.findall(r"^(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*\{", kalla, re.M)
            elif Path(sokvag).name.startswith("docker-compose") or Path(sokvag).name.startswith("compose."):
                symboler = re.findall(r"^  ([a-z0-9][a-z0-9_-]*):\s*$", kalla, re.M)
        for vard in set(VARD_RE.findall(kalla)):
            mal = VARDAR.get(vard) or f"extern:{vard}"
            if mal != omr:
                anrop[(omr, mal)] += 1
                kopplingar.append((sokvag, mal))
        filer.append({
            "id": sokvag, "omrade": omr, "typ": typ, "sprak": suf.lstrip(".") or Path(sokvag).name,
            "rader": len(rader), "beskrivning": beskr, "symboler": list(dict.fromkeys(symboler))[:14],
        })
    per_omr = Counter(f["omrade"] for f in filer)
    rader_omr = Counter()
    for f in filer:
        rader_omr[f["omrade"]] += f["rader"]
    data = {
        "skapad": date.today().isoformat(),
        "nivaer": [{"id": i, "namn": n, "beskrivning": b} for i, n, b in NIVAER],
        "omraden": [{"id": o, "katalog": k or "/", "namn": n, "niva": nv, "beskrivning": b,
                     "filer": per_omr[o], "rader": rader_omr[o]} for o, k, n, nv, b in OMRADEN if per_omr[o]],
        "externa": [{"id": f"extern:{k}", "namn": v} for k, v in EXTERNA.items()],
        "filer": filer,
        "kopplingar": [{"fran": a, "till": b} for a, b in dict.fromkeys(kopplingar)],
        "anrop": [{"fran": a, "till": b, "antal": n} for (a, b), n in sorted(anrop.items())],
        "summa": {"filer": len(filer), "rader": sum(f["rader"] for f in filer), "testfall": testfall,
                  "kod": sum(1 for f in filer if f["typ"] == "kod"), "test": sum(1 for f in filer if f["typ"] == "test"),
                  "konfig": sum(1 for f in filer if f["typ"] == "konfig")},
    }
    UT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # Liten sammanfattning för startsidan (så att den inte laddar hela kartan).
    (UT.parent / "kodkarta-summa.json").write_text(json.dumps(
        {"skapad": data["skapad"], "summa": data["summa"], "nivaer": data["nivaer"], "omraden": data["omraden"]},
        ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    utan = sum(1 for f in filer if not f["beskrivning"])
    print(f"{len(filer)} filer, {data['summa']['rader']} rader, {len(data['kopplingar'])} kopplingar, "
          f"{testfall} testfall, {utan} utan beskrivning -> {UT.relative_to(ROT).as_posix()} ({UT.stat().st_size // 1024} kB)")


if __name__ == "__main__":
    main()
