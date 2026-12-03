// Gör package.json-filerna i JOBBKATALOGEN (en kopia, aldrig appens källkod) giltiga för npm
// och vite 8. bun – som t.ex. Google AI Studio använder – accepterar avslutande kommatecken
// ("…": "^7.0.2",\n }), men npm (EJSONPARSE) och vite 8:s upplösare gör det inte.
//
// Rör BARA filer som inte redan är giltig JSON, och skriver BARA om resultatet blir giltig JSON.
// Bara kommatecken direkt före } eller ] tas bort; text inuti strängar lämnas orörd.
// Appar vars package.json redan är giltiga byggs alltså exakt som förut.
import { readFileSync, writeFileSync, readdirSync, lstatSync, rmSync } from 'node:fs';
import { join, relative } from 'node:path';
import { pathToFileURL } from 'node:url';

const HOPPA = new Set(['node_modules', 'dist', 'build', 'out', '.npm-cache', '.git']);

function* hitta(dir, djup = 0) {
  if (djup > 5) return;
  let namn;
  try { namn = readdirSync(dir); } catch { return; }
  for (const n of namn) {
    if (HOPPA.has(n)) continue;
    const p = join(dir, n);
    let s;
    try { s = lstatSync(p); } catch { continue; }          // lstat: följ aldrig symlänkar
    if (s.isDirectory()) yield* hitta(p, djup + 1);
    else if (s.isFile() && n === 'package.json') yield p;
  }
}

export function utanAvslutandeKommatecken(text) {
  let ut = '';
  let iStrang = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (iStrang) {
      ut += c;
      if (c === '\\') { ut += text[i + 1] ?? ''; i++; }
      else if (c === '"') iStrang = false;
      continue;
    }
    if (c === '"') { iStrang = true; ut += c; continue; }
    if (c === ',') {
      let j = i + 1;
      while (j < text.length && /\s/.test(text[j])) j++;
      if (text[j] === '}' || text[j] === ']') continue;   // avslutande kommatecken: hoppa över
    }
    ut += c;
  }
  return ut;
}

export function laga(rot) {
  const lagade = [];
  for (const p of hitta(rot)) {
    let text;
    try { text = readFileSync(p, 'utf8'); } catch { continue; }
    try { JSON.parse(text); continue; } catch { /* ogiltig: försök laga */ }
    const ny = utanAvslutandeKommatecken(text);
    try { JSON.parse(ny); } catch { continue; }            // gick inte att laga: npm visar felet
    writeFileSync(p, ny);
    lagade.push(relative(rot, p));
  }
  return lagade;
}

// ---------------------------------------------------------------- package-lock.json
// En låsfil kan peka på ett annat register än npm:s: Replit-exporter har
// "resolved": "http://package-firewall.replit.local/npm/<paket>/-/<fil>.tgz" (2026-11-24). Byggboxen
// når bara registry.npmjs.org via npm-proxy, så npm försökte om och om igen tills bygget slog i
// tidsgränsen. I kopian skrivs sådana adresser om till registry.npmjs.org när sökvägen slutar på
// npm:s vanliga /<paket>/-/<fil>.tgz; integrity-hashen står kvar, så npm installerar exakt samma fil
// eller avbryter. Går någon adress inte att skriva om tas låsfilen bort, och npm löser beroendena ur
// package.json i stället. Låsfiler som redan pekar på npm rörs inte.
const NPM = 'https://registry.npmjs.org/';

function paketnamn(nyckel) {
  const i = nyckel.lastIndexOf('node_modules/');
  return i < 0 ? nyckel : nyckel.slice(i + 'node_modules/'.length);
}

function nyAdress(adress, namn) {
  if (typeof adress !== 'string' || adress.startsWith(NPM)) return adress;
  let u;
  try { u = new URL(adress); } catch { return adress; }        // git+ssh, file: … lämnas
  if (!/^https?:$/.test(u.protocol)) return adress;
  const fil = u.pathname.split('/').pop();
  if (!namn || !fil.endsWith('.tgz') || !u.pathname.endsWith(`/${namn}/-/${fil}`)) return null;
  return `${NPM}${namn}/-/${fil}`;
}

export function lagaLasfil(rot) {
  const p = join(rot, 'package-lock.json');
  let lock;
  try { lock = JSON.parse(readFileSync(p, 'utf8')); } catch { return null; }
  const vardar = new Set();
  let omskrivna = 0;
  let gar = true;
  const besok = (post, namn) => {
    if (!post || typeof post !== 'object' || typeof post.resolved !== 'string') return;
    const ny = nyAdress(post.resolved, namn);
    if (ny === post.resolved) return;
    try { vardar.add(new URL(post.resolved).host); } catch { /* */ }
    if (ny === null) { gar = false; return; }
    post.resolved = ny; omskrivna++;
  };
  for (const [nyckel, post] of Object.entries(lock.packages || {})) if (nyckel) besok(post, paketnamn(nyckel));
  const v1 = (deps) => {
    for (const [namn, post] of Object.entries(deps || {})) { besok(post, namn); v1(post?.dependencies); }
  };
  v1(lock.dependencies);
  if (!vardar.size) return null;
  if (!gar) { rmSync(p, { force: true }); return { borttagen: true, vardar: [...vardar], omskrivna: 0 }; }
  writeFileSync(p, JSON.stringify(lock, null, 2));
  return { borttagen: false, vardar: [...vardar], omskrivna };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  for (const p of laga(process.cwd())) console.log(`package.json: avslutande kommatecken borttagna i ${p}`);
  const l = lagaLasfil(process.cwd());
  if (l?.borttagen) console.log(`package-lock.json: pekade på ${l.vardar.join(', ')}; låsfilen används inte i kopian`);
  else if (l) console.log(`package-lock.json: ${l.omskrivna} adresser till ${l.vardar.join(', ')} pekar nu på registry.npmjs.org`);
}
