"""Förkontrollens lagningar från modellprovet 2026-12-11 (testservern): fel som modellerna gör ofta och som
går att rätta utan modellen. Offline och synkrona, som test_appcheck.py."""
import json
import os
import tempfile

from app.appcheck import Report, _autofix, bygg_projektskal


def _projekt(files: dict[str, str], pkg: dict | None = None, pkg_text: str | None = None) -> str:
    d = tempfile.mkdtemp(prefix="appcheck-mp-")
    if pkg is not None:
        pkg_text = json.dumps(pkg)
    if pkg_text is not None:
        with open(os.path.join(d, "package.json"), "w", encoding="utf-8") as fh:
            fh.write(pkg_text)
    for rel, body in files.items():
        full = os.path.join(d, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(body)
    return d


def _las(d: str, rel: str) -> str:
    with open(os.path.join(d, rel.replace("/", os.sep)), encoding="utf-8") as fh:
        return fh.read()


REACT_PKG = {"name": "x", "type": "module", "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
             "devDependencies": {"vite": "^5.4.0", "@vitejs/plugin-react": "^4.3.1"}}
APP = "import React, { useState } from 'react';\nexport default function App() {\n  return (<div>Hej</div>);\n}\n"
INDEX_APP = '<!DOCTYPE html><html><body><div id="root"></div><script type="module" src="/src/App.jsx"></script></body></html>'


# ---- index.html startar komponenten direkt (10 av 45 fel) ------------------------------

def test_index_som_startar_app_pekas_om_till_main():
    d = _projekt({"index.html": INDEX_APP, "src/App.jsx": APP}, REACT_PKG)
    rep = Report()
    _autofix(d, json.load(open(os.path.join(d, "package.json"))), rep)
    html = _las(d, "index.html")
    assert 'src="/src/main.jsx"' in html and "App.jsx" not in html
    main = _las(d, "src/main.jsx")
    assert "createRoot(document.getElementById('root'))" in main and "import App from './App'" in main
    assert any("startade komponenten" in n for n in rep.notes)


def test_befintlig_main_som_renderar_ateranvands():
    main = "import { createRoot } from 'react-dom/client';\nimport App from './App';\ncreateRoot(document.getElementById('root')).render(<App/>);\n"
    d = _projekt({"index.html": INDEX_APP, "src/App.jsx": APP, "src/main.jsx": main}, REACT_PKG)
    _autofix(d, dict(REACT_PKG), Report())
    assert 'src="/src/main.jsx"' in _las(d, "index.html")
    assert _las(d, "src/main.jsx").endswith(main)  # bara React-importen (steg 1d) läggs till


def test_entry_som_sjalv_renderar_rors_inte():
    app = APP + "\nimport { createRoot } from 'react-dom/client';\ncreateRoot(document.getElementById('root')).render(<App/>);\n"
    d = _projekt({"index.html": INDEX_APP, "src/App.jsx": app}, REACT_PKG)
    _autofix(d, dict(REACT_PKG), Report())
    assert 'src="/src/App.jsx"' in _las(d, "index.html")
    assert not os.path.exists(os.path.join(d, "src", "main.jsx"))


def test_befintlig_main_utan_render_ger_ingen_gissning():
    d = _projekt({"index.html": INDEX_APP, "src/App.jsx": APP, "src/main.jsx": "console.log(1)\n"}, REACT_PKG)
    _autofix(d, dict(REACT_PKG), Report())
    assert 'src="/src/App.jsx"' in _las(d, "index.html")


def test_vanlig_main_entry_paverkas_inte():
    html = INDEX_APP.replace("App.jsx", "main.jsx")
    main = "import { createRoot } from 'react-dom/client';\nimport App from './App';\ncreateRoot(document.getElementById('root')).render(<App/>);\n"
    d = _projekt({"index.html": html, "src/App.jsx": APP, "src/main.jsx": main}, REACT_PKG)
    rep = Report()
    _autofix(d, dict(REACT_PKG), rep)
    assert _las(d, "index.html") == html
    assert not any("startade komponenten" in n for n in rep.notes)


# ---- package.json saknas eller är trasig (5 av 45) -------------------------------------

def test_saknad_package_json_ger_standardskal():
    d = _projekt({"src/App.jsx": APP, "src/App.css": "body{}"})
    rep = Report()
    pkg = bygg_projektskal(d, rep)
    assert pkg and pkg["dependencies"]["react"] and pkg["devDependencies"]["@vitejs/plugin-react"]
    assert json.load(open(os.path.join(d, "package.json")))["scripts"]["build"] == "vite build"
    _autofix(d, pkg, rep)  # sedan skapas main.jsx och index.html som vanligt
    assert os.path.isfile(os.path.join(d, "src", "main.jsx"))
    assert 'src="/src/main.jsx"' in _las(d, "index.html")


def test_trasig_package_json_raddar_beroenden():
    text = '{"name": "x", "dependencies": {"react": "^18.3.1", "recharts": "^2.12.0",}, }'
    d = _projekt({"src/App.jsx": APP}, pkg_text=text)
    rep = Report()
    pkg = bygg_projektskal(d, rep)
    assert pkg["dependencies"]["recharts"] == "^2.12.0"
    assert any("gick inte att läsa" in n for n in rep.notes)


def test_statisk_app_utan_react_far_inget_skal():
    d = _projekt({"index.html": "<h1>Hej</h1>", "script.js": "console.log(1)"})
    assert bygg_projektskal(d, Report()) is None
    assert not os.path.exists(os.path.join(d, "package.json"))


# ---- påhittade paketnamn (2 av 45) -----------------------------------------------------

def test_vite_plugin_react_byts_mot_riktiga_paketet():
    pkg = {"name": "x", "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
           "devDependencies": {"vite": "^5.4.0", "vite-plugin-react": "^4.3.1"}}
    cfg = "import { defineConfig } from 'vite';\nimport react from 'vite-plugin-react';\nexport default defineConfig({plugins:[react()]});\n"
    d = _projekt({"vite.config.js": cfg, "index.html": INDEX_APP.replace("App.jsx", "main.jsx"),
                  "src/main.jsx": "import { createRoot } from 'react-dom/client';\ncreateRoot(document.getElementById('root')).render(<div/>);\n"}, pkg)
    rep = Report()
    _autofix(d, pkg, rep)
    ny = json.load(open(os.path.join(d, "package.json")))
    assert "vite-plugin-react" not in ny["devDependencies"]
    assert ny["devDependencies"]["@vitejs/plugin-react"] == "^4.3.1"
    assert "from '@vitejs/plugin-react'" in _las(d, "vite.config.js")


# ---- Chart.js-controllers (1 av 45) ---------------------------------------------------

def test_chartjs_import_byts_till_auto():
    kort = ("import { Chart, BarElement, CategoryScale } from 'chart.js';\n"
            "Chart.register(BarElement, CategoryScale);\nexport default function K(){return <canvas/>;}\n")
    pkg = dict(REACT_PKG, dependencies={**REACT_PKG["dependencies"], "chart.js": "^4.4.0"})
    d = _projekt({"src/K.jsx": kort}, pkg)
    rep = Report()
    _autofix(d, pkg, rep)
    k = _las(d, "src/K.jsx")
    assert "from 'chart.js/auto'" in k and "Chart.register(BarElement" in k
    assert any("chart.js/auto" in n for n in rep.notes)


def test_react_chartjs2_far_sidoeffektimport():
    kort = "import { Bar } from 'react-chartjs-2';\nexport default function K(){return <Bar data={{}}/>;}\n"
    pkg = dict(REACT_PKG, dependencies={**REACT_PKG["dependencies"], "chart.js": "^4.4.0", "react-chartjs-2": "^5.2.0"})
    d = _projekt({"src/K.jsx": kort}, pkg)
    _autofix(d, pkg, Report())
    assert _las(d, "src/K.jsx").startswith("import 'chart.js/auto';\n")


def test_utan_chartjs_rors_inget():
    d = _projekt({"src/K.jsx": "import x from 'chart.jsx-lib';\n"}, dict(REACT_PKG))
    _autofix(d, dict(REACT_PKG), Report())
    assert _las(d, "src/K.jsx") == "import x from 'chart.jsx-lib';\n"


# ---- Tailwind via CDN (12 av Gemma 4 26B:s 13 fel) -------------------------------------

def test_tailwind_cdn_byggs_in():
    html = ('<html><head><script src="https://cdn.tailwindcss.com"></script>\n'
            '<script>tailwind.config = { theme: { extend: {} } }</script>\n</head>'
            '<body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>')
    main = "import { createRoot } from 'react-dom/client';\nimport App from './App';\ncreateRoot(document.getElementById('root')).render(<App/>);\n"
    d = _projekt({"index.html": html, "src/main.jsx": main, "src/App.jsx": APP}, dict(REACT_PKG))
    rep = Report()
    _autofix(d, dict(REACT_PKG), rep)
    ny = _las(d, "index.html")
    assert "cdn.tailwindcss.com" not in ny and "tailwind.config" not in ny and "/src/main.jsx" in ny
    assert _las(d, "src/tailwind.css") == '@import "tailwindcss";\n'
    assert "import './tailwind.css';" in _las(d, "src/main.jsx")
    assert any("egen tailwind.config" in n for n in rep.notes)


def test_tailwind_cdn_med_app_som_entry_far_bade_main_och_css():
    html = INDEX_APP.replace("<body>", '<head><script src="https://cdn.tailwindcss.com"></script></head><body>')
    d = _projekt({"index.html": html, "src/App.jsx": APP}, dict(REACT_PKG))
    _autofix(d, dict(REACT_PKG), Report())
    assert "cdn.tailwindcss.com" not in _las(d, "index.html")
    assert "import './tailwind.css';" in _las(d, "src/main.jsx")


def test_andra_externa_skript_rors_inte():
    html = INDEX_APP.replace("<body>", '<head><script src="https://cdn.example.com/x.js"></script></head><body>')
    d = _projekt({"index.html": html, "src/App.jsx": APP}, dict(REACT_PKG))
    _autofix(d, dict(REACT_PKG), Report())
    assert "cdn.example.com" in _las(d, "index.html")


# ---- skydd mot påhittade paketnamn ("slopsquatting", 2026-12-11) ----------------------
# Gemma 4 31B skrev 'tailwind-css@^3.4.13' (404 i npm). Namnet kan registreras av vem som helst;
# förut släpptes ett existerande paket utanför allowlistan igenom med bara en varning.
import asyncio  # noqa: E402

from app import appcheck, npmregistry  # noqa: E402


def test_tailwind_css_byts_mot_tailwindcss():
    pkg = {"name": "x", "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
           "devDependencies": {"vite": "^5.4.0", "@vitejs/plugin-react": "^4.3.1", "tailwind-css": "^3.4.13"}}
    d = _projekt({"index.html": INDEX_APP.replace("App.jsx", "main.jsx"), "src/App.jsx": APP,
                  "src/main.jsx": "import App from './App';\n"}, pkg)
    rep = Report()
    _autofix(d, pkg, rep)
    ny = json.load(open(os.path.join(d, "package.json")))
    assert "tailwind-css" not in ny["devDependencies"]
    assert ny["devDependencies"]["tailwindcss"] == "^3.4.13"
    assert any("tailwind-css" in n for n in rep.notes)


def test_liknande_namn_mappas_bara_nar_det_ar_entydigt():
    assert appcheck._alias_for("tailwind-css") == "tailwindcss"
    assert appcheck._alias_for("react_dom") == "react-dom"
    assert appcheck._alias_for("Chart-js") == "chart.js"
    assert appcheck._alias_for("vite-plugin-react") == "@vitejs/plugin-react"   # PAKET_ALIAS
    # tillåtna och andra riktiga paket rörs inte (colors är ett eget paket, inte color)
    for namn in ("tailwindcss", "react", "lodash", "colors", "@radix-ui/react-dialog"):
        assert appcheck._alias_for(namn) is None, namn


def test_lik_nycklarna_krockar_inte():
    assert len(appcheck._LIKNANDE) == len(appcheck.ALLOWLIST)


def test_liknar_foreslar_narmaste_kanda_paket():
    assert appcheck._liknar("tailwindcs") == "tailwindcss"
    assert appcheck._liknar("rechart") == "recharts"
    assert appcheck._liknar("lodash") is None
    assert appcheck._liknar("d4") is None   # för kort för att gissa


def _validera(deps: dict, finns, dagar, monkeypatch) -> Report:
    async def fejk_finns(spec, cwd=None, timeout=25):
        return finns
    async def fejk_dagar(name, timeout=25):
        return dagar
    monkeypatch.setattr(appcheck, "_npm_view_exists", fejk_finns)
    monkeypatch.setattr(appcheck, "_dagar_sedan_registrerat", fejk_dagar)
    pkg = {"name": "x", "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1", **deps}}
    d = _projekt({"index.html": INDEX_APP.replace("App.jsx", "main.jsx"), "src/App.jsx": APP}, pkg)
    rep = Report()
    asyncio.run(appcheck._validate(d, pkg, rep))
    return rep


def test_nyregistrerat_paket_utanfor_allowlistan_stoppas(monkeypatch):
    rep = _validera({"rechartz": "^1.0.0"}, True, 12, monkeypatch)
    fel = [e for e in rep.errors if "rechartz" in e]
    assert fel and "12 dagar" in fel[0] and "'recharts'" in fel[0]


def test_gammalt_paket_utanfor_allowlistan_ar_varning_som_forut(monkeypatch):
    rep = _validera({"lodash": "^4.17.21"}, True, 4000, monkeypatch)
    assert not [e for e in rep.errors if "lodash" in e]
    assert any("lodash" in w for w in rep.warnings)


def test_okand_alder_slapps_som_forut(monkeypatch):
    rep = _validera({"lodash": "^4.17.21"}, True, None, monkeypatch)
    assert not [e for e in rep.errors if "lodash" in e]


def test_paket_som_inte_finns_far_forslag(monkeypatch):
    rep = _validera({"rechart": "^2.0.0"}, False, None, monkeypatch)
    assert any("finns inte" in e and "Menade du 'recharts'" in e for e in rep.errors)


def test_skapad_lases_ur_registret():
    import httpx
    riktig = httpx.AsyncClient

    def handler(req):
        if req.url.raw_path.endswith(b"/saknas"):
            return httpx.Response(404, json={})
        return httpx.Response(200, json={"time": {"created": "2026-12-01T10:00:00.000Z"}, "versions": {"1.0.0": {}}})

    def fejk(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return riktig(*a, **kw)
    npmregistry.httpx.AsyncClient = fejk
    try:
        assert asyncio.run(npmregistry.skapad("nytt-paket")) == "2026-12-01T10:00:00.000Z"
        assert asyncio.run(npmregistry.skapad("saknas")) is None
        assert asyncio.run(npmregistry.skapad("../etc/passwd")) is None
    finally:
        npmregistry.httpx.AsyncClient = riktig


# ---- vägar förbi kontrollen (variantskanningen 2026-12-11) ----------------------------

def _validera_projekt(pkg: dict, filer: dict, svar: dict, monkeypatch) -> tuple[Report, list]:
    """Som _validera men med egna filer; svar = {paketnamn: (finns, dagar)}; returnerar frågade spec."""
    fragade = []

    async def fejk_finns(spec, cwd=None, timeout=25):
        fragade.append(spec)
        return svar.get(npmregistry.split_spec(spec)[0], (True, 4000))[0]

    async def fejk_dagar(name, timeout=25):
        return svar.get(name, (True, 4000))[1]
    monkeypatch.setattr(appcheck, "_npm_view_exists", fejk_finns)
    monkeypatch.setattr(appcheck, "_dagar_sedan_registrerat", fejk_dagar)
    d = _projekt({"index.html": INDEX_APP.replace("App.jsx", "main.jsx"), "src/App.jsx": APP, **filer}, pkg)
    rep = Report()
    asyncio.run(appcheck._validate(d, pkg, rep))
    return rep, fragade


def test_npm_alias_under_tillatet_namn_kontrolleras(monkeypatch):
    pkg = {"name": "x", "dependencies": {"react": "npm:ondsint@^1.0.0", "react-dom": "^18.3.1"}}
    rep, fragade = _validera_projekt(pkg, {}, {"ondsint": (True, 5)}, monkeypatch)
    assert "ondsint@^1.0.0" in fragade
    assert any("alias för ondsint" in e and "5 dagar" in e for e in rep.errors)


def test_npm_alias_till_tillatet_paket_slapps(monkeypatch):
    pkg = {"name": "x", "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1", "react18": "npm:react@^18.3.1"}}
    rep, fragade = _validera_projekt(pkg, {}, {}, monkeypatch)
    assert not fragade and not rep.errors


def test_optional_peer_och_overrides_kontrolleras(monkeypatch):
    pkg = {"name": "x", "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
           "optionalDependencies": {"opt-ny": "1.0.0"}, "peerDependencies": {"peer-ny": "1.0.0"},
           "overrides": {"react": {"djup-ny": "1.0.0"}}}
    svar = {n: (True, 3) for n in ("opt-ny", "peer-ny", "djup-ny")}
    rep, _ = _validera_projekt(pkg, {}, svar, monkeypatch)
    for n in svar:
        assert any(f"'{n}'" in e for e in rep.errors), n


def test_workspace_paket_kontrolleras_men_inte_losa_package_json(monkeypatch):
    inre = json.dumps({"name": "inre", "dependencies": {"inre-ny": "1.0.0"}})
    svar = {"inre-ny": (True, 3)}
    # utan workspaces/file: installerar npm inte mappen – rörs inte (t.ex. Replit-imports server/)
    rep, fragade = _validera_projekt({"name": "x", "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"}},
                                     {"server/package.json": inre}, svar, monkeypatch)
    assert not fragade and not rep.errors
    # med workspaces kontrolleras den
    rep, _ = _validera_projekt({"name": "x", "workspaces": ["paket/*"],
                                "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"}},
                               {"paket/a/package.json": inre}, svar, monkeypatch)
    assert any("'inre-ny'" in e for e in rep.errors)
    # och via file:
    rep, _ = _validera_projekt({"name": "x", "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1",
                                                             "lokal": "file:./lokal"}},
                               {"lokal/package.json": inre}, svar, monkeypatch)
    assert any("'inre-ny'" in e for e in rep.errors)


def test_blockerat_paket_bakom_alias_stoppas(monkeypatch):
    pkg = {"name": "x", "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1", "ui": "npm:express@^4"}}
    rep, _ = _validera_projekt(pkg, {}, {}, monkeypatch)
    assert any("express" in e for e in rep.errors)

# ---- Andra omgången: XML-omslaget <![CDATA[ ]]> runt en fil (6 av 41) -----------------------

MAIN = "import { createRoot } from 'react-dom/client';\nimport App from './App';\ncreateRoot(document.getElementById('root')).render(<App/>);\n"
INDEX_MAIN = INDEX_APP.replace("App.jsx", "main.jsx")


def test_cdata_runt_index_html_tas_bort():
    d = _projekt({"index.html": "<![CDATA[" + INDEX_MAIN + "\n]]>", "src/App.jsx": APP, "src/main.jsx": MAIN},
                 REACT_PKG)
    rep = Report()
    _autofix(d, dict(REACT_PKG), rep)
    html = _las(d, "index.html")
    assert html.startswith("<!DOCTYPE html>") and "CDATA" not in html and "]]>" not in html
    assert any("CDATA" in n for n in rep.notes)


def test_cdata_runt_index_utan_main_ger_main_jsx():
    # Qwen3-Coder-Next: CDATA-omslag + ingen main.jsx -> omslaget bort, sedan skapas entryn (1f).
    d = _projekt({"index.html": "<![CDATA[" + INDEX_MAIN + "]]>", "src/App.jsx": APP}, REACT_PKG)
    _autofix(d, dict(REACT_PKG), Report())
    assert "CDATA" not in _las(d, "index.html")
    assert "createRoot" in _las(d, "src/main.jsx")


def test_cdata_mitt_i_fil_rors_inte():
    svg = "<svg><style><![CDATA[ .a{fill:red} ]]></style></svg>\n"
    kod = "const s = '<![CDATA[x]]>';\nexport default s;\n"
    d = _projekt({"index.html": INDEX_MAIN, "src/App.jsx": APP, "src/main.jsx": MAIN, "public/i.svg": svg,
                  "src/s.js": kod}, REACT_PKG)
    _autofix(d, dict(REACT_PKG), Report())
    assert _las(d, "public/i.svg") == svg and _las(d, "src/s.js") == kod


# ---- Andra omgången: import och export stämmer inte fast namnet finns (2 av 41) -------------

def test_default_import_av_odeklarerad_default_far_export_default():
    # glm47: main.jsx gör 'import App from ./App.jsx', App.jsx har 'function App' men ingen export.
    app = "import { useState } from 'react';\nfunction Rubrik() { return <h1>x</h1>; }\nfunction App() {\n  return <Rubrik/>;\n}\n"
    d = _projekt({"index.html": INDEX_MAIN, "src/App.jsx": app, "src/main.jsx": MAIN}, REACT_PKG)
    rep = Report()
    _autofix(d, dict(REACT_PKG), rep)
    assert _las(d, "src/App.jsx").rstrip().endswith("export default App;")
    assert any("export default App" in n for n in rep.notes)


def test_namngiven_import_av_odeklarerad_konstant_exporteras():
    # nanbeige: import { FRAGOR } from './Enketa' där Enketa har 'const FRAGOR' + default-komponent.
    enketa = "const FRAGOR = [{ id: 'f1' }];\nexport default function Enketa() {\n  return <ul>{FRAGOR.length}</ul>;\n}\n"
    samm = "import { FRAGOR } from './Enketa'\nexport default function Samm() { return <p>{FRAGOR.length}</p>; }\n"
    app = "import Enketa from './components/Enketa';\nimport Samm from './components/Samm';\nexport default function App(){return <div><Enketa/><Samm/></div>;}\n"
    d = _projekt({"index.html": INDEX_MAIN, "src/main.jsx": MAIN, "src/App.jsx": app,
                  "src/components/Enketa.jsx": enketa, "src/components/Samm.jsx": samm}, REACT_PKG)
    _autofix(d, dict(REACT_PKG), Report())
    ny = _las(d, "src/components/Enketa.jsx")
    assert ny.rstrip().endswith("export { FRAGOR };") and ny.count("export default") == 1


def test_namngiven_import_av_default_funktion_far_namnexport():
    form = "export default function AnmalanForm() { return <form/>; }\n"
    app = "import { AnmalanForm } from './AnmalanForm.jsx';\nexport default function App(){return <AnmalanForm/>;}\n"
    d = _projekt({"index.html": INDEX_MAIN, "src/main.jsx": MAIN, "src/App.jsx": app, "src/AnmalanForm.jsx": form},
                 REACT_PKG)
    _autofix(d, dict(REACT_PKG), Report())
    assert _las(d, "src/AnmalanForm.jsx").rstrip().endswith("export { AnmalanForm };")


def test_namn_som_inte_finns_i_malfilen_gissas_inte():
    lista = "export default function Lista() { return <ul/>; }\n"
    app = ("import { anmalanLista } from './Lista';\nimport Annan from './Annan';\n"
           "export default function App(){return <div/>;}\n")
    annan = "export function Ngt() { return null; }\n"
    d = _projekt({"index.html": INDEX_MAIN, "src/main.jsx": MAIN, "src/App.jsx": app, "src/Lista.jsx": lista,
                  "src/Annan.jsx": annan}, REACT_PKG)
    rep = Report()
    _autofix(d, dict(REACT_PKG), rep)
    assert _las(d, "src/Lista.jsx").endswith(lista)  # bara React-importen (steg 1d) läggs till
    assert _las(d, "src/Annan.jsx") == annan
    assert not any("lade till export" in n for n in rep.notes)


def test_redan_exporterat_och_export_stjarna_rors_inte():
    a = "export const X = 1;\nexport default function A(){return null;}\n"
    b = "export * from './a';\nconst Y = 2;\n"
    app = "import { X } from './a';\nimport { Y } from './b';\nimport A from './a';\nexport default function App(){return <A/>;}\n"
    d = _projekt({"index.html": INDEX_MAIN, "src/main.jsx": MAIN, "src/App.jsx": app, "src/a.jsx": a, "src/b.js": b},
                 REACT_PKG)
    _autofix(d, dict(REACT_PKG), Report())
    assert _las(d, "src/a.jsx") == a and _las(d, "src/b.js") == b


# ---- Andra omgången: JSX i en .js-fil (1 av 41) ---------------------------------------------



def test_ren_js_och_config_rors_inte():
    ren = "export const storre = (a, b) => a < b ? b : a;\nexport const lista = '<li>';\n"
    cfg = "import { defineConfig } from 'vite';\nexport default defineConfig({});\n"
    d = _projekt({"index.html": INDEX_MAIN, "src/main.jsx": MAIN, "src/App.jsx": APP, "src/util.js": ren,
                  "vite.config.js": cfg}, REACT_PKG)
    _autofix(d, dict(REACT_PKG), Report())
    assert _las(d, "src/util.js") == ren and _las(d, "vite.config.js") == cfg
