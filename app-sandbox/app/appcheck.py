"""Förkontroll (preflight) av appens källkod FÖRE bygget.

Två strategier som körs deterministiskt på SERVERN (där vi äger byggsteget),
oberoende av vad byggar-modellen råkade skriva:

  A-hård (auto-fix): normalisera projektet så hela felklasser försvinner —
    * tvinga relativ bas sker redan via CLI ('vite build --base=./' i builder.py),
      så #9 ("vit ruta") kan inte återuppstå.
    * injicera 'vite' + '@vitejs/plugin-react' i devDependencies om de saknas.
    * döp om *.config.js som använder module.exports till *.config.cjs när
      package.json har "type":"module" (#7: "module is not defined in ES module").
    * generera en minimal index.html om den saknas (vite kräver den) — upptäcker
      entrypunkt (src/main.jsx o.dyl.) och mount-element-id automatiskt.
    * generera en saknad React-entry (src/main.jsx) när index.html refererar den men
      modellen aldrig skrev filen, och en App-komponent finns — annars förblir #root
      tom och rök-testet underkänner ("tom sida"). Se DRIFTSATTNING_LOGG #40.
    * auto-deklarera odeklarerade ALLOWLIST-paket som importeras i källkoden (t.ex.
      'import "pdfjs-dist"' utan rad i package.json) — annars faller vite-build med
      "Rollup failed to resolve import". Pinnad version via VERSION_MAP. Se #51.

  B (validering): underkänn appar som inte kan/ska byggas, FÖRE 'npm install':
    * backend/serverappar (express/fastify/koa/nest/db, app.listen, createServer) — #11
    * native-paket som inte kan kompileras i byggmiljön (sharp/canvas/bcrypt/...) — #7
    * React Native/Expo (beroenden + 'from react-native'/'expo start') som HÄNGER bygget — #394
    * påhittade beroenden: hybrid = allowlist + existens-check i npm-registret
      (msal@^2.38.0 fångas direkt) — #11
    * saknad index.html UTAN igenkänd entrypunkt (kan då inte auto-genereras)

Returnerar en Report som visas i bygg-loggen för användaren.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import egress, npmregistry

# Paket som alltid är OK (vettade i frontend-/kommunal kontext).
ALLOWLIST: set[str] = {
    "react", "react-dom", "react-router-dom", "react-router",
    "vite", "@vitejs/plugin-react", "@vitejs/plugin-react-swc",
    "typescript", "tailwindcss", "postcss", "autoprefixer", "sass", "less",
    "@azure/msal-browser", "@azure/msal-react",
    "date-fns", "dayjs", "luxon", "zod", "yup",
    "clsx", "classnames", "lucide-react", "react-icons",
    "recharts", "chart.js", "react-chartjs-2", "d3",
    "framer-motion", "zustand", "jotai", "immer",
    "@tanstack/react-query", "@tanstack/react-table",
    "axios", "papaparse", "xlsx", "pdfjs-dist", "jspdf", "html2canvas",
    # Word-läsning i webbläsaren. Saknades 2026-09-23: verksamheternas underlag
    # (bemanningsscheman, personalförteckningar, samverkansanteckningar) kommer som
    # .docx, och en app som ska analysera dem måste kunna läsa texten ur dem. Ren
    # JS, ingen native kompilering — samma klass som pdfjs-dist och xlsx.
    "mammoth",
    "marked", "dompurify", "uuid", "nanoid", "ical.js", "ics", "file-saver",
    "qrcode", "react-markdown", "remark-gfm",
    # Skapa (öppen lane) — bredare paket-allowlist (PLAN_Skapa_oppen_lane.md). Rena
    # frontend-libs som funkar offline: kartor, canvas/3D, ljud, animation, media, spel.
    # Native-blocket (NATIVE_DEPS) och backend-blocket (BACKEND_DEPS) gäller fortfarande.
    "leaflet", "react-leaflet", "maplibre-gl", "react-map-gl",
    "three", "@react-three/fiber", "@react-three/drei",
    "konva", "react-konva", "fabric", "p5", "matter-js", "pixi.js",
    "tone", "howler", "wavesurfer.js",
    "gsap", "swiper", "embla-carousel-react", "react-spring", "@use-gesture/react",
    "chroma-js", "color", "html5-qrcode", "qr-scanner", "canvas-confetti",
}
# Hela scope-prefix som är OK.
ALLOWLIST_SCOPES: tuple[str, ...] = (
    "@fontsource/", "@radix-ui/", "@tanstack/", "@azure/", "@vitejs/",
    "@heroicons/", "@types/", "@emotion/", "@mui/", "@chakra-ui/",
)
# Versionsspecar vi inte existens-kollar (icke-semver).
SKIP_SPEC_PREFIX = ("git+", "file:", "http:", "https:", "link:", "workspace:", "github:")

# Pinnade versioner för allowlist-paket som auto-deklareras (GAP 1). Behövs bara där
# "latest" är riskabelt: pdfjs-dist är versionskänslig (worker-sökvägen i prompt-receptet
# antar v4 — en auto-indragen v5 skulle bryta den). Övriga allowlist-paket är stabila nog
# för "latest" (fallback). Håll i synk med PDF-receptet i generate.py. Se LOGG #51.
VERSION_MAP: dict[str, str] = {
    "pdfjs-dist": "^4.7.76",
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
}

# Påhittade namn på riktiga paket -> det riktiga namnet (modellprovet 2026-12-11: Devstral skrev
# 'vite-plugin-react@^4.3.1' två gånger av 22, och vite.config importerade ändå rätt paket).
# Namn med ett entydigt riktigt paket som regeln för liknande namn (_LIKNANDE) inte fångar.
# OBS: 'vite-plugin-react' FINNS i npm (ett gammalt tredjepartspaket, 4.0.1) – just därför byts
# det i stället för att installeras: en modell som skriver det menar det officiella pluginet.
PAKET_ALIAS: dict[str, str] = {
    "vite-plugin-react": "@vitejs/plugin-react",
    "@vite/plugin-react": "@vitejs/plugin-react",
    "@vitejs/react": "@vitejs/plugin-react",
}


# ---- Skydd mot påhittade paketnamn ("slopsquatting", 2026-12-11) -----------------------
# Modeller hittar på paketnamn som liknar kända (Gemma 4 31B: 'tailwind-css' för 'tailwindcss').
# Ett sådant namn kan registreras av vem som helst, och förut släpptes ett paket utanför
# allowlistan igenom med bara en varning om det fanns. Två lager, båda osynliga för en vanlig app:
#   1) Ett namn som bara skiljer sig från ett tillåtet paket i skiljetecken/versaler
#      ('tailwind-css', 'Chart-js', 'react_dom') byts mot det tillåtna (i _autofix, utan nät).
#   2) Ett paket utanför allowlistan som registrerats i npm för mindre än NYTT_PAKET_DAGAR sedan
#      stoppas (i _validate); nyregistrerade namn är hur sådana paket ser ut.
NYTT_PAKET_DAGAR = 90


def _lik_nyckel(namn: str) -> str:
    """Namnet utan versaler och skiljetecken: 'tailwind-css' och 'tailwindcss' → 'tailwindcss'."""
    return re.sub(r"[-_.]", "", (namn or "").lower())


_LIKNANDE: dict[str, str] = {_lik_nyckel(n): n for n in ALLOWLIST}
assert len(_LIKNANDE) == len(ALLOWLIST), "två allowlist-paket har samma lik-nyckel"


def _alias_for(namn: str) -> str | None:
    """Det tillåtna paket ett påhittat namn betyder, eller None (namnet är tillåtet/okänt)."""
    if _dep_allowed(namn):
        return None
    if namn in PAKET_ALIAS:
        return PAKET_ALIAS[namn]
    ratt = _LIKNANDE.get(_lik_nyckel(namn))
    return ratt if ratt and ratt != namn else None


def _avstand(a: str, b: str, tak: int = 2) -> int:
    """Levenshtein-avstånd, avbrutet vid tak+1 (räcker för att föreslå ett namn)."""
    if abs(len(a) - len(b)) > tak:
        return tak + 1
    rad = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        ny = [i]
        for j, cb in enumerate(b, 1):
            ny.append(min(rad[j] + 1, ny[j - 1] + 1, rad[j - 1] + (ca != cb)))
        if min(ny) > tak:
            return tak + 1
        rad = ny
    return rad[-1]


def _liknar(namn: str, tak: int = 2) -> str | None:
    """Ett tillåtet paket med nästan samma namn (för felmeddelandet), eller None."""
    nyckel = _lik_nyckel(namn)
    if len(nyckel) < 4:
        return None
    bast = sorted((_avstand(nyckel, k, tak), n) for k, n in _LIKNANDE.items())
    return bast[0][1] if bast and bast[0][0] <= tak and bast[0][1] != namn else None
# Standardversioner för projektskalet (samma som _autofix lägger till när något saknas).
SKAL_VERSIONER: dict[str, str] = {
    "react": "^18.3.1", "react-dom": "^18.3.1", "vite": "^5.4.0", "@vitejs/plugin-react": "^4.3.1",
}

# Paket som kräver NATIVE kompilering -> går inte att installera i bygg-miljön (#7).
# Hård block (som backend) -> tydligt fel till reparationsloopen FÖRE 'npm install'
# kraschar kryptiskt. Skiljt från BACKEND_DEPS (server) — dessa är klient-bibliotek
# som ändå inte byggs. better-sqlite3/sqlite3 ligger redan i BACKEND_DEPS.
NATIVE_DEPS: set[str] = {
    "sharp", "canvas", "node-canvas", "bcrypt", "node-gyp", "node-sass",
    "puppeteer", "puppeteer-core", "playwright", "playwright-core",
    "robotjs", "fsevents", "grpc", "@grpc/grpc-js", "couchbase", "sqlite",
}

# React Native / Expo: kräver native byggsteg/emulator -> WebContainer/bygget HÄNGER
# (#394 "mobil"-prompten). Hård block -> tydligt fel i st f hängning.
EXPO_RN_DEPS: set[str] = {
    "expo", "react-native", "react-native-web", "@expo/cli", "expo-router",
    "@react-navigation/native", "react-native-reanimated",
}
EXPO_RN_SCOPES: tuple[str, ...] = ("react-native-", "expo-", "@react-native", "@expo/")
EXPO_RN_PATTERNS = [
    re.compile(r"""\bfrom\s+['"]react-native['"]"""),
    re.compile(r"""\brequire\(\s*['"]react-native['"]\s*\)"""),
    re.compile(r"\bexpo\s+start\b"),
]

# Paket som avslöjar en backend/serverapp -> hård blockering.
BACKEND_DEPS: set[str] = {
    "express", "fastify", "koa", "@nestjs/core", "restify", "hapi", "@hapi/hapi",
    "mongoose", "pg", "mysql", "mysql2", "sqlite3", "better-sqlite3",
    "socket.io", "nodemon", "pm2", "body-parser",
}
# Kodmönster som avslöjar en server -> hård blockering.
SERVER_PATTERNS = [
    re.compile(r"\.createServer\s*\("),
    re.compile(r"\bapp\.listen\s*\("),
    re.compile(r"""\bfrom\s+['"](express|fastify|koa|http|https|net)['"]"""),
    re.compile(r"""\brequire\(\s*['"](express|fastify|koa|http|https|net)['"]\s*\)"""),
]
SRC_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")

# #16-klassen: byggda appar saknar internetåtkomst i drift → externa script/CDN laddas
# aldrig och globaler som window.pdfjsLib blir undefined (krasch vid körning). Fånga
# statiskt FÖRE bygge i stället för att låta det passera till en användares klick.
EXTERNAL_SCRIPT = re.compile(r"""<script\b[^>]*\bsrc\s*=\s*['"]https?://""", re.I)
# Bibliotek som finns LOKALT hos oss (/app/_vendor/...) — då är felmeddelandet inte
# "det går inte" utan "byt sökväg". Se app/vendor.py.
VENDOR_SCRIPT = re.compile(r"""<script\b[^>]*\bsrc\s*=\s*['"]https?://[^'"]*geogebra\.org""", re.I)
CDN_HOSTS = re.compile(r"(cdnjs\.cloudflare\.com|unpkg\.com|cdn\.jsdelivr\.net|esm\.sh)", re.I)
WINDOW_PDFJS = re.compile(r"\bwindow\.pdfjsLib\b")
# Externt INBÄDDAT innehåll (iframe/embed/object/media med extern URL). `[^<]*?` korsar
# radbrytningar men stannar vid nästa tagg → fångar JSX-iframes som sträcker sig över FLERA
# RADER (t.ex. en Spotify-iframe), till skillnad från en rad-för-rad-scan. Byggda appar är
# offline (CSP default-src 'self') → embeddet blir tomt/kraschar. Hård grind FÖRE bygget så
# det blir ett tydligt fel som reparationsloopen självläker. Se DRIFTSATTNING_LOGG.
EXTERNAL_EMBED = re.compile(
    r"""<(?:iframe|embed|object|video|audio|source|track)\b[^<]*?\b(?:src|data)\s*=\s*['"]https?://""",
    re.I,
)
# Samma men FÅNGAR URL:en → används för att i öppen lane (Skapa) släppa igenom embeds mot
# allowlistade domäner (egress.host_allowed) och bara blockera icke-listade. I säker lane
# blockeras alla externa embeds. Se PLAN_Skapa_oppen_lane.md.
# Inline-skript (utan src=) i index.html — för kontrollen av text-"lappar" (3e).
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", re.I)

EXTERNAL_EMBED_URL = re.compile(
    r"""<(?:iframe|embed|object|video|audio|source|track)\b[^<]*?\b(?:src|data)\s*=\s*['"](https?://[^'"\s]+)""",
    re.I,
)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def ok(self) -> bool:
        return not self.errors

    def text(self) -> str:
        lines = ["== Forkontroll (validering fore bygge) =="]
        for n in self.notes:
            lines.append("FIX:     " + n)
        for w in self.warnings:
            lines.append("VARNING: " + w)
        for e in self.errors:
            lines.append("FEL:     " + e)
        if not (self.notes or self.warnings or self.errors):
            lines.append("OK: inga anmarkningar.")
        return "\n".join(lines)


def _read_pkg(src_dir: str) -> dict | None:
    p = os.path.join(src_dir, "package.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:  # noqa: BLE001
        return None


def _write_pkg(src_dir: str, pkg: dict) -> None:
    with open(os.path.join(src_dir, "package.json"), "w", encoding="utf-8") as fh:
        json.dump(pkg, fh, indent=2, ensure_ascii=False)


# Kataloger i projektroten som andra vibe coding-plattformar lägger med i sina exporter
# (2026-11-23). supabase/ har migrationer, config och edge functions (Deno, hämtar från CDN),
# .bolt/ och .lovable/ verktygens egna inställningar. Inget av det byggs in i appen (vite tar
# bara med det entrypunkten importerar) och det körs aldrig här, så det granskas inte som
# appkod. Katalogerna ligger kvar i källkoden som underlag när backend flyttas in till FormA(I).
# base44/ (nyare Base44-exporter, riktiga repon 2026-11-23): entities/*.jsonc och ibland
# functions/ (Deno). Samma sak: underlag, aldrig appkod.
PLATTFORMSKATALOGER = ("supabase", ".bolt", ".lovable", "base44")

# Replit-exporter (mallen fullstack_js, 2026-11-23): klienten ligger i client/ (index.html och
# src/), den gamla Express-servern i server/*.ts och tabellerna (drizzle) i shared/. Byggboxen
# bygger bara klienten och tar bort serverpaketen ur byggets kopia (buildbox/plattformar.mjs,
# samma lista). Servern körs aldrig här; den flyttas in till FormA(I) med "Flytta in backend".
# server/*.js som ser ut som en serverfunktion (export default, ingen webbserver) är fortfarande
# en serverfunktion.
REPLIT_SERVERPAKET = frozenset(BACKEND_DEPS | {
    "express-session", "connect-pg-simple", "passport", "passport-local", "@neondatabase/serverless",
    "postgres", "ws", "tsx", "drizzle-kit", "esbuild", "memorystore", "multer", "cors", "dotenv",
    "bcrypt", "bcryptjs", "jsonwebtoken", "openid-client", "node-cron", "nodemailer", "cookie-parser",
    "helmet", "morgan", "compression",
    # Headless-webbläsare (PDF/skärmdumpar på servern) körs aldrig i webbläsaren (2026-11-24).
    "playwright", "playwright-core", "puppeteer", "puppeteer-core",
})


def ar_replit(src_dir: str) -> bool:
    """En Replit-export: client/index.html men ingen index.html i roten, och .replit eller server/."""
    if os.path.isfile(os.path.join(src_dir, "index.html")):
        return False
    if not os.path.isfile(os.path.join(src_dir, "client", "index.html")):
        return False
    return os.path.isfile(os.path.join(src_dir, ".replit")) or os.path.isdir(os.path.join(src_dir, "server"))


def fran_replit(src_dir: str) -> bool:
    """Appen kommer från Replit, även efter att klienten flyttats från client/ till roten (AI:n
    gjorde så i provet i drift 2026-11-23). Då är server/*.ts fortfarande den gamla servern."""
    return ar_replit(src_dir) or os.path.isfile(os.path.join(src_dir, ".replit"))


_REPLIT_ALIAS = re.compile(
    r"""["']?(@[\w-]*)["']?\s*:\s*path\.resolve\(\s*(?:import\.meta\.dirname|__dirname)\s*,([^)]*)\)""")
_REPLIT_BANNER = re.compile(
    r"""\s*(?:<!--[^>]*Replit[^>]*-->\s*)?<script\b[^>]*src=["']https?://[^"']*replit[^"']*["'][^>]*>\s*</script>""", re.I)


_POSTCSS_TAILWIND = re.compile(r"""^[ \t]*["']?tailwindcss["']?\s*:\s*\{\s*\}\s*,?[ \t]*\r?\n""", re.MULTILINE)


def replit_till_rot(src_dir: str, rep: Report) -> bool:
    """En Replit-export får FormA(I):s vanliga struktur, i appens källkod (inte bara i bygget):
    client/* flyttas till roten, vite.config skrivs utan Replits plugin och utan root: client,
    sökvägar i tailwind/tsconfig/components.json följer med och utvecklarbannern (ett externt
    skript) tas bort. Den gamla servern i server/ och tabellerna i shared/ ligger kvar; servern
    flyttas in med "Flytta in backend". Provet i drift 2026-11-23: med klienten kvar i client/
    flyttade modellen den själv och lämnade den gamla klienten kvar, eftersom filer inte kan tas
    bort i en ändring. Bara när ar_replit() (client/index.html, ingen index.html i roten)."""
    if not ar_replit(src_dir):
        return False
    klient = os.path.join(src_dir, "client")
    flyttade, krockar = 0, []
    for rot, _kat, filer in os.walk(klient):
        for f in filer:
            fran = os.path.join(rot, f)
            rel = os.path.relpath(fran, klient)
            till = os.path.join(src_dir, rel)
            if os.path.exists(till):
                krockar.append(rel.replace(os.sep, "/"))
                continue
            os.makedirs(os.path.dirname(till), exist_ok=True)
            os.replace(fran, till)
            flyttade += 1
    for rot, _kat, _f in sorted(os.walk(klient), key=lambda t: -len(t[0])):
        try:
            os.rmdir(rot)
        except OSError:
            pass

    # vite.config: samma alias, pekade om från client/ till roten.
    alias: dict[str, str] = {}
    tailwind_vite = False
    for namn in ("vite.config.ts", "vite.config.js", "vite.config.mjs", "vite.config.mts", "vite.config.cjs"):
        p = os.path.join(src_dir, namn)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as fh:
            kod = fh.read()
        tailwind_vite = tailwind_vite or "@tailwindcss/vite" in kod
        for m in _REPLIT_ALIAS.finditer(kod):
            delar = [d.strip("./") for d in re.findall(r"""["']([^"']+)["']""", m.group(2))]
            vag = "/".join(d for d in delar if d)
            alias[m.group(1)] = re.sub(r"^client(/|$)", "", vag) or "."
        os.remove(p)
    alias = alias or {"@": "src", "@shared": "shared", "@assets": "attached_assets"}
    rader = "\n".join(f'      "{k}": path.resolve(__dirname, "{v}"),' for k, v in alias.items())
    with open(os.path.join(src_dir, "vite.config.ts"), "w", encoding="utf-8") as fh:
        fh.write('// Skriven av FormA(I) vid importen från Replit: klienten flyttades från client/ till roten.\n'
                 'import { defineConfig } from "vite";\nimport react from "@vitejs/plugin-react";\n'
                 + ('import tailwindcss from "@tailwindcss/vite";\n' if tailwind_vite else '')
                 + 'import path from "path";\n\nexport default defineConfig({\n'
                 + f'  plugins: [react(){", tailwindcss()" if tailwind_vite else ""}],\n'
                 + f'  resolve: {{\n    alias: {{\n{rader}\n    }},\n  }},\n}});\n')

    # Tailwind 4 via @tailwindcss/vite (2026-11-24, Replit-exporten application-tailor): pluginen
    # följer med ovan, och `tailwindcss: {}` tas bort ur postcss-konfigurationen. Tailwind 4 går
    # inte att köra som PostCSS-plugin (vite-bygget avbryts), och med vite-pluginen behövs raden inte.
    if tailwind_vite:
        for namn in ("postcss.config.js", "postcss.config.cjs", "postcss.config.mjs",
                     "client/postcss.config.js", "client/postcss.config.cjs", "client/postcss.config.mjs"):
            p = os.path.join(src_dir, namn)
            if not os.path.isfile(p):
                continue
            with open(p, encoding="utf-8", errors="replace") as fh:
                kod = fh.read()
            ny = _POSTCSS_TAILWIND.sub("", kod)
            if ny != kod:
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(ny)

    # index.html: Replits utvecklarbanner. Övriga konfigurationsfiler: client/ → roten.
    idx = os.path.join(src_dir, "index.html")
    if os.path.isfile(idx):
        with open(idx, encoding="utf-8", errors="replace") as fh:
            html = fh.read()
        ny = _REPLIT_BANNER.sub("", html)
        if ny != html:
            with open(idx, "w", encoding="utf-8") as fh:
                fh.write(ny)
    for namn in ("tailwind.config.ts", "tailwind.config.js", "tailwind.config.cjs", "tailwind.config.mjs",
                 "tsconfig.json", "components.json", "postcss.config.js"):
        p = os.path.join(src_dir, namn)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as fh:
            kod = fh.read()
        ny = re.sub(r"""(["'])\./client/""", r"\1./", kod)
        ny = re.sub(r"""(["'])client/""", r"\1", ny)
        if ny != kod:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(ny)

    # Replits egna plugin behövs inte längre; serverpaketen ligger kvar tills servern är inflyttad.
    pkg_p = os.path.join(src_dir, "package.json")
    pkg = _read_pkg(src_dir)
    if pkg:
        for k in ("dependencies", "devDependencies"):
            for n in [n for n in (pkg.get(k) or {}) if n.startswith("@replit/")]:
                del pkg[k][n]
        with open(pkg_p, "w", encoding="utf-8") as fh:
            json.dump(pkg, fh, indent=2, ensure_ascii=False)
    # Markören som säger att server/ är den gamla Replit-servern (se fran_replit).
    marker = os.path.join(src_dir, ".replit")
    if not os.path.isfile(marker):
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write("# Importerad från Replit. FormA(I) flyttade klienten från client/ till roten.\n")
    rep.notes.append(f"Replit-export: klienten flyttades från client/ till roten ({flyttade} filer), vite.config.ts "
                     "skrevs utan Replits plugin. Servern i server/ körs inte här; flytta in den med "
                     "\"Flytta in backend\"." + (f" Fanns redan i roten (ej flyttade): {', '.join(krockar[:5])}." if krockar else ""))
    return True


_TOM_MODUL = re.compile(r"\s*(?:export\s*\{\s*\}\s*;?\s*)?")


def tom_modul(kod: str) -> bool:
    """En fil som skrivits över med `export {};` eller tömts: borttagen (filer kan inte raderas i
    en ändring, se receptet FLYTTA IN)."""
    return bool(_TOM_MODUL.fullmatch(kod or ""))


def replit_serverpaket(namn: str) -> bool:
    """Paket som bara den gamla Replit-servern använder (tas bort ur byggets kopia)."""
    if namn.startswith("@replit/"):
        return True
    if namn.startswith("@types/"):
        namn = namn[len("@types/"):]
    return namn in REPLIT_SERVERPAKET


def ar_replit_serverfil(src_dir: str, rel: str) -> bool:
    """server/<fil> i en Replit-export som är den gamla servern och inte en serverfunktion."""
    rel = rel.replace(os.sep, "/")
    if not rel.startswith("server/"):
        return False
    if not _SERVER_NAMN.match(rel[len("server/"):]):
        return True
    try:
        with open(os.path.join(src_dir, rel), encoding="utf-8", errors="replace") as fh:
            kod = fh.read()
    except OSError:
        return False
    return any(p.search(kod) for p in SERVER_PATTERNS) or not _SERVER_EXPORT.search(kod)


_TESTKATALOG = re.compile(r"(^|/)(test|tests|__tests__|__mocks__|e2e|cypress|playwright)/")
_TESTFIL = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$")


def ar_testfil(rel: str) -> bool:
    """Tester och deras hjälpfiler. De byggs aldrig in i appen (vite följer bara importerna från
    entryn), så serverkod i dem stoppar inte bygget (2026-11-24, Replit-exporten application-tailor)."""
    rel = rel.replace(os.sep, "/")
    return bool(_TESTKATALOG.search(rel) or _TESTFIL.search(rel))


def _iter_source_files(src_dir: str):
    replit = fran_replit(src_dir)
    for root, dirs, files in os.walk(src_dir):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "dist", "build", "out", ".git")
                   and not (root == src_dir and d in PLATTFORMSKATALOGER)]
        for f in files:
            if f.endswith(SRC_EXT):
                p = os.path.join(root, f)
                if replit and ar_replit_serverfil(src_dir, os.path.relpath(p, src_dir)):
                    continue
                yield p


def ar_next(src_dir: str) -> bool:
    """En Next.js-export (t.ex. från v0): `next` bland beroendena, app/ eller pages/ och ingen
    egen vite.config. Byggboxen skriver index.html och vite-konfiguration i byggets kopia
    (buildbox/plattformar.mjs), så en saknad index.html är inget fel här."""
    pkg = _read_pkg(src_dir)
    if not pkg or "next" not in _all_deps(pkg):
        return False
    if any(os.path.isfile(os.path.join(src_dir, f"vite.config.{e}")) for e in ("js", "ts", "mjs", "cjs", "mts")):
        return False
    return any(os.path.isdir(os.path.join(src_dir, d)) for d in ("app", "src/app", "pages", "src/pages"))


def _all_deps(pkg: dict) -> dict[str, str]:
    deps: dict[str, str] = {}
    for key in ("dependencies", "devDependencies"):
        d = pkg.get(key)
        if isinstance(d, dict):
            deps.update({str(k): str(v) for k, v in d.items()})
    return deps


def _dep_allowed(name: str) -> bool:
    return name in ALLOWLIST or name.startswith(ALLOWLIST_SCOPES)


# Tänkbara Vite-entrypunkter (prioordning). Genereras index.html laddar den första.
_ENTRY_CANDIDATES = (
    "src/main.tsx", "src/main.jsx", "src/main.ts", "src/main.js",
    "src/index.tsx", "src/index.jsx", "src/index.ts", "src/index.js",
    "main.tsx", "main.jsx", "main.ts", "main.js",
    "index.tsx", "index.jsx", "index.ts", "index.js",
)


def _find_entry(src_dir: str) -> str | None:
    """Hitta appens entrypunkt (relativ sökväg med '/'), eller None."""
    for rel in _ENTRY_CANDIDATES:
        if os.path.isfile(os.path.join(src_dir, rel.replace("/", os.sep))):
            return rel
    return None


def _detect_mount_id(entry_path: str) -> str:
    """Läs entryn och hitta vilket element-id appen monteras i (default 'root')."""
    try:
        with open(entry_path, encoding="utf-8") as fh:
            body = fh.read()
    except Exception:  # noqa: BLE001
        return "root"
    m = re.search(r"""getElementById\(\s*['"]([\w-]+)['"]\s*\)""", body)
    if m:
        return m.group(1)
    m = re.search(r"""querySelector\(\s*['"]#([\w-]+)['"]\s*\)""", body)
    if m:
        return m.group(1)
    return "root"


async def _npm_view_exists(spec: str, cwd: str | None = None, timeout: int = 25) -> bool | None:
    """True=finns, False=finns inte, None=kunde inte avgöra.

    T-2 (2026-11-23): frågar registrets HTTP-API i stället för att köra `npm view`, så att
    app-sandbox inte behöver Node. `cwd` används inte längre (kvar för anroparna)."""
    return await npmregistry.finns(spec, timeout=timeout)


async def _dagar_sedan_registrerat(name: str, timeout: int = 25) -> int | None:
    """Hur många dagar sedan paketet registrerades i npm, eller None om okänt (släpps som förut)."""
    t = await npmregistry.skapad(name, timeout=timeout)
    if not t:
        return None
    try:
        skapad = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        return None
    if skapad.tzinfo is None:
        skapad = skapad.replace(tzinfo=timezone.utc)
    return max(0, (datetime.now(timezone.utc) - skapad).days)


# ---- A-hård: deterministiska normaliseringar (auto-fix) ---------------------

_NODE_BUILTINS = frozenset({
    "assert", "buffer", "child_process", "crypto", "events", "fs", "http", "https",
    "module", "net", "os", "path", "perf_hooks", "process", "querystring", "stream",
    "string_decoder", "timers", "tls", "url", "util", "vm", "zlib",
})
_CONFIG_FILE_RE = re.compile(r"\.config\.(?:js|mjs|cjs|ts|mts|cts)$")
# Fångar bare-specifier i import/export-from/dynamisk import/require.
_BARE_IMPORT_RE = re.compile(
    r"""(?:\bimport\b[^'"]*?\bfrom\b\s*|\bimport\s*|\bexport\b[^'"]*?\bfrom\b\s*"""
    r"""|\brequire\s*\(\s*|\bimport\s*\(\s*)['"]([^'"\n]+)['"]"""
)


def _pkg_name_from_specifier(spec: str) -> str | None:
    """'@scope/name/sub' -> '@scope/name'; 'name/sub' -> 'name'. None för relativa,
    absoluta, node:-prefix, inbyggda Node-moduler, Vite-alias ('@/...') och virtuella
    moduler ('virtual:...', '\\0...') — inget av dessa är ett npm-paket."""
    if not spec:
        return None
    spec = spec.split("?", 1)[0].strip()  # ta bort Vite-query ('pkg/x.mjs?url')
    # Vite-src-alias '@/...' och virtuella moduler är inga npm-paket.
    if spec.startswith(("@/", "virtual:", "\0")):
        return None
    if not spec or spec[0] in "./" or spec.startswith("node:"):
        return None
    parts = spec.split("/")
    name = "/".join(parts[:2]) if spec.startswith("@") and len(parts) >= 2 else parts[0]
    if spec.startswith("@") and len(parts) < 2:
        return None  # naket '@' utan scope/namn -> inte ett paket
    return None if name in _NODE_BUILTINS else name


def _config_imports(src_dir: str) -> set[str]:
    """Paket som importeras i *.config.*-filer (vite/postcss/tailwind m.fl.). Dessa laddas
    som ESM-moduler under bygget och MÅSTE ligga i projektets node_modules — toolchainens
    NODE_PATH räcker inte (Node ESM ignorerar NODE_PATH). Saknas paketet i package.json blir
    bygget ett kryptiskt 'ERR_MODULE_NOT_FOUND: Cannot find package'. Se DRIFTSATTNING_LOGG #29."""
    found: set[str] = set()
    try:
        names = os.listdir(src_dir)
    except OSError:
        return found
    for name in names:
        if not _CONFIG_FILE_RE.search(name):
            continue
        try:
            with open(os.path.join(src_dir, name), encoding="utf-8") as fh:
                body = fh.read()
        except Exception:  # noqa: BLE001
            continue
        for m in _BARE_IMPORT_RE.finditer(body):
            pkgname = _pkg_name_from_specifier(m.group(1))
            if pkgname:
                found.add(pkgname)
    return found


def _source_imports(src_dir: str) -> set[str]:
    """Alla npm-paket som importeras i KÄLLKODEN (App.jsx m.fl.), inte bara config-filer.
    Används för att auto-deklarera odeklarerade allowlist-importer (GAP 1): modellen skriver
    ofta 'import "pdfjs-dist"' utan rad i package.json -> 'Rollup failed to resolve import'
    vid vite-build (DRIFTSATTNING_LOGG #51). Alias/virtuella/query-specar filtreras bort i
    _pkg_name_from_specifier."""
    found: set[str] = set()
    for path in _iter_source_files(src_dir):
        try:
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
        except Exception:  # noqa: BLE001
            continue
        for m in _BARE_IMPORT_RE.finditer(body):
            pkgname = _pkg_name_from_specifier(m.group(1))
            if pkgname:
                found.add(pkgname)
    return found


# Range-operatorer som inte får stå framför en dist-tag ('^latest' etc.).
_RANGE_OP_RE = re.compile(r"^\s*(?:\^|~|>=|<=|>|<|=)+\s*")
# En giltig semver-range-start efter operatorn (siffra, v+siffra, x-range, '*').
_SEMVER_START_RE = re.compile(r"^(?:v?\d|[xX](?:[.\-]|$)|\*\s*$)")


def _sanitize_dep_version(ver: str) -> str | None:
    """'^latest'->'latest', '~next'->'next', '^*'->'*'. Returnerar städad sträng om 'ver'
    är en range-operator framför en dist-tag (ogiltigt -> npm EINVALIDTAGNAME), annars None
    (lämna orörd). Riktiga semver-ranges ('^5.4.0', '>=2.0.0') och nakna taggar rörs inte."""
    if not isinstance(ver, str):
        return None
    raw = ver.strip()
    rest = _RANGE_OP_RE.sub("", raw, count=1)
    if rest == raw:
        return None  # ingen ledande range-operator -> orörd
    if rest == "*":
        return "*"  # '^*' -> '*'
    if rest and not _SEMVER_START_RE.match(rest):
        return rest  # operator + dist-tag ('^latest') -> bara taggen
    return None  # operator + giltig semver -> orörd


# Importerar redan React (default, namngiven default, eller '* as React') från 'react'.
_REACT_IMPORT_RE = re.compile(r"""\bimport\b[^\n;]*?\bReact\b[^\n;]*?\bfrom\b\s*['"]react['"]""")
# JSX-användning: öppnande/stängande tagg eller fragment (grov men träffsäker heuristik).
_JSX_USE_RE = re.compile(r"</[A-Za-z][\w.]*\s*>|<[A-Za-z][\w.]*[\s/>]|<>")
# Refererar React som värde (React.createElement, React.Fragment, ...).
_REACT_VALUE_RE = re.compile(r"\bReact\s*\.")


def _ensure_react_imports(src_dir: str, rep: Report) -> bool:
    """Injicera "import React from 'react'" i JSX/TSX-filer som använder JSX (eller refererar
    React) men saknar React-importen. Utan den kastar bygget 'React is not defined' i rök-testet
    när modellens vite.config saknar react()-pluginen (esbuilds classic JSX-runtime). Idempotent
    och ofarlig under automatic runtime. Anropas bara för React-projekt. Se DRIFTSATTNING_LOGG #31."""
    changed = False
    for path in _iter_source_files(src_dir):
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".jsx", ".tsx", ".js", ".ts", ".mjs"):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
        except Exception:  # noqa: BLE001
            continue
        if _REACT_IMPORT_RE.search(body) or "@jsxImportSource" in body or "@jsx " in body:
            continue  # importerar redan React, eller använder en egen JSX-runtime (Preact m.fl.)
        uses_jsx = ext in (".jsx", ".tsx") and bool(_JSX_USE_RE.search(body))
        if not (uses_jsx or _REACT_VALUE_RE.search(body)):
            continue
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("import React from 'react';\n" + body)
        except Exception:  # noqa: BLE001
            continue
        rel = os.path.relpath(path, src_dir).replace(os.sep, "/")
        rep.notes.append(f"injicerade \"import React\" i {rel} (saknades; JSX/React-referens).")
        changed = True
    return changed


# ---- Namnkrock: komponenten heter samma som något den importerar ------------
# Uppmätt 2026-09-10: dashboard-mallen föll i vite-build 3/3 körningar, alltid likadant:
#
#     import { BarChart, Bar, XAxis, ... } from 'recharts';
#     export default function BarChart({ data }) { ... <BarChart data={data}> ... }
#
# esbuild: 'The symbol "BarChart" has already been declared'. Modellen döper sitt
# omslag efter diagrammet det ritar — samma sak i LineChart.jsx. Det är inte slarv i en
# enskild körning utan ett stabilt mönster, och det stoppar ett helt bygge.
#
# Fixen är trygg just för DEFAULT-exporter: en default-export namnges av den som
# importerar den (`import BarChart from './BarChart.jsx'`), så det lokala namnet syns
# ingen annanstans. Byter vi det binder referenserna inne i filen till importen — vilket
# är precis vad modellen menade. Vi rör INTE namngivna exporter; där skulle ett byte
# trasa sönder den som importerar.
_IMPORT_BLOCK_RE = re.compile(r"import\s*\{([^}]*)\}\s*from\s*['\"][^'\"]+['\"]", re.S)
_DEFAULT_DECL_RE = re.compile(
    r"^(?P<pre>\s*export\s+default\s+(?:async\s+)?(?:function|class)\s+)(?P<namn>[A-Za-z_$][\w$]*)",
    re.M)
# 'const X = ...' + separat 'export default X'
_CONST_DECL_RE = re.compile(
    r"^(?P<pre>\s*(?:const|let|var|function|class)\s+)(?P<namn>[A-Za-z_$][\w$]*)", re.M)


def _importerade_namn(body: str) -> set[str]:
    """Namn som filen importerar med klammer, efter ev. 'as'-alias."""
    namn: set[str] = set()
    for m in _IMPORT_BLOCK_RE.finditer(body):
        for bit in m.group(1).split(","):
            n = bit.strip().split(" as ")[-1].strip()
            if n and n.isidentifier():
                namn.add(n)
    return namn


def _byt_namn_pa_krockande_default(body: str) -> tuple[str, str, str] | None:
    """(ny_body, gammalt_namn, nytt_namn) om filen har en default-exporterad deklaration
    vars namn också importeras. Annars None."""
    imp = _importerade_namn(body)
    if not imp:
        return None

    m = _DEFAULT_DECL_RE.search(body)
    if m and m.group("namn") in imp:
        gammalt = m.group("namn")
        # Exporteras namnet ÄVEN med namn (`export { BarChart }`) importerar någon annan
        # fil det. Då rör vi det inte: ett tydligt byggfel är bättre än en tyst trasig
        # import.
        if re.search(rf"\bexport\s*\{{[^}}]*\b{re.escape(gammalt)}\b", body):
            return None
        nytt = gammalt + "Wrapper"
        while nytt in imp or re.search(rf"\b{re.escape(nytt)}\b", body):
            nytt += "_"
        ny = body[:m.start()] + m.group("pre") + nytt + body[m.end():]
        return ny, gammalt, nytt

    # Variant: 'const X = () => ...' längre ner följt av 'export default X'.
    for m in _CONST_DECL_RE.finditer(body):
        gammalt = m.group("namn")
        if gammalt not in imp:
            continue
        if not re.search(rf"^\s*export\s+default\s+{re.escape(gammalt)}\s*;?\s*$", body, re.M):
            continue
        if re.search(rf"\bexport\s+(?:const|let|var|function|class)\s+{re.escape(gammalt)}\b", body):
            return None      # namngiven export — någon annan importerar det namnet
        nytt = gammalt + "Wrapper"
        while nytt in imp or re.search(rf"\b{re.escape(nytt)}\b", body):
            nytt += "_"
        ny = body[:m.start()] + m.group("pre") + nytt + body[m.end():]
        ny = re.sub(rf"^(\s*export\s+default\s+){re.escape(gammalt)}(\s*;?\s*)$",
                    rf"\g<1>{nytt}\g<2>", ny, flags=re.M)
        return ny, gammalt, nytt
    return None


def _fixa_namnkrockar(src_dir: str, rep: Report) -> bool:
    """Döp om default-exporterade deklarationer som krockar med en import i samma fil."""
    changed = False
    for path in _iter_source_files(src_dir):
        if os.path.splitext(path)[1].lower() not in (".jsx", ".tsx", ".js", ".ts", ".mjs"):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
        except Exception:  # noqa: BLE001
            continue
        res = _byt_namn_pa_krockande_default(body)
        if not res:
            continue
        ny, gammalt, nytt = res
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(ny)
        except Exception:  # noqa: BLE001
            continue
        rel = os.path.relpath(path, src_dir).replace(os.sep, "/")
        rep.notes.append(
            f"{rel}: default-exporten {gammalt} hette samma som en import och dopte om "
            f"sig till {nytt} (esbuild: 'has already been declared'). "
            f"Default-exporter namnges av den som importerar dem, sa inget annat paverkas."
        )
        changed = True
    return changed


# Relativ CSS-import som MÅSTE motsvaras av en fil på disk: 'import "./x.css"',
# 'import s from "./x.module.css"', '@import "./y.css"', "@import url('./z.css')".
_CSS_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[^'"]*?\sfrom\s+)?|@import\s+(?:url\()?)\s*['"](\.\.?/[^'"]+\.css)['"]"""
)


def _ensure_local_css_imports(src_dir: str, rep: Report) -> bool:
    """Skapa en tom CSS-fil när en relativ import ('import "./App.css"') saknar sin fil.
    Lokala modellen skriver ofta 'import "./App.css"' i App.jsx utan att generera App.css
    -> 'vite build' faller med 'Could not resolve "./App.css"'. En tom CSS-fil är ofarlig
    (appen byggs och fungerar, bara utan just de stilarna) och är säkrare än att strippa
    importen. Samma mönster som 1b/1d. Idempotent; skapar bara filer inom src_dir.
    Se DRIFTSATTNING_LOGG #32."""
    src_real = os.path.realpath(src_dir)
    created: set[str] = set()
    # Importörer = JS/TS-källor (importerar CSS) + befintliga CSS-filer (@import).
    importers: list[str] = list(_iter_source_files(src_dir))
    for root, dirs, files in os.walk(src_dir):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "dist", "build", "out", ".git")]
        importers += [os.path.join(root, f) for f in files if f.endswith(".css")]
    for path in importers:
        try:
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
        except Exception:  # noqa: BLE001
            continue
        base = os.path.dirname(path)
        for m in _CSS_IMPORT_RE.finditer(body):
            target = os.path.realpath(os.path.join(base, m.group(1)))
            # Håll oss inom projektet; hoppa redan existerande/skapade.
            if os.path.commonpath([src_real, target]) != src_real:
                continue
            if target in created or os.path.exists(target):
                continue
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write("/* FormA(I): autogenererad tom CSS (importerades men saknades). */\n")
            except Exception:  # noqa: BLE001
                continue
            created.add(target)
            rel_imp = os.path.relpath(path, src_dir).replace(os.sep, "/")
            rel_tgt = os.path.relpath(target, src_dir).replace(os.sep, "/")
            rep.notes.append(f"skapade tom CSS {rel_tgt} (importerades i {rel_imp}, saknades).")
    return bool(created)


# Lokal modul-src som index.html laddar: '<script type="module" src="/src/main.jsx">'.
_SCRIPT_SRC_RE = re.compile(r"""<script\b[^>]*\bsrc\s*=\s*['"]([^'"]+)['"]""", re.I)
_ENTRY_EXT = (".jsx", ".tsx", ".js", ".ts")
# Tänkbara App-komponenter (prioordning) som en saknad entry kan montera.
_APP_CANDIDATES = (
    "src/App.tsx", "src/App.jsx", "src/app.tsx", "src/app.jsx",
    "App.tsx", "App.jsx", "app.tsx", "app.jsx",
)


def _find_app_component(src_dir: str) -> str | None:
    """Hitta en App-komponent (relativ sökväg med '/'), eller None."""
    for rel in _APP_CANDIDATES:
        if os.path.isfile(os.path.join(src_dir, rel.replace("/", os.sep))):
            return rel
    return None


def _html_script_entry(html: str) -> str | None:
    """Den lokala modul-src index.html laddar (utan ledande '/' eller './'), eller None.
    Hoppar externa (http/protokoll-relativa) script."""
    for m in _SCRIPT_SRC_RE.finditer(html):
        src = m.group(1).strip()
        if src.startswith(("http://", "https://", "//")):
            continue
        if src.lower().endswith(_ENTRY_EXT):
            if src.startswith("./"):
                src = src[2:]
            return src.lstrip("/")
    return None


def _index_mount_id_from_html(html: str) -> str:
    """Element-id som index.html erbjuder att montera i (default 'root')."""
    m = re.search(r"""<div\b[^>]*\bid\s*=\s*['"]([\w-]+)['"]""", html, re.I)
    return m.group(1) if m else "root"


def _ensure_react_entry(src_dir: str, react_app: bool, pkg: dict, rep: Report) -> bool:
    """Skapa en saknad React-entrypunkt (src/main.jsx o.dyl.) när index.html (eller
    konventionen) kräver den men modellen aldrig skrev filen, och en App-komponent finns.
    Utan entryn monteras appen aldrig -> #root förblir tom -> rök-testet underkänner
    ("Appen renderade en tom sida"). Skriver en minimal createRoot-entry som monterar
    <App/>. Endast React-projekt; skapar bara filer INOM src_dir (commonpath-grind mot
    path-escape, som 1e); rör aldrig befintliga filer; idempotent. Säkrar även react/
    react-dom i dependencies (entryn importerar dem). Se DRIFTSATTNING_LOGG #40."""
    if not react_app:
        return False
    app_rel = _find_app_component(src_dir)
    if not app_rel:
        return False  # ingen App att montera -> låt övriga steg/valideringen hantera

    src_real = os.path.realpath(src_dir)
    idx_path = os.path.join(src_dir, "index.html")
    html = ""
    if os.path.isfile(idx_path):
        try:
            with open(idx_path, encoding="utf-8") as fh:
                html = fh.read()
        except Exception:  # noqa: BLE001
            html = ""

    # Vilken entry behöver finnas på disk?
    ref = _html_script_entry(html) if html else None
    if ref is not None:
        # index.html pekar på en modul-entry. Finns den redan -> inget att göra.
        if os.path.isfile(os.path.join(src_dir, ref.replace("/", os.sep))):
            return False
        target_rel = ref
    else:
        # Ingen modul-referens (eller ingen index.html). Finns redan en entry -> klart.
        if _find_entry(src_dir) is not None:
            return False
        # Skapa en konventionell entry så index.html-steget (3) sedan kan generera HTML:en.
        app_ext = os.path.splitext(app_rel)[1].lower()
        target_rel = "src/main.tsx" if app_ext == ".tsx" else "src/main.jsx"

    target = os.path.realpath(os.path.join(src_dir, target_rel.replace("/", os.sep)))
    if os.path.commonpath([src_real, target]) != src_real:
        return False
    if os.path.exists(target):
        return False

    # Importspecifier från entryns katalog till App-komponenten (utan filändelse).
    app_abs = os.path.realpath(os.path.join(src_dir, app_rel.replace("/", os.sep)))
    spec = os.path.relpath(app_abs, os.path.dirname(target)).replace(os.sep, "/")
    spec = re.sub(r"\.(?:jsx|tsx|js|ts)$", "", spec)
    if not spec.startswith("."):
        spec = "./" + spec

    mount = _index_mount_id_from_html(html) if html else "root"
    bang = "!" if os.path.splitext(target)[1].lower() in (".tsx", ".ts") else ""
    body = (
        "import React from 'react';\n"
        "import { createRoot } from 'react-dom/client';\n"
        f"import App from '{spec}';\n\n"
        f"createRoot(document.getElementById('{mount}'){bang}).render(\n"
        "  <React.StrictMode>\n"
        "    <App />\n"
        "  </React.StrictMode>,\n"
        ");\n"
    )
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(body)
    except Exception:  # noqa: BLE001
        return False
    rel_tgt = os.path.relpath(target, src_dir).replace(os.sep, "/")
    rep.notes.append(f"skapade React-entry {rel_tgt} (monterar <App/> i #{mount}; saknades).")

    # Entryn importerar react + react-dom/client -> säkra dem i dependencies.
    deps = _all_deps(pkg)
    dependencies = pkg.setdefault("dependencies", {})
    dep_changed = False
    for name in ("react", "react-dom"):
        if name not in deps:
            dependencies[name] = "^18.3.1"
            dep_changed = True
    if dep_changed:
        _write_pkg(src_dir, pkg)
        rep.notes.append("la till react/react-dom i dependencies (entryn importerar dem; saknades).")
    return True


_RENDER_RE = re.compile(r"\b(?:createRoot|hydrateRoot)\s*\(|\bReactDOM\s*\.\s*render\s*\(|\brender\s*\(\s*<")
_REACT_KALLA_RE = re.compile(r"""from\s+['"]react['"]|<[A-Z][\w.]*[\s/>]|return\s*\(\s*<""")


def _ar_react_kalla(src_dir: str) -> bool:
    """Finns React-källkod (en .jsx/.tsx-fil, eller en fil som importerar react)?"""
    for path in _iter_source_files(src_dir):
        if path.lower().endswith((".jsx", ".tsx")):
            return True
        try:
            with open(path, encoding="utf-8") as fh:
                if re.search(r"""from\s+['"]react['"]""", fh.read()):
                    return True
        except Exception:  # noqa: BLE001
            continue
    return False


def bygg_projektskal(src_dir: str, rep: Report) -> dict | None:
    """Saknad eller trasig package.json i en React-app: lägg standardskalet under modellens filer.

    Modellen skriver ibland bara komponenterna (App.jsx, ev. CSS) och tolkar en kort beskrivning
    som en ändring av en befintlig app. Utan package.json underkänns bygget, fast koden kan vara
    hel. Modellprovet 2026-12-11: 5 av 45 misslyckade byggen. Skalet är Vite + React med samma
    versioner som _autofix använder; beroenden ur en trasig package.json räddas när de går att
    läsa ut. Resten (källimporter, index.html, main.jsx) gör _autofix som vanligt efteråt.
    Rör bara package.json, och bara när det finns React-källkod (statiska appar går via /files)."""
    if not _ar_react_kalla(src_dir):
        return None
    p = os.path.join(src_dir, "package.json")
    raddade: dict[str, str] = {}
    trasig = os.path.isfile(p)
    if trasig:
        try:
            with open(p, encoding="utf-8") as fh:
                text = fh.read()
        except Exception:  # noqa: BLE001
            text = ""
        for namn, ver in re.findall(r'"((?:@[\w.-]+/)?[\w.-]+)"\s*:\s*"([~^<>=]*\d[\w.\-+]*|latest)"', text):
            if namn not in ("version", "name") and _pkg_name_from_specifier(namn) == namn:
                raddade[namn] = ver
    namn = re.sub(r"[^a-z0-9-]+", "-", os.path.basename(os.path.normpath(src_dir)).lower()).strip("-") or "app"
    pkg = {
        "name": namn[:60], "private": True, "version": "0.0.0", "type": "module",
        "scripts": {"dev": "vite", "build": "vite build", "preview": "vite preview"},
        "dependencies": {"react": SKAL_VERSIONER["react"], "react-dom": SKAL_VERSIONER["react-dom"]},
        "devDependencies": {"vite": SKAL_VERSIONER["vite"],
                            "@vitejs/plugin-react": SKAL_VERSIONER["@vitejs/plugin-react"]},
    }
    for n, v in raddade.items():
        if n not in pkg["dependencies"] and n not in pkg["devDependencies"]:
            pkg["dependencies"][n] = v
    _write_pkg(src_dir, pkg)
    if trasig:
        rep.notes.append("package.json gick inte att läsa – ersatte den med standardskalet (Vite + React)"
                         + (f" och behöll {len(raddade)} beroenden." if raddade else "."))
    else:
        rep.notes.append("package.json saknades – lade in standardskalet (Vite + React) under appens filer.")
    return pkg


def _ratta_komponent_entry(src_dir: str, rep: Report) -> bool:
    """index.html startar en komponentfil (oftast src/App.jsx) i stället för en entry som monterar den.

    Komponenten exporteras men renderas aldrig, så #root förblir tom och rök-testet underkänner
    ("tom sida"). Modellprovet 2026-12-11: 10 av 45 misslyckade byggen, alla med just
    src="/src/App.jsx". Lagning: skapa src/main.jsx (eller .tsx) som monterar komponenten och peka
    om index.html dit. Rör inget om filen själv renderar, saknar default-export, eller om en
    befintlig main-fil inte monterar något (då är läget oklart)."""
    idx = os.path.join(src_dir, "index.html")
    if not os.path.isfile(idx):
        return False
    try:
        with open(idx, encoding="utf-8") as fh:
            html = fh.read()
    except Exception:  # noqa: BLE001
        return False
    ref = _html_script_entry(html)
    if not ref:
        return False
    m = next((x for x in _SCRIPT_SRC_RE.finditer(html) if _html_script_entry(x.group(0)) == ref), None)
    if m is None:
        return False
    src_real = os.path.realpath(src_dir)
    ref_abs = os.path.realpath(os.path.join(src_dir, ref.replace("/", os.sep)))
    if os.path.commonpath([src_real, ref_abs]) != src_real or not os.path.isfile(ref_abs):
        return False
    try:
        with open(ref_abs, encoding="utf-8") as fh:
            kod = fh.read()
    except Exception:  # noqa: BLE001
        return False
    if _RENDER_RE.search(kod) or not re.search(r"\bexport\s+default\b", kod) or not _REACT_KALLA_RE.search(kod):
        return False
    ext = os.path.splitext(ref_abs)[1].lower()
    mal_rel = "src/main.tsx" if ext in (".tsx", ".ts") else "src/main.jsx"
    mal = os.path.realpath(os.path.join(src_dir, mal_rel.replace("/", os.sep)))
    if mal == ref_abs:
        return False
    mount = _index_mount_id_from_html(html)
    if os.path.exists(mal):
        try:
            with open(mal, encoding="utf-8") as fh:
                if not _RENDER_RE.search(fh.read()):
                    return False
        except Exception:  # noqa: BLE001
            return False
        skapad = False
    else:
        spec = os.path.relpath(ref_abs, os.path.dirname(mal)).replace(os.sep, "/")
        spec = re.sub(r"\.(?:jsx|tsx|js|ts)$", "", spec)
        if not spec.startswith("."):
            spec = "./" + spec
        bang = "!" if mal_rel.endswith(".tsx") else ""
        try:
            os.makedirs(os.path.dirname(mal), exist_ok=True)
            with open(mal, "w", encoding="utf-8") as fh:
                fh.write(
                    "import React from 'react';\n"
                    "import { createRoot } from 'react-dom/client';\n"
                    f"import App from '{spec}';\n\n"
                    f"createRoot(document.getElementById('{mount}'){bang}).render(\n"
                    "  <React.StrictMode>\n"
                    "    <App />\n"
                    "  </React.StrictMode>,\n"
                    ");\n"
                )
        except Exception:  # noqa: BLE001
            return False
        skapad = True
    ny_html = html[:m.start(1)] + "/" + mal_rel + html[m.end(1):]
    with open(idx, "w", encoding="utf-8") as fh:
        fh.write(ny_html)
    rep.notes.append(f"index.html startade komponenten {ref} direkt (inget monterades) – "
                     + (f"skapade {mal_rel} som monterar den" if skapad else f"pekade om till {mal_rel}")
                     + f" i #{mount}.")
    return True


def _normalisera_paketalias(src_dir: str, pkg: dict, rep: Report) -> bool:
    """Byt påhittade paketnamn (PAKET_ALIAS och liknande namn, _alias_for) mot det riktiga,
    i package.json och i importer."""
    bytta: dict[str, str] = {}
    for sect in ("dependencies", "devDependencies"):
        sektion = pkg.get(sect)
        if not isinstance(sektion, dict):
            continue
        for fel in list(sektion):
            ratt = _alias_for(str(fel))
            if not ratt:
                continue
            ver = sektion.pop(fel)
            if ratt not in _all_deps(pkg):
                sektion[ratt] = SKAL_VERSIONER.get(ratt) or VERSION_MAP.get(ratt) or str(ver)
            rep.notes.append(f"bytte det påhittade paketet '{fel}' mot '{ratt}'.")
            bytta[str(fel)] = ratt
    andrat = bool(bytta)
    if andrat:
        monster = re.compile(r"""(['"])(%s)\1""" % "|".join(re.escape(k) for k in bytta))
        filer = list(_iter_source_files(src_dir)) + [
            os.path.join(src_dir, f) for f in os.listdir(src_dir) if re.match(r"vite\.config\.\w+$", f)]
        for path in dict.fromkeys(filer):
            try:
                with open(path, encoding="utf-8") as fh:
                    kod = fh.read()
                ny = monster.sub(lambda m: m.group(1) + bytta[m.group(2)] + m.group(1), kod)
                if ny != kod:
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(ny)
            except Exception:  # noqa: BLE001
                continue
    return andrat


def _chartjs_auto(src_dir: str, rep: Report) -> bool:
    """Chart.js 4 kräver att varje diagramtyp registreras; modellerna glömmer controllers
    ('"bar" is not a registered controller' i rök-testet). 'chart.js/auto' registrerar allt och
    exporterar samma namn, så importen byts dit. Ett eget Chart.register() efteråt är ofarligt.
    Filer som bara använder react-chartjs-2 får en sidoeffektimport av chart.js/auto."""
    andrade: list[str] = []
    for path in _iter_source_files(src_dir):
        try:
            with open(path, encoding="utf-8") as fh:
                kod = fh.read()
        except Exception:  # noqa: BLE001
            continue
        ny = re.sub(r"""(\bfrom\s*|\bimport\s*)(['"])chart\.js\2""", r"\1\2chart.js/auto\2", kod)
        if ny == kod and re.search(r"""from\s*['"]react-chartjs-2['"]""", kod) and "chart.js/auto" not in kod:
            ny = "import 'chart.js/auto';\n" + kod
        if ny != kod:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(ny)
            andrade.append(os.path.relpath(path, src_dir).replace(os.sep, "/"))
    if andrade:
        rep.notes.append("Chart.js: importerar 'chart.js/auto' så att alla diagramtyper är registrerade ("
                         + ", ".join(andrade[:5]) + ").")
    return bool(andrade)


_TW_CDN_TAGG = re.compile(
    r"""[ \t]*<script\b[^>]*\bsrc\s*=\s*['"]https?://cdn\.tailwindcss\.com[^'"]*['"][^>]*>\s*</script>[ \t]*\r?\n?""", re.I)
_TW_INLINE_CONFIG = re.compile(r"""[ \t]*<script\b[^>]*>\s*tailwind\.config\s*=[\s\S]*?</script>[ \t]*\r?\n?""", re.I)


def _tailwind_fran_cdn(src_dir: str, rep: Report) -> bool:
    """Tailwind via CDN-skriptet (cdn.tailwindcss.com) laddas aldrig i drift och fäller förkontrollen
    (externt skript). Modellprovet 2026-12-11: 12 av Gemma 4 26B:s 13 fel. Lagning: ta bort taggen
    (och ett inline `tailwind.config = …`, som annars ger ReferenceError), lägg `@import "tailwindcss"`
    i src/tailwind.css och importera den i appens entry. Byggboxen (ai_studio.mjs, medTailwind)
    installerar sedan Tailwind 4 och PostCSS i jobbkopian. Rör inget om entryn inte går att hitta."""
    idx = os.path.join(src_dir, "index.html")
    if not os.path.isfile(idx):
        return False
    try:
        with open(idx, encoding="utf-8") as fh:
            html = fh.read()
    except Exception:  # noqa: BLE001
        return False
    if not _TW_CDN_TAGG.search(html):
        return False
    ny_html = _TW_CDN_TAGG.sub("", html)
    egen_config = bool(_TW_INLINE_CONFIG.search(ny_html))
    ny_html = _TW_INLINE_CONFIG.sub("", ny_html)
    ref = _html_script_entry(ny_html) or _find_entry(src_dir)
    if not ref:
        return False
    src_real = os.path.realpath(src_dir)
    entry = os.path.realpath(os.path.join(src_dir, ref.replace("/", os.sep)))
    if os.path.commonpath([src_real, entry]) != src_real or not os.path.isfile(entry):
        return False
    css = os.path.join(src_dir, "src", "tailwind.css")
    try:
        if not os.path.exists(css):
            os.makedirs(os.path.dirname(css), exist_ok=True)
            with open(css, "w", encoding="utf-8") as fh:
                fh.write('@import "tailwindcss";\n')
        spec = os.path.relpath(os.path.realpath(css), os.path.dirname(entry)).replace(os.sep, "/")
        if not spec.startswith("."):
            spec = "./" + spec
        with open(entry, encoding="utf-8") as fh:
            kod = fh.read()
        if "tailwind.css" not in kod:
            with open(entry, "w", encoding="utf-8") as fh:
                fh.write(f"import '{spec}';\n" + kod)
        with open(idx, "w", encoding="utf-8") as fh:
            fh.write(ny_html)
    except Exception:  # noqa: BLE001
        return False
    rep.notes.append("Tailwind laddades från CDN (fungerar inte i drift) – byggs nu in via src/tailwind.css"
                     + (" (egen tailwind.config i index.html togs bort)." if egen_config else "."))
    return True


# ---- Modellprovet 2026-12-11, andra omgången: fel som återbygget lämnade kvar ----------------

_TEXTFIL_EXT = (".html", ".htm", ".css", ".json", ".md", ".svg") + SRC_EXT
_CDATA_HELT = re.compile(r"\A(\s*)<!\[CDATA\[(.*)\]\]>(\s*)\Z", re.S)


def _hoppa_katalog(root: str, d: str, src_dir: str) -> bool:
    return d in ("node_modules", "dist", "build", "out", ".git") or (root == src_dir and d in PLATTFORMSKATALOGER)


def _packa_upp_cdata(src_dir: str, rep: Report) -> bool:
    """En fil vars HELA innehåll är `<![CDATA[ … ]]>` har fått med XML-omslaget från modellens
    svarsformat (boltAction). Omslaget hör inte till filen: Vite kan inte läsa index.html och
    bygget faller med ett tomt 'error during build:'. Modellprovet 2026-12-11: 6 av Qwen3-Coder-
    Nexts 8 kvarvarande fel, och inga andra filer i provet hade CDATA. Bara omslag runt hela
    filen tas bort; CDATA mitt i en fil (t.ex. i en SVG) rörs inte."""
    andrade: list[str] = []
    for root, dirs, files in os.walk(src_dir):
        dirs[:] = [d for d in dirs if not _hoppa_katalog(root, d, src_dir)]
        for f in files:
            if not f.lower().endswith(_TEXTFIL_EXT):
                continue
            path = os.path.join(root, f)
            try:
                with open(path, encoding="utf-8") as fh:
                    kod = fh.read()
            except Exception:  # noqa: BLE001
                continue
            m = _CDATA_HELT.match(kod)
            if not m or "]]>" in m.group(2):
                continue  # flera CDATA-block = inte ett omslag
            inne = m.group(2)
            if inne.startswith("\n"):
                inne = inne[1:]
            if not inne.endswith("\n"):
                inne += "\n"
            try:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(inne)
            except Exception:  # noqa: BLE001
                continue
            andrade.append(os.path.relpath(path, src_dir).replace(os.sep, "/"))
    if andrade:
        rep.notes.append("tog bort XML-omslaget <![CDATA[ … ]]> runt " + ", ".join(sorted(andrade)[:5])
                         + " (följde med från svarsformatet).")
    return bool(andrade)


_IMPORT_FRAN_RE = re.compile(r"""^[ \t]*import\s+([^'";]+?)\s+from\s+(['"])(\.\.?/[^'"]+)\2""", re.M)
_MODUL_EXT = (".jsx", ".js", ".tsx", ".ts", ".mjs")


def _los_lokal_modul(fran: str, spec: str, src_real: str) -> str | None:
    bas = os.path.realpath(os.path.join(os.path.dirname(fran), spec))
    if os.path.commonpath([src_real, bas]) != src_real:
        return None
    kandidater = [bas] if bas.endswith(_MODUL_EXT) else []
    kandidater += [bas + e for e in _MODUL_EXT] + [os.path.join(bas, "index" + e) for e in _MODUL_EXT]
    for k in kandidater:
        if os.path.isfile(k):
            return k
    return None


def _namngivna_exporter(kod: str) -> set[str] | None:
    """Namn modulen exporterar med namn; None om den har `export *` (då vet vi inte)."""
    if re.search(r"^\s*export\s*\*", kod, re.M):
        return None
    namn = set(re.findall(
        r"^\s*export\s+(?:declare\s+)?(?:async\s+)?(?:function\*?|class|const|let|var|enum|interface|type)\s+([A-Za-z_$][\w$]*)",
        kod, re.M))
    for m in re.finditer(r"\bexport\s*\{([^}]*)\}", kod):
        for bit in m.group(1).split(","):
            bit = bit.strip()
            if bit:
                namn.add(bit.split(" as ")[-1].strip())
    return namn


def _har_default_export(kod: str) -> bool:
    return bool(re.search(r"\bexport\s+default\b", kod) or re.search(r"\bas\s+default\b", kod))


def _deklarerad_pa_toppniva(kod: str, namn: str) -> bool:
    """`namn` deklareras i kolumn 0 (toppnivå i formaterad kod): function/class/const/let/var,
    med eller utan `export default` framför function/class."""
    return bool(re.search(
        rf"^(?:export\s+default\s+)?(?:async\s+)?(?:function\*?|class|const|let|var)\s+{re.escape(namn)}\b",
        kod, re.M))


def _exportera_deklarerade_namn(src_dir: str, rep: Report) -> bool:
    """Import och export som inte stämmer, när målfilen redan HAR det som efterfrågas under exakt
    det namnet – bara exporten saknas:
      * `import { X } from './Y'` där Y deklarerar X på toppnivå (ofta `export default function X`)
        men inte exporterar X med namn  ->  `export { X };` läggs sist i Y.
      * `import X from './Y'` där Y saknar default-export men deklarerar X på toppnivå
        ->  `export default X;` läggs sist i Y.
    Inget annat ändras: finns inte namnet i målfilen (eller har den `export *`) är det modellens
    riktiga fel och lämnas åt reparationsloopen. Modellprovet 2026-12-11 (glm47 main.jsx -> App,
    nanbeige FRAGOR)."""
    src_real = os.path.realpath(src_dir)
    tillagg: dict[str, dict[str, set[str] | bool]] = {}
    for path in _iter_source_files(src_dir):
        try:
            with open(path, encoding="utf-8") as fh:
                kod = fh.read()
        except Exception:  # noqa: BLE001
            continue
        for m in _IMPORT_FRAN_RE.finditer(kod):
            klausul, spec = m.group(1).strip(), m.group(3)
            if klausul.startswith(("type ", "*")):
                continue
            mal = _los_lokal_modul(path, spec, src_real)
            if not mal or os.path.realpath(mal) == os.path.realpath(path):
                continue
            try:
                with open(mal, encoding="utf-8") as fh:
                    malkod = fh.read()
            except Exception:  # noqa: BLE001
                continue
            namngivna = _namngivna_exporter(malkod)
            if namngivna is None:
                continue
            t = tillagg.setdefault(mal, {"namn": set(), "default": False})
            km = re.search(r"\{([^}]*)\}", klausul)
            if km:
                for bit in km.group(1).split(","):
                    n = bit.strip().split(" as ")[0].strip()
                    if n and n.isidentifier() and n != "default" and n not in namngivna \
                            and _deklarerad_pa_toppniva(malkod, n):
                        t["namn"].add(n)
            standard = klausul.split("{")[0].strip().rstrip(",").strip()
            if standard and standard.isidentifier() and not _har_default_export(malkod) \
                    and _deklarerad_pa_toppniva(malkod, standard):
                t["default"] = standard
    andrat = False
    for mal, t in tillagg.items():
        rader = []
        if t["namn"]:
            rader.append("export { " + ", ".join(sorted(t["namn"])) + " };")
        if t["default"]:
            rader.append(f"export default {t['default']};")
        if not rader:
            continue
        try:
            with open(mal, encoding="utf-8") as fh:
                kod = fh.read()
            with open(mal, "w", encoding="utf-8") as fh:
                fh.write(kod.rstrip("\n") + "\n\n" + "\n".join(rader) + "\n")
        except Exception:  # noqa: BLE001
            continue
        rel = os.path.relpath(mal, src_dir).replace(os.sep, "/")
        rep.notes.append(f"{rel}: lade till {' '.join(rader)} (namnet fanns i filen men exporterades inte "
                         "så som det importerades).")
        andrat = True
    return andrat


def _autofix(src_dir: str, pkg: dict, rep: Report) -> None:
    changed = False

    # 0) Påhittade paketnamn med ett entydigt riktigt paket (PAKET_ALIAS) byts innan något annat
    #    läser beroendelistan, så att steg 1 ser det riktiga namnet. Modellprovet 2026-12-11.
    if _normalisera_paketalias(src_dir, pkg, rep):
        changed = True

    # 1) Säkerställ vite-verktyg i devDependencies (annars 'vite build' kraschar).
    deps = _all_deps(pkg)
    devs = pkg.setdefault("devDependencies", {})
    if "vite" not in deps:
        devs["vite"] = "^5.4.0"
        rep.notes.append("la till 'vite' i devDependencies (saknades).")
        changed = True
    react_app = "react" in deps or any(
        "react" in str(v) for v in (pkg.get("dependencies") or {}).values()
    )
    if react_app and "@vitejs/plugin-react" not in deps and "@vitejs/plugin-react-swc" not in deps:
        devs["@vitejs/plugin-react"] = "^4.3.1"
        rep.notes.append("la till '@vitejs/plugin-react' i devDependencies (saknades).")
        changed = True

    # 1b) Generellt: paket som importeras i en config-fil men saknas i package.json. ESM-
    #     config resolvar inte via NODE_PATH, så varje importerat paket måste deklareras
    #     (annars ERR_MODULE_NOT_FOUND). Lägg saknade i devDependencies; existensen valideras
    #     sedan i steg 4 (hallucinerat paket -> tydligt fel till reparationsloopen istället för
    #     en kryptisk byggkrasch). vite/plugin-react hanteras ovan med kända versioner.
    deps = _all_deps(pkg)
    for name in sorted(_config_imports(src_dir)):
        if name in deps:
            continue
        devs[name] = "latest"
        deps[name] = "latest"
        rep.notes.append(f"la till '{name}' i devDependencies (importeras i en config-fil, saknades).")
        changed = True

    # 1b2) GAP 1: paket som importeras i KÄLLKODEN men saknas i package.json. Modellen
    #      glömmer ofta dependency-raden (t.ex. 'import "pdfjs-dist"' utan deklaration) ->
    #      'Rollup failed to resolve import' vid vite-build (DRIFTSATTNING_LOGG #51).
    #      KONSERVATIVT: auto-deklarera bara ALLOWLIST-paket (kända/riktiga) med pinnad
    #      version (VERSION_MAP, annars 'latest'). Icke-allowlist rörs ej — de fångas av
    #      existens-checken (steg 4) + reparationsloopen, så alias/typos ger inte falsklarm.
    deps = _all_deps(pkg)
    dependencies = pkg.setdefault("dependencies", {})
    for name in sorted(_source_imports(src_dir)):
        if name in deps or not _dep_allowed(name):
            continue
        dependencies[name] = VERSION_MAP.get(name, "latest")
        deps[name] = dependencies[name]
        rep.notes.append(
            f"la till '{name}@{dependencies[name]}' i dependencies "
            "(importeras i kallkoden, saknades i package.json)."
        )
        changed = True

    # 1c) Städa ogiltig "range-operator + dist-tag" ('^latest', '~next', '^*'). Moln-modeller
    #     skriver detta; 'npm install' kraschar då med EINVALIDTAGNAME (deps-dry-run-steget).
    #     Se DRIFTSATTNING_LOGG #31.
    for sect in ("dependencies", "devDependencies"):
        section = pkg.get(sect)
        if not isinstance(section, dict):
            continue
        for name, ver in list(section.items()):
            fixed = _sanitize_dep_version(str(ver))
            if fixed is not None and fixed != ver:
                section[name] = fixed
                rep.notes.append(
                    f"normaliserade ogiltig version '{name}@{ver}' -> '{name}@{fixed}' "
                    "(range-operator pa dist-tag)."
                )
                changed = True

    if changed:
        _write_pkg(src_dir, pkg)

    # 1d) Säkerställ React i scope för JSX (annars 'React is not defined' i rök-testet när
    #     vite.config saknar react()-pluginen). Endast för React-projekt. Se DRIFTSATTNING_LOGG #31.
    if react_app:
        _ensure_react_imports(src_dir, rep)

    # 1d2) Namnkrock mellan en default-export och en import i samma fil (BarChart från
    #      recharts + 'export default function BarChart'). Stabilt mönster i dashboard-
    #      mallen: 3/3 körningar, två filer per körning. Se DRIFTSATTNING_LOGG 2026-09-10.
    _fixa_namnkrockar(src_dir, rep)

    # 1e) Skapa tom CSS för relativ import som saknar sin fil ('import "./App.css"' utan att
    #     App.css genereras). Lokala modellen gör ofta detta -> 'vite build' faller med
    #     'Could not resolve "./App.css"'. Gäller alla projekt (inte bara React). Se #32.
    _ensure_local_css_imports(src_dir, rep)

    # 1e2) Modellprovet 2026-12-11, andra omgången (41 kvarvarande fel efter återbygget):
    #      XML-omslaget <![CDATA[ … ]]> runt en hel fil och import/export som
    #      inte stämmer fast namnet finns i målfilen. Före 1f, som läser index.html och entryn.
    _packa_upp_cdata(src_dir, rep)
    _exportera_deklarerade_namn(src_dir, rep)

    # 1f) Skapa saknad React-entry (src/main.jsx o.dyl.) när index.html refererar den men
    #     modellen aldrig skrev filen (eller både index.html OCH entry saknas men App finns).
    #     Utan entryn monteras appen aldrig -> #root tom -> rök-testet underkänner. MÅSTE köra
    #     före steg 3 så att index.html-genereringen hittar den nya entryn. Se #40.
    #     Först: index.html som startar en komponentfil direkt (src="/src/App.jsx") pekas om till en
    #     monterande main.jsx (modellprovet 2026-12-11: 10 av 45 misslyckade byggen).
    if react_app:
        _ratta_komponent_entry(src_dir, rep)
        _ensure_react_entry(src_dir, react_app, pkg, rep)

    # 1h) Tailwind via CDN-skriptet byggs in i stället (modellprovet 2026-12-11).
    _tailwind_fran_cdn(src_dir, rep)

    # 1g) Chart.js: 'chart.js/auto' registrerar alla diagramtyper (modellprovet 2026-12-11).
    if "chart.js" in _all_deps(pkg) or "react-chartjs-2" in _all_deps(pkg):
        _chartjs_auto(src_dir, rep)

    # 2) ESM/CJS: när type:module krockar *.config.js med module.exports -> döp om .cjs.
    if pkg.get("type") == "module":
        for name in os.listdir(src_dir):
            if not (name.endswith(".config.js")):
                continue
            full = os.path.join(src_dir, name)
            try:
                with open(full, encoding="utf-8") as fh:
                    body = fh.read()
            except Exception:  # noqa: BLE001
                continue
            if "module.exports" in body or re.search(r"\brequire\s*\(", body):
                target = full[: -len(".js")] + ".cjs"
                if os.path.exists(target):
                    # .cjs-varianten finns redan (dublett). Den trasiga .js:en läses som
                    # ESM under type:module och fäller vite-bygget — ta bort dubbletten
                    # (.cjs är den korrekta CommonJS-filen). Annars lämnades .js:en kvar.
                    os.remove(full)
                    rep.notes.append(
                        f"tog bort {name} ({os.path.basename(target)} finns redan; ES-modul-krock)."
                    )
                else:
                    os.rename(full, target)
                    rep.notes.append(f"dopte om {name} -> {os.path.basename(target)} (ES-modul-krock).")

    # 3) index.html saknas: Vite kräver den. Modellen glömmer ofta filen — generera
    #    en minimal som laddar den upptäckta entrypunkten i rätt mount-element.
    if not os.path.isfile(os.path.join(src_dir, "index.html")):
        entry = _find_entry(src_dir)
        if entry:
            mount = _detect_mount_id(os.path.join(src_dir, entry.replace("/", os.sep)))
            title = str(pkg.get("name") or "App").strip() or "App"
            html = (
                "<!doctype html>\n"
                '<html lang="sv">\n'
                "  <head>\n"
                '    <meta charset="UTF-8" />\n'
                '    <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
                f"    <title>{title}</title>\n"
                "  </head>\n"
                "  <body>\n"
                f'    <div id="{mount}"></div>\n'
                f'    <script type="module" src="/{entry}"></script>\n'
                "  </body>\n"
                "</html>\n"
            )
            with open(os.path.join(src_dir, "index.html"), "w", encoding="utf-8") as fh:
                fh.write(html)
            rep.notes.append(f"skapade index.html (saknades) som laddar /{entry} i #{mount}.")


# ---- B: validering ----------------------------------------------------------

def _blocked_dep_errors(deps: dict[str, str]) -> list[str]:
    """Beroenden som gör att appen inte kan/ska byggas (synkron, nätverksfri → enhetstestbar).
    Tre hårda klasser: backend/server (#11), native-kompilering (#7), React Native/Expo (#394)."""
    errs: list[str] = []
    names = set(deps)

    backend_hits = sorted(n for n in names if n in BACKEND_DEPS)
    if backend_hits:
        errs.append(
            "Appen ser ut att vara en backend/serverapp (beroenden: "
            + ", ".join(backend_hits)
            + "). Endast frontend (Vite/React eller statiskt) kan byggas och koras har. "
            "Spara data via ./data och AI via ./ai istallet for en egen server."
        )

    native_hits = sorted(n for n in names if n in NATIVE_DEPS)
    if native_hits:
        errs.append(
            "Beroenden som kraver native kompilering gar inte att installera i byggmiljon: "
            + ", ".join(native_hits)
            + ". Anvand en ren JS/webb-motsvarighet (t.ex. bild i webblasaren via canvas-API:t, "
            "inte 'canvas'-paketet; PDF via 'pdfjs-dist'; hash via Web Crypto)."
        )

    expo_hits = sorted(n for n in names if n in EXPO_RN_DEPS or n.startswith(EXPO_RN_SCOPES))
    if expo_hits:
        errs.append(
            "Appen ser ut att vara React Native/Expo (beroenden: "
            + ", ".join(expo_hits)
            + "). Sadana kraver native byggsteg/emulator och HANGER bygget. Bygg en responsiv "
            "WEBBAPP (Vite + React + responsiv CSS) i stallet — den fungerar lika bra i mobilen."
        )
    return errs


_DEP_FALT = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


def _namn_ur_nyckel(nyckel: str) -> str:
    """'react@^18' → 'react', '@s/x@1' → '@s/x' (nycklar i overrides kan ha en range)."""
    return npmregistry.split_spec(nyckel)[0]


def _overrides(varde, foralder: str | None, ut: list[tuple[str, str]]) -> None:
    """Plocka (namn, version) ur npm:s overrides, som kan vara nästlade; '.' = föräldern själv."""
    if not isinstance(varde, dict):
        return
    for k, v in varde.items():
        namn = foralder if k == "." else _namn_ur_nyckel(str(k))
        if isinstance(v, str) and namn:
            ut.append((namn, v))
        elif isinstance(v, dict):
            _overrides(v, namn, ut)


def _beroenden_att_kontrollera(src_dir: str, pkg: dict, deps: dict[str, str]) -> list[tuple[str, str, str]]:
    """Allt npm kan installera ur källkoden, som (visas som, paketnamn, version).

    Förut lästes bara dependencies/devDependencies i rot-package.json (variantskanningen 2026-12-11).
    Nu också: optionalDependencies, peerDependencies (npm 7+ installerar rotens peers), overrides,
    alla package.json längre ner i trädet (workspaces och file:-paket) och npm-alias
    ('"react": "npm:annat@1"' installerar 'annat' under namnet react – målet kontrolleras)."""
    par: list[tuple[str, str]] = list(deps.items())
    for falt in ("optionalDependencies", "peerDependencies"):
        if isinstance(pkg.get(falt), dict):
            par += [(str(k), str(v)) for k, v in pkg[falt].items()]
    _overrides(pkg.get("overrides"), None, par)
    # Inre package.json installeras bara via workspaces eller file:/link: – annars rörs de inte
    # (t.ex. en Replit-imports servermapp, som inte byggs).
    rot = os.path.realpath(src_dir)
    lokala = set()
    for _, v in par:
        if v.startswith(("file:", "link:")):
            mal = os.path.realpath(os.path.join(src_dir, v.split(":", 1)[1]))
            if mal.startswith(rot + os.sep):
                lokala.add(mal)
    alla = bool(pkg.get("workspaces"))
    for root, dirs, files in os.walk(src_dir):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "dist", "build", "out", ".git")]
        if "package.json" not in files or os.path.realpath(root) == rot:
            continue
        if not (alla or os.path.realpath(root) in lokala):
            continue
        try:
            with open(os.path.join(root, "package.json"), encoding="utf-8") as fh:
                inre = json.load(fh)
        except Exception:  # noqa: BLE001 — trasig inre package.json: npm faller själv
            continue
        if isinstance(inre, dict):
            for falt in _DEP_FALT:
                if isinstance(inre.get(falt), dict):
                    par += [(str(k), str(v)) for k, v in inre[falt].items()]
            _overrides(inre.get("overrides"), None, par)
    ut: list[tuple[str, str, str]] = []
    for namn, ver in par:
        if ver.startswith("npm:"):
            mal, mal_ver = npmregistry.split_spec(ver[4:])
            ut.append((f"{namn} (alias för {mal})", mal, mal_ver))
        else:
            ut.append((namn, namn, ver))
    return list(dict.fromkeys(ut))


async def _validate(src_dir: str, pkg: dict, rep: Report, open_lane: bool = False) -> None:
    deps = _all_deps(pkg)
    if fran_replit(src_dir):
        # Serverpaketen tas bort ur byggets kopia (plattformar.mjs); bara klienten byggs.
        deps = {n: v for n, v in deps.items() if not replit_serverpaket(n)}
    kontroll = _beroenden_att_kontrollera(src_dir, pkg, deps)

    # 1) Beroende-baserade hårda block: backend (#11), native (#7), Expo/RN (#394).
    rep.errors.extend(_blocked_dep_errors(deps))
    extra = {n: v for _, n, v in kontroll if n not in deps}
    if extra:
        rep.errors.extend(_blocked_dep_errors(extra))

    # 2) Backend/Expo via kodmönster (även utan avslöjande beroende).
    for path in _iter_source_files(src_dir):
        try:
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
        except Exception:  # noqa: BLE001
            continue
        rel = os.path.relpath(path, src_dir)
        if ar_testfil(rel):
            continue
        for pat in SERVER_PATTERNS:
            if pat.search(body):
                rep.errors.append(
                    f"Serverkod hittad i {rel} ({pat.pattern}). En frontend far inte starta "
                    "en webbserver — bygg om som ren frontend."
                )
                break
        for pat in EXPO_RN_PATTERNS:
            if pat.search(body):
                rep.errors.append(
                    f"React Native/Expo-kod hittad i {rel} ({pat.pattern}). Bygg en responsiv "
                    "webbapp (Vite + React) i stallet — RN/Expo hanger bygget."
                )
                break

    # 3) index.html krävs för vite. Autofix genererar den om en entrypunkt finns;
    #    hamnar vi här saknas BÅDE index.html och en igenkänd entry -> kan inte bygga.
    if not os.path.isfile(os.path.join(src_dir, "index.html")) and not ar_next(src_dir) and not ar_replit(src_dir):
        rep.errors.append(
            "index.html saknas och ingen entrypunkt (t.ex. src/main.jsx) hittades — "
            "kan inte bygga. Lagg till en index.html i projektroten som laddar din app."
        )

    # 3b) #16-klassen, hård grind: externa script-taggar i index.html laddas aldrig
    #     i drift (ingen internetåtkomst) → blockera så appen inte kraschar för en
    #     användare. (Mjuk frontlinje finns i systemprompten; detta är hårda grinden.)
    idx = os.path.join(src_dir, "index.html")
    if os.path.isfile(idx):
        try:
            with open(idx, encoding="utf-8") as fh:
                html = fh.read()
        except Exception:  # noqa: BLE001
            html = ""
        if EXTERNAL_SCRIPT.search(html):
            # Ett generellt "importera från npm" hjälper inte den som klistrat in en
            # GeoGebra-sida: deras bibliotek finns inte på npm i den form sidan använder.
            # Det ligger däremot LOKALT hos oss — säg vilken rad som ska ändras i stället
            # för att lämna läraren med ett nej.
            if VENDOR_SCRIPT.search(html):
                rep.errors.append(
                    "index.html laddar GeoGebra fran deras server. Byt till plattformens "
                    "lokala kopia: <script src=\"/app/_vendor/geogebra/deployggb.js\"> och "
                    "applet.setHTML5Codebase('/app/_vendor/geogebra/HTML5/5.0/web3d/'); "
                    "da fungerar hela JS-API:t."
                )
            else:
                rep.errors.append(
                    "index.html laddar ett externt <script src=\"http...\">. Byggda appar "
                    "saknar internetatkomst — importera biblioteket fran npm i stallet for "
                    "via CDN/script-tagg."
                )

    # 3c) #16-klassen: window.pdfjsLib / CDN-globaler i kallkoden -> undefined i drift.
    for path in _iter_source_files(src_dir):
        try:
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
        except Exception:  # noqa: BLE001
            continue
        rel = os.path.relpath(path, src_dir)
        if WINDOW_PDFJS.search(body):
            rep.errors.append(
                f"{rel} anvander 'window.pdfjsLib' (forvantar pdf.js som global fran CDN). "
                "Importera pdfjs-dist fran npm: \"import * as pdfjsLib from 'pdfjs-dist'\" "
                "och peka workern via '?url' — inte via CDN/window.pdfjsLib; byggda appar "
                "saknar internet."
            )
        elif CDN_HOSTS.search(body):
            m = CDN_HOSTS.search(body)
            rep.errors.append(
                f"{rel} refererar en CDN ({m.group(1)}). Byggda appar saknar internet — "
                "installera beroendet fran npm och importera det i stallet."
            )

    # 3d) Externt INBÄDDAT innehåll (iframe/embed/media med http-URL), MULTILINE-medvetet.
    #     En rad-för-rad-scan (som kodgranskningen förr körde) missar JSX-iframes som är
    #     uppdelade på flera rader → appen byggdes "godkänd" men blev tom i drift (Spotify-
    #     iframe-buggen, 2026-06-29). Hård grind här → tydligt fel som repareras automatiskt.
    #     ÖPPEN LANE (Skapa): embeds mot ALLOWLISTADE domäner (egress.host_allowed) släpps
    #     igenom — bara icke-listade blockeras. SÄKER LANE: alla externa embeds blockeras.
    embed_files = list(_iter_source_files(src_dir))
    idx_html = os.path.join(src_dir, "index.html")
    if os.path.isfile(idx_html):
        embed_files.append(idx_html)
    for path in embed_files:
        try:
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
        except Exception:  # noqa: BLE001
            continue
        rel = os.path.relpath(path, src_dir).replace(os.sep, "/")
        for m in EXTERNAL_EMBED_URL.finditer(body):
            url = m.group(1)
            if open_lane and egress.host_allowed(url):
                continue  # tillåten embed-domän i öppen lane
            kontext = (" mot en icke-tillaten doman" if open_lane else "")
            rep.errors.append(
                f"{rel} baddar in externt innehall{kontext} (<iframe>/<embed>/media: {url[:60]}). "
                "Byggda appar ar offline (CSP) -> inbaddningen blir tom/kraschar. Ta bort "
                "embeddet och lanka i stallet till adressen (<a href=\"...\" target=\"_blank\" "
                "rel=\"noreferrer\">) eller visa en QR-kod (paketet 'qrcode') som oppnar den "
                "utanfor appen."
            )
            break  # ett fel per fil räcker för reparationsloopen

    # 3e) Text-"lappar" i index.html (2026-10-14, NIS 2-appen). Vid en ändring skrev modellen
    #     ett inline-skript som letar upp text på sidan och byter den i efterhand, styrt av en
    #     MutationObserver. Skriptet ändrade själv sidan → observern triggades igen → oändlig
    #     loop som låste HELA fliken (förhandsvisningen delar process med arbetsytan). Text ska
    #     ändras där den står i källkoden. En observer som kopplar bort sig under ändringen
    #     loopar inte — den släpps med en varning.
    if os.path.isfile(idx_html):
        try:
            with open(idx_html, encoding="utf-8") as fh:
                idx_text = fh.read()
        except Exception:  # noqa: BLE001
            idx_text = ""
        for m in INLINE_SCRIPT.finditer(idx_text):
            kod = m.group(1)
            if "MutationObserver" not in kod:
                continue
            if "disconnect(" in kod:
                rep.warnings.append(
                    "index.html har ett inline-skript med MutationObserver som ändrar sidan i "
                    "efterhand. Flytta hellre texterna in i källkoden (src/).")
            else:
                rep.errors.append(
                    "index.html har ett inline-skript som bevakar sidan med MutationObserver och "
                    "ändrar den i efterhand — det triggar sig självt i en oändlig loop och låser "
                    "webbläsaren. Ta bort skriptet och ändra texterna där de står i källkoden "
                    "(t.ex. datafilen eller komponenten under src/).")
            break

    # 3f) Text-"lappar" i BYGGSTEGET (2026-10-21, Reflektion). Samma genväg som 3e, ett steg
    #     tidigare: i stället för att skriva om en stor App.jsx lade modellen tio ändringar i
    #     rad som ett Vite-plugin i vite.config.js — `transform()` som letar upp textbitar i
    #     källfilerna och byter dem vid varje bygge (392 rader). @vitejs/plugin-react kör FÖRE
    #     pluginet, så det fick redan kompilerad kod: rena texter träffade, alla JSX-ändringar
    #     missade TYST. Användaren såg sina önskemål "gå igenom delvis" och förstod ingenting.
    #     Källkoden ändras i källfilen — aldrig genom att skriva om den när den byggs.
    for namn in ("vite.config.js", "vite.config.mjs", "vite.config.ts"):
        vc = os.path.join(src_dir, namn)
        if not os.path.isfile(vc):
            continue
        try:
            with open(vc, encoding="utf-8") as fh:
                vc_text = fh.read()
        except Exception:  # noqa: BLE001
            continue
        if re.search(r"\btransform(?:IndexHtml)?\s*\(", vc_text) and re.search(r"\.replace(?:All)?\s*\(", vc_text):
            rep.errors.append(
                f"{namn} skriver om källkoden när appen byggs (ett plugin med transform() som byter "
                "text i filerna). Sådana ändringar missar tyst och syns inte i appen. Ta bort pluginet "
                f"ur {namn} och gör ändringarna direkt i källfilerna under src/ — är en fil för stor, "
                "bryt ut den del du ändrar till en egen fil.")
        break

    # 4) Beroenden: hybrid (allowlist + existens-check + ålder, se "Skydd mot påhittade paketnamn").
    for visas, name, ver in kontroll:
        if _dep_allowed(name):
            continue
        spec = name if (not ver or ver in ("*", "latest", "next") or ver.startswith(SKIP_SPEC_PREFIX)) else f"{name}@{ver}"
        exists = await _npm_view_exists(spec, src_dir)
        liknar = _liknar(name)
        paket, name = name, visas   # felet visar aliaset (så att reparationsloopen hittar raden)
        if exists is False:
            tips = f" Menade du '{liknar}'?" if liknar else ""
            rep.errors.append(f"Beroendet '{spec}' finns inte i npm-registret (paket/version saknas).{tips}")
        elif exists is True:
            dagar = await _dagar_sedan_registrerat(paket)
            if dagar is not None and dagar < NYTT_PAKET_DAGAR:
                ers = f"'{liknar}'" if liknar else "ett känt paket eller egen kod"
                rep.errors.append(
                    f"Beroendet '{name}' registrerades i npm för {dagar} dagar sedan och är inte ett av de "
                    f"kända paketen. Nya paket med namn som liknar kända är ett vanligt sätt att smyga in "
                    f"skadlig kod. Använd {ers} i stället.")
            else:
                lik = f" (liknar '{liknar}')" if liknar else ""
                rep.warnings.append(f"Beroendet '{name}' ar utanfor allowlist men finns{lik} (flaggat for granskning).")
        else:
            rep.warnings.append(f"Kunde inte verifiera beroendet '{spec}' mot registret (slapps igenom).")


async def preflight(src_dir: str, open_lane: bool = False, serverfunktioner: bool = False) -> Report:
    """Kör A-hård (auto-fix) följt av B (validering). Mutera ev. package.json/configs.
    open_lane=True (Skapa öppen lane) → embeds mot allowlistade domäner släpps igenom."""
    rep = Report()
    pkg = _read_pkg(src_dir)
    if pkg is None:
        # Ingen/trasig package.json: statisk app hanteras inte här (gar via /files). Finns
        # React-källkod läggs standardskalet under (modellprovet 2026-12-11), annars saknas
        # byggunderlag.
        pkg = bygg_projektskal(src_dir, rep)
    if pkg is None:
        rep.errors.append("package.json saknas eller ar trasig — kan inte bygga.")
        return rep
    replit_till_rot(src_dir, rep)
    _autofix(src_dir, pkg, rep)
    # Läs om efter ev. fixar.
    pkg = _read_pkg(src_dir) or pkg
    await _validate(src_dir, pkg, rep, open_lane)
    if serverfunktioner:
        # Bara när ägaren har funktionen. Annars är server/ en vanlig katalog som förut (t.ex.
        # i en AI Studio-export) – den ska inte plötsligt fälla bygget.
        kontrollera_server(src_dir, rep)
    return rep


# ---- Serverfunktioner (server/*.js, fas 1 2026-11-22, se serverfn.py) ------------------
# Funktionerna körs i Deno utan internet, utan filsystem och utan npm. Allt som inte kan
# fungera där stoppas HÄR, med ett fel som reparationsloopen kan rätta, i stället för att
# ge ett 500-fel först när någon klickar i appen.
_SERVER_NAMN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}\.js$")
_SERVER_IMPORT = re.compile(
    r"""(?:\bimport\s*(?:[^'"();]*?\bfrom\s*)?|\bexport\s+[^'"();]*?\bfrom\s*|\bimport\s*\(\s*)['"]([^'"]+)['"]""")
_SERVER_EXPORT = re.compile(r"\bexport\s+default\b")
_SERVER_DENO = re.compile(r"\bDeno\s*\.")
_SERVER_FETCH = re.compile(r"\bfetch\s*\(")
_FRONTEND_IMPORTERAR_SERVER = re.compile(r"""['"](?:\.\.?/)+server/[^'"]*['"]""")


def _tom_fil(p: str) -> bool:
    if not os.path.isfile(p) or os.path.getsize(p) > 200:
        return False
    with open(p, encoding="utf-8", errors="replace") as fh:
        return tom_modul(fh.read())


def kontrollera_server(src_dir: str, rep: Report) -> None:
    from .serverfn import MAX_FIL_BYTE, MAX_FILER
    kat = os.path.join(src_dir, "server")
    if os.path.isdir(kat):
        filer = sorted(os.listdir(kat))
        if fran_replit(src_dir):   # den gamla Replit-servern är inga serverfunktioner
            filer = [f for f in filer if not ar_replit_serverfil(src_dir, f"server/{f}")]
        filer = [f for f in filer if not _tom_fil(os.path.join(kat, f))]   # överskriven = borttagen
        if len(filer) > MAX_FILER:
            rep.errors.append(f"server/ har {len(filer)} filer; hogst {MAX_FILER} serverfunktioner per app.")
        for f in filer:
            p = os.path.join(kat, f)
            rel = f"server/{f}"
            if os.path.isdir(p) or not _SERVER_NAMN.match(f):
                rep.errors.append(
                    f"{rel}: serverfunktioner ar platta .js-filer med namn av sma bokstaver, siffror, "
                    "- och _ (t.ex. server/boka.js). Inga underkataloger, inga .ts-filer.")
                continue
            if os.path.getsize(p) > MAX_FIL_BYTE:
                rep.errors.append(f"{rel} ar storre an {MAX_FIL_BYTE // 1000} kB. Dela upp logiken.")
                continue
            with open(p, encoding="utf-8", errors="replace") as fh:
                kod = fh.read()
            if not _SERVER_EXPORT.search(kod):
                rep.errors.append(f"{rel} saknar `export default async (req, plattform) => {{ ... }}`.")
            for spec in _SERVER_IMPORT.findall(kod):
                if not re.fullmatch(r"\./[a-z0-9][a-z0-9_-]{0,39}\.js", spec):
                    rep.errors.append(
                        f"{rel} importerar '{spec}'. Serverfunktioner far bara importera andra filer i "
                        "server/ (t.ex. './hjalp.js'); inga npm-paket, inga node:-moduler och inga adresser.")
            if _SERVER_DENO.search(kod):
                rep.errors.append(
                    f"{rel} anvander Deno-API:er. Serverfunktioner har inget filsystem, ingen miljo och "
                    "inget natverk; anvand plattform-objektet (plattform.data, plattform.ai ...).")
            if _SERVER_FETCH.search(kod):
                rep.errors.append(
                    f"{rel} anropar fetch(). Serverfunktioner nar inte internet; anvand plattform.data, "
                    "plattform.ai och plattform.extern i stallet.")
    # Frontend-koden får inte bunta in serverkoden: den ska köras på servern, inte i webbläsaren.
    for path in _iter_source_files(src_dir):
        rel = os.path.relpath(path, src_dir).replace(os.sep, "/")
        if rel.startswith("server/") or ar_testfil(rel):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                if _FRONTEND_IMPORTERAR_SERVER.search(fh.read()):
                    rep.errors.append(
                        f"{rel} importerar fran server/. Anropa serverfunktionen med "
                        "fetch('./fn/<namn>') i stallet; koden i server/ kors pa servern.")
        except OSError:
            continue
