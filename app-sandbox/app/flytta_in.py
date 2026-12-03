"""Flytta in backend I STEG (2026-11-24, LOGG #205).

Varför: "Flytta in backend" skickade hela appen till modellen i ett enda svar. Det fungerar
med molnmodellen, men en app som klassas personuppgift skrivs om av den lokala formai-coder
(65k kontext, 16k tokens svar). Uppmätt i drift 2026-11-24 (LOGG #204): Migdalor från
Base44 (94 filer, ~640 000 tecken källkod) använde fortfarande Base44 efter tio minuter och
bygget föll; church-connect från Replit gav inga filer alls. Ingen modell med 16k tokens
svar kan skriva om 640 000 tecken.

Två grepp, i den här ordningen:

1. GRUNDEN (utan AI, deterministisk). Base44-appar är byggda på samma mall: en klient
   (src/api/base44Client.js) och anrop som `base44.entities.X.list()` i varje sida. Klienten
   byts mot en FormA(I)-klient med SAMMA anrop (formaiClient.js) som går till ./data, ./me,
   ./files och ./ai/chat. Sidorna behöver då inte skrivas om, bara byta namn på klienten.
   Dessutom: AuthContext läser ./me, vite-pluginet och paketen tas bort, entitetsscheman blir
   formai-datamodell.json och bilder på den gamla plattformens lagring pekar på ./bilder/.
   Samma läxa som Replit-importen (#202): styr strukturen deterministiskt, inte via prompten.
2. AI-STEGEN. Det som grunden inte klarar (Supabase-appar, Replit-appar, rester) delas i
   steg: datalagret, inloggningen och sidorna i omgångar. Varje steg skickar BARA sina filer
   till modellen, och omgångarna är så små att svaret ryms i den lokala modellens tak.

Planen räknas om från källkoden efter varje bygge: filer som inte längre använder en extern
backend faller bort av sig själva, och gränssnittet föreslår nästa steg tills inget är kvar.

Klassningen påverkas inte: stegen går genom /generate som vanligt, och en app som klassas
personuppgift skrivs fortfarande om av den lokala modellen.
"""
from __future__ import annotations

import json
import posixpath
import re

from .plattformar import _BARA_KLIENT, _EXT, _LASFILER, BACKENDS

# ---------------------------------------------------------------- igenkänning per fil
_HOPPA = ("node_modules/", "dist/")


def backend_per_fil(filer: dict[str, str]) -> dict[str, list[str]]:
    """{sökväg: [backends]} för klientfiler som använder en extern backend. Samma mönster
    och samma undantag som byggstatusens `backend_utanfor` (plattformar.extern_backend_i_filer)."""
    from .appcheck import PLATTFORMSKATALOGER
    hoppa = _HOPPA + tuple(f"{d}/" for d in PLATTFORMSKATALOGER)
    ut: dict[str, list[str]] = {}
    for rel, innehall in filer.items():
        if rel.startswith(hoppa) or not rel.endswith(_EXT) or posixpath.basename(rel) in _LASFILER:
            continue
        hittade = [namn for namn, monster in BACKENDS
                   if not (namn in _BARA_KLIENT and rel.startswith("server/"))
                   and monster.search(innehall or "")]
        if hittade:
            ut[rel] = hittade
    return ut


# ---------------------------------------------------------------- grunden: Base44
# Bilder på den gamla plattformens lagring (Base44 lägger appens bilder i Supabase Storage).
# CSP:n släpper inte fram externa bilder, och adressen räknas som Supabase i igenkänningen.
# De pekas om till ./bilder/<fil>, där plattformen serverar bilder som ägaren laddar upp.
_EXTERN_BILD = re.compile(
    r"https?://(?:[\w-]+\.supabase\.(?:co|in)/storage/v1/object/public|media\.base44\.com|"
    r"base44\.app/api/apps/[\w-]+/files)/[^\s\"'`)]*?/([\w.-]+\.(?:png|jpe?g|gif|svg|webp|ico))")
_BASE44_LANK = re.compile(r"[ \t]*<link[^>]*https?://(?:[\w-]+\.)?base44\.(?:com|app)[^>]*>[ \t]*\r?\n?")
_KOD = (".js", ".jsx", ".ts", ".tsx", ".mjs")
_IMPORT_KLIENT = re.compile(r"""(from\s+|import\s*\(\s*)(['"])([^'"]*?)base44Client(\.jsx?|\.tsx?)?\2""")
# Identifieraren base44 (inte @base44/sdk, base44.com, base44Client eller "base44_…").
_IDENT = re.compile(r"(?<![\w$@./'\"`-])base44(?![\w$-])")

FORMAI_KLIENT = r"""// FormA(I): appens backend hos FormA(I) i stället för hos Base44.
// Skapad av "Flytta in backend". Samma anrop som förut (formai.entities.X.list(),
// formai.auth.me() …), men allt går till appens egen server på organisationens plattform:
// data till ./data, inloggningen till ./me (organisationens konto), filer till ./files och AI
// till ./ai/chat. Inget skickas till Base44.

// Appens rot. Den byggda koden ligger i assets/, och sidorna kan ha egna vägar
// (/Dashboard …), så adresserna räknas från modulen och inte från sidan.
const _modul = import.meta.url;
const BAS = _modul.includes('/assets/')
  ? _modul.slice(0, _modul.lastIndexOf('/assets/') + 1)
  : new URL('./', document.baseURI).toString();
const adress = (vag) => new URL(vag, BAS).toString();

async function anrop(vag, { method = 'GET', body, headers = {} } = {}) {
  const fil = typeof Blob !== 'undefined' && body instanceof Blob;
  const r = await fetch(adress(vag), {
    method,
    credentials: 'same-origin',
    headers: body !== undefined && !fil ? { 'Content-Type': 'application/json', ...headers } : headers,
    body: body === undefined ? undefined : fil ? body : JSON.stringify(body),
  });
  if (!r.ok) {
    let detail = '';
    try { detail = (await r.json()).detail; } catch { /* inget JSON-svar */ }
    const fel = new Error(typeof detail === 'string' && detail ? detail : `Anropet misslyckades (${r.status}).`);
    fel.status = r.status;
    fel.response = { status: r.status, data: { detail } };
    throw fel;
  }
  const text = await r.text();
  return text ? JSON.parse(text) : null;
}

// Base44 lämnar ut poster platta ({ id, created_date, ...fälten }); ./data har fälten i data.
const platta = (p) => (p ? {
  ...(p.data || {}),
  id: p.id,
  created_date: p.created_at,
  updated_date: p.updated_at || p.created_at,
} : p);
const SYSTEMFALT = ['id', 'created_date', 'updated_date', '_id'];
const rensa = (data) => {
  const ut = { ...(data || {}) };
  for (const f of SYSTEMFALT) delete ut[f];
  return ut;
};
const FALTNAMN = { created_date: 'created_at', updated_date: 'updated_at' };
const lika = (a, b) => (a === b || (a != null && b != null && String(a) === String(b)));

// Base44:s filter (som MongoDB): { f: v }, { f: { $in: [...] } }, { f: { $gte: 3 } } …
// Kontrolleras här i webbläsaren, så att listor, tal och sanningsvärden fungerar som förut.
function stammer(post, fraga) {
  for (const [f, villkor] of Object.entries(fraga || {})) {
    const v = post[f];
    if (villkor && typeof villkor === 'object' && !Array.isArray(villkor)) {
      for (const [op, x] of Object.entries(villkor)) {
        if (op === '$in' && !(Array.isArray(x) && x.some((y) => (Array.isArray(v) ? v.some((z) => lika(z, y)) : lika(v, y))))) return false;
        if (op === '$nin' && Array.isArray(x) && x.some((y) => lika(v, y))) return false;
        if (op === '$ne' && lika(v, x)) return false;
        if (op === '$eq' && !lika(v, x)) return false;
        if (op === '$gt' && !(v > x)) return false;
        if (op === '$gte' && !(v >= x)) return false;
        if (op === '$lt' && !(v < x)) return false;
        if (op === '$lte' && !(v <= x)) return false;
        if (op === '$exists' && (v !== undefined && v !== null) !== Boolean(x)) return false;
        if (op === '$regex' && !new RegExp(x, villkor.$options || '').test(String(v ?? ''))) return false;
      }
    } else if (Array.isArray(v) && !Array.isArray(villkor)) {
      if (!v.some((z) => lika(z, villkor))) return false;
    } else if (!(villkor === null ? v == null : lika(v, villkor))) {
      return false;
    }
  }
  return true;
}

function ordning(sort) {
  if (!sort || typeof sort !== 'string') return null;
  const desc = sort.startsWith('-');
  const falt = sort.replace(/^[-+]/, '');
  return { falt: FALTNAMN[falt] || falt, dir: desc ? 'desc' : 'asc' };
}

async function allaPoster(namn, sort) {
  const p = new URLSearchParams();
  const o = ordning(sort);
  if (o) { p.set('order', o.falt); p.set('order_dir', o.dir); }
  const ut = [];
  for (let offset = 0; ; offset += 1000) {
    p.set('limit', '1000');
    p.set('offset', String(offset));
    const svar = await anrop(`data/${encodeURIComponent(namn)}?${p}`);
    const poster = (svar && svar.records) || [];
    ut.push(...poster.map(platta));
    if (poster.length < 1000) return ut;
  }
}

async function enPost(namn, id) {
  return platta(await anrop(`data/${encodeURIComponent(namn)}/${encodeURIComponent(id)}`));
}

const _entiteter = {};
function entitet(namn) {
  if (_entiteter[namn]) return _entiteter[namn];
  const vag = `data/${encodeURIComponent(namn)}`;
  const e = {
    async list(sort, limit, skip) {
      const alla = await allaPoster(namn, sort);
      return alla.slice(skip || 0, limit ? (skip || 0) + limit : undefined);
    },
    async filter(fraga, sort, limit, skip) {
      const alla = (await allaPoster(namn, sort)).filter((p) => stammer(p, fraga));
      return alla.slice(skip || 0, limit ? (skip || 0) + limit : undefined);
    },
    get: (id) => enPost(namn, id),
    async create(data) {
      const ny = rensa(data);
      if (ny.created_by === undefined) {
        try { ny.created_by = (await formai.auth.me()).email; } catch { /* inte inloggad */ }
      }
      return platta(await anrop(vag, { method: 'POST', body: ny }));
    },
    async bulkCreate(lista) {
      const ut = [];
      for (let i = 0; i < (lista || []).length; i += 100) {
        const del = lista.slice(i, i + 100).map(rensa);
        const svar = await anrop('data/_batch', {
          method: 'POST',
          body: { operationer: del.map((d) => ({ op: 'skapa', samling: namn, data: d })) },
        });
        (svar?.resultat || []).forEach((r, j) => ut.push({ ...del[j], id: r.id }));
      }
      return ut;
    },
    async update(id, andringar) {
      let nu;
      try {
        nu = await anrop(`${vag}/${encodeURIComponent(id)}`);
      } catch (fel) {
        // Användaren saknar ännu en egen post i User (id = e-posten): skapa den.
        if (fel.status === 404 && namn === 'User' && String(id).includes('@')) {
          _jag = null;
          return e.create({ email: id, ...andringar });
        }
        throw fel;
      }
      const data = { ...(nu?.data || {}), ...rensa(andringar) };
      if (namn === 'User') _jag = null;
      return platta(await anrop(`${vag}/${encodeURIComponent(id)}`, { method: 'PUT', body: data }));
    },
    async delete(id) {
      await anrop(`${vag}/${encodeURIComponent(id)}`, { method: 'DELETE' });
      return { id };
    },
    async deleteMany(fraga) {
      const bort = await e.filter(fraga);
      for (const p of bort) await e.delete(p.id);
      return { deleted: bort.length };
    },
    // Realtid finns inte: sidan hämtar listan igen efter sina egna ändringar.
    subscribe: () => () => {},
    schema: async () => ({}),
  };
  _entiteter[namn] = e;
  return e;
}

// ---- Inloggningen: organisationens konto gäller redan, appen loggar aldrig in själv ----------------
// ./me ger { email, name, roller, hantera }. Appens egna fält om användaren (roll, team …)
// ligger i samlingen User, precis som hos Base44. Den som får hantera appen är admin.
let _jag = null;
async function hamtaJag() {
  const m = await anrop('me');
  if (!m || !m.email) {
    const fel = new Error('Du är inte inloggad. Ladda om sidan.');
    fel.status = 401;
    throw fel;
  }
  let egen = null;
  try {
    egen = (await entitet('User').filter({ email: m.email }))[0] || null;
    if (!egen) egen = platta(await anrop('data/User', { method: 'POST', body: { email: m.email, full_name: m.name, role: 'user' } }));
  } catch { /* samlingen User är valfri */ }
  return {
    ...(egen || {}),
    id: egen?.id || m.email,
    email: m.email,
    full_name: egen?.full_name || m.name,
    role: m.hantera ? 'admin' : (egen?.role || 'user'),
    roller: m.roller || [],
  };
}

const auth = {
  me() {
    if (!_jag) _jag = hamtaJag().catch((fel) => { _jag = null; throw fel; });
    return _jag;
  },
  async updateMe(andringar) {
    const jag = await auth.me();
    _jag = null;
    return entitet('User').update(jag.id || jag.email, andringar);
  },
  async isAuthenticated() {
    try { await auth.me(); return true; } catch { return false; }
  },
  // Utloggning sker i organisationens inloggning, inte i appen. Gå till appens startsida.
  logout() { window.location.href = BAS; },
  redirectToLogin() { console.warn('FormA(I): organisationens inloggning gäller redan.'); },
  setToken() {},
  // Äldre appar använder auth-objektet som entiteten User (User.list(), User.update(id, …)).
  list: (...a) => entitet('User').list(...a),
  filter: (...a) => entitet('User').filter(...a),
  get: (id) => entitet('User').get(id),
  update: (id, data) => entitet('User').update(id, data),
  delete: (id) => entitet('User').delete(id),
};

// ---- Integrationer ------------------------------------------------------------------
function tolkaJson(text) {
  const t = String(text || '').replace(/^\s*```(?:json)?/i, '').replace(/```\s*$/, '').trim();
  try { return JSON.parse(t); } catch { /* leta upp objektet i texten */ }
  const start = t.search(/[[{]/);
  const slut = Math.max(t.lastIndexOf('}'), t.lastIndexOf(']'));
  return JSON.parse(t.slice(start, slut + 1));
}

async function fragaAI(prompt, schema) {
  const text = schema
    ? `${prompt}\n\nSvara ENDAST med JSON (inga förklaringar) enligt detta JSON Schema:\n${JSON.stringify(schema)}`
    : prompt;
  const svar = await anrop('ai/chat', { method: 'POST', body: { messages: [{ role: 'user', content: text }] } });
  const innehall = svar?.choices?.[0]?.message?.content ?? '';
  return schema ? tolkaJson(innehall) : innehall;
}

const Core = {
  // Klassen styr modellen; appen väljer aldrig modell eller leverantör.
  InvokeLLM: ({ prompt, response_json_schema } = {}) => fragaAI(prompt, response_json_schema),
  async UploadFile({ file } = {}) {
    const namn = file?.name || 'fil';
    const svar = await anrop('files', {
      method: 'POST',
      body: file,
      headers: {
        'X-Filename': /^[\x20-\x7e]*$/.test(namn) ? namn : encodeURIComponent(namn),
        'Content-Type': file?.type || 'application/octet-stream',
      },
    });
    return { file_url: `./files/${svar.id}`, file_id: svar.id };
  },
  UploadPrivateFile: (a) => Core.UploadFile(a).then((r) => ({ file_uri: r.file_url })),
  CreateFileSignedUrl: async ({ file_uri } = {}) => ({ signed_url: file_uri }),
  // Mejl går genom plattformens påminnelser, med dagens datum.
  async SendEmail({ to, subject, body } = {}) {
    await anrop('paminnelser', {
      method: 'POST',
      body: { till: to, amne: subject || '', text: body || '', nar: new Date().toISOString().slice(0, 10) },
    });
    return { status: 'skickat' };
  },
  async ExtractDataFromUploadedFile({ file_url, json_schema } = {}) {
    try {
      const r = await fetch(new URL(file_url, BAS).toString(), { credentials: 'same-origin' });
      const text = (await r.text()).slice(0, 60000);
      const output = await fragaAI(`Plocka ut uppgifterna ur filen nedan.\n\n${text}`, json_schema);
      return { status: 'success', output };
    } catch (fel) {
      return { status: 'error', details: fel.message };
    }
  },
  async SendSMS() { throw new Error('SMS finns inte i FormA(I).'); },
  async GenerateImage() { throw new Error('Bilder kan inte skapas av appar i FormA(I).'); },
};

const saknas = (vad) => new Proxy({}, {
  get: (_, namn) => (typeof namn === 'string' && namn !== 'then'
    ? async () => { throw new Error(`${vad} ${namn} finns inte i FormA(I).`); }
    : undefined),
});

export const formai = {
  entities: new Proxy({}, {
    get: (_, namn) => (typeof namn === 'string' && namn !== 'then' ? entitet(namn) : undefined),
  }),
  auth,
  integrations: new Proxy({ Core }, {
    get: (mal, namn) => (namn in mal ? mal[namn] : typeof namn === 'string' && namn !== 'then' ? saknas('Integrationen') : undefined),
  }),
  functions: { invoke: async (namn) => { throw new Error(`Serverfunktionen ${namn} är inte flyttad till FormA(I).`); } },
  agents: saknas('Agenten'),
  appLogs: { logUserInApp: async () => {} },
};
formai.asServiceRole = formai;
export default formai;
"""

AUTHCONTEXT = r"""import React, { createContext, useState, useContext, useEffect } from 'react';
import { formai } from '__KLIENT__';

// FormA(I): organisationens inloggning gäller redan, så appen loggar aldrig in själv. Vem som är
// inloggad kommer från ./me (via formai.auth.me()). Samma värden som förut, så att sidorna
// fungerar oförändrade.
const AuthContext = createContext();

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [isLoadingAuth, setIsLoadingAuth] = useState(true);
  const [authError, setAuthError] = useState(null);

  const checkAppState = async () => {
    setIsLoadingAuth(true);
    setAuthError(null);
    try {
      const jag = await formai.auth.me();
      setUser(jag);
      setIsAuthenticated(true);
    } catch (error) {
      setUser(null);
      setIsAuthenticated(false);
      setAuthError({ type: 'unknown', message: error.message || 'Kunde inte läsa vem du är. Ladda om sidan.' });
    } finally {
      setIsLoadingAuth(false);
    }
  };

  useEffect(() => {
    checkAppState();
  }, []);

  const logout = () => formai.auth.logout();
  const navigateToLogin = () => formai.auth.redirectToLogin();

  return (
    <AuthContext.Provider value={{
      user,
      isAuthenticated,
      isLoadingAuth,
      isLoadingPublicSettings: false,
      authError,
      appPublicSettings: null,
      logout,
      navigateToLogin,
      checkAppState
    }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
"""

APP_PARAMS = """// FormA(I): Base44:s app-parametrar (app-id, token, server) behövs inte längre.
// Appen pratar bara med sin egen server, och inloggningen är organisationens.
export const appParams = {
  appId: null,
  serverUrl: null,
  token: null,
  fromUrl: typeof window === 'undefined' ? '' : window.location.href,
  functionsVersion: null,
};
"""


def _relativ_import(fran: str, till: str) -> str:
    """Importsökväg från filen `fran` till modulen `till` (utan filändelse)."""
    r = posixpath.relpath(posixpath.splitext(till)[0], posixpath.dirname(fran) or ".")
    return r if r.startswith(".") else "./" + r


def _ar_base44(filer: dict[str, str]) -> bool:
    try:
        pkg = json.loads(filer.get("package.json") or "{}")
    except ValueError:
        pkg = {}
    beroenden = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    return any(k.startswith("@base44/") for k in beroenden) or any(
        "@base44/sdk" in t for p, t in filer.items() if p.endswith(_KOD) and not p.startswith(_HOPPA))


def _jsonc(text: str):
    """JSON med kommentarer och avslutande komman (Base44:s .jsonc)."""
    ut, i, i_strang = [], 0, False
    while i < len(text):
        c = text[i]
        if i_strang:
            ut.append(c)
            if c == "\\" and i + 1 < len(text):
                ut.append(text[i + 1])
                i += 1
            elif c == '"':
                i_strang = False
        elif c == '"':
            i_strang = True
            ut.append(c)
        elif text.startswith("//", i):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            slut = text.find("*/", i + 2)
            i = len(text) if slut < 0 else slut + 2
            continue
        else:
            ut.append(c)
        i += 1
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(ut)))


_SCHEMAKATALOGER = ("base44/entities/", "entities/", "src/entities/")


def datamodell_fran_entiteter(filer: dict[str, str]) -> dict | None:
    """Base44:s entitetsscheman (JSON Schema) → formai-datamodell.json.

    Försiktigt: tal blir `valfri` (formulär skickar ofta "3" som text, och en strängare regel
    än Base44:s hade stoppat sparningar som fungerade förut), User får inga krav (posten
    skapas av klienten vid första besöket med bara e-post och namn). Standardvärden följer
    med, eftersom koden kan räkna med att Base44 fyllde i dem."""
    samlingar: dict[str, dict] = {}
    for p, t in sorted(filer.items()):
        if not p.startswith(_SCHEMAKATALOGER) or p.count("/") > 2:
            continue
        try:
            schema = _jsonc(t)
        except ValueError:
            continue
        if not isinstance(schema, dict) or not isinstance(schema.get("properties"), dict):
            continue
        namn = str(schema.get("name") or posixpath.splitext(posixpath.basename(p))[0])
        if not re.fullmatch(r"[A-Za-z0-9_]+", namn):
            continue
        krav = set(schema.get("required") or []) if namn != "User" else set()
        falt = {}
        for f, regel in list(schema["properties"].items())[:100]:
            if not re.fullmatch(r"[A-Za-z0-9_]+", f) or not isinstance(regel, dict):
                continue
            typ = {"string": "text", "boolean": "bool", "array": "lista", "object": "objekt"}.get(
                regel.get("type"), "valfri")
            if typ == "text" and regel.get("format") in ("date", "date-time"):
                typ = "datum"
            r: dict = {"typ": typ}
            if f in krav:
                r["krav"] = True
            if isinstance(regel.get("enum"), list) and regel["enum"] and typ == "text":
                r["val"] = regel["enum"][:100]
            if "default" in regel and isinstance(regel["default"], (str, int, float, bool)):
                r["standard"] = regel["default"]
            falt[f] = r
        if falt:
            samlingar[namn] = {"falt": falt}
    return {"samlingar": samlingar} if samlingar else None


def _vite_utan_base44(kod: str) -> str:
    """Ta bort @base44/vite-plugin ur vite.config och ge '@' samma betydelse som pluginet gav."""
    kod = re.sub(r"^\s*import\s+\w+\s+from\s+['\"]@base44/vite-plugin['\"];?[ \t]*\r?\n", "", kod, flags=re.M)
    m = re.search(r"\bbase44\s*\(", kod)
    if m:
        djup, i = 0, m.end() - 1
        while i < len(kod):
            djup += {"(": 1, ")": -1}.get(kod[i], 0)
            if djup == 0:
                break
            i += 1
        slut = i + 1
        efter = re.match(r"\s*,?[ \t]*\r?\n?", kod[slut:])
        borjan = kod.rfind("\n", 0, m.start()) + 1
        if kod[borjan:m.start()].strip():
            borjan = m.start()
        kod = kod[:borjan] + kod[slut + (efter.end() if efter else 0):]
    if "alias" not in kod and "defineConfig({" in kod:
        kod = kod.replace(
            "defineConfig({",
            "defineConfig({\n  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },", 1)
        kod = "import { fileURLToPath, URL } from 'node:url'\n" + kod
    return kod


def grund(filer: dict[str, str], titel: str = "") -> dict[str, str]:
    """De deterministiska ändringarna. {sökväg: nytt innehåll}; tomt = inget att göra.

    Bara läsning och textändringar. Inget skrivs här: gränssnittet lägger filerna i arbetsytan
    och bygger som vanligt (utkast, klassning, kodgranskning, versioner)."""
    ut: dict[str, str] = {}

    def satt(p: str, t: str) -> None:
        if filer.get(p) != t:
            ut[p] = t

    # Bilder på den gamla plattformens lagring (gäller alla appar, inte bara Base44).
    for p, t in filer.items():
        if p.endswith(_KOD + (".html", ".css")) and not p.startswith(_HOPPA) and _EXTERN_BILD.search(t):
            satt(p, _EXTERN_BILD.sub(lambda m: f"./bilder/{m.group(1)}", t))

    if not _ar_base44(filer):
        return ut
    nu = lambda p: ut.get(p, filer.get(p))  # noqa: E731

    gammal_klient = next((p for p in filer if posixpath.basename(p) in ("base44Client.js", "base44Client.ts")), None)
    klient = posixpath.join(posixpath.dirname(gammal_klient), "formaiClient.js") if gammal_klient else "src/api/formaiClient.js"
    satt(klient, FORMAI_KLIENT)
    if gammal_klient:
        # Kvar för den som importerar den gamla sökvägen; anropen går ändå till FormA(I).
        satt(gammal_klient, "// FormA(I): appens backend finns i formaiClient.js.\n"
                            "export { formai as base44 } from './formaiClient';\n")

    for p in list(filer):
        if not p.endswith(_KOD) or p.startswith(_HOPPA) or p in (klient, gammal_klient):
            continue
        t = nu(p)
        if not _IMPORT_KLIENT.search(t):
            continue
        t = _IMPORT_KLIENT.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}formaiClient{m.group(2)}", t)
        satt(p, _IDENT.sub("formai", t))

    # AuthContext efter Base44:s mall (läser app-params och @base44/sdk).
    for p in filer:
        if posixpath.basename(p) in ("AuthContext.jsx", "AuthContext.js", "AuthContext.tsx"):
            t = filer[p]
            if ("@base44/sdk" in t or "app-params" in t) and "AuthProvider" in t and "useAuth" in t:
                satt(p, AUTHCONTEXT.replace("__KLIENT__", _relativ_import(p, klient)))
    for p in filer:
        if posixpath.basename(p) in ("app-params.js", "app-params.ts") and "base44" in filer[p]:
            satt(p, APP_PARAMS)

    # Paketen och vite-pluginet.
    try:
        pkg = json.loads(filer.get("package.json") or "{}")
    except ValueError:
        pkg = None
    if isinstance(pkg, dict):
        andrad = False
        for k in ("dependencies", "devDependencies"):
            for namn in [n for n in (pkg.get(k) or {}) if n.startswith("@base44/")]:
                del pkg[k][namn]
                andrad = True
        if andrad:
            satt("package.json", json.dumps(pkg, ensure_ascii=False, indent=2) + "\n")
    for p in ("vite.config.js", "vite.config.mjs", "vite.config.ts"):
        if p in filer and "@base44/vite-plugin" in filer[p]:
            satt(p, _vite_utan_base44(filer[p]))

    if "index.html" in filer:
        t = _BASE44_LANK.sub("", nu("index.html"))
        if titel:
            t = re.sub(r"<title>\s*Base44 APP\s*</title>", f"<title>{titel}</title>", t)
        satt("index.html", t)

    if "formai-datamodell.json" not in filer:
        modell = datamodell_fran_entiteter(filer)
        if modell:
            satt("formai-datamodell.json", json.dumps(modell, ensure_ascii=False, indent=2) + "\n")
    return ut


# ---------------------------------------------------------------- AI-stegen
# Tecken källkod per steg. Svaret måste rymma varje fil i sin helhet: den lokala modellen har
# 16k tokens svar (generate.BUILD_MAX_TOKENS_BY_MODEL), och kod är ~3 tecken per token. 24 000
# tecken in ger plats för samma mängd ut med marginal. Molnmodellerna har 48k tokens svar.
STEG_TECKEN = {"lokal": 24_000, "moln": 120_000}
STEG_FILER = {"lokal": 12, "moln": 60}

# Datalagret: klienter och API-moduler, och i Replit-appar datahookarna (src/hooks/use-classes.ts)
# och vägbeskrivningarna i shared/ (church-connect, 2026-11-24).
_DATALAGER = re.compile(r"(^|/)(api|integrations|services|firebase|supabase|shared)(/|\.)|(^|/)lib/(?!.*(auth|login))[^/]*"
                        r"(client|supabase|firebase|queryClient|query-client|api|db|data)[^/]*$"
                        r"|(^|/)hooks/(?!.*(auth|login|session|user))[^/]+$", re.I)
_INLOGGNING = re.compile(r"auth|login|logout|signin|signup|sign-in|sign-up|register|session|protected|app-params",
                         re.I)

RUBRIK = {
    "datalager": "Datalagret",
    "inloggning": "Inloggningen",
    "sidor": "Sidorna",
}
_UPPDRAG = {
    "datalager": (
        "Skriv om datalagret till FormA(I):s egen databas (./data), filer till ./files och AI-anrop "
        "till ./ai/chat. Behåll SAMMA exporterade funktioner, namn och svarsformer, så att sidorna "
        "som använder modulerna fungerar utan att ändras."),
    "inloggning": (
        "Skriv om inloggningen till organisationens konto: läs GET ./me ({ email, name }). Behåll SAMMA "
        "exporter och samma form på värdena (user, isAuthenticated, isLoading …), så att sidorna "
        "inte behöver ändras. Inloggnings- och registreringssidor leder till startsidan."),
    "sidor": (
        "Byt BARA anropen till den gamla backenden mot ./data, ./me, ./files och ./ai/chat (eller "
        "mot appens egna moduler i src/lib/ och src/api/ om de redan gör det). Ändra inget annat i "
        "filerna: utseende, texter och logik står kvar."),
}


_PAKET = (" Ta till sist bort de externa paketen ur package.json, men bara de som ingen fil i appen "
          "importerar längre.")


def _typ_for(p: str) -> str:
    if p == "package.json" or _DATALAGER.search(p):
        return "datalager"
    if _INLOGGNING.search(posixpath.basename(p)) or "/auth/" in p:
        return "inloggning"
    return "sidor"


def ai_steg(filer: dict[str, str], lage: str = "lokal") -> list[dict]:
    """Filerna som fortfarande använder en extern backend, i steg som ryms i modellen."""
    per_fil = backend_per_fil(filer)
    tak, max_filer = STEG_TECKEN.get(lage, STEG_TECKEN["lokal"]), STEG_FILER.get(lage, STEG_FILER["lokal"])
    grupper: dict[str, list[str]] = {"datalager": [], "inloggning": [], "sidor": []}
    for p in sorted(per_fil, key=lambda x: (x.count("/"), x)):
        grupper[_typ_for(p)].append(p)
    grupper["datalager"] = [p for p in grupper["datalager"] if p != "package.json"]
    steg: list[dict] = []
    for typ in ("datalager", "inloggning", "sidor"):
        omgang: list[str] = []
        storlek = 0
        for p in grupper[typ]:
            n = len(filer.get(p) or "")
            if omgang and (storlek + n > tak or len(omgang) >= max_filer):
                steg.append({"typ": typ, "filer": omgang})
                omgang, storlek = [], 0
            omgang.append(p)
            storlek += n
        if omgang:
            steg.append({"typ": typ, "filer": omgang})
    # Paketen tas bort i SISTA steget, när ingen kod längre använder dem. I första steget bröt
    # det bygget: klienten importerade fortfarande drizzle-orm (church-connect, 2026-11-24).
    pkg = filer.get("package.json") or ""
    if steg and re.search(r'"(@supabase/supabase-js|firebase|@base44/sdk|@google/genai|'
                          r'@google/generative-ai|openai|@anthropic-ai/sdk|express)"', pkg):
        steg[-1]["filer"].append("package.json")
    antal = {t: sum(1 for s in steg if s["typ"] == t) for t in RUBRIK}
    nr = {t: 0 for t in RUBRIK}
    for s in steg:
        nr[s["typ"]] += 1
        s["rubrik"] = RUBRIK[s["typ"]] + (f" ({nr[s['typ']]} av {antal[s['typ']]})" if antal[s["typ"]] > 1 else "")
        s["tecken"] = sum(len(filer.get(p) or "") for p in s["filer"])
        s["backends"] = sorted({b for p in s["filer"] for b in per_fil.get(p, [])})
    return steg


def steg_prompt(steg: dict, nr: int, totalt: int) -> str:
    filer = ", ".join(steg["filer"])
    return (f"Flytta in backend till FormA(I), steg {nr} av {totalt}: {steg['rubrik'].lower()}. "
            f"{_UPPDRAG[steg['typ']]}{_PAKET if 'package.json' in steg['filer'] else ''} "
            f"Du ser bara filerna i det här steget ({filer}). Skriv ut VARJE "
            "fil du ändrar i sin helhet och rör inga andra filer; resten av appen flyttas i nästa steg. "
            "Följ receptet FLYTTA IN BACKEND.")


def plan(filer: dict[str, str], lage: str = "lokal", titel: str = "") -> dict:
    """Vad som återstår: grunden (om den har något att göra) och AI-stegen efter den."""
    per_fil = backend_per_fil(filer)
    g = grund(filer, titel)
    efter = {**filer, **g}
    steg = ai_steg(efter, lage)
    totalt = len(steg) + (1 if g else 0)
    ut_steg: list[dict] = []
    if g:
        ut_steg.append({"typ": "grund", "rubrik": "Byt den gamla plattformens klient mot FormA(I):s",
                        "filer": sorted(g), "tecken": 0, "backends": []})
    for i, s in enumerate(steg, start=len(ut_steg) + 1):
        ut_steg.append({**s, "prompt": steg_prompt(s, i, totalt)})
    bilder = sorted({m.group(1) for t in g.values() for m in re.finditer(r"\./bilder/([\w.-]+)", t)
                     if f"./bilder/{m.group(1)}" not in "".join(filer.values())})
    return {
        "backends": sorted({b for v in per_fil.values() for b in v}),
        "filer_med_backend": len(per_fil),
        "lage": lage,
        "steg": ut_steg,
        "bilder_att_ladda_upp": bilder,
    }


def plan_for_app(project_id: str, titel: str = "") -> dict:
    from . import nulage
    from ._common import _dataklass
    filer = dict(nulage.las_kallkod(project_id))
    # Allt som inte är öppet byggs av den lokala modellen (klassningens golv i generate.py).
    lage = "moln" if (_dataklass(project_id) or "") in ("öppen", "oppen") else "lokal"
    return plan(filer, lage, titel)


def grund_for_app(project_id: str, titel: str = "") -> dict[str, str]:
    from . import nulage
    return grund(dict(nulage.las_kallkod(project_id)), titel)
