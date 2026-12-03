"""End-to-end-test för "Kör på server" (server-side build).

Körs INNE i app-sandbox-containern (har app.config för admin-nyckeln och når
både localhost:8090 och http://bolt:5173 på formai-net):

    docker exec -w /app formai-app-sandbox-1 python tests/e2e_publish.py

Testar:
  A) Hela kedjan genom bolts route (POST /api/publish-server build + GET-status)
     med en LÄTT Vite-app.
  B) Direkt mot app-sandbox med en TUNG app (pdfjs-dist) — bevisar att det bygge
     som kraschade i webbläsarens WebContainer (esbuild OOM) går bra på servern.

För varje app verifieras: bygge -> done, serverad index.html med RELATIV bas
(./assets/...), att JS-assetet är nåbart under /app/<id>/, samt radering.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request as u

from app.config import settings

SB = "http://localhost:8090"
BOLT = "http://bolt:5173"
KEY = settings.master_key

RESULTS: list[tuple[str, bool, str]] = []


def _raw(url, method="GET", body=None, headers=None, timeout=420):
    data = json.dumps(body).encode() if body is not None else None
    r = u.Request(url, data=data, method=method)
    for k, v in (headers or {}).items():
        r.add_header(k, v)
    if data:
        r.add_header("Content-Type", "application/json")
    try:
        resp = u.urlopen(r, timeout=timeout)
        return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:  # noqa: BLE001
        return 0, str(e).encode()


def jreq(url, **kw):
    s, raw = _raw(url, **kw)
    try:
        return s, json.loads(raw)
    except Exception:  # noqa: BLE001
        return s, {"_raw": raw.decode("utf-8", "replace")[:600]}


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, ("| " + detail) if detail else "", flush=True)
    return bool(cond)


def poll(status_url_fn, tries=180, interval=2):
    last = {"status": "timeout"}
    for _ in range(tries):
        time.sleep(interval)
        _s, d = status_url_fn()
        if isinstance(d, dict):
            last = d
            if d.get("status") in ("done", "error"):
                return d
    return last


def verify_served(pid, label):
    s, raw = _raw(f"{SB}/app/{pid}/")
    html = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else ""
    check(f"[{label}] serve / -> 200", s == 200, f"status={s}")
    rel = ("./assets/" in html) or ('="assets/' in html) or ('src="./' in html)
    check(f"[{label}] index.html har RELATIV bas", rel, html[:160].replace("\n", " "))
    m = re.search(r'src="(\.?/?assets/[^"]+\.js)"', html)
    if m:
        asset = m.group(1).lstrip("./")
        s2, _ = _raw(f"{SB}/app/{pid}/{asset}")
        check(f"[{label}] JS-asset nåbar under /app/{pid}/", s2 == 200, f"{asset} status={s2}")
    else:
        check(f"[{label}] hittade JS-asset i index.html", False, "ingen <script src=assets>")


def delete_app(pid, label):
    # Underkanda byggen registreras aldrig (deleted=False), men kallkoden ska anda
    # stadas bort (files_removed=True). Godkann endera.
    s, d = jreq(f"{SB}/apps/{pid}", method="DELETE", headers={"X-Admin-Key": KEY})
    check(f"[{label}] DELETE app (rensad)", s == 200 and (d.get("deleted") or d.get("files_removed")), str(d))
    s2, _ = _raw(f"{SB}/app/{pid}/")
    check(f"[{label}] borttagen (serve -> 404)", s2 == 404, f"status={s2}")


LIGHT = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-light", "version": "1.0.0", "private": True,
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>light</title></head>"
        "<body><div id=app></div><script type=module src=/src/main.js></script></body></html>",
     "encoding": "utf8"},
    {"path": "src/main.js", "content": "document.getElementById('app').textContent='light ok';", "encoding": "utf8"},
]

HEAVY = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-heavy", "version": "1.0.0", "private": True,
        "scripts": {"build": "vite build"},
        "dependencies": {"pdfjs-dist": "^4.7.76"},
        "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>heavy</title></head>"
        "<body><div id=app></div><script type=module src=/src/main.js></script></body></html>",
     "encoding": "utf8"},
    {"path": "src/main.js", "content":
        "import * as pdfjsLib from 'pdfjs-dist';\n"
        "document.getElementById('app').textContent = 'pdfjs ' + pdfjsLib.version;\n",
     "encoding": "utf8"},
]


def test_via_bolt_light():
    pid = "_e2e_light"
    print("\n=== A) Hela kedjan genom bolt-route (lätt app) ===", flush=True)
    s, d = jreq(f"{BOLT}/api/publish-server", method="POST",
                body={"project_id": pid, "title": "E2E Light", "owner_email": "", "build": True, "files": LIGHT})
    check("[light] bolt POST /api/publish-server", s == 200 and d.get("status") in ("building", "done"), f"status={s} {d}")
    res = poll(lambda: jreq(f"{BOLT}/api/publish-server?project_id={pid}"))
    check("[light] bygge klart (done)", res.get("status") == "done", f"status={res.get('status')} err={res.get('error')}")
    if res.get("status") != "done":
        print("LOGG:\n", (res.get("log_tail") or "")[-1200:], flush=True)
    verify_served(pid, "light")
    delete_app(pid, "light")


def test_direct_heavy():
    pid = "_e2e_heavy"
    print("\n=== B) Direkt mot app-sandbox (TUNG pdfjs-app) ===", flush=True)
    s, d = jreq(f"{SB}/apps/{pid}/build", method="POST", headers={"X-Admin-Key": KEY},
                body={"title": "E2E Heavy", "owner_email": "", "files": HEAVY})
    check("[heavy] POST /apps/{id}/build", s == 200 and d.get("status") in ("building", "done"), f"status={s} {d}")
    res = poll(lambda: jreq(f"{SB}/apps/{pid}/build/status", headers={"X-Admin-Key": KEY}))
    ok = res.get("status") == "done"
    check("[heavy] tungt bygge klart utan OOM (done)", ok, f"status={res.get('status')} err={res.get('error')}")
    if not ok:
        print("LOGG:\n", (res.get("log_tail") or "")[-1500:], flush=True)
    verify_served(pid, "heavy")
    delete_app(pid, "heavy")


# ---- Förkontroll (grind A+B): negativa + auto-fix-fall ---------------------

def _build_direct(pid, files, title):
    s, d = jreq(f"{SB}/apps/{pid}/build", method="POST", headers={"X-Admin-Key": KEY},
                body={"title": title, "owner_email": "", "files": files})
    if s != 200:
        return s, {"status": "http_error", "error": str(d)}
    return s, poll(lambda: jreq(f"{SB}/apps/{pid}/build/status", headers={"X-Admin-Key": KEY}))


def _errjoin(res):
    return " | ".join(res.get("errors") or []) + " || " + str(res.get("error") or "")


# C) Backend/serverapp -> ska UNDERKÄNNAS av förkontrollen (före npm install).
BACKEND = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-backend", "version": "1.0.0", "private": True,
        "scripts": {"build": "vite build"},
        "dependencies": {"express": "^4.18.2"},
        "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content": "<!doctype html><html><body><div id=app></div></body></html>", "encoding": "utf8"},
    {"path": "src/server.js", "content":
        "const express = require('express');\n"
        "const app = express();\n"
        "app.listen(3000, () => console.log('igang'));\n",
     "encoding": "utf8"},
]


def test_backend_rejected():
    pid = "_e2e_backend"
    print("\n=== C) Backend underkanns av forkontrollen ===", flush=True)
    _s, res = _build_direct(pid, BACKEND, "E2E Backend")
    check("[backend] bygge UNDERKANT (error)", res.get("status") == "error", _errjoin(res))
    errs = " ".join(res.get("errors") or []).lower()
    check("[backend] fellistan namner backend/server/express", res.get("status") == "error" and
          any(t in errs for t in ("backend", "server", "express")), _errjoin(res))
    check("[backend] stannade FORE npm install (stage=preflight)", res.get("stage") == "preflight", f"stage={res.get('stage')}")
    s2, _ = _raw(f"{SB}/app/{pid}/")
    check("[backend] inte serverad", s2 == 404, f"status={s2}")
    delete_app(pid, "backend")


# D) Påhittat npm-paket -> ska UNDERKÄNNAS (existens-check i förkontrollen).
FAKEDEP = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-fakedep", "version": "1.0.0", "private": True,
        "scripts": {"build": "vite build"},
        "dependencies": {"definitely-not-a-real-pkg-9q8w7e6r": "^1.0.0"},
        "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content": "<!doctype html><html><body><div id=app></div></body></html>", "encoding": "utf8"},
    {"path": "src/main.js", "content": "console.log('x');", "encoding": "utf8"},
]


def test_fakedep_rejected():
    pid = "_e2e_fakedep"
    print("\n=== D) Pahittat npm-paket underkanns ===", flush=True)
    _s, res = _build_direct(pid, FAKEDEP, "E2E FakeDep")
    check("[fakedep] bygge UNDERKANT (error)", res.get("status") == "error", _errjoin(res))
    errs = " ".join(res.get("errors") or []).lower()
    check("[fakedep] fellistan namner paketet/registret",
          "definitely-not-a-real-pkg" in errs or "registr" in errs, _errjoin(res))
    delete_app(pid, "fakedep")


# E) Omöjlig version av tillåtet paket -> ska fångas i beroende-torrkörningen.
BADVER = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-badver", "version": "1.0.0", "private": True,
        "scripts": {"build": "vite build"},
        "dependencies": {"axios": "^999.999.999"},
        "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content": "<!doctype html><html><body><div id=app></div></body></html>", "encoding": "utf8"},
    {"path": "src/main.js", "content": "console.log('x');", "encoding": "utf8"},
]


def test_badversion_rejected():
    pid = "_e2e_badver"
    print("\n=== E) Omojlig paketversion fangas i torrkorningen ===", flush=True)
    _s, res = _build_direct(pid, BADVER, "E2E BadVer")
    check("[badver] bygge UNDERKANT (error)", res.get("status") == "error", _errjoin(res))
    check("[badver] stannade i beroende-torrkorningen (stage=deps-dry-run)",
          res.get("stage") == "deps-dry-run", f"stage={res.get('stage')}")
    delete_app(pid, "badver")


# F) ESM/CJS-krock -> auto-fix dopa om *.config.js -> *.config.cjs, bygget ska passera.
ESM = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-esm", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "vite.config.js", "content":
        "const path = require('path');\nmodule.exports = { build: { outDir: 'dist' } };\n",
     "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>esm</title></head>"
        "<body><div id=app></div><script type=module src=/src/main.js></script></body></html>",
     "encoding": "utf8"},
    {"path": "src/main.js", "content": "document.getElementById('app').textContent='esm ok';", "encoding": "utf8"},
]


def test_esm_autofix():
    pid = "_e2e_esm"
    print("\n=== F) ESM/CJS auto-fix (config.js -> config.cjs) ===", flush=True)
    _s, res = _build_direct(pid, ESM, "E2E ESM")
    ok = res.get("status") == "done"
    check("[esm] bygge klart efter auto-fix (done)", ok, f"status={res.get('status')} err={res.get('error')}")
    log = (res.get("log_tail") or "").lower()
    check("[esm] forkontrollen dopte om config.js -> .cjs",
          "config.cjs" in log or "dopte om" in log, log[:200].replace("\n", " "))
    if not ok:
        print("LOGG:\n", (res.get("log_tail") or "")[-1500:], flush=True)
    else:
        verify_served(pid, "esm")
    delete_app(pid, "esm")


# F2) ESM/CJS-DUBLETT: BÅDE postcss.config.js (CommonJS) OCH postcss.config.cjs finns
#     under type:module. Tidigare hoppade auto-fixen över omdöpningen när .cjs redan
#     fanns -> den trasiga .js:en lämnades kvar och fällde vite-bygget. Nu tas .js bort.
ESMDUP = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-esmdup", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "vite.config.js", "content":
        "import { defineConfig } from 'vite';\nexport default defineConfig({ build: { outDir: 'dist' } });\n",
     "encoding": "utf8"},
    {"path": "postcss.config.cjs", "content": "module.exports = { plugins: {} };\n", "encoding": "utf8"},
    {"path": "postcss.config.js", "content": "module.exports = { plugins: {} };\n", "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>esmdup</title></head>"
        "<body><div id=app></div><script type=module src=/src/main.js></script></body></html>",
     "encoding": "utf8"},
    {"path": "src/main.js", "content": "document.getElementById('app').textContent='esmdup ok';", "encoding": "utf8"},
]


def test_esm_dup_autofix():
    pid = "_e2e_esmdup"
    print("\n=== F2) ESM/CJS-dublett (.js + .cjs) -> ta bort .js ===", flush=True)
    _s, res = _build_direct(pid, ESMDUP, "E2E ESM dup")
    ok = res.get("status") == "done"
    check("[esmdup] bygge klart efter auto-fix (done)", ok,
          f"status={res.get('status')} err={res.get('error')}")
    log = (res.get("log_tail") or "").lower()
    check("[esmdup] forkontrollen tog bort dubbletten postcss.config.js",
          "tog bort postcss.config.js" in log or "tog bort" in log, log[:200].replace("\n", " "))
    if not ok:
        print("LOGG:\n", (res.get("log_tail") or "")[-1500:], flush=True)
    else:
        verify_served(pid, "esmdup")
    delete_app(pid, "esmdup")


# G) React/Vite UTAN index.html (modellen glömmer ofta) -> auto-fix genererar den.
NOIDX = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-noindex", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"},
        "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
        "devDependencies": {"vite": "^5.4.0", "@vitejs/plugin-react": "^4.3.1"},
    }), "encoding": "utf8"},
    {"path": "vite.config.js", "content":
        "import { defineConfig } from 'vite';\n"
        "import react from '@vitejs/plugin-react';\n"
        "export default defineConfig({ plugins: [react()] });\n",
     "encoding": "utf8"},
    {"path": "src/main.jsx", "content":
        "import React from 'react';\n"
        "import { createRoot } from 'react-dom/client';\n"
        "function App() { return React.createElement('div', null, 'noindex ok'); }\n"
        "createRoot(document.getElementById('app')).render(React.createElement(App));\n",
     "encoding": "utf8"},
]


def test_missing_index_autofix():
    pid = "_e2e_noindex"
    print("\n=== G) Saknad index.html -> auto-fix genererar den ===", flush=True)
    _s, res = _build_direct(pid, NOIDX, "E2E NoIndex")
    ok = res.get("status") == "done"
    check("[noindex] bygge klart efter auto-fix (done)", ok, f"status={res.get('status')} err={res.get('error')}")
    log = (res.get("log_tail") or "").lower()
    check("[noindex] forkontrollen skapade index.html", "skapade index.html" in log, log[:200].replace("\n", " "))
    if not ok:
        print("LOGG:\n", (res.get("log_tail") or "")[-1500:], flush=True)
    else:
        verify_served(pid, "noindex")
    delete_app(pid, "noindex")


# ============================================================================
#  F-40: isolerat bygge — säkerhets- + rök-testfall (spec §8). Bevisar att
#  byggskulden i #10 är stängd och att runtime-fel (#16-klassen) fångas.
# ============================================================================

def _served_text(pid, relpath):
    s, raw = _raw(f"{SB}/app/{pid}/{relpath}")
    return s, (raw.decode("utf-8", "replace") if isinstance(raw, bytes) else "")


def _main_asset(pid):
    """Hitta den byggda JS-asset:en ur den serverade index.html."""
    _s, html = _served_text(pid, "")
    m = re.search(r'src="(\.?/?assets/[^"]+\.js)"', html)
    return m.group(1).lstrip("./") if m else None


# H) TOM ENV: appen försöker baka in en plattformshemlighet via process.env i
#    vite.config (define). Buildboxen har TOM env → värdet blir 'EMPTY' och den
#    riktiga nyckeln finns ALDRIG i bundlen. Bevisar att bygget inte ärver os.environ.
EMPTYENV = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-emptyenv", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "vite.config.js", "content":
        "import { defineConfig } from 'vite';\n"
        "export default defineConfig({ define: {\n"
        "  __SECRET__: JSON.stringify(process.env.APP_SANDBOX_MASTER_KEY || 'EMPTY'),\n"
        "} });\n",
     "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>env</title></head>"
        "<body><div id=app></div><script type=module src=/src/main.js></script></body></html>",
     "encoding": "utf8"},
    {"path": "src/main.js", "content":
        "document.getElementById('app').textContent = __SECRET__;\n", "encoding": "utf8"},
]


def test_empty_env():
    pid = "_e2e_emptyenv"
    print("\n=== H) Tom env: hemlighet lacker INTE in i bygget ===", flush=True)
    _s, res = _build_direct(pid, EMPTYENV, "E2E EmptyEnv")
    ok = res.get("status") == "done"
    check("[emptyenv] bygge klart (done)", ok, f"status={res.get('status')} err={res.get('error')}")
    if ok:
        asset = _main_asset(pid)
        if asset:
            _s2, js = _served_text(pid, asset)
            check("[emptyenv] plattformsnyckeln finns EJ i bundlen",
                  bool(KEY) and KEY not in js, "nyckel hittad i bundle!" if KEY in js else "ren")
            check("[emptyenv] bundlen visar 'EMPTY' (env var tom i buildbox)", "EMPTY" in js)
        else:
            check("[emptyenv] hittade JS-asset", False, "ingen asset i index.html")
    delete_app(pid, "emptyenv")


# I) IGNORE-SCRIPTS: appens egna postinstall skriver public/sentinel.txt. Med
#    --ignore-scripts körs den ALDRIG → sentinel saknas i dist (404). Bygget lyckas ändå.
IGNORESCRIPTS = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-postinstall", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {
            "build": "vite build",
            "postinstall": "node -e \"const fs=require('fs');fs.mkdirSync('public',{recursive:true});fs.writeFileSync('public/sentinel.txt','RAN')\"",
        },
        "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>pi</title></head>"
        "<body><div id=app>ok</div></body></html>", "encoding": "utf8"},
    {"path": "src/main.js", "content": "console.log('x');", "encoding": "utf8"},
]


def test_ignore_scripts():
    pid = "_e2e_postinstall"
    print("\n=== I) ignore-scripts: postinstall korde INTE ===", flush=True)
    _s, res = _build_direct(pid, IGNORESCRIPTS, "E2E Postinstall")
    ok = res.get("status") == "done"
    check("[ignore-scripts] bygge klart (done)", ok, f"status={res.get('status')} err={res.get('error')}")
    if ok:
        # OBS: serve() har SPA-fallback → saknad fil ger index.html (200), inte 404.
        # Assertera därför på INNEHÅLL: postinstall skulle skrivit 'RAN' i sentinel.txt.
        _s2, body = _served_text(pid, "sentinel.txt")
        check("[ignore-scripts] postinstall korde EJ (sentinel saknas via SPA-fallback)",
              "RAN" not in body, f"innehall: {body[:60].strip()}")
    delete_app(pid, "postinstall")


# O) INGET INTERNT NÄT: vite-plugin försöker nå litellm vid bygget och skriver
#    utfallet till net.txt. På build-net (ingen route dit) → 'BLOCKED'. Bygget lyckas.
NOINTERNALNET = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-nonet", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "vite.config.js", "content":
        "import { defineConfig } from 'vite';\n"
        "export default defineConfig({ plugins: [{\n"
        "  name: 'netcheck',\n"
        "  async buildStart() {\n"
        "    let r = 'BLOCKED';\n"
        "    try {\n"
        "      const ac = new AbortController();\n"
        "      const t = setTimeout(() => ac.abort(), 5000);\n"
        "      const resp = await fetch('http://litellm:4000/health', { signal: ac.signal });\n"
        "      clearTimeout(t); r = 'REACHED:' + resp.status;\n"
        "    } catch (e) { r = 'BLOCKED'; }\n"
        "    this.emitFile({ type: 'asset', fileName: 'net.txt', source: r });\n"
        "  },\n"
        "}] });\n",
     "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>nonet</title></head>"
        "<body><div id=app>ok</div></body></html>", "encoding": "utf8"},
    {"path": "src/main.js", "content": "console.log('x');", "encoding": "utf8"},
]


def test_no_internal_net():
    pid = "_e2e_nonet"
    print("\n=== O) Inget internt nat: bygget nar INTE litellm ===", flush=True)
    _s, res = _build_direct(pid, NOINTERNALNET, "E2E NoNet")
    ok = res.get("status") == "done"
    check("[nonet] bygge klart (done)", ok, f"status={res.get('status')} err={res.get('error')}")
    if ok:
        _s2, txt = _served_text(pid, "net.txt")
        check("[nonet] byggcontainern nADDE INTE litellm (BLOCKED)",
              "BLOCKED" in txt and "REACHED" not in txt, f"net.txt={txt[:60]}")
    delete_app(pid, "nonet")


# J) STATISK #16: extern <script src=https://cdnjs…> i index.html -> error i preflight.
CDNSCRIPT = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-cdn", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head>"
        "<script src=\"https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js\"></script>"
        "</head><body><div id=app></div></body></html>", "encoding": "utf8"},
    {"path": "src/main.js", "content": "console.log('x');", "encoding": "utf8"},
]


def test_cdn_script_rejected():
    pid = "_e2e_cdn"
    print("\n=== J) Statisk #16: extern CDN-script underkanns i preflight ===", flush=True)
    _s, res = _build_direct(pid, CDNSCRIPT, "E2E CDN")
    check("[cdn] bygge UNDERKANT (error)", res.get("status") == "error", _errjoin(res))
    check("[cdn] stannade i preflight (fore bygge)", res.get("stage") == "preflight", f"stage={res.get('stage')}")
    errs = " ".join(res.get("errors") or []).lower()
    check("[cdn] fellistan namner CDN/script/internet",
          any(t in errs for t in ("cdn", "script", "internet")), _errjoin(res))
    delete_app(pid, "cdn")


# K) STATISK #16: window.pdfjsLib i kallkod -> error i preflight.
WINDOWPDF = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-winpdf", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>w</title></head>"
        "<body><div id=app></div><script type=module src=/src/main.js></script></body></html>",
     "encoding": "utf8"},
    {"path": "src/main.js", "content":
        "const pdfjsLib = window.pdfjsLib;\n"
        "document.getElementById('app').textContent = pdfjsLib.version;\n", "encoding": "utf8"},
]


def test_window_pdfjs_rejected():
    pid = "_e2e_winpdf"
    print("\n=== K) Statisk #16: window.pdfjsLib underkanns i preflight ===", flush=True)
    _s, res = _build_direct(pid, WINDOWPDF, "E2E WindowPdf")
    check("[winpdf] bygge UNDERKANT (error)", res.get("status") == "error", _errjoin(res))
    check("[winpdf] stannade i preflight", res.get("stage") == "preflight", f"stage={res.get('stage')}")
    errs = " ".join(res.get("errors") or []).lower()
    check("[winpdf] fellistan pekar mot pdfjs-dist/npm", "pdfjs" in errs, _errjoin(res))
    delete_app(pid, "winpdf")


# L) RÖK-TEST: init-krasch (throw i modul-scope) -> error i stage=smoke-test.
INITCRASH = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-crash", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>crash</title></head>"
        "<body><div id=app></div><script type=module src=/src/main.js></script></body></html>",
     "encoding": "utf8"},
    {"path": "src/main.js", "content":
        "throw new Error('init-krasch i modul-scope');\n", "encoding": "utf8"},
]


def test_smoke_init_crash():
    pid = "_e2e_crash"
    print("\n=== L) Rok-test: init-krasch fangas (stage=smoke-test) ===", flush=True)
    _s, res = _build_direct(pid, INITCRASH, "E2E InitCrash")
    check("[crash] bygge UNDERKANT (error)", res.get("status") == "error", _errjoin(res))
    check("[crash] stage=smoke-test (byggde men kraschade vid laddning)",
          res.get("stage") == "smoke-test", f"stage={res.get('stage')}")
    s2, _ = _raw(f"{SB}/app/{pid}/")
    check("[crash] EJ publicerad (404)", s2 == 404, f"status={s2}")
    delete_app(pid, "crash")


# M) RÖK-TEST: blank sida (renderar inget i #app) -> error i stage=smoke-test.
BLANK = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-blank", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>blank</title></head>"
        "<body><div id=app></div><script type=module src=/src/main.js></script></body></html>",
     "encoding": "utf8"},
    {"path": "src/main.js", "content": "/* renderar medvetet ingenting */\nconsole.log('tyst');\n", "encoding": "utf8"},
]


def test_smoke_blank_page():
    pid = "_e2e_blank"
    print("\n=== M) Rok-test: blank sida fangas (stage=smoke-test) ===", flush=True)
    _s, res = _build_direct(pid, BLANK, "E2E Blank")
    check("[blank] bygge UNDERKANT (error)", res.get("status") == "error", _errjoin(res))
    check("[blank] stage=smoke-test", res.get("stage") == "smoke-test", f"stage={res.get('stage')}")
    errs = " ".join(res.get("errors") or []).lower()
    check("[blank] fellistan namner tom sida", "tom sida" in errs or "tom" in errs, _errjoin(res))
    delete_app(pid, "blank")


# N) RÖK-TEST falskt-positivt undviks: appen anropar ./ai/chat vid KLICK (inte vid
#    load) och renderar innehåll direkt → nätfel mot ./ai i isolering ignoreras → done.
AICLICK = [
    {"path": "package.json", "content": json.dumps({
        "name": "e2e-aiclick", "version": "1.0.0", "private": True, "type": "module",
        "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5.4.0"},
    }), "encoding": "utf8"},
    {"path": "index.html", "content":
        "<!doctype html><html><head><title>ai</title></head>"
        "<body><div id=app></div><script type=module src=/src/main.js></script></body></html>",
     "encoding": "utf8"},
    {"path": "src/main.js", "content":
        "const el = document.getElementById('app');\n"
        "el.innerHTML = '<button id=go>Fraga AI</button>';\n"
        "document.getElementById('go').addEventListener('click', async () => {\n"
        "  await fetch('./ai/chat', { method: 'POST', body: '{}' });\n"
        "});\n", "encoding": "utf8"},
]


def test_smoke_false_positive_avoided():
    pid = "_e2e_aiclick"
    print("\n=== N) Rok-test: ./ai-anrop vid klick ger INTE falskt fel ===", flush=True)
    _s, res = _build_direct(pid, AICLICK, "E2E AiClick")
    ok = res.get("status") == "done"
    check("[aiclick] bygge klart (done) — rok-testet godkande", ok,
          f"status={res.get('status')} stage={res.get('stage')} err={res.get('error')}")
    if ok:
        verify_served(pid, "aiclick")
    delete_app(pid, "aiclick")


if __name__ == "__main__":
    if not KEY:
        print("FEL: master_key saknas i app-sandbox-konfigen."); sys.exit(2)
    test_via_bolt_light()
    test_direct_heavy()
    test_backend_rejected()
    test_fakedep_rejected()
    test_badversion_rejected()
    test_esm_autofix()
    test_esm_dup_autofix()
    test_missing_index_autofix()
    # F-40: isolerat bygge — säkerhet + rök-test (spec §8)
    test_empty_env()
    test_ignore_scripts()
    test_no_internal_net()
    test_cdn_script_rejected()
    test_window_pdfjs_rejected()
    test_smoke_init_crash()
    test_smoke_blank_page()
    test_smoke_false_positive_avoided()
    passed = sum(1 for _, c, _ in RESULTS if c)
    total = len(RESULTS)
    print(f"\n==== RESULTAT: {passed}/{total} PASS ====", flush=True)
    sys.exit(0 if passed == total else 1)
