"""Kodkollen (kodkoll.py): lokala, deterministiska kontroller av genererade React-appar.

Det som måste hålla:
  * Varje regel hittar sitt felmönster (fallen kommer ur domarnas bedömningar av den lokala modellens appar).
  * Hög precision: det korrekta mönstret bredvid flaggas inte (JSX-text, ett datum som tolkas som UTC,
    FormData till ./ai/transcribe, rå body till ./files, en effekt som körs om när villkoret ändras).
  * Fynden har formen {regel, fil, rad, utdrag, rad_text} och blir en kort granskningstext.
"""
import json

from app import kodkoll

PKG = json.dumps({"dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1", "qrcode": "^1.5.4"},
                  "devDependencies": {"vite": "^5.4.0", "@vitejs/plugin-react": "^4.3.1"}})


def _app(app_jsx: str, **ovriga) -> list[dict]:
    filer = [{"path": "package.json", "content": PKG},
             {"path": "src/main.jsx", "content":
              "import React from 'react';\nimport ReactDOM from 'react-dom/client';\nimport App from './App';\n"
              "import './index.css';\nReactDOM.createRoot(document.getElementById('root')).render(<App />);\n"},
             {"path": "src/index.css", "content": "body{}"},
             {"path": "src/App.jsx", "content": app_jsx}]
    filer += [{"path": p, "content": c} for p, c in ovriga.items()]
    return filer


def _regler(filer, **kw) -> list[str]:
    return [f["regel"] for f in kodkoll.granska(filer, **kw)]


# --- datum ----------------------------------------------------------------------------------------

def test_dagens_datum_via_toisostring_flaggas_med_rad():
    kod = ("import { useState } from 'react';\nexport default function App() {\n"
           "  const [d] = useState(new Date().toISOString().slice(0, 10));\n  return <p>{d}</p>;\n}\n")
    fynd = kodkoll.granska(_app(kod))
    assert [f["regel"] for f in fynd] == ["datum-iso"]
    f = fynd[0]
    assert set(f) == {"regel", "fil", "rad", "utdrag", "rad_text"}
    assert (f["fil"], f["rad"]) == ("src/App.jsx", 3)
    assert "toISOString" in f["utdrag"] and "useState" in f["rad_text"]


def test_split_T_och_lokalt_framraknat_datum_flaggas():
    kod = ("export function vecka(m) {\n  const d = new Date(m);\n  d.setHours(0, 0, 0, 0);\n"
           "  return d.toISOString().split('T')[0];\n}\nexport default function App() { return null; }\n")
    assert _regler(_app(kod)) == ["datum-iso"]


def test_datum_som_tolkas_som_utc_och_tidsstampel_flaggas_inte():
    kod = ("export default function App({ s }) {\n"
           "  const a = new Date('2026-12-11').toISOString().slice(0, 10);\n"
           "  const b = new Date().toISOString();\n"
           "  const c = new Date(x - x.getTimezoneOffset() * 60000).toISOString().slice(0, 10);\n"
           "  return <p>{a}{b}{c}</p>;\n}\n")
    assert _regler(_app(kod)) == []


# --- ref på villkorligt renderat element ------------------------------------------------------------

REF_BUGG = """import { useState, useEffect, useRef } from 'react';
export default function App() {
  const [visa, setVisa] = useState(false);
  const [text, setText] = useState('');
  const ref = useRef(null);
  useEffect(() => {
    const ctx = ref.current.getContext('2d');
    ctx.fillRect(0, 0, 10, 10);
  }, [text]);
  return (
    <div>
      {visa && (
        <canvas ref={ref} />
      )}
    </div>
  );
}
"""


def test_canvas_som_renderas_villkorligt_och_ritas_i_effekt_flaggas():
    fynd = kodkoll.granska(_app(REF_BUGG))
    assert [f["regel"] for f in fynd] == ["ref-villkorlig"]
    assert fynd[0]["rad"] == 13 and "visa" in fynd[0]["utdrag"]


def test_ref_via_usecallback_i_ternary_flaggas():
    kod = """import { useState, useEffect, useRef, useCallback } from 'react';
export default function App() {
  const [klar, setKlar] = useState(false);
  const ref = useRef(null);
  const rita = useCallback(() => { ref.current.width = 10; setKlar(true); }, []);
  useEffect(() => { rita(); }, [rita]);
  return <div>{klar ? (<canvas ref={ref} />) : (<canvas ref={ref} style={{ display: 'none' }} />)}</div>;
}
"""
    assert _regler(_app(kod)) == ["ref-villkorlig"]  # en gång per ref


def test_ref_flaggas_inte_om_effekten_beror_pa_villkoret_eller_bara_anvands_i_klick():
    ok1 = REF_BUGG.replace("}, [text]);", "}, [text, visa]);")
    ok2 = REF_BUGG.replace("    const ctx = ref.current.getContext('2d');\n    ctx.fillRect(0, 0, 10, 10);\n", "")
    ok3 = REF_BUGG.replace("{visa && (", "{(").replace("      )}", "      )}")
    for kod in (ok1, ok2, ok3):
        assert _regler(_app(kod)) == []


# --- ./ai/transcribe och ./files ------------------------------------------------------------------

def test_ljud_som_ra_body_till_transcribe_flaggas():
    kod = ("export default function App() {\n  async function skicka(file) {\n"
           "    const res = await fetch('./ai/transcribe', {\n      method: 'POST',\n"
           "      headers: { 'Content-Type': file.type },\n      body: file,\n    });\n  }\n"
           "  return <input type=\"file\" onChange={e => skicka(e.target.files[0])} />;\n}\n")
    fynd = kodkoll.granska(_app(kod))
    assert [f["regel"] for f in fynd] == ["transcribe-body"]
    assert fynd[0]["rad"] == 3


def test_formdata_med_ratt_falt_ar_ok_men_fel_falt_och_egen_multipart_header_flaggas():
    ok = ("export default function App() {\n  async function skicka(file) {\n    const fd = new FormData();\n"
          "    fd.append('file', file);\n    await fetch('./ai/transcribe', { method: 'POST', body: fd });\n  }\n"
          "  return null;\n}\n")
    assert _regler(_app(ok)) == []
    fel_falt = ok.replace("fd.append('file'", "fd.append('audio'")
    assert _regler(_app(fel_falt)) == ["transcribe-falt"]
    header = ok.replace("method: 'POST',", "method: 'POST', headers: { 'Content-Type': 'multipart/form-data' },")
    assert _regler(_app(header)) == ["multipart-header"]


def test_files_tar_ra_body_inte_formdata():
    fel = ("export default function App() {\n  async function ladda(f) {\n    const fd = new FormData();\n"
           "    fd.append('file', f);\n    await fetch('./files', { method: 'POST', body: fd });\n  }\n"
           "  return null;\n}\n")
    assert _regler(_app(fel)) == ["files-formdata"]
    ratt = ("export default function App() {\n  async function ladda(f) {\n    await fetch('./files', "
            "{ method: 'POST', headers: { 'X-Filename': f.name }, body: f });\n  }\n  return null;\n}\n")
    assert _regler(_app(ratt)) == []


# --- odefinierade namn ----------------------------------------------------------------------------

def test_odefinierad_funktion_och_komponent_flaggas():
    kod = ("import { useState } from 'react';\nexport default function App() {\n"
           "  const [x, setX] = useState(0);\n  const ok = () => setX(raknaUt(x));\n"
           "  return <div><Rubrik text=\"Hej\" /><button onClick={ok}>Spara</button></div>;\n}\n")
    assert sorted(_regler(_app(kod))) == ["komponent-odefinierad", "odefinierad"]


def test_bindningar_globaler_och_jsx_text_flaggas_inte():
    kod = """import React, { useState, useEffect } from 'react';
import * as Lib from './lib';
const { formatera: fmt, ...rest } = { formatera: (x) => x };
function Kort({ titel, barn }) { return <section>{titel}{barn}</section>; }
class Lista extends React.Component { visa(a) { return a; } render() { return this.visa(<ul />); } }
export default function App() {
  const [poster, setPoster] = useState([]);
  useEffect(() => { fetch('./data/p').then(r => r.json()).then(d => setPoster(d.records)); }, []);
  const total = poster.reduce((s, p) => s + Number(p.data.belopp), 0);
  try { JSON.parse('{}'); } catch (err) { console.log(err); }
  for (const [i, p] of poster.entries()) { fmt(p); }
  return (
    <Kort titel="Översikt">
      <p>All data stannar i FormA(I) – se avsnitt 2(b) nedan.</p>
      <Lista />
      <Lib.Tabell rader={poster} />
      <React.Fragment>{parseInt('3', 10)}{total}{rest && setTimeout(() => {}, 0)}</React.Fragment>
    </Kort>
  );
}
"""
    assert _regler(_app(kod, **{"src/lib.js": "export const Tabell = () => null;"})) == []


# --- importer -------------------------------------------------------------------------------------

def test_import_av_fil_som_saknas_och_paket_som_saknas_flaggas():
    kod = ("import Diagram from './components/Diagram';\nimport { format } from 'date-fns';\n"
           "export default function App() { return <Diagram d={format(new Date(), 'yyyy')} />; }\n")
    fynd = kodkoll.granska(_app(kod))
    assert sorted(f["regel"] for f in fynd) == ["import-fil-saknas", "paket-saknas"]
    assert any("date-fns" in f["utdrag"] for f in fynd)


def test_importer_som_finns_flaggas_inte():
    kod = ("import Diagram from './components/Diagram';\nimport { hjalp } from './utils';\n"
           "import QRCode from 'qrcode';\nimport data from './data.json';\nimport logga from './logga.svg';\n"
           "export default function App() { return <Diagram q={QRCode} h={hjalp} d={data} l={logga} />; }\n")
    filer = _app(kod, **{"src/components/Diagram.jsx": "export default function Diagram() { return null; }",
                         "src/utils/index.js": "export function hjalp() {}",
                         "src/data.json": "[]", "src/logga.svg": "<svg/>",
                         "vite.config.js": "import { defineConfig } from 'vite';\nimport react from "
                                           "'@vitejs/plugin-react';\nimport path from 'node:path';\n"
                                           "import fs from 'fs';\nexport default defineConfig({ plugins: [react()] });"})
    assert _regler(filer) == []


def test_export_som_saknas_flaggas():
    kod = ("import Diagram from './Diagram';\nimport { Stapel, Linje } from './Diagram';\n"
           "export default function App() { return <><Diagram /><Stapel /><Linje /></>; }\n")
    filer = _app(kod, **{"src/Diagram.jsx": "export function Stapel() { return null; }\nconst Linje = 1;\n"})
    fynd = kodkoll.granska(filer)
    assert [f["regel"] for f in fynd] == ["export-saknas", "export-saknas"]
    assert "standardexport" in fynd[0]["utdrag"] and "Linje" in fynd[1]["utdrag"]
    ok = _app(kod, **{"src/Diagram.jsx": "function D() {}\nconst Stapel = 1, Linje = 2;\n"
                                         "export { D as default, Stapel, Linje };\n"})
    assert _regler(ok) == []


def test_ovriga_filer_raknas_vid_en_andring():
    kod = "import Diagram from './Diagram';\nexport default function App() { return <Diagram />; }\n"
    andrade = [{"path": "src/App.jsx", "content": kod}]
    ovriga = [{"path": "src/Diagram.jsx", "content": "export default () => null;"},
              {"path": "package.json", "content": PKG}]
    assert _regler(andrade, ovriga=ovriga) == []
    # utan package.json går paketen inte att kontrollera – då flaggas de inte
    assert _regler([{"path": "src/App.jsx", "content": "import x from 'okant';\nexport default x;"}]) == []


def test_trasig_package_json_flaggas():
    filer = _app("export default function App() { return null; }")
    filer[0]["content"] = '{"dependencies": {"react": "^18.3.1",}}'
    assert _regler(filer) == ["package-json-trasig"]


# --- text till granskningen -----------------------------------------------------------------------

def test_granskningstext_listar_fynd_och_rattning():
    assert kodkoll.som_granskningstext([]) == ""
    fynd = kodkoll.granska(_app("export default function App() {\n"
                                "  return <p>{new Date().toISOString().slice(0, 10)}</p>;\n}\n"))
    text = kodkoll.som_granskningstext(fynd)
    assert "src/App.jsx rad 2" in text and "[datum-iso]" in text and "getFullYear" in text


def test_trasig_eller_konstig_kod_faller_aldrig():
    filer = [{"path": "src/App.jsx", "content": "export default function App( { return <div>{'"},
             {"path": "src/x.js", "content": None}, {"path": None, "content": "x"}]
    assert isinstance(kodkoll.granska(filer), list)


def test_namn_med_mellanslag_och_felstavad_hanterare():
    from app import kodkoll
    kod = ("import { useCallback, useState } from 'react';\n"
           "export default function App() {\n"
           "  const [fraga, setFraga] = useState('');\n"
           "  const rensa = () => setFraga('');\n"
           "  const hanteraFra ga = useCallback(async () => {}, []);\n"
           "  for (let x of [1]) {}\n"
           "  return <div><button onClick={rensra}>Rensa</button><button onClick={rensa}>Ok</button></div>;\n"
           "}\n")
    f = kodkoll.granska([{"path": "src/App.jsx", "content": kod}])
    regler = [(x["regel"], x["utdrag"]) for x in f]
    assert ("namn-med-mellanslag", "hanteraFra ga") in regler
    assert ("odefinierad", "{rensra}") in regler
    assert not any(u == "{rensa}" for _, u in regler)
    assert not any(u.startswith("x of") for _, u in regler)
