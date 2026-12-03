"""Serverfunktioner i bygget (2026-11-22): förkontrollen och kodgranskningen täcker server/."""
from __future__ import annotations

import pytest

from app import appcheck, codereview

OK = "import { tak } from './regler.js';\nexport default async (req, plattform) => ({ tak });\n"


def _app(tmp_path, server: dict[str, str], src: str = "export default function App() { return null }\n"):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "App.jsx").write_text(src, encoding="utf-8")
    (tmp_path / "server").mkdir()
    for namn, kod in server.items():
        p = tmp_path / "server" / namn
        if namn.endswith("/"):
            p.mkdir()
        else:
            p.write_text(kod, encoding="utf-8")
    return str(tmp_path)


def _fel(tmp_path, server, src=None):
    rep = appcheck.Report()
    appcheck.kontrollera_server(_app(tmp_path, server, *( [src] if src else [])), rep)
    return rep.errors


def test_giltig_serverkod_gar_igenom(tmp_path):
    assert _fel(tmp_path, {"boka.js": OK, "regler.js": "export const tak = 20;\nexport default {};\n"}) == []


def test_ingen_server_katalog_ingen_kontroll(tmp_path):
    (tmp_path / "src").mkdir()
    rep = appcheck.Report()
    appcheck.kontrollera_server(str(tmp_path), rep)
    assert rep.errors == []


@pytest.mark.parametrize("kod,ord", [
    ("import x from 'lodash';\nexport default async () => x;", "lodash"),
    ("import fs from 'node:fs';\nexport default async () => 1;", "node:fs"),
    ("import { a } from 'npm:zod';\nexport default async () => 1;", "npm:zod"),
    ("import a from 'https://deno.land/x/a.js';\nexport default async () => 1;", "https://deno.land"),
    ("export default async () => (await import('jsr:@std/path')).x;", "jsr:@std/path"),
    ("export { x } from '../src/hemlig.js';\nexport default async () => 1;", "../src/hemlig.js"),
    ("export default async () => Deno.env.get('X');", "Deno-API"),
    ("export default async () => (await fetch('http://169.254.169.254/')).text();", "fetch()"),
    ("export const x = 1;", "export default"),
])
def test_forbjudet_i_serverkod(tmp_path, kod, ord):
    fel = _fel(tmp_path, {"boka.js": kod})
    assert fel and any(ord in f for f in fel), fel


@pytest.mark.parametrize("namn", ["Boka.js", "boka.ts", "boka.mjs", "under/", "_hemlig.js"])
def test_bara_platta_js_filer(tmp_path, namn):
    fel = _fel(tmp_path, {namn: OK})
    assert any("platta .js-filer" in f for f in fel), fel


def test_frontend_far_inte_importera_serverkoden(tmp_path):
    fel = _fel(tmp_path, {"boka.js": "export default async () => 1;\n"},
               src="import boka from '../server/boka.js';\nexport default function App() { return null }\n")
    assert any("importerar fran server/" in f for f in fel), fel


def test_preflight_kor_serverkontrollen(tmp_path):
    import asyncio
    import json
    d = _app(tmp_path, {"boka.js": "import x from 'express';\nexport default async () => 1;"})
    (tmp_path / "package.json").write_text(json.dumps({"name": "a", "dependencies": {}}))
    (tmp_path / "index.html").write_text("<div id=root></div><script type=module src=/src/main.jsx></script>")
    (tmp_path / "src" / "main.jsx").write_text("import App from './App.jsx';\n")
    rep = asyncio.run(appcheck.preflight(d, serverfunktioner=True))
    assert any("server/boka.js importerar 'express'" in f for f in rep.errors), rep.errors
    # Utan funktionen är server/ en vanlig katalog som förut (t.ex. en AI Studio-export).
    rep = asyncio.run(appcheck.preflight(d))
    assert not any("importerar 'express'" in f for f in rep.errors), rep.errors


def test_kodgranskningen_tacker_server(tmp_path):
    d = _app(tmp_path, {"boka.js": "export default async () => { Deno.run({cmd:['sh']}); "
                                  "await import('npm:x'); console.log('hej'); };\n"},
             src="Deno.run(); console.log('x');\n")
    assert not any(f["kind"].startswith("server-") for f in codereview.review(d)["findings"])
    cr = codereview.review(d, serverfunktioner=True)
    typer = {(f["file"], f["kind"]) for f in cr["findings"]}
    assert ("server/boka.js", "server-rattighet") in typer
    assert ("server/boka.js", "server-beroende") in typer
    assert ("server/boka.js", "server-utskrift") in typer
    assert cr["verdict"] == "AVVISAD"
    # Frontendkoden granskas som förut, utan serverkontrollerna.
    assert not any(f["file"].startswith("src/") and f["kind"].startswith("server-") for f in cr["findings"])


@pytest.mark.parametrize("pa", [False, True])
def test_bygget_med_och_utan_funktionen(tmp_path, monkeypatch, pa):
    """Utan funktionen: inget märke till buildbox, ingen _server/ i utkastet – som förut.
    Med: märket finns (syntaxkontrollen i build.sh) och server/ följer med som _server/."""
    import asyncio
    import os
    from app import builder
    from app.config import settings
    src = tmp_path / "src_app"
    (src / "server").mkdir(parents=True)
    (src / "server" / "boka.js").write_text("export default async () => 1;\n")
    monkeypatch.setattr(settings, "buildwork_dir", str(tmp_path / "work"))
    monkeypatch.setattr(settings, "apps_dir", str(tmp_path / "apps"))
    sett = {}

    async def _runner(jobb):
        work = os.path.join(settings.buildwork_dir, jobb)
        sett["marke"] = os.path.exists(os.path.join(work, ".formai-serverfunktioner"))
        os.makedirs(os.path.join(work, "dist"))
        open(os.path.join(work, "dist", "index.html"), "w").write("<html></html>")
        return {"rc": 0, "stage": "ok", "log": ""}

    async def _klar(ut):
        sett["server"] = sorted(os.listdir(os.path.join(ut, "_server"))) if os.path.isdir(
            os.path.join(ut, "_server")) else None
        return "/app/x/_utkast/"
    monkeypatch.setattr(builder, "_call_build_runner", _runner)
    monkeypatch.setattr(builder.depscan, "scan", lambda w: asyncio.sleep(0, {"verdict": "ok"}))
    job = {"status": "building", "log": ""}
    asyncio.run(builder._bygg(job, "x", str(src), _klar, False, pa))
    assert job["status"] == "done", job
    assert sett["marke"] is pa
    assert sett["server"] == (["boka.js"] if pa else None)
