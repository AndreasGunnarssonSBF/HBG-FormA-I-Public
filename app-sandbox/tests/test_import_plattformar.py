"""Import av färdiga appar från andra vibe coding-plattformar (2026-11-23).

- supabase/, .bolt/ och .lovable/ i projektroten granskas inte som appkod: varken av
  förkontrollen eller av kodgranskningen. De byggs och körs aldrig här.
- En Next.js-export (t.ex. v0) saknar index.html; byggboxen skriver den, så förkontrollen
  ska inte kräva den.
- Rök-testets SMOKE-BACKEND-rader blir `backend_utanfor` i byggstatusen.
"""
import json
import os
import tempfile

from app import codereview
from app.appcheck import PLATTFORMSKATALOGER, _iter_source_files, ar_next
from app.builder import _parse_smoke_backend


def _projekt(filer: dict[str, str]) -> str:
    d = tempfile.mkdtemp(prefix="import-test-")
    for rel, kropp in filer.items():
        p = os.path.join(d, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(kropp)
    return d


EDGE = 'import { createClient } from "https://esm.sh/@supabase/supabase-js@2";\nconst k = Deno.env.get("X");\n'


def test_plattformskataloger_granskas_inte_som_appkod():
    d = _projekt({
        "package.json": "{}",
        "src/main.tsx": "export {}\n",
        "supabase/functions/rakna/index.ts": EDGE,
        ".bolt/prompt.ts": "export {}\n",
        "lib/supabase/hjalp.ts": "export {}\n",      # inte i roten: granskas som vanligt
    })
    rel = sorted(os.path.relpath(p, d).replace(os.sep, "/") for p in _iter_source_files(d))
    assert rel == ["lib/supabase/hjalp.ts", "src/main.tsx"]
    assert {"supabase", ".bolt", ".lovable", "base44"} <= set(PLATTFORMSKATALOGER)
    granskade = sorted(os.path.relpath(p, d).replace(os.sep, "/") for p in codereview._iter_files(d))
    assert "supabase/functions/rakna/index.ts" not in granskade and "src/main.tsx" in granskade


def test_next_export_kraver_ingen_index_html():
    pkg = json.dumps({"scripts": {"build": "next build"}, "dependencies": {"next": "15.2.4", "react": "^19"}})
    assert ar_next(_projekt({"package.json": pkg, "app/page.tsx": "export default () => null\n"}))
    assert ar_next(_projekt({"package.json": pkg, "src/pages/index.tsx": "export default () => null\n"}))
    # Utan sidor, utan next eller med egen vite.config: inte en Next-export.
    assert not ar_next(_projekt({"package.json": pkg, "README.md": ""}))
    assert not ar_next(_projekt({"package.json": "{}", "app/page.tsx": ""}))
    assert not ar_next(_projekt({"package.json": pkg, "app/page.tsx": "", "vite.config.ts": ""}))


def test_extern_backend_kanns_igen_i_kallkoden():
    from app.plattformar import extern_backend_i_filer, extern_backend_i_katalog
    filer = [
        ("package.json", '{"dependencies":{"@supabase/supabase-js":"^2"}}'),
        ("src/integrations/supabase/client.ts", "createClient(SUPABASE_URL, KEY)"),
        ("src/ai.ts", "import { GoogleGenAI } from '@google/genai';"),
        ("server/index.ts", "import express from 'express';"),                 # servern själv räknas inte
        ("src/firebase.ts", "import { initializeApp } from 'firebase/app';"),
        ("node_modules/openai/index.js", "from 'openai'"),            # node_modules räknas inte
        ("README.md", "@base44/sdk"),                                  # bara kod och package.json
    ]
    assert extern_backend_i_filer(filer) == ["firebase", "gemini", "supabase"]
    # Klientens anrop till en egen server avgör (Replit: fetch/apiRequest/queryKey mot /api/...).
    for kod in ("fetch('/api/bokningar')", 'apiRequest("POST", "/api/bokningar", d)', "queryKey: [`/api/x`]"):
        assert extern_backend_i_filer([("src/pages/home.tsx", kod)]) == ["express"], kod
    assert extern_backend_i_filer([("src/a.ts", "fetch('https://x.se/api/a'); fetch('./api/b')")]) == []
    assert extern_backend_i_filer([("src/App.tsx", "fetch('./data/rapporter')")]) == []
    # Efter flytten ligger supabase/ kvar som underlag; den räknas inte (annars följer receptet
    # med i varje ändring, provet i drift 2026-11-23).
    assert extern_backend_i_filer([("supabase/functions/x/index.ts", "from 'https://esm.sh/@supabase/supabase-js@2'"),
                                   ("src/lib/data.ts", "fetch('./data/t')")]) == []
    d = _projekt({"src/api.ts": "import { createClient } from '@base44/sdk';\n", "dist/x.js": "@supabase/supabase-js"})
    assert extern_backend_i_katalog(d) == ["base44"]


def test_byggprompten_far_receptet_bara_nar_backend_finns():
    from app.generate import _system_prompt
    utan = _system_prompt(False)
    med = _system_prompt(False, False, ["supabase", "gemini"])
    assert "FLYTTA IN BACKEND" not in utan
    assert "FLYTTA IN BACKEND" in med and "(supabase, gemini)" in med
    assert "./data/<tabell>" in med and "formai-behorighet.json" in med and "./ai/chat" in med
    # Filer kan inte raderas i en ändring: klientfilerna med nycklar ska skrivas över (2026-11-23,
    # provet i drift lämnade src/integrations/supabase/client.ts kvar med nyckeln).
    assert "Skriv därför ÖVER" in med and "export {};" in med
    # Receptet står före serverfunktionerna, som det hänvisar till.
    bada = _system_prompt(False, True, ["supabase"])
    assert bada.index("FLYTTA IN BACKEND") < bada.index("SERVERFUNKTIONER (egen kod")


REPLIT_PKG = json.dumps({"type": "module", "dependencies": {
    "express": "^4.21.2", "pg": "^8", "@neondatabase/serverless": "^0.10.4", "passport": "^0.7.0",
    "react": "^18.3.1", "react-dom": "^18.3.1"},
    "devDependencies": {"@replit/vite-plugin-cartographer": "^0.2.7", "@types/express": "4.17.21",
                        "tsx": "^4.19.1", "vite": "^5.4.14"}})
SERVERFN = "export default async (req, plattform) => ({ ok: true });\n"


def _replit(extra: dict[str, str] | None = None) -> str:
    return _projekt({
        "package.json": REPLIT_PKG, ".replit": 'run = "npm run dev"\n',
        "client/index.html": '<div id="root"></div><script type="module" src="/src/main.tsx"></script>',
        "client/src/main.tsx": "export {}\n",
        "server/index.ts": "import express from 'express';\nconst app = express();\napp.listen(5000);\n",
        "server/routes.ts": "import type { Express } from 'express';\nimport { createServer } from 'http';\n",
        **(extra or {}),
    })


REPLIT_VITE = """import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";
import runtimeErrorOverlay from "@replit/vite-plugin-runtime-error-modal";
export default defineConfig({
  plugins: [react(), runtimeErrorOverlay()],
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "client", "src"),
      "@shared": path.resolve(import.meta.dirname, "shared"),
    },
  },
  root: path.resolve(import.meta.dirname, "client"),
  build: { outDir: path.resolve(import.meta.dirname, "dist/public"), emptyOutDir: true },
});
"""


def _las(d: str, rel: str) -> str:
    with open(os.path.join(d, rel), encoding="utf-8") as fh:
        return fh.read()


def test_replit_klienten_flyttas_till_roten():
    from app import appcheck
    d = _replit({
        "vite.config.ts": REPLIT_VITE,
        "client/index.html": ('<div id="root"></div><script type="module" src="/src/main.tsx"></script>\n'
                              '    <!-- This is a script tag for the Replit dev banner. -->\n'
                              '    <script type="text/javascript" src="https://replit.com/public/js/replit-dev-banner.js"></script>\n'),
        "client/src/pages/home.tsx": "fetch('/api/bokningar')\n",
        "tailwind.config.ts": 'export default { content: ["./client/index.html", "./client/src/**/*.{ts,tsx}"] };\n',
        "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./client/src/*"], "@shared/*": ["./shared/*"]}}}',
    })
    rep = appcheck.Report()
    assert appcheck.replit_till_rot(d, rep)
    assert not os.path.exists(os.path.join(d, "client"))
    assert os.path.isfile(os.path.join(d, "src", "pages", "home.tsx")) and os.path.isfile(os.path.join(d, "src", "main.tsx"))
    assert "replit-dev-banner" not in _las(d, "index.html") and "/src/main.tsx" in _las(d, "index.html")
    vite = _las(d, "vite.config.ts")
    assert "@replit" not in vite and "root:" not in vite and '"client"' not in vite and "client/src" not in vite
    assert '"@": path.resolve(__dirname, "src")' in vite and '"@shared": path.resolve(__dirname, "shared")' in vite
    assert "./client/" not in _las(d, "tailwind.config.ts") and '"./src/*"' in _las(d, "tsconfig.json")
    assert "@replit/vite-plugin-cartographer" not in _las(d, "package.json") and '"express"' in _las(d, "package.json")
    assert appcheck.fran_replit(d) and not appcheck.ar_replit(d)
    assert not appcheck.replit_till_rot(d, appcheck.Report())     # en gång räcker
    # Utan .replit skrivs markören, så att server/ fortsatt räknas som den gamla servern.
    d2 = _projekt({"package.json": REPLIT_PKG, "client/index.html": "", "server/index.ts": "import express from 'express';"})
    assert appcheck.replit_till_rot(d2, appcheck.Report()) and appcheck.fran_replit(d2)


def test_replit_export_klarar_forkontrollen_och_servern_granskas_inte():
    import asyncio
    from app import appcheck
    d = _replit({"server/boka.js": SERVERFN})
    assert appcheck.ar_replit(d)
    rep = asyncio.run(appcheck.preflight(d, open_lane=True, serverfunktioner=True))
    assert rep.errors == [], rep.errors
    assert any("Replit-export: klienten flyttades" in n for n in rep.notes)
    rel = sorted(os.path.relpath(p, d).replace(os.sep, "/") for p in _iter_source_files(d))
    assert rel == ["server/boka.js", "src/main.tsx", "vite.config.ts"]     # en äkta serverfunktion granskas
    granskade = sorted(os.path.relpath(p, d).replace(os.sep, "/") for p in codereview._iter_files(d))
    assert "server/index.ts" not in granskade and "src/main.tsx" in granskade
    # En trasig serverfunktion i samma app stoppas fortfarande.
    rep = asyncio.run(appcheck.preflight(_replit({"server/hamta.js": "export default async () => fetch('https://x.se');\n"}),
                                         open_lane=True, serverfunktioner=True))
    assert any("server/hamta.js anropar fetch()" in f for f in rep.errors), rep.errors


def test_replit_server_efter_flytt_och_overskrivna_filer():
    """Provet i drift 2026-11-23: AI:n flyttade klienten till roten (index.html där) och skrev
    över server/*.ts med `export {};`. Den gamla servern ska fortfarande inte läsas som
    serverfunktioner, och en överskriven fil räknas som borttagen."""
    import asyncio
    from app import appcheck
    d = _replit({"index.html": '<script type="module" src="/src/main.tsx"></script>', "src/main.tsx": "export {}\n",
                 "server/index.ts": "export {};\n", "server/routes.ts": "export {};\n", "server/db.ts": "",
                 "server/boka.js": SERVERFN})
    assert not appcheck.ar_replit(d) and appcheck.fran_replit(d)
    rep = asyncio.run(appcheck.preflight(d, open_lane=True, serverfunktioner=True))
    assert rep.errors == [], rep.errors
    assert appcheck.tom_modul("export {};\n") and appcheck.tom_modul("") and not appcheck.tom_modul("export const a = 1;")
    # Utan .replit: en överskriven server/x.ts är borttagen, en riktig .ts-fil fortfarande ett fel.
    vanlig = _projekt({"package.json": "{}", "index.html": "", "server/gammal.ts": "export {};", "server/ny.ts": "const a = 1;"})
    rep = appcheck.Report()
    appcheck.kontrollera_server(vanlig, rep)
    assert [f for f in rep.errors if "server/gammal.ts" in f] == [] and any("server/ny.ts" in f for f in rep.errors)


def test_serverpaket_stoppas_fortfarande_utanfor_replit():
    import asyncio
    from app import appcheck
    assert appcheck.replit_serverpaket("@types/express") and appcheck.replit_serverpaket("@replit/vite-plugin-x")
    assert not appcheck.replit_serverpaket("react") and not appcheck.replit_serverpaket("drizzle-orm")
    # Samma paket i en vanlig app (index.html i roten) är fortfarande en serverapp.
    d = _projekt({"package.json": REPLIT_PKG, "index.html": '<script type="module" src="/src/main.tsx"></script>',
                  "src/main.tsx": "export {}\n", "server/index.ts": "import express from 'express';\n"})
    assert not appcheck.ar_replit(d)
    rep = asyncio.run(appcheck.preflight(d, open_lane=True))
    assert any("backend/serverapp" in f for f in rep.errors) and any("Serverkod hittad" in f for f in rep.errors)
    # client/index.html utan server/ eller .replit är ingen Replit-export.
    assert not appcheck.ar_replit(_projekt({"package.json": "{}", "client/index.html": ""}))


def test_receptet_tacker_replit_och_base44():
    from app.plattformar import extern_backend_i_katalog, flytta_in_recept
    s = flytta_in_recept(["base44", "express"])
    assert "(base44, express)" in s
    assert "src/api/base44Client.js" in s and "entities/*.json" in s and "InvokeLLM" in s and "./paminnelser" in s
    assert "server/routes.ts" in s and "shared/schema.ts" in s and "aldrig '/api'" in s and "@replit/*" in s
    assert extern_backend_i_katalog(_replit({"client/src/home.tsx": "fetch('/api/bokningar')"})) == ["express"]
    # Efter flytten anropar klienten ./data; den gamla servern kvar i server/ räknas inte.
    assert extern_backend_i_katalog(_replit({"client/src/home.tsx": "fetch('./data/bokningar')"})) == []


def test_rok_testets_backendrader_blir_backend_utanfor():
    logg = ("STAGE=smoke-test\nSMOKE-A11Y: none\nSMOKE-BACKEND: supabase|3\n"
            "SMOKE-BACKEND: gemini|1\nSMOKE-BACKEND: supabase|2\nSTAGE=ok\n")
    assert _parse_smoke_backend(logg) == [{"backend": "gemini", "anrop": 1}, {"backend": "supabase", "anrop": 5}]
    assert _parse_smoke_backend("STAGE=ok\n") == []


def test_receptet_tar_replits_inloggning():
    """Replit-appar loggar in med passport eller Replit Auth (2026-11-23, riktiga exporter):
    hooken ska läsa ./me, inloggningssidan bort och users/lösenord inte in i datamodellen."""
    from app.plattformar import flytta_in_recept
    r = flytta_in_recept(["express"])
    for ord_ in ("passport-local", "replitAuth", "/api/auth/user", "/api/register", "useAuth",
                 "GET ./me", "ProtectedRoute", "users och sessions", "queryClient.ts", "['./data/x']", "lösenord"):
        assert ord_ in r, ord_


def test_replit_tester_och_headless_webblasare_stoppar_inte():
    """Riktiga Replit-exporten application-tailor (2026-11-24): test/ med supertest mot servern och
    playwright-core (PDF på servern) stoppade förkontrollen fast inget av det byggs in i klienten."""
    import asyncio
    from app import appcheck
    pkg = json.loads(REPLIT_PKG)
    pkg["dependencies"]["playwright-core"] = "^1.48.0"
    d = _replit({
        "package.json": json.dumps(pkg),
        "test/helpers.ts": "import express from 'express';\nimport { routes } from '../server/routes';\n",
        "test/config.test.ts": "import { config } from '../server/config';\n",
        "client/src/App.spec.tsx": "import { x } from '../../server/x';\n",
    })
    rep = asyncio.run(appcheck.preflight(d, open_lane=True, serverfunktioner=True))
    assert rep.errors == [], rep.errors
    assert appcheck.ar_testfil("test/helpers.ts") and appcheck.ar_testfil("src/__tests__/a.tsx")
    assert appcheck.ar_testfil("client/src/App.test.tsx") and not appcheck.ar_testfil("src/pages/testing.tsx")
    # Utanför Replit är headless-webbläsaren fortfarande ett native-paket, och serverkod i
    # appens egna filer stoppas som förut.
    assert any("playwright-core" in f for f in appcheck._blocked_dep_errors({"playwright-core": "1"}))
    rep = asyncio.run(appcheck.preflight(_replit({"client/src/api.ts": "import { x } from '../../server/routes';\n"}),
                                         open_lane=True, serverfunktioner=True))
    assert any("importerar fran server/" in f for f in rep.errors), rep.errors


def test_replit_tailwind4_via_vite_foljer_med():
    """application-tailor (2026-11-24): vite.config använde @tailwindcss/vite och postcss.config.js
    hade kvar `tailwindcss: {}`. Utan pluginen stoppade Tailwind 4 vite-bygget som PostCSS-plugin."""
    from app import appcheck
    vite = REPLIT_VITE.replace('import path from "path";',
                               'import path from "path";\nimport tailwindcss from "@tailwindcss/vite";')
    d = _replit({"vite.config.ts": vite,
                 "postcss.config.js": "export default {\n  plugins: {\n    tailwindcss: {},\n    autoprefixer: {},\n  },\n}\n"})
    assert appcheck.replit_till_rot(d, appcheck.Report())
    v = _las(d, "vite.config.ts")
    assert 'import tailwindcss from "@tailwindcss/vite"' in v and "plugins: [react(), tailwindcss()]" in v
    pc = _las(d, "postcss.config.js")
    assert "tailwindcss" not in pc and "autoprefixer: {}" in pc
    # Utan vite-pluginen rörs postcss-konfigurationen inte (Tailwind 3).
    d2 = _replit({"vite.config.ts": REPLIT_VITE,
                  "postcss.config.js": "export default { plugins: { tailwindcss: {}, autoprefixer: {} } }\n"})
    assert appcheck.replit_till_rot(d2, appcheck.Report())
    assert "plugins: [react()]," in _las(d2, "vite.config.ts") and "tailwindcss: {}" in _las(d2, "postcss.config.js")
