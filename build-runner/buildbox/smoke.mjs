// Rök-test: serverar dist/ lokalt, laddar i headless Chromium, fångar runtime-fel vid
// sidladdning/init (blank skärm, odefinierade globaler, blockerade CDN-laddningar).
// Rader skrivs som "SMOKE-ERROR: ..." (app-sandbox parsar dem). Exit 1 vid fel.
import { chromium } from 'playwright';
import http from 'node:http';
import { readFile, stat } from 'node:fs/promises';
import { join, extname, sep } from 'node:path';

// axe-core bakas in i toolchain (offline). Saknas den (äldre byggbox) hoppar vi WCAG tyst.
const AXE_PATH = join(process.env.NODE_PATH || '/opt/toolchain/node_modules', 'axe-core', 'axe.min.js');

const DIST = join(process.cwd(), 'dist');
// Delade bibliotek, monterade read-only av build-runner (VENDOR_HOST_DIR). Saknas
// mounten finns katalogen inte och /app/_vendor/ svarar 404 — som före funktionen.
const VENDOR = process.env.VENDOR_DIR || '/vendor';
const WAIT = Number(process.env.SMOKE_WAIT_MS || 4000);
const MIME = { '.html':'text/html', '.js':'text/javascript', '.mjs':'text/javascript',
  '.css':'text/css', '.json':'application/json', '.svg':'image/svg+xml',
  '.png':'image/png', '.jpg':'image/jpeg', '.wasm':'application/wasm', '.map':'application/json' };

// Förväntade fel i ISOLERING (appen når inte gatewayen/datalagret härinne) — ignoreras.
// OBS: en 404 loggas av Chromium som en GENERISK, URL-lös console.error ("Failed to load
// resource ... 404"), så URL-mönstren nedan matchar inte den raden. Vi ignorerar därför den
// generiska raden här och fångar i stället äkta saknade resurser (med URL) i response-handlern,
// där /data//ai//app-vägar undantas. Annars faller varje app som läser ./data vid laddning
// (t.ex. formulär/enkät) orättvist — i drift proxas ./data/./ai under /app/<id>/.
const EXPECTED = [/\/ai\//, /\/data\//, /\/app\//, /\/me\b/, /\/files\b/, /\/extern\//, /\/rum\b/,
  /\/paminnelser\b/, /\/bevakning\b/, /\/fn\//, /\/api\//,/litellm/, /formai-data/,
  /Failed to fetch/i, /Network ?Error/i,/ERR_(NAME_NOT_RESOLVED|CONNECTION)/i,
  /Failed to load resource/i];
const expected = (s) => EXPECTED.some((re) => re.test(s || ''));

// Kända externa backends (2026-11-23, import från andra vibe coding-plattformar). En app från
// Lovable eller Bolt anropar Supabase när sidan laddas. Anropet når aldrig ut, varken här eller
// i drift (connect-src 'self'), så det kan inte läcka något. Det ska inte fälla bygget: appen
// blir ett utkast, och statusen säger vilken backend som behöver flyttas in till FormA(I)
// ("Flytta in backend"). Rader: "SMOKE-BACKEND: <namn>|<antal anrop>". Andra externa anrop är
// fel som förut.
const BACKENDS = [
  ['supabase', /\.supabase\.(co|in|net)$/],
  ['firebase', /(\.firebaseio\.com|^firestore\.googleapis\.com|^identitytoolkit\.googleapis\.com|^securetoken\.googleapis\.com|^firebasestorage\.googleapis\.com|\.firebaseapp\.com)$/],
  ['base44', /(^|\.)base44\.(com|app)$/],
  ['gemini', /^generativelanguage\.googleapis\.com$/],
  ['openai', /^api\.openai\.com$/],
  ['anthropic', /^api\.anthropic\.com$/],
];
const backends = new Map();
let lamnadeTill = null;   // backend som sidan försökte navigera till (inloggning)
function backend(u) {
  try {
    const h = new URL(u).hostname;
    const b = BACKENDS.find(([, re]) => re.test(h));
    return b ? b[0] : null;
  } catch { return null; }
}

const server = http.createServer(async (req, res) => {
  // Spegla driftbeteendet: i drift proxas ./data//ai under /app/<id>/ och en GET mot
  // en ännu icke-seedad nyckel ger 200 + null (förstagång), inte 404. Här i isolering
  // svarar vi likadant så att en app som läser sin data vid start får giltig JSON (null)
  // i stället för en 404 vars text-body får res.json() att kasta — vilket annars fäller
  // bygget orättvist. (Tidigare ignorerades 404:n bara; nu undviker vi felkällan helt.)
  const path0 = req.url.split('?')[0];
  // Identitet: i drift finns ALLTID en inloggad användare (Zero Trust) → ./me ger ett riktigt
  // {email,name}. Svara därför med en DUMMY-identitet (inte null) så att appar som gatar sin
  // rendering på identitet (t.ex. "Hej {name}") faktiskt renderar i rök-testet, precis som i
  // drift. Null förr → identitets-appar visade tom sida och föll orättvist.
  if (/^\/me(\/|$)/.test(path0)) {
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end('{"email":"test.anvandare@kommun.example","name":"Test Testsson"}');
    return;
  }
  // Fillagring: ./files (lista) → tom; en enskild ./files/<id> → tom 200 (ingen 404-krasch).
  if (/^\/files(\/|$)/.test(path0)) {
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end('{"files":[]}');
    return;
  }
  // Plattformens övriga vägar (2026-11-22, demomallen Utedagen föll här): ./rum, ./paminnelser
  // och ./bevakning svarar i drift med tomma listor för en ny användare; ./extern når ingen
  // källa härinne och svarar som när källan inte svarar (503 + detail) – det appen redan är
  // instruerad att visa som ett vänligt fel. Förut gav alla fyra 404 med text och bygget föll.
  if (/^\/rum(\/|$)/.test(path0)) {
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(path0 === '/rum' || path0 === '/rum/' ? '{"rum":[],"jag":"test.anvandare@kommun.example"}' : 'null');
    return;
  }
  if (/^\/paminnelser(\/|$)/.test(path0)) {
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end('{"paminnelser":[]}');
    return;
  }
  if (/^\/bevakning(\/|$)/.test(path0)) {
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end('{"bevakningar":[]}');
    return;
  }
  if (/^\/extern(\/|$)/.test(path0)) {
    res.writeHead(503, { 'content-type': 'application/json' });
    res.end('{"detail":"Källan svarar inte just nu."}');
    return;
  }
  // Serverfunktioner (./fn/<namn>, 2026-11-22) körs inte i rök-testet: de behöver plattformen.
  // Svaret är det appen ska tåla i drift när servern är upptagen (503 + detail). Själva
  // serverkoden syntaxkontrolleras i build.sh.
  if (/^\/fn(\/|$)/.test(path0)) {
    res.writeHead(503, { 'content-type': 'application/json' });
    res.end('{"detail":"Serverfunktionen körs inte i rök-testet."}');
    return;
  }
  // En egen server (Replit-exporter m.fl., 2026-11-23): klienten anropar /api/... på sin egen
  // origin, och där fanns appens Express-server. Den körs aldrig i FormA(I). Anropen räknas som
  // backend "express" (se BACKENDS) och svarar som en server som inte finns, så att bygget blir
  // ett utkast och statusen föreslår "Flytta in backend".
  if (/^\/api(\/|$)/.test(path0)) {
    backends.set('express', (backends.get('express') || 0) + 1);
    res.writeHead(503, { 'content-type': 'application/json' });
    res.end('{"message":"Appens gamla server finns inte i FormA(I)."}');
    return;
  }
  // Lista en samling (GET ./data/<samling>, 2026-12-11): i drift svarar formai-data ALLTID
  // { records: [...] } — en tom samling ger { records: [] }, aldrig null (main.py list_records).
  // Bara en enskild post som saknas blir 404 → null i app-sandbox (runtime.py data_proxy).
  // Förut fick listan också null, och appar som skriver `data.records ?? []` (riktigt i drift)
  // föll i rök-testet med "Cannot read properties of null (reading 'records')" — modellprovet
  // på testservern visade det hos fyra av sex modeller.
  if (req.method === 'GET' && /^\/data\/[^/_][^/]*\/?$/.test(path0)) {
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end('{"records":[]}');
    return;
  }
  if (/^\/(data|ai)(\/|$)/.test(path0)) {
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end('null');
    return;
  }
  // Delade bibliotek: i drift serveras /app/_vendor/... av app-sandbox på appens egen
  // origin. Speglas här, annars 404:ar t.ex. GeoGebras deployggb.js, globalen blir
  // undefined och sidan kastar ReferenceError — ett fel som bara finns i byggmiljön.
  // Saknas mounten svarar vi 404 som förut; ett bygge ska inte falla på att servern
  // glömt hämta paketet, men appen får då inte heller ett falskt godkännande.
  if (path0.startsWith('/app/_vendor/')) {
    try {
      const rel = decodeURIComponent(path0.slice('/app/_vendor/'.length));
      const p = join(VENDOR, rel);
      if (!p.startsWith(VENDOR + sep)) throw new Error('utanför /vendor');
      res.writeHead(200, { 'content-type': MIME[extname(p)] || 'application/octet-stream' });
      res.end(await readFile(p));
    } catch { res.writeHead(404); res.end('not found'); }
    return;
  }
  try {
    let p = join(DIST, decodeURIComponent(path0));
    if ((await stat(p)).isDirectory()) p = join(p, 'index.html');
    res.writeHead(200, { 'content-type': MIME[extname(p)] || 'application/octet-stream' });
    res.end(await readFile(p));
  } catch {
    // SPA-reserven, som i drift (runtime.py _servera_fran): en väg utan filändelse
    // (/Onboarding i en Base44-app med BrowserRouter) får index.html. En saknad fil med
    // ändelse (en JS-chunk, en bild) är fortfarande ett fel. Migdalor föll här 2026-11-24.
    if (!extname(path0)) {
      try {
        const html = await readFile(join(DIST, 'index.html'));
        res.writeHead(200, { 'content-type': MIME['.html'] || 'text/html' });
        res.end(html);
        return;
      } catch { /* ingen index.html: 404 nedan */ }
    }
    res.writeHead(404); res.end('not found');
  }
});

const errors = [];
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const port = server.address().port;
const browser = await chromium.launch({ args: ['--no-sandbox'] });
const page = await browser.newPage();

// T-4, andra delen (2026-11-22): build-net saknar internet. Externa anrop avbryts direkt i
// stället för att vänta på DNS eller en tidsgräns, så att sidan laddar lika snabbt som förut.
// Typsnitt, stilmallar, bilder och media från andra värdar tillåts av öppna lanens CSP och
// kan inte få appen att krascha; att de inte laddas här ska inte fälla bygget (mätt före
// bytet: 20 appar länkar Google Fonts). Skript och anrop är 'self' i drift (script-src och
// connect-src), så ett externt skript eller anrop räknas fortfarande som fel nedan.
const OFARLIGA_TYPER = new Set(['image', 'font', 'stylesheet', 'media']);
const lokal = (u) => !/^https?:\/\//.test(u) || u.startsWith(`http://127.0.0.1:${port}/`);
await page.route('**/*', (route) =>
  lokal(route.request().url()) ? route.continue() : route.abort('internetdisconnected'));

page.on('pageerror', (e) => { const m = e.message || String(e); if (!expected(m)) errors.push('Ohanterat undantag: ' + m); });
page.on('console', (msg) => { if (msg.type() === 'error') { const t = msg.text(); if (!expected(t)) errors.push('console.error: ' + t); } });
// HTTP-statusfel (4xx/5xx) fångas här MED url, så äkta saknade resurser (t.ex. en saknad
// JS-chunk eller bild) fäller bygget — men förväntade ./data//ai//app-404:er undantas.
page.on('response', (resp) => {
  // Bara appens EGNA (main-frame) anrop kan fälla bygget. Inbäddade iframes (Spotify/YouTube/
  // kartor i öppna lanen) laddar sitt eget innehåll i en sub-frame och gör interna nätanrop som
  // ändå failar i den offline-byggboxen → de ska inte räknas som appfel.
  if (resp.frame() !== page.mainFrame()) return;
  const st = resp.status();
  if (st >= 400 && !expected(resp.url())) errors.push(`Resurs saknas (HTTP ${st}): ${resp.url()}`);
});
page.on('requestfailed', (req) => {
  if (req.frame() !== page.mainFrame()) return;  // se response-handlern: ignorera embeds interna anrop
  if (OFARLIGA_TYPER.has(req.resourceType())) return;  // typsnitt/bilder utifrån: se page.route ovan
  const u = req.url();
  const b = backend(u);
  if (b) {   // se BACKENDS ovan
    backends.set(b, (backends.get(b) || 0) + 1);
    // Sidan försökte gå till backendens inloggning (t.ex. Base44, Firebase). Då blir sidan tom
    // här; det är backenden som ska flyttas in, inte ett fel i appen.
    if (req.isNavigationRequest()) lamnadeTill = b;
    return;
  }
  if (/^https?:\/\//.test(u) && !u.includes(`127.0.0.1:${port}`) && !expected(u))
    errors.push('Blockerad extern resurs (appen saknar internet): ' + u);  // fångar CDN-mönstret (#16)
});

try {
  await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: 'load', timeout: 15000 });
  await page.waitForTimeout(WAIT);                 // låt init-koden köra klart
  const empty = await page.evaluate(() => {
    const el = document.getElementById('root') || document.getElementById('app') || document.body;
    return !el || el.innerHTML.trim().length === 0;
  });
  if (empty && errors.length === 0 && !lamnadeTill) errors.push('Appen renderade en tom sida (inget innehåll i root/app).');

  // WCAG-granskning (risk 13): kör axe-core i sidan. ICKE-blockerande — påverkar inte exit.
  // En rad per överträdelse-typ, grupperad på allvarlighetsgrad: "SMOKE-A11Y: <impact>|<id>|<help>".
  // Kördes axe utan fynd → "SMOKE-A11Y: none" (så app-sandbox vet att granskningen faktiskt gick).
  if (errors.length === 0) {
    try {
      const axeSrc = await readFile(AXE_PATH, 'utf8');
      await page.addScriptTag({ content: axeSrc });
      const res = await page.evaluate(async () => {
        // eslint-disable-next-line no-undef
        // preload: false – annars hämtar axe externa stilmallar (t.ex. Google Fonts) med XHR.
        // Byggnätet saknar internet (#172), XHR:en föll och räknades som appfel, så varje app
        // med Google Fonts föll i rök-testet fast granskningen ska vara icke-blockerande.
        const r = await axe.run(document, { resultTypes: ['violations'], preload: false });
        return r.violations.map((v) => ({ impact: v.impact, id: v.id, help: v.help }));
      });
      if (!res.length) console.log('SMOKE-A11Y: none');
      for (const v of res) console.log(`SMOKE-A11Y: ${v.impact || 'minor'}|${v.id}|${(v.help || '').replace(/[\r\n|]+/g, ' ')}`);
    } catch { /* axe saknas eller kunde inte köras → hoppa WCAG tyst (icke-blockerande) */ }
  }
} catch (e) {
  errors.push('Sidan kunde inte laddas: ' + (e.message || String(e)));
} finally {
  await browser.close(); server.close();
}

for (const [b, n] of backends) console.log(`SMOKE-BACKEND: ${b}|${n}`);
for (const e of errors) console.log('SMOKE-ERROR: ' + e);
process.exit(errors.length ? 1 : 0);
