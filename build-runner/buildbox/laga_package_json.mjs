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

export function lagaLasfil(rot, filnamn = 'package-lock.json') {
  const p = join(rot, filnamn);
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

// ---------------------------------------------------------------- rätt paket bakom adressen
// Förkontrollen (appcheck.py) granskar NAMNEN i package.json, men npm hämtar det låsfilen
// pekar på. En post "node_modules/react" med "resolved" till ett ANNAT pakets tarboll på
// registry.npmjs.org gick förbi allt: npm-proxy släpper registret, integrity stämmer med den
// tarbollen, och paketet installerades under ett tillåtet namn (skanning 2026-12-11). Varje
// adress måste därför vara exakt npm:s egen för namnet och versionen:
//   https://registry.npmjs.org/<namn>/-/<basnamn>-<version>.tgz   (@s/x → /@s/x/-/x-<v>.tgz)
// Stämmer en post inte används låsfilen inte i kopian och npm löser fritt ur package.json, som
// förkontrollen har granskat – samma väg som `borttagen` ovan. Ingen spärr: bygget går vidare.
// Gäller både package-lock.json och npm-shrinkwrap.json (som npm läser före package-lock.json).
const LASFILER = ['npm-shrinkwrap.json', 'package-lock.json'];
const VERSION = /^[0-9A-Za-z][0-9A-Za-z.+-]*$/;

export function vantadAdress(namn, version) {
  if (typeof namn !== 'string' || typeof version !== 'string' || !VERSION.test(version)) return null;
  if (!/^(@[a-z0-9][\w.-]*\/)?[a-z0-9][\w.-]*$/i.test(namn)) return null;
  return `${NPM}${namn}/-/${namn.split('/').pop()}-${version}.tgz`;
}

// Lokal länk (arbetsytor, "link": true): en relativ sökväg inne i projektet, ingen hämtning.
function lokalLank(post) {
  const r = post.resolved;
  return post.link === true && !r.includes(':') && !r.startsWith('/') && !r.split(/[\\/]/).includes('..');
}

function postFel(post, namn) {
  if (!post || typeof post !== 'object') return null;
  if (post.resolved === undefined) {
    // Utan adress hämtar npm <namn>@<version> från registret; en URL eller ett alias i
    // "version" skulle ta en annan väg.
    return post.version === undefined || (typeof post.version === 'string' && VERSION.test(post.version))
      ? null : `${namn}: version ${JSON.stringify(post.version)}`;
  }
  if (typeof post.resolved === 'string' && lokalLank(post)) return null;
  const vantad = vantadAdress(namn, post.version);
  return vantad && post.resolved === vantad ? null : `${namn}: ${post.resolved}`;
}

export function felIPaketadresser(lock) {
  const fel = [];
  if (!lock || typeof lock !== 'object') return ['låsfilen är inte ett objekt'];
  for (const [nyckel, post] of Object.entries(lock.packages || {})) {
    if (!nyckel) continue;                                     // "" = projektet självt
    const f = postFel(post, paketnamn(nyckel));
    if (f) fel.push(f);
  }
  const v1 = (deps, djup = 0) => {
    if (djup > 50) { fel.push('dependencies: för djup'); return; }
    for (const [namn, post] of Object.entries(deps || {})) {
      const f = postFel(post, namn);
      if (f) fel.push(f);
      v1(post?.dependencies, djup + 1);
    }
  };
  v1(lock.dependencies);
  return fel;
}

// Kör efter lagaLasfil (som skriver om andra värdar till npm). Returnerar de låsfiler som togs
// bort, med de första avvikande posterna.
export function kontrolleraLasfiler(rot) {
  const borttagna = [];
  for (const filnamn of LASFILER) {
    const p = join(rot, filnamn);
    let text;
    try { text = readFileSync(p, 'utf8'); } catch { continue; }   // filen finns inte
    let fel;
    try { fel = felIPaketadresser(JSON.parse(text)); } catch { fel = ['går inte att läsa som JSON']; }
    if (!fel.length) continue;
    rmSync(p, { force: true });
    borttagna.push({ fil: filnamn, fel });
  }
  return borttagna;
}

function huvud(rot) {
  try {
    for (const p of laga(rot)) console.log(`package.json: avslutande kommatecken borttagna i ${p}`);
  } catch (e) { console.log(`package.json: kunde inte lagas (${e?.message ?? e})`); }
  try {
    for (const filnamn of LASFILER) {
      const l = lagaLasfil(rot, filnamn);
      if (l?.borttagen) console.log(`${filnamn}: pekade på ${l.vardar.join(', ')}; låsfilen används inte i kopian`);
      else if (l) console.log(`${filnamn}: ${l.omskrivna} adresser till ${l.vardar.join(', ')} pekar nu på registry.npmjs.org`);
    }
    for (const { fil, fel } of kontrolleraLasfiler(rot)) {
      console.log(`VARNING ${fil}: ${fel.length} paket pekar inte på npm:s egen tarboll för namnet `
        + `(t.ex. ${fel.slice(0, 3).join('; ')}); låsfilen används inte i kopian, npm löser ur package.json`);
    }
  } catch (e) {
    // Fail-closed: kunde låsfilerna inte prövas används de inte (build.sh kör skriptet med || true).
    for (const filnamn of LASFILER) rmSync(join(rot, filnamn), { force: true });
    console.log(`VARNING låsfilerna kunde inte prövas (${e?.message ?? e}); de används inte i kopian`);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) huvud(process.cwd());
