"""Text-"lappar" i index.html (2026-10-14, NIS 2-appen).

Modellen lade ett inline-skript i index.html som bytte texter i efterhand, styrt av en
MutationObserver. Skriptet ändrade själv sidan → observern triggades igen → oändlig loop
som låste hela Skapa-fliken. Förkontrollen stoppar mönstret (lagningsloopen tar bort det);
en observer som kopplar bort sig under ändringen loopar inte och släpps med en varning.
"""
from __future__ import annotations

import asyncio
import json

from app import appcheck, generate

PKG = {"name": "x", "type": "module", "scripts": {"build": "vite build"},
       "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
       "devDependencies": {"vite": "^5.4.0", "@vitejs/plugin-react": "^4.3.1"}}

LOOP = """<script>
  function replaceTexts(){ document.querySelectorAll('strong').forEach(h => { h.textContent = 'Ny'; }); }
  const observer = new MutationObserver(replaceTexts);
  observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true });
</script>"""

SAKER = """<script>
  function replaceTexts(){ document.querySelectorAll('strong').forEach(h => { h.textContent = 'Ny'; }); }
  const observer = new MutationObserver(() => { observer.disconnect(); try { replaceTexts(); } finally {
    observer.observe(document.documentElement, { childList: true, subtree: true }); } });
</script>"""


def _app(tmp_path, extra_script=""):
    (tmp_path / "package.json").write_text(json.dumps(PKG), encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.jsx").write_text(
        "import { createRoot } from 'react-dom/client';\ncreateRoot(document.getElementById('root')).render(null);\n",
        encoding="utf-8")
    (tmp_path / "index.html").write_text(
        '<!doctype html><html><body><div id="root"></div>'
        '<script type="module" src="/src/main.jsx"></script>' + extra_script + "</body></html>",
        encoding="utf-8")
    return asyncio.run(appcheck.preflight(str(tmp_path)))


def test_loopande_textlapp_stoppas(tmp_path):
    rep = _app(tmp_path, LOOP)
    assert any("MutationObserver" in e and "oändlig loop" in e for e in rep.errors), rep.errors


def test_observer_som_kopplar_bort_sig_far_bara_varning(tmp_path):
    rep = _app(tmp_path, SAKER)
    assert not any("MutationObserver" in e for e in rep.errors)
    assert any("MutationObserver" in w for w in rep.warnings)


def test_vanlig_index_html_berors_inte(tmp_path):
    rep = _app(tmp_path)
    assert not any("MutationObserver" in m for m in rep.errors + rep.warnings)


def test_byggprompten_forbjuder_textlappar():
    for lane in (False, True):
        assert "inga MutationObserver/TreeWalker" in generate._system_prompt(lane)


# ---- Samma lapp i byggsteget (2026-10-21, Reflektion) -------------------------------

VITE_LAPP = """import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
function brandNamePlugin() {
  return { name: 'brand', transform(code, id) {
    if (id.endsWith('/src/App.jsx')) return { code: code.replaceAll('Retrolabbet', 'Reflektion'), map: null };
  } };
}
export default defineConfig({ plugins: [brandNamePlugin(), react()] });
"""

VITE_VANLIG = """import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({ plugins: [react()], base: './' });
"""


def _app_vite(tmp_path, vite):
    (tmp_path / "vite.config.js").write_text(vite, encoding="utf-8")
    return _app(tmp_path)


def test_vite_plugin_som_skriver_om_kallkoden_stoppas(tmp_path):
    rep = _app_vite(tmp_path, VITE_LAPP)
    assert any("vite.config.js skriver om källkoden" in e for e in rep.errors), rep.errors


def test_vanlig_vite_config_berors_inte(tmp_path):
    rep = _app_vite(tmp_path, VITE_VANLIG)
    assert not any("skriver om källkoden" in e for e in rep.errors)


def test_byggprompten_forbjuder_vite_lappar():
    for lane in (False, True):
        assert "plugin i vite.config med transform()" in generate._system_prompt(lane)
