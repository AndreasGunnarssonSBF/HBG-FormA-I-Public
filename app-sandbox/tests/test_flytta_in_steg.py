"""Flytta in backend i steg (2026-11-24, LOGG #205).

- Grunden (utan AI) byter Base44-klienten mot FormA(I):s med samma anrop: sidorna byter bara
  namn på klienten, AuthContext läser ./me, paketen och vite-pluginet försvinner, entitets-
  scheman blir formai-datamodell.json och bilder på Base44:s lagring pekar på ./bilder/.
- Efter grunden känner igenkänningen inte längre igen Base44, och låsfilen räknas inte.
- AI-stegen delar det som är kvar i datalagret, inloggningen och sidorna i omgångar som ryms
  i den lokala modellens svar.
- /generate med `filer` skickar BARA stegets filer till modellen, inte hela appen.
"""
import asyncio
import json

from app import flytta_in, generate
from app.plattformar import extern_backend_i_filer

KLIENT = """import { createClient } from '@base44/sdk';
import { appParams } from '@/lib/app-params';
export const base44 = createClient({ appId: appParams.appId, requiresAuth: false });
"""
SIDA = """import React from 'react';
import { base44 } from '@/api/base44Client';
export default function Hem() {
  const ladda = async () => {
    const u = await base44.auth.me();
    const lista = await base44.entities.Crew.list('-created_date');
    await base44.integrations.Core.UploadFile({ file: null });
    return [u, lista, 'base44_token', 'https://app.base44.com'];
  };
  return <img src="https://abc.supabase.co/storage/v1/object/public/base44-prod/public/x/logo_8.png" />;
}
"""
AUTH = """import React, { createContext } from 'react';
import { base44 } from '@/api/base44Client';
import { appParams } from '@/lib/app-params';
import { createAxiosClient } from '@base44/sdk/dist/utils/axios-client';
export const AuthProvider = ({ children }) => children;
export const useAuth = () => ({});
"""
VITE = """import base44 from "@base44/vite-plugin"
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  logLevel: 'error',
  plugins: [
    base44({
      legacySDKImports: process.env.X === 'true'
    }),
    react(),
  ]
});
"""
PKG = json.dumps({"name": "base44-app", "type": "module", "dependencies": {
    "@base44/sdk": "^0.8.3", "@base44/vite-plugin": "^0.2.0", "react": "^18.2.0"}})
SCHEMA = """{
  // Kommentarer finns i Base44:s .jsonc
  "name": "Crew",
  "type": "object",
  "properties": {
    "name": { "type": "string" },
    "order": { "type": "number", "default": 0 },
    "status": { "type": "string", "enum": ["ny", "klar"], "default": "ny" },
    "datum": { "type": "string", "format": "date" },
    "aktiv": { "type": "boolean" },
  },
  "required": ["name"],
}"""


def _base44_app() -> dict[str, str]:
    return {
        "package.json": PKG,
        "package-lock.json": '{"packages": {"node_modules/@base44/sdk": {}}}',
        "index.html": '<html><head>\n    <link rel="icon" href="https://base44.com/logo_v2.svg" />\n'
                      "    <title>Base44 APP</title></head><body></body></html>",
        "vite.config.js": VITE,
        "src/api/base44Client.js": KLIENT,
        "src/api/entities.js": "import { base44 } from './base44Client';\nexport const User = base44.auth;\n",
        "src/lib/AuthContext.jsx": AUTH,
        "src/lib/app-params.js": "const k = `base44_${'x'}`;\nexport const appParams = {};\n",
        "src/pages/Hem.jsx": SIDA,
        "base44/entities/Crew.jsonc": SCHEMA,
    }


def test_grunden_tar_bort_base44_ur_klientkoden():
    filer = _base44_app()
    assert extern_backend_i_filer(list(filer.items())) == ["base44", "supabase"]
    g = flytta_in.grund(filer, "Migdalor")
    efter = {**filer, **g}
    # Inget kvar som igenkänningen (och därmed byggstatusens backend_utanfor) ser.
    assert extern_backend_i_filer(list(efter.items())) == []
    assert flytta_in.backend_per_fil(efter) == {}
    # Sidan: samma anrop, ny klient.
    sida = efter["src/pages/Hem.jsx"]
    assert "import { formai } from '@/api/formaiClient';" in sida
    assert "formai.auth.me()" in sida and "formai.entities.Crew.list('-created_date')" in sida
    assert "formai.integrations.Core.UploadFile" in sida
    # Strängar och adresser rörs inte (bara identifieraren byter namn).
    assert "'base44_token'" in sida and "https://app.base44.com" in sida
    assert 'src="./bilder/logo_8.png"' in sida
    assert efter["src/api/entities.js"].startswith("import { formai } from './formaiClient';")
    # Klienten och den gamla sökvägen.
    klient = efter["src/api/formaiClient.js"]
    assert "export const formai" in klient and "'data/_batch'" in klient and "anrop('me')" in klient
    assert "base44.app" not in klient and "@base44" not in klient
    assert "export { formai as base44 } from './formaiClient';" in efter["src/api/base44Client.js"]
    # Inloggningen läser ./me genom klienten, med samma värden som förut.
    auth = efter["src/lib/AuthContext.jsx"]
    assert "from '../api/formaiClient'" in auth and "@base44" not in auth
    for nyckel in ("isLoadingPublicSettings", "navigateToLogin", "checkAppState", "appPublicSettings"):
        assert nyckel in auth
    assert "base44" not in efter["src/lib/app-params.js"]


def test_grunden_paket_vite_index_och_datamodell():
    g = flytta_in.grund(_base44_app(), "Migdalor")
    pkg = json.loads(g["package.json"])
    assert pkg["dependencies"] == {"react": "^18.2.0"}
    vite = g["vite.config.js"]
    assert "base44" not in vite and "react()," in vite
    assert "'@': fileURLToPath(new URL('./src', import.meta.url))" in vite
    assert vite.startswith("import { fileURLToPath, URL } from 'node:url'")
    assert "base44.com" not in g["index.html"] and "<title>Migdalor</title>" in g["index.html"]
    modell = json.loads(g["formai-datamodell.json"])["samlingar"]["Crew"]["falt"]
    assert modell["name"] == {"typ": "text", "krav": True}
    assert modell["order"] == {"typ": "valfri", "standard": 0}      # tal kan komma som text
    assert modell["status"] == {"typ": "text", "val": ["ny", "klar"], "standard": "ny"}
    assert modell["datum"]["typ"] == "datum" and modell["aktiv"]["typ"] == "bool"


def test_grunden_ar_tom_for_appar_utan_base44():
    filer = {"package.json": '{"dependencies": {"react": "^18"}}', "src/App.jsx": "export default 1;\n"}
    assert flytta_in.grund(filer) == {}
    assert flytta_in.plan(filer)["steg"] == []


def test_lasfilen_raknas_inte_som_backend():
    assert extern_backend_i_filer([("package-lock.json", '"@base44/sdk"'),
                                   ("src/App.jsx", "export default 1;")]) == []


def test_user_schema_far_inga_krav():
    schema = '{"name": "User", "properties": {"role": {"type": "string"}}, "required": ["role"]}'
    modell = flytta_in.datamodell_fran_entiteter({"base44/entities/User.jsonc": schema})
    assert modell == {"samlingar": {"User": {"falt": {"role": {"typ": "text"}}}}}


def _supabase_app(sidor: int, storlek: int) -> dict[str, str]:
    anrop = "const { data } = await supabase.from('t').select('*');\n"
    filer = {
        "package.json": '{"dependencies": {"@supabase/supabase-js": "^2"}}',
        "src/integrations/supabase/client.ts": "import { createClient } from '@supabase/supabase-js';\n",
        "src/hooks/useAuth.tsx": "supabase.auth.getUser(); import '@supabase/supabase-js';\n",
        "src/components/Knapp.tsx": "export const Knapp = 1;\n",   # ingen backend: inte med
    }
    for i in range(sidor):
        filer[f"src/pages/Sida{i:02}.tsx"] = "// @supabase/supabase-js\n" + anrop + "x" * storlek
    return filer


def test_ai_stegen_ryms_i_den_lokala_modellen():
    filer = _supabase_app(sidor=10, storlek=9_000)
    p = flytta_in.plan(filer, "lokal")
    steg = p["steg"]
    assert [s["typ"] for s in steg][:2] == ["datalager", "inloggning"]
    assert steg[0]["filer"] == ["src/integrations/supabase/client.ts"]
    # Paketen tas bort sist, när ingen kod använder dem (church-connect bröt annars bygget).
    assert steg[-1]["filer"][-1] == "package.json" and "Ta till sist bort" in steg[-1]["prompt"]
    assert "package.json" not in [f for s in steg[:-1] for f in s["filer"]]
    assert steg[1]["filer"] == ["src/hooks/useAuth.tsx"]
    sidsteg = [s for s in steg if s["typ"] == "sidor"]
    assert len(sidsteg) == 5                       # 10 sidor à ~9 000 tecken, två per steg
    assert all(s["tecken"] <= flytta_in.STEG_TECKEN["lokal"] for s in sidsteg)
    assert sidsteg[0]["rubrik"] == "Sidorna (1 av 5)"
    assert "src/components/Knapp.tsx" not in [f for s in steg for f in s["filer"]]
    assert steg[2]["prompt"].startswith("Flytta in backend till FormA(I), steg 3 av 7: sidorna (1 av 5).")
    # Molnmodellen tar allt på en gång.
    assert len([s for s in flytta_in.plan(filer, "moln")["steg"] if s["typ"] == "sidor"]) == 1


def test_planen_borjar_med_grunden_for_base44():
    p = flytta_in.plan(_base44_app(), "lokal", "Migdalor")
    assert p["backends"] == ["base44", "supabase"]
    assert [s["typ"] for s in p["steg"]] == ["grund"]
    assert p["bilder_att_ladda_upp"] == ["logo_8.png"]


def test_generate_skickar_bara_stegets_filer(monkeypatch):
    seen: dict = {}
    filer = [("src/a.ts", "AAA"), ("src/b.ts", "BBB"), ("src/stor.ts", "S" * 50_000)]
    monkeypatch.setattr(generate.nulage, "las_kallkod", lambda app_id: filer)

    async def fake_effective(description, requested, requested_class=None, etiketter=None, project_id=None):
        return "formai-coder", "personuppgift"

    class _Stream:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def aiter_lines(self):
            yield "data: [DONE]"

    class _StreamClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def stream(self, method, url, json=None, headers=None):
            seen.update(json or {})
            return _Stream()

    monkeypatch.setattr(generate, "_effective_model", fake_effective)
    monkeypatch.setattr(generate.httpx, "AsyncClient", lambda *a, **kw: _StreamClient())
    historik = [{"role": "user", "content": "x"},
                {"role": "assistant", "content": "<boltArtifact>HELA APPEN " + "Z" * 1000 + "</boltArtifact>"},
                {"role": "user", "content": "Flytta in backend, steg 2 av 3."}]
    handelser = []

    async def _drain():
        async for h in generate.generate_sse(prompt="", model="formai-cloud", messages=historik,
                                             app_id="p1", user="a@b.se", filer=["src/a.ts", "src/b.ts"]):
            handelser.append(h)

    asyncio.run(_drain())
    msgs = seen["messages"]
    assert seen["model"] == "formai-coder"            # klassningen är oförändrad
    kod = msgs[2]["content"]
    assert 'filePath="src/a.ts"' in kod and 'filePath="src/b.ts"' in kod
    assert "stor.ts" not in kod and "HELA APPEN" not in json.dumps(msgs)
    assert msgs[-1] == {"role": "user", "content": "Flytta in backend, steg 2 av 3."}
    start = json.loads(next(h for h in handelser if '"start"' in h)[5:])
    assert "2 filer för det här steget" in start["notis"]
