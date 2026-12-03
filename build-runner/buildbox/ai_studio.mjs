// Anpassar JOBBKATALOGEN (en kopia, aldrig appens källkod) för appar som exporterats från
// Google AI Studio, så att de byggs här som de gör där. Två saker, båda under snäva villkor så
// att andra appar byggs exakt som förut (#175, 2026-11-22):
//
// 1. AI Studios eget skript. index.html laddar `/_aistudio-iframe.js`, som bara finns i AI
//    Studios förhandsvisning. Saknas filen i public/ ger den 404, rök-testet fäller bygget och i
//    drift blir det ett konsolfel. Taggen tas bort – BARA om filen saknas i public/.
//
// 2. Tailwind 4 som AI Studio tillhandahåller själv. CSS:en har `@import "tailwindcss"` men appen
//    anger inget Tailwind-paket och ingen PostCSS-konfiguration. Då läggs `tailwindcss` och
//    `@tailwindcss/postcss` till i kopians package.json och en postcss.config.mjs skrivs – BARA om
//    inget Tailwind-paket är angivet och ingen PostCSS-konfiguration finns.
import { existsSync, readFileSync, writeFileSync, readdirSync, lstatSync } from 'node:fs';
import { join } from 'node:path';

const SKRIPT = /[ \t]*<script\b[^>]*\bsrc=["']\/?_aistudio-iframe\.js[^"']*["'][^>]*>\s*<\/script>[ \t]*\r?\n?/gi;
const TW_IMPORT = /@import\s+(?:url\(\s*)?["']tailwindcss["']/;
const TW_PAKET = ['tailwindcss', '@tailwindcss/vite', '@tailwindcss/postcss'];
const POSTCSS = ['postcss.config.js', 'postcss.config.cjs', 'postcss.config.mjs', 'postcss.config.ts',
  '.postcssrc', '.postcssrc.json', '.postcssrc.js', '.postcssrc.cjs', '.postcssrc.mjs'];
export const TW_VERSION = '^4';

export function utanAiStudioSkript(rot) {
  const p = join(rot, 'index.html');
  if (!existsSync(p) || existsSync(join(rot, 'public', '_aistudio-iframe.js'))) return false;
  const html = readFileSync(p, 'utf8');
  const ny = html.replace(SKRIPT, '');
  if (ny === html) return false;
  writeFileSync(p, ny);
  return true;
}

function* cssFiler(dir, djup = 0) {
  if (djup > 5) return;
  let namn;
  try { namn = readdirSync(dir); } catch { return; }
  for (const n of namn) {
    if (n === 'node_modules' || n === 'dist' || n.startsWith('.')) continue;
    const p = join(dir, n);
    let s;
    try { s = lstatSync(p); } catch { continue; }
    if (s.isDirectory()) yield* cssFiler(p, djup + 1);
    else if (s.isFile() && n.endsWith('.css')) yield p;
  }
}

export function medTailwind(rot) {
  const pj = join(rot, 'package.json');
  if (!existsSync(pj) || POSTCSS.some((f) => existsSync(join(rot, f)))) return false;
  let paket;
  try { paket = JSON.parse(readFileSync(pj, 'utf8')); } catch { return false; }
  const angivna = { ...paket.dependencies, ...paket.devDependencies, ...paket.peerDependencies };
  if (TW_PAKET.some((n) => n in angivna)) return false;
  let anvands = false;
  for (const f of cssFiler(rot)) {
    try { if (TW_IMPORT.test(readFileSync(f, 'utf8'))) { anvands = true; break; } } catch { /* hoppa */ }
  }
  if (!anvands) return false;
  paket.devDependencies = { ...paket.devDependencies, tailwindcss: TW_VERSION, '@tailwindcss/postcss': TW_VERSION };
  writeFileSync(pj, JSON.stringify(paket, null, 2) + '\n');
  writeFileSync(join(rot, 'postcss.config.mjs'), "export default { plugins: { '@tailwindcss/postcss': {} } };\n");
  return true;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const rot = process.cwd();
  if (utanAiStudioSkript(rot)) console.log('AI Studio: /_aistudio-iframe.js finns inte här – taggen borttagen i index.html');
  if (medTailwind(rot)) console.log(`AI Studio: Tailwind ${TW_VERSION} tillagt (@import "tailwindcss" utan angivet paket)`);
}
