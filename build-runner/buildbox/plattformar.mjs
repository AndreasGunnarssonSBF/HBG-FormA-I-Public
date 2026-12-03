// Anpassar JOBBKATALOGEN (en kopia, aldrig appens källkod) för appar som exporterats från andra
// vibe coding-plattformar, så att de byggs med Vite här (2026-11-23, PLAN_import_andra_plattformar).
// Varje fall gäller under snäva villkor så att andra appar byggs exakt som förut. CRA och Next.js
// rör aldrig en app som har en egen vite.config. Replit, Base44 och SWC (Lovable) beskrivs vid
// sina funktioner längre ned.
//
// 1. Create React App (react-scripts, t.ex. äldre exporter från ChatGPT och andra verktyg):
//    index.html ligger i public/ med %PUBLIC_URL% och %REACT_APP_*%, JSX skrivs i .js-filer och
//    koden läser process.env.REACT_APP_*. Här skrivs en index.html i roten, en vite.config.mjs
//    som tolkar JSX i src/**/*.js och ersätter process.env med värdena från .env, och public/
//    index.html tas bort ur kopian (vite skulle annars kopiera den över den byggda sidan).
//
// 2. Next.js (t.ex. v0 från Vercel), för sidor som körs i webbläsaren: app/**/page.* (och
//    pages/**) blir vägar i en HashRouter, app/layout.* blir ramen utan <html>/<body>, och
//    next/link, next/image, next/navigation, next/font, next/head, next/script och next/dynamic
//    får enkla ersättare. `next` tas bort ur kopians beroenden (servern behövs inte och paketet
//    drar in plattformsbinärer). Serverdelar (app/api, server actions, async serverkomponenter)
//    fungerar inte i en webbapp. De flyttas in med "Flytta in backend" (fas 2).
import { existsSync, readFileSync, writeFileSync, mkdirSync, readdirSync, rmSync, lstatSync } from 'node:fs';
import { join, relative } from 'node:path';

const VITE_CONFIG = ['vite.config.js', 'vite.config.ts', 'vite.config.mjs', 'vite.config.cjs', 'vite.config.mts'];
const ENTRY = ['src/index.js', 'src/index.jsx', 'src/index.tsx', 'src/index.ts', 'src/main.js', 'src/main.jsx', 'src/main.tsx'];

function lasJson(p) { try { return JSON.parse(readFileSync(p, 'utf8')); } catch { return null; } }
function beroenden(pkg) { return { ...(pkg?.dependencies || {}), ...(pkg?.devDependencies || {}) }; }
function harViteConfig(rot) { return VITE_CONFIG.some((f) => existsSync(join(rot, f))); }

export function lasEnv(rot, prefix) {
  const ut = {};
  for (const fil of ['.env', '.env.production', '.env.local', '.env.production.local']) {
    const p = join(rot, fil);
    if (!existsSync(p)) continue;
    for (const rad of readFileSync(p, 'utf8').split(/\r?\n/)) {
      const m = rad.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/);
      if (!m || !m[1].startsWith(prefix)) continue;
      ut[m[1]] = m[2].replace(/^(['"])(.*)\1$/, '$2');
    }
  }
  return ut;
}

// ---------------------------------------------------------------- Create React App
export function arCra(rot) {
  const pkg = lasJson(join(rot, 'package.json'));
  return Boolean(pkg && beroenden(pkg)['react-scripts']) && !harViteConfig(rot);
}

export function anpassaCra(rot) {
  if (!arCra(rot)) return false;
  const entry = ENTRY.find((f) => existsSync(join(rot, f)));
  if (!entry) return false;
  const env = lasEnv(rot, 'REACT_APP_');
  const pub = join(rot, 'public', 'index.html');
  let html = existsSync(pub) ? readFileSync(pub, 'utf8')
    : '<!doctype html><html lang="sv"><head><meta charset="utf-8" /><title>App</title></head><body><div id="root"></div></body></html>';
  html = html.replace(/%PUBLIC_URL%\/?/g, './').replace(/%([A-Z0-9_]+)%/g, (hel, k) => (k in env ? env[k] : (k === 'NODE_ENV' ? 'production' : '')));
  html = html.replace(/<script\b[^>]*type=["']module["'][^>]*src=["'][^"']*src\/[^"']*["'][^>]*>\s*<\/script>/gi, '');
  html = html.replace(/<\/body>/i, `  <script type="module" src="/${entry}"></script>\n</body>`);
  writeFileSync(join(rot, 'index.html'), html);
  if (existsSync(pub)) rmSync(pub);
  const processEnv = JSON.stringify({ ...env, NODE_ENV: 'production', PUBLIC_URL: '.' });
  writeFileSync(join(rot, 'vite.config.mjs'), `// Skriven av FormA(I):s byggsteg för en Create React App-export (plattformar.mjs).
import { defineConfig, transformWithEsbuild } from 'vite';
import react from '@vitejs/plugin-react';

const jsxIJs = {
  name: 'formai-cra-jsx-i-js',
  enforce: 'pre',
  async transform(kod, id) {
    if (!/\\/src\\/.*\\.js$/.test(id.split('?')[0])) return null;
    return transformWithEsbuild(kod, id, { loader: 'jsx', jsx: 'automatic' });
  },
};

export default defineConfig({
  plugins: [jsxIJs, react()],
  define: { 'process.env': ${JSON.stringify(processEnv)} },
  build: { outDir: 'dist' },
});
`);
  console.log(`Create React App: byggs med vite (entry ${entry}, ${Object.keys(env).length} REACT_APP_-värden)`);
  return true;
}

// ---------------------------------------------------------------- SWC (Lovable m.fl.)
// @vitejs/plugin-react-swc laddar @swc/core, ett native-paket. Native-binärer kan inte laddas i
// byggboxen i drift ("Failed to load native binding"; jobbkatalogen tillåter inte det, se
// NATIVE_DEPS i appcheck.py). Lovable-exporter använder det, och lovable-tagger (bara för
// Lovables egen förhandsvisning). I kopian byts pluginet mot @vitejs/plugin-react, som gör samma
// sak med esbuild och Babel, och lovable-tagger blir en tom funktion.
export function anpassaSwc(rot) {
  const config = VITE_CONFIG.map((f) => join(rot, f)).find((p) => existsSync(p));
  if (!config) return false;
  let kod = readFileSync(config, 'utf8');
  const swc = /['"]@vitejs\/plugin-react-swc['"]/.test(kod);
  const tagger = /['"]lovable-tagger['"]/.test(kod);
  if (!swc && !tagger) return false;
  kod = kod.replace(/(['"])@vitejs\/plugin-react-swc\1/g, "'@vitejs/plugin-react'");
  kod = kod.replace(/^\s*import\s*\{\s*componentTagger\s*\}\s*from\s*['"]lovable-tagger['"];?\s*$/m,
    'const componentTagger = () => null;   // lovable-tagger: bara för Lovables förhandsvisning');
  writeFileSync(config, kod);
  const pkgP = join(rot, 'package.json');
  const pkg = lasJson(pkgP);
  if (pkg) {
    for (const k of ['dependencies', 'devDependencies']) {
      if (pkg[k]) { delete pkg[k]['@vitejs/plugin-react-swc']; delete pkg[k]['lovable-tagger']; delete pkg[k]['@swc/core']; }
    }
    pkg.devDependencies = pkg.devDependencies || {};
    if (!beroenden(pkg)['@vitejs/plugin-react']) pkg.devDependencies['@vitejs/plugin-react'] = '^4.3.4';
    writeFileSync(pkgP, JSON.stringify(pkg, null, 2));
    rmSync(join(rot, 'package-lock.json'), { force: true });
  }
  console.log(`vite: ${swc ? '@vitejs/plugin-react-swc → @vitejs/plugin-react' : ''}${swc && tagger ? ', ' : ''}${tagger ? 'lovable-tagger borttagen' : ''} (native-paket laddas inte i byggboxen)`);
  return true;
}

// ---------------------------------------------------------------- Next.js
export function arNext(rot) {
  const pkg = lasJson(join(rot, 'package.json'));
  if (!pkg || !beroenden(pkg).next || harViteConfig(rot)) return false;
  return ['app', 'src/app', 'pages', 'src/pages'].some((d) => existsSync(join(rot, d)));
}

function* filer(dir, djup = 0) {
  if (djup > 8 || !existsSync(dir)) return;
  for (const n of readdirSync(dir)) {
    if (n === 'node_modules' || n.startsWith('.')) continue;
    const p = join(dir, n);
    if (lstatSync(p).isDirectory()) yield* filer(p, djup + 1);
    else yield p;
  }
}

export function vagFranAppfil(rel) {
  // app/om/[id]/page.tsx -> /om/:id ; (grupp)-kataloger och @parallel försvinner
  const delar = rel.replace(/^(src\/)?app\//, '').split('/').slice(0, -1)
    .filter((d) => !/^\(.*\)$/.test(d) && !d.startsWith('@'))
    .map((d) => d.replace(/^\[\[?\.\.\.(.+?)\]?\]$/, '*').replace(/^\[(.+)\]$/, ':$1'));
  return '/' + delar.join('/');
}

export function vagFranPagesfil(rel) {
  // pages/om/[id].tsx -> /om/:id ; pages/index.tsx -> /
  let v = rel.replace(/^(src\/)?pages\//, '').replace(/\.(t|j)sx?$/, '');
  if (v === 'index') v = '';
  v = v.replace(/\/index$/, '');
  return '/' + v.split('/').filter(Boolean)
    .map((d) => d.replace(/^\[\[?\.\.\.(.+?)\]?\]$/, '*').replace(/^\[(.+)\]$/, ':$1')).join('/');
}

function tsAlias(rot) {
  for (const f of ['tsconfig.json', 'jsconfig.json']) {
    if (!existsSync(join(rot, f))) continue;
    const t = readFileSync(join(rot, f), 'utf8');
    const m = t.match(/"@\/\*"\s*:\s*\[\s*"\.\/?([^"*]*)\*?"/);
    if (m) return m[1].replace(/\/$/, '') || '.';
  }
  return existsSync(join(rot, 'src', 'app')) || existsSync(join(rot, 'src', 'pages')) ? 'src' : '.';
}

const SHIMS = {
  'link.jsx': `import React from 'react';
import { Link as RLink } from 'react-router-dom';
const extern = (h) => /^(https?:|mailto:|tel:|#)/.test(h);
const Link = React.forwardRef(function Link({ href, children, prefetch, replace, scroll, shallow, legacyBehavior, passHref, ...rest }, ref) {
  const h = typeof href === 'object' && href ? (href.pathname || '/') + (href.search || '') : String(href ?? '/');
  if (extern(h)) return <a ref={ref} href={h} {...rest}>{children}</a>;
  return <RLink ref={ref} to={h} replace={replace} {...rest}>{children}</RLink>;
});
export default Link;
`,
  'image.jsx': `import React from 'react';
const Image = React.forwardRef(function Image({ src, alt = '', fill, priority, quality, placeholder, blurDataURL, loader, unoptimized, style, ...rest }, ref) {
  const s = typeof src === 'object' && src ? src.src : src;
  const st = fill ? { position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', ...style } : style;
  return <img ref={ref} src={s} alt={alt} style={st} loading={priority ? 'eager' : 'lazy'} {...rest} />;
});
export default Image;
`,
  'navigation.jsx': `import { useLocation, useNavigate, useParams as rParams } from 'react-router-dom';
export function useRouter() {
  const n = useNavigate();
  return { push: (h) => n(h), replace: (h) => n(h, { replace: true }), back: () => n(-1), forward: () => n(1), refresh: () => {}, prefetch: () => {} };
}
export function usePathname() { return useLocation().pathname; }
export function useSearchParams() { return new URLSearchParams(useLocation().search); }
export function useParams() { return rParams(); }
export function useSelectedLayoutSegment() { return null; }
export function useSelectedLayoutSegments() { return []; }
export function redirect(h) { window.location.hash = '#' + h; }
export function permanentRedirect(h) { redirect(h); }
export function notFound() { throw new Error('Sidan finns inte'); }
`,
  'font.js': `const typsnitt = () => ({ className: '', variable: '', style: { fontFamily: 'inherit' } });
export default typsnitt;
export const Inter = typsnitt, Roboto = typsnitt, Geist = typsnitt, Geist_Mono = typsnitt, Poppins = typsnitt,
  Open_Sans = typsnitt, Lato = typsnitt, Montserrat = typsnitt, Nunito = typsnitt, Source_Sans_3 = typsnitt,
  DM_Sans = typsnitt, Manrope = typsnitt, Outfit = typsnitt, Raleway = typsnitt, Work_Sans = typsnitt,
  Playfair_Display = typsnitt, Merriweather = typsnitt, Space_Grotesk = typsnitt, JetBrains_Mono = typsnitt,
  Fira_Code = typsnitt, IBM_Plex_Sans = typsnitt, Plus_Jakarta_Sans = typsnitt, Rubik = typsnitt, Noto_Sans = typsnitt;
`,
  'head.jsx': `import { useEffect } from 'react';
import React from 'react';
export default function Head({ children }) {
  useEffect(() => {
    const t = React.Children.toArray(children).find((c) => c && c.type === 'title');
    if (t) document.title = [].concat(t.props.children).join('');
  }, [children]);
  return null;
}
`,
  'script.jsx': `export default function Script() { return null; }
`,
  'dynamic.jsx': `import React, { Suspense, lazy } from 'react';
export default function dynamic(laddare, opt = {}) {
  const L = lazy(async () => { const m = await laddare(); return { default: m.default || m }; });
  return function Dynamisk(props) { return <Suspense fallback={opt.loading ? <opt.loading /> : null}><L {...props} /></Suspense>; };
}
`,
};

export function anpassaNext(rot) {
  if (!arNext(rot)) return false;
  const pkgP = join(rot, 'package.json');
  const pkg = lasJson(pkgP);
  const appRot = existsSync(join(rot, 'src', 'app')) ? 'src/app' : 'app';
  const pagesRot = existsSync(join(rot, 'src', 'pages')) ? 'src/pages' : 'pages';

  const sidor = [];
  for (const p of filer(join(rot, appRot))) {
    const rel = relative(rot, p).split('\\').join('/');
    if (/\/page\.(t|j)sx?$/.test(rel)) sidor.push({ fil: rel, vag: vagFranAppfil(rel) });
  }
  for (const p of filer(join(rot, pagesRot))) {
    const rel = relative(rot, p).split('\\').join('/');
    if (/\.(t|j)sx?$/.test(rel) && !/\/(_app|_document|_error|404|500)\.|\/api\//.test(rel)) sidor.push({ fil: rel, vag: vagFranPagesfil(rel) });
  }
  if (!sidor.length) return false;
  const layoutFil = ['tsx', 'jsx', 'js'].map((e) => `${appRot}/layout.${e}`).find((f) => existsSync(join(rot, f)));
  const appFil = ['tsx', 'jsx', 'js'].map((e) => `${pagesRot}/_app.${e}`).find((f) => existsSync(join(rot, f)));
  const asyncSidor = sidor.filter((s) => /export\s+default\s+async\s+function/.test(readFileSync(join(rot, s.fil), 'utf8')));
  const api = existsSync(join(rot, appRot, 'api')) || existsSync(join(rot, pagesRot, 'api'));

  let titel = 'App';
  if (layoutFil) {
    const m = readFileSync(join(rot, layoutFil), 'utf8').match(/title\s*:\s*(?:\{[^}]*default\s*:\s*)?["'`]([^"'`]+)["'`]/);
    if (m) titel = m[1];
  }

  const shimDir = join(rot, 'formai-next');
  mkdirSync(shimDir, { recursive: true });
  for (const [namn, kod] of Object.entries(SHIMS)) writeFileSync(join(shimDir, namn), kod);

  const importer = sidor.map((s, i) => `import Sida${i} from '/${s.fil}';`).join('\n');
  const vagar = sidor.map((s, i) => `      <Route path=${JSON.stringify(s.vag)} element={<Sida${i} />} />`).join('\n');
  writeFileSync(join(shimDir, 'main.jsx'), `// Skriven av FormA(I):s byggsteg för en Next.js-export (plattformar.mjs).
import React from 'react';
import { createRoot } from 'react-dom/client';
import { HashRouter, Routes, Route } from 'react-router-dom';
${layoutFil ? `import * as Rot from '/${layoutFil}';` : ''}
${appFil ? `import NextApp from '/${appFil}';` : ''}
${importer}

// Rotlayouten returnerar <html><body>…</body></html>. Den kan inte ligga i en div, så bara
// innehållet i <body> används (med bodyns klasser).
function utanHtml(el) {
  if (!el || typeof el !== 'object') return el;
  if (el.type === 'html') {
    const barn = [].concat(el.props.children).filter(Boolean);
    const body = barn.find((b) => b && b.type === 'body');
    return body ? utanHtml(body) : null;
  }
  if (el.type === 'body') return <div className={el.props.className} style={el.props.style}>{el.props.children}</div>;
  if (el.type === 'head') return null;
  return el;
}

function Ram({ children }) {
  ${layoutFil ? `const L = Rot.default;
  return L ? utanHtml(L({ children, params: {} })) : children;` : 'return children;'}
}

function Sidor() {
  return (
    <Routes>
${vagar}
      <Route path="*" element={<p style={{ padding: '2rem' }}>Sidan finns inte.</p>} />
    </Routes>
  );
}

const innehall = ${appFil ? '<NextApp Component={Sidor} pageProps={{}} />' : '<Sidor />'};
createRoot(document.getElementById('root')).render(<HashRouter><Ram>{innehall}</Ram></HashRouter>);
`);

  writeFileSync(join(rot, 'index.html'), `<!doctype html>
<html lang="sv">
  <head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" /><title>${titel.replace(/[<>&]/g, '')}</title></head>
  <body><div id="root"></div><script type="module" src="/formai-next/main.jsx"></script></body>
</html>
`);

  const alias = tsAlias(rot);
  writeFileSync(join(rot, 'vite.config.mjs'), `// Skriven av FormA(I):s byggsteg för en Next.js-export (plattformar.mjs).
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'node:url';
const r = (p) => fileURLToPath(new URL(p, import.meta.url));
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: [
      { find: /^next\\/link$/, replacement: r('./formai-next/link.jsx') },
      { find: /^next\\/image$/, replacement: r('./formai-next/image.jsx') },
      { find: /^next\\/(navigation|router)$/, replacement: r('./formai-next/navigation.jsx') },
      { find: /^next\\/font\\/(google|local)$/, replacement: r('./formai-next/font.js') },
      { find: /^next\\/head$/, replacement: r('./formai-next/head.jsx') },
      { find: /^next\\/script$/, replacement: r('./formai-next/script.jsx') },
      { find: /^next\\/dynamic$/, replacement: r('./formai-next/dynamic.jsx') },
      { find: /^@\\//, replacement: r('./${alias === '.' ? '' : alias + '/'}') },
    ],
  },
  define: { 'process.env': ${JSON.stringify(JSON.stringify({ NODE_ENV: 'production', ...lasEnv(rot, 'NEXT_PUBLIC_') }))} },
  build: { outDir: 'dist' },
});
`);

  // Beroenden i kopian: react-router-dom för vägarna; next behövs inte (och drar in binärer).
  for (const k of ['dependencies', 'devDependencies']) {
    if (pkg[k]) { delete pkg[k].next; delete pkg[k]['eslint-config-next']; delete pkg[k]['@next/eslint-plugin-next']; }
  }
  pkg.dependencies = pkg.dependencies || {};
  if (!beroenden(pkg)['react-router-dom']) pkg.dependencies['react-router-dom'] = '^6.28.0';
  writeFileSync(pkgP, JSON.stringify(pkg, null, 2));
  rmSync(join(rot, 'package-lock.json'), { force: true });   // låst mot next; löses om utan den

  console.log(`Next.js: byggs med vite (${sidor.length} sidor${layoutFil ? ', rotlayout' : ''}${appFil ? ', _app' : ''})`);
  if (asyncSidor.length) console.log(`Next.js: ${asyncSidor.length} sidor är async serverkomponenter och fungerar inte i webbläsaren: ${asyncSidor.map((s) => s.fil).join(', ')}`);
  if (api) console.log('Next.js: API-vägar (api/) körs inte här. Flytta in dem med "Flytta in backend".');
  return true;
}

// ---------------------------------------------------------------- Replit
// Mallen fullstack_js: klienten i client/ (index.html, src/), en Express-server i server/*.ts och
// tabeller (drizzle) i shared/. vite.config.ts pekar root på client/ och laddar Replits egna
// plugin (@replit/vite-plugin-*). I kopian skrivs en vite.config.mjs som bygger klienten till
// dist/ med samma alias, utan Replits plugin, och serverpaketen tas bort ur package.json. Samma
// lista som REPLIT_SERVERPAKET i app-sandbox/app/appcheck.py (som släpper igenom dem i
// förkontrollen just för att de tas bort här). Servern körs aldrig; den flyttas in till FormA(I)
// med "Flytta in backend". Replits utvecklarbanner (ett externt skript) tas bort ur index.html.
const SERVERPAKET = new Set([
  'express', 'fastify', 'koa', '@nestjs/core', 'restify', 'hapi', '@hapi/hapi', 'mongoose', 'pg',
  'mysql', 'mysql2', 'sqlite3', 'better-sqlite3', 'socket.io', 'nodemon', 'pm2', 'body-parser',
  'express-session', 'connect-pg-simple', 'passport', 'passport-local', '@neondatabase/serverless',
  'postgres', 'ws', 'tsx', 'drizzle-kit', 'esbuild', 'memorystore', 'multer', 'cors', 'dotenv',
  'bcrypt', 'bcryptjs', 'jsonwebtoken', 'openid-client', 'node-cron', 'nodemailer', 'cookie-parser',
  'helmet', 'morgan', 'compression',
  'playwright', 'playwright-core', 'puppeteer', 'puppeteer-core',
]);
export function serverpaket(namn) {
  if (namn.startsWith('@replit/')) return true;
  return SERVERPAKET.has(namn.startsWith('@types/') ? namn.slice('@types/'.length) : namn);
}

export function arReplit(rot) {
  if (existsSync(join(rot, 'index.html')) || !existsSync(join(rot, 'client', 'index.html'))) return false;
  return existsSync(join(rot, '.replit')) || existsSync(join(rot, 'server'));
}

export function replitAlias(kod) {
  // "@shared": path.resolve(import.meta.dirname, "shared") → { '@shared': 'shared' }
  const alias = {};
  const re = /["']?(@[\w-]*)["']?\s*:\s*path\.resolve\(\s*(?:import\.meta\.dirname|__dirname)\s*,([^)]*)\)/g;
  for (const m of kod.matchAll(re)) {
    const delar = [...m[2].matchAll(/["']([^"']+)["']/g)].map((x) => x[1].replace(/^\.\/|\/$/g, ''));
    if (delar.length) alias[m[1]] = delar.join('/');
  }
  return Object.keys(alias).length ? alias : { '@': 'client/src', '@shared': 'shared', '@assets': 'attached_assets' };
}

export function anpassaReplit(rot) {
  if (!arReplit(rot)) return false;
  const gammal = VITE_CONFIG.map((f) => join(rot, f)).find((p) => existsSync(p));
  const alias = replitAlias(gammal ? readFileSync(gammal, 'utf8') : '');
  for (const f of VITE_CONFIG) rmSync(join(rot, f), { force: true });
  const aliasRader = Object.entries(alias)
    .map(([k, v]) => `      { find: /^${k.replace(/[/-]/g, '\\$&')}(?=\\/|$)/, replacement: r('./${v}') },`).join('\n');
  writeFileSync(join(rot, 'vite.config.mjs'), `// Skriven av FormA(I):s byggsteg för en Replit-export (plattformar.mjs).
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'node:url';
const r = (p) => fileURLToPath(new URL(p, import.meta.url));
export default defineConfig({
  root: r('./client'),
  plugins: [react()],
  resolve: {
    alias: [
${aliasRader}
    ],
  },
  build: { outDir: r('./dist'), emptyOutDir: true },
});
`);
  const html = join(rot, 'client', 'index.html');
  const fore = readFileSync(html, 'utf8');
  const efter = fore.replace(/\s*<script\b[^>]*src=["']https?:\/\/[^"']*replit[^"']*["'][^>]*>\s*<\/script>/gi, '');
  if (efter !== fore) writeFileSync(html, efter);

  const pkgP = join(rot, 'package.json');
  const pkg = lasJson(pkgP);
  const borta = [];
  if (pkg) {
    for (const k of ['dependencies', 'devDependencies', 'optionalDependencies']) {
      for (const n of Object.keys(pkg[k] || {})) if (serverpaket(n)) { delete pkg[k][n]; borta.push(n); }
    }
    pkg.devDependencies = pkg.devDependencies || {};
    if (!beroenden(pkg)['@vitejs/plugin-react']) pkg.devDependencies['@vitejs/plugin-react'] = '^4.3.4';
    writeFileSync(pkgP, JSON.stringify(pkg, null, 2));
    rmSync(join(rot, 'package-lock.json'), { force: true });   // låst mot serverpaketen
  }
  console.log(`Replit: klienten i client/ byggs med vite (alias ${Object.keys(alias).join(', ')}); `
    + `${borta.length} serverpaket borttagna ur kopian. Servern i server/ körs inte här. Flytta in den med "Flytta in backend".`);
  return true;
}

// ---------------------------------------------------------------- Base44
// @base44/sdk med requiresAuth: true skickar webbläsaren till Base44:s inloggning när sidan
// laddas, så att utkastet aldrig visas (rök-testet såg en tom sida). I kopian sätts den till
// false: appen visas, och anropen till Base44 når ändå aldrig ut (connect-src 'self'). De
// räknas som "backend utanför FormA(I)" tills backend är inflyttad.
export function anpassaBase44(rot) {
  const pkg = lasJson(join(rot, 'package.json'));
  if (!pkg || !beroenden(pkg)['@base44/sdk']) return false;
  let antal = 0;
  for (const fil of filer(join(rot, 'src'))) {
    if (!/\.(jsx?|tsx?)$/.test(fil)) continue;
    const kod = readFileSync(fil, 'utf8');
    if (!/['"]@base44\/sdk['"]/.test(kod)) continue;
    const ny = kod.replace(/\brequiresAuth\s*:\s*true\b/g, 'requiresAuth: false /* FormA(I): ingen Base44-inloggning */');
    if (ny !== kod) { writeFileSync(fil, ny); antal += 1; }
  }
  if (antal) console.log(`Base44: inloggningskravet mot Base44 avstängt i kopian (${antal} fil). Flytta in backend med "Flytta in backend".`);
  return antal > 0;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const rot = process.cwd();
  try { anpassaReplit(rot); } catch (e) { console.log('Replit: anpassningen hoppades över: ' + e.message); }
  try { anpassaBase44(rot); } catch (e) { console.log('Base44: anpassningen hoppades över: ' + e.message); }
  try { anpassaCra(rot); } catch (e) { console.log('Create React App: anpassningen hoppades över: ' + e.message); }
  try { anpassaNext(rot); } catch (e) { console.log('Next.js: anpassningen hoppades över: ' + e.message); }
  try { anpassaSwc(rot); } catch (e) { console.log('vite: SWC-anpassningen hoppades över: ' + e.message); }
}
