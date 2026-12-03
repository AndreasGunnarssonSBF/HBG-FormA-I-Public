// Paketerar färdig HTML till ett projekt byggkedjan kan bygga.
//
// Beställaren vill kunna göra i FormA(I) det han gör i Google Sites: klistra in
// färdig kod och få en körande app, utan att gå via modellen. Det som saknades var
// aldrig motorn — `POST /apps/{id}/build` bryr sig inte om koden kom från en modell
// eller en lärare — utan de tre mekaniska stegen mellan "jag har HTML" och "det
// finns ett projekt". Dem gör den här filen.
//
// ⚠️ RECEPTET ÄR INTE GODTYCKLIGT. Det är utprovat med sju varianter genom den
// riktiga byggkedjan (se PILOT_Matematikverkstan.md):
//
//   1. package.json med vite **>= 7** — äldre versioner fäller depscan på
//      path traversal, och bygget stoppas innan det ens börjat.
//   2. Handskrivna filer i **public/** — vite kopierar dem rakt igenom, orörda.
//   3. index.html i **roten** — ligger den i public/ ger smoke-testet 404.
//
// Ren statisk HTML *utan* package.json stoppas helt. Det är därför den här filen
// finns i stället för en instruktion i ett dokument.
//
// ── TVÅ RECEPT, inte ett (2026-09-21) ────────────────────────────────────────
// Receptet ovan gäller en FÄRDIG SIDA. För ett riktigt källkodsprojekt är det
// direkt fel: lägger man `src/main.jsx` i public/ blir den en statisk fil som
// vite aldrig kompilerar, och bygget ger ett tomt skal. Upptäckt när ett riktigt
// Vite-projekt (52 filer, sju vyer) inte gick att lägga in via gränssnittet —
// medan SAMMA träd byggde grönt när det skickades rakt till `POST /apps/{id}/build`.
// Motorn kunde alltså hela tiden; det var paketeringen som platta till det.
// `arKallkodsprojekt()` skiljer fallen åt, och då skickas trädet oförändrat.

import type { BuildFile } from './api';

export interface ImportFil {
  /** Sökväg som användaren gav den, t.ex. "index.html" eller "bilder/logo.png". */
  path: string;
  content: string;
  /** "base64" för binärt (bilder, typsnitt); annars utf-8. */
  encoding?: string;
}

export interface Paket {
  filer: BuildFile[];
  /** Vad användaren bör veta INNAN bygget startar — inte fel, men värt en blick. */
  varningar: string[];
}

/** Minsta möjliga vite-projekt. Versionen är ett krav, inte en smaksak (se ovan). */
export function paketJson(namn: string): string {
  return JSON.stringify({
    name: sakerPaketnamn(namn),
    private: true,
    version: '1.0.0',
    type: 'module',
    scripts: { build: 'vite build' },
    devDependencies: { vite: '^7.1.5' },
  }, null, 2) + '\n';
}

/** npm-paketnamn får bara innehålla gemener, siffror, bindestreck och punkt. */
export function sakerPaketnamn(namn: string): string {
  const rent = (namn || '')
    .toLowerCase()
    .replace(/[\u00e5\u00e4]/g, 'a')
    .replace(/\u00f6/g, 'o')
    .replace(/[^a-z0-9._-]+/g, '-')
    .replace(/^[-._]+/, '')
    .replace(/[-._]+$/, '')
    .slice(0, 40);
  return rent || 'importerad-app';
}

/** Normalisera en sökväg: framåtsnedstreck, ingen inledande ./ eller /, inga "..". */
export function normaliseraSokvag(p: string): string {
  const rent = (p || '').split('\\').join('/');
  // Path traversal stoppas även serverside, men en fil som tyst hamnar fel är
  // svårare att förstå än en som avvisas här.
  return rent.split('/').filter((d) => d && d !== '.' && d !== '..').join('/');
}

/**
 * Hitta filer som rot-HTML:en refererar och som vite FÖRSÖKER lösa upp själv.
 *
 * ⚠️ Det här är fällan i receptet. Vite processar rotens index.html: en
 * `<link rel="stylesheet" href="x.css">` eller `<script type="module" src="x.js">`
 * med relativ sökväg måste finnas bredvid index.html, annars STANNAR bygget.
 * Vanliga `<script src="x.js">` (utan type=module) rör vite inte — de fungerar
 * från public/, eftersom public/ hamnar i samma katalog som index.html i bygget.
 */
export function refererarViteLoser(html: string): string[] {
  const ut: string[] = [];
  const lagg = (v: string | undefined | null) => {
    if (!v) return;
    if (/^(https?:|data:|#|\/\/|mailto:)/i.test(v)) return;
    if (v.charAt(0) === '/') return; // absolut → vite rör den inte
    ut.push(normaliseraSokvag(v));
  };
  const lankar = html.match(/<link\b[^>]*>/gi) || [];
  for (const tagg of lankar) {
    if (!/rel\s*=\s*["']?stylesheet/i.test(tagg)) continue;
    const m = tagg.match(/href\s*=\s*["']([^"']+)["']/i);
    lagg(m && m[1]);
  }
  const skript = html.match(/<script\b[^>]*>/gi) || [];
  for (const tagg of skript) {
    if (!/type\s*=\s*["']?module/i.test(tagg)) continue;
    const m = tagg.match(/src\s*=\s*["']([^"']+)["']/i);
    lagg(m && m[1]);
  }
  return Array.from(new Set(ut));
}

/**
 * Alla lokala filer sidan hämtar — skript, stilar, bilder.
 *
 * Skiljer sig från refererarViteLoser: de här STOPPAR inte bygget om de saknas,
 * men sidan blir trasig i tysthet (osynlig bild, död knapp). Det är precis en
 * sådan tystnad som gör att en importerad app ser klar ut utan att vara det.
 */
export function lokalaReferenser(html: string): string[] {
  const ut: string[] = [];
  const traffar = html.match(/\b(?:src|href)\s*=\s*["'][^"']+["']/gi) || [];
  for (const t of traffar) {
    const m = t.match(/["']([^"']+)["']/);
    const v = m && m[1];
    if (!v) continue;
    if (/^(https?:|data:|#|\/\/|mailto:|tel:|javascript:)/i.test(v)) continue;
    if (v.charAt(0) === '/') continue;
    ut.push(normaliseraSokvag(v.split('?')[0].split('#')[0]));
  }
  return Array.from(new Set(ut.filter(Boolean)));
}

/** Kataloger som aldrig ska skickas: installeras eller byggs på servern ändå, och
 *  node_modules ensamt är tiotusentals filer. Servern hoppar över dem också, men då
 *  har webbläsaren redan läst in dem i minnet. */
const SKIP_KATALOGER = ['node_modules', 'dist', 'build', 'out', '.git', '.vite'];

function iSkipKatalog(path: string): boolean {
  return path.split('/').some((d) => SKIP_KATALOGER.indexOf(d) !== -1);
}

/** Filer som ska läsas som base64 — bilder och typsnitt får inte tolkas som UTF-8. */
export const BINAR_FIL = /\.(png|jpe?g|gif|webp|avif|ico|woff2?|ttf|otf|eot|mp3|mp4|webm|ogg|pdf)$/i;

/**
 * Packa upp en zip till importfiler.
 *
 * GitHubs "Download ZIP" är det naturliga sättet att få med sig ett projekt från ett
 * annat verktyg — och zip-filen gick förut inte att välja: den lästes som EN textfil,
 * ingen HTML hittades, och importen sa "Appen behöver minst en sida" (2026-10-15).
 * Mappen GitHub lägger ytterst ("repo-main/") skalas bort av paketera() som vanligt.
 */
export async function packaUppZip(data: ArrayBuffer | Uint8Array): Promise<ImportFil[]> {
  // Lat import, som i etiketter.ts: JSZip laddas först när någon faktiskt väljer en zip.
  const JSZip = (await import('jszip')).default;
  const zip = await JSZip.loadAsync(data);
  const ut: ImportFil[] = [];
  for (const post of Object.values(zip.files)) {
    if (post.dir) continue;
    const path = normaliseraSokvag(post.name);
    // __MACOSX/ och ._-filer är Finders metadata, inte projektet.
    if (!path || iSkipKatalog(path) || /(^|\/)(__MACOSX\/|\._)/.test(path)) continue;
    ut.push(BINAR_FIL.test(path)
      ? { path, content: await post.async('base64'), encoding: 'base64' }
      : { path, content: await post.async('string') });
  }
  return ut;
}

/**
 * Väljer man en HEL projektmapp får varje fil mappens namn först
 * ("vibe-main/index.html"). Då finns ingen index.html i roten, och receptet nedan
 * hittar ingen startsida alls. Delar ALLA filer samma första mapp skalas den bort.
 */
export function skalaBortYttreMapp(filer: ImportFil[]): ImportFil[] {
  if (filer.length < 2) return filer;
  const forsta = filer[0].path.split('/')[0];
  if (!forsta || !filer.every((f) => f.path.split('/')[0] === forsta)) return filer;
  if (filer.every((f) => f.path.indexOf('/') === -1)) return filer; // alla i roten redan
  return filer.map((f) => ({ ...f, path: f.path.slice(forsta.length + 1) }))
    .filter((f) => f.path);
}

/**
 * Ett GitHub-repo hämtas som zip med repots namn ytterst ("min-app-main/"). Pekade
 * adressen på en mapp i repot (…/tree/main/frontend) behålls bara den mappen, som rot.
 */
export function valjUndermapp(filer: ImportFil[], undermapp: string): ImportFil[] {
  const utan = skalaBortYttreMapp(filer);
  const mapp = undermapp.replace(/^\/+|\/+$/g, '');
  if (!mapp) return utan;
  const prefix = `${mapp}/`;
  return utan.filter((f) => f.path.startsWith(prefix))
    .map((f) => ({ ...f, path: f.path.slice(prefix.length) }));
}

/**
 * Är det här ett riktigt källkodsprojekt (Vite/React) snarare än en färdig sida?
 *
 * Avgörs av två saker tillsammans: en package.json med ett build-skript, OCH en
 * entrypunkt som vite känner igen (src/main.jsx och syskon). Bara package.json
 * räcker inte — en inklistrad HTML-sida kan ha en sådan med.
 */
export function arKallkodsprojekt(filer: ImportFil[]): boolean {
  const pkg = filer.find((f) => f.path === 'package.json');
  if (!pkg || !/"build"\s*:/.test(pkg.content)) return false;
  if (filer.some((f) => VITE_ENTRYPUNKTER.indexOf(f.path) !== -1)) return true;
  // Exporter från andra plattformar (2026-11-23): Next.js (t.ex. v0) och Create React App
  // saknar index.html i roten. Byggets eget steg gör om dem till vite (buildbox/plattformar.mjs),
  // så de skickas oförändrade som källkod.
  if (/"next"\s*:/.test(pkg.content)
      && filer.some((f) => /^(src\/)?(app|pages)\//.test(f.path))) return true;
  if (/"react-scripts"\s*:/.test(pkg.content)) return true;
  // Replit (mallen fullstack_js): klienten i client/ och en Express-server i server/. Bygget
  // bygger klienten; servern flyttas in med "Flytta in backend".
  if (filer.some((f) => f.path === 'client/index.html')
      && filer.some((f) => f.path === '.replit' || f.path.startsWith('server/'))) return true;
  // Flera AI-verktyg lägger entrypunkten bredvid index.html i stället för i src/
  // (`index.tsx`, `app.ts` …). Pekar rotens index.html med type="module" på en
  // källfil som finns i trädet är det ett källkodsprojekt, vad filen än heter —
  // annars hamnar den i public/ och vite kompilerar den aldrig.
  // Både "index.tsx" och "/index.tsx" — vite löser rot-absoluta sökvägar mot projektroten.
  const rot = filer.find((f) => f.path.toLowerCase() === 'index.html');
  if (!rot) return false;
  const skript = rot.content.match(/<script\b[^>]*>/gi) || [];
  return skript.some((tagg) => {
    if (!/type\s*=\s*["']?module/i.test(tagg)) return false;
    const m = tagg.match(/src\s*=\s*["']([^"']+)["']/i);
    const src = m && !/^(https?:|\/\/|data:)/i.test(m[1]) ? normaliseraSokvag(m[1]) : '';
    return /\.(tsx?|jsx?|mjs)$/i.test(src) && filer.some((f) => f.path === src);
  });
}

/**
 * Inget att bygga en startsida av — men VARFÖR? "Ingen HTML-fil" är sant men hjälper
 * ingen: rapporterat 2026-10-15 (en pilotanvändare) om ett kodprojekt hämtat från GitHub.
 * Mappen från ett annat verktyg är oftast en av tre saker, och var och en har sitt
 * eget nästa steg. Säg vilken det är.
 */
export function utanStartsida(filer: ImportFil[]): string {
  const pkg = filer.find((f) => f.path === 'package.json');
  const finns = (re: RegExp) => filer.some((f) => re.test(f.path));
  if (finns(/\.zip$/i)) {
    return 'Det du valt är en zip-fil som inte gick att packa upp. Packa upp den på din '
      + 'dator (högerklicka → Extrahera alla) och välj sedan den uppackade mappen.';
  }
  if (pkg && /"next"\s*:/.test(pkg.content)) {
    return 'Projektet är byggt med Next.js men varken mappen app/ eller pages/ kom med, eller så '
      + 'saknar package.json ett "build"-skript. Välj hela projektmappen (eller zip-filen) så '
      + 'att alla filer följer med.';
  }
  if (finns(/\.py$/i) || finns(/(^|\/)requirements\.txt$/i)) {
    return 'Projektet innehåller Python-kod. Appar i FormA(I) körs i webbläsaren, så Python '
      + 'körs inte här. Har Python-koden tagit fram en webbsida (till exempel en karta) laddar '
      + 'du upp den sidan, tillsammans med filerna den läser in.';
  }
  return 'Ingen HTML-fil hittades bland de ' + filer.length + ' filerna, och en app behöver en '
    + 'startsida (index.html). Välj mappen där index.html ligger. Kommer koden från GitHub som '
    + 'zip-fil går det också bra att välja zip-filen direkt.';
}

const VITE_ENTRYPUNKTER = [
  'src/main.tsx', 'src/main.jsx', 'src/main.ts', 'src/main.js',
  'src/index.tsx', 'src/index.jsx', 'src/index.ts', 'src/index.js',
  'main.tsx', 'main.jsx', 'main.ts', 'main.js',
];

/**
 * Paketera inklistrad HTML eller uppladdade filer till ett byggbart projekt.
 *
 * `filer` ska innehålla en fil som blir startsidan. Är den inte döpt till
 * index.html används den första HTML-filen i listan.
 */
export function paketera(namn: string, filer: ImportFil[]): Paket {
  const varningar: string[] = [];
  const rena = skalaBortYttreMapp(
    filer
      .map((f) => ({ ...f, path: normaliseraSokvag(f.path) }))
      .filter((f) => f.path),
  ).filter((f) => !iSkipKatalog(f.path));

  if (!rena.length) return { filer: [], varningar: [] };

  // ── Riktigt källkodsprojekt: rör INTE sökvägarna. ────────────────────────────
  // Receptet nedan (allt utom index.html till public/) är rätt för en färdig sida
  // och fel för ett källkodsträd: `src/main.jsx` och komponenterna hamnar då som
  // statiska filer som vite aldrig kompilerar, och bygget ger ett tomt skal.
  // Byggkedjan tar emot hela trädet som det är — bevisat 2026-09-21 med ett
  // 52-filers Vite-projekt rakt mot `POST /apps/{id}/build`: grönt bygge.
  if (arKallkodsprojekt(rena)) {
    const pkg = rena.find((f) => f.path === 'package.json')!;
    const vite = pkg.content.match(/"vite"\s*:\s*"[^0-9]*(\d+)/);
    if (vite && Number(vite[1]) < 7) {
      // Stoppar inte bygget (depscan är rådgivande), men appen får en anmärkning
      // i registret som ingen förstår om den inte står här.
      varningar.push('Din vite-version är äldre än 7 — bygget fungerar, men appen får '
        + 'en säkerhetsanmärkning i registret. Uppdatera gärna vite i package.json.');
    }
    varningar.push('Hela projektet byggs som det är: ' + rena.length + ' filer, '
      + 'dina egna sökvägar och din egen package.json.');
    return {
      filer: rena.map((f) => ({ path: f.path, content: f.content, encoding: f.encoding })),
      varningar,
    };
  }

  // Startsidan: index.html om den finns, annars första HTML-filen.
  let start = rena.find((f) => f.path.toLowerCase() === 'index.html');
  if (!start) {
    start = rena.find((f) => /\.html?$/i.test(f.path));
    if (start) varningar.push('Ingen index.html hittades — ' + start.path + ' används som startsida.');
  }
  if (!start) {
    return { filer: [], varningar: [utanStartsida(rena)] };
  }

  const startfil = start;
  const ovriga = rena.filter((f) => f !== startfil);

  // Steg 3: startsidan i roten. Ligger den i public/ ger smoke-testet 404.
  const ut: BuildFile[] = [
    { path: 'index.html', content: startfil.content, encoding: startfil.encoding },
  ];

  // Steg 2: allt annat i public/ — vite kopierar rakt igenom, med sökvägarna kvar.
  for (const f of ovriga) {
    if (f.path === 'package.json') continue; // hanteras nedan
    ut.push({ path: 'public/' + f.path, content: f.content, encoding: f.encoding });
  }

  // Steg 1: package.json. Skriver användaren en egen vinner den — men bara om den
  // faktiskt har ett build-skript, annars har byggkedjan inget att köra.
  const egen = ovriga.find((f) => f.path === 'package.json');
  if (egen && /"build"\s*:/.test(egen.content)) {
    ut.push({ path: 'package.json', content: egen.content });
    varningar.push('Din egen package.json används.');
  } else {
    if (egen) varningar.push('Din package.json saknar ett build-skript — vi lade till en som fungerar.');
    ut.push({ path: 'package.json', content: paketJson(namn) });
  }

  // Fällan: refererar startsidan filer som vite själv försöker lösa upp?
  const kraver = refererarViteLoser(startfil.content);
  const saknas: string[] = [];
  for (const k of kraver) {
    const finns = ovriga.find((f) => f.path === k);
    if (finns) {
      // Lägg den BREDVID index.html också — annars hittar vite den inte vid bygget.
      ut.push({ path: k, content: finns.content, encoding: finns.encoding });
    } else {
      saknas.push(k);
    }
  }
  if (saknas.length) {
    const en = saknas.length === 1;
    varningar.push(
      'Startsidan hämtar ' + saknas.join(', ') + ', men ' +
      (en ? 'den filen finns' : 'de filerna finns') + ' inte bland de inskickade. ' +
      'Bygget stannar på det — ladda upp ' + (en ? 'den' : 'dem') + ', eller lägg in ' +
      'koden direkt i HTML:en.',
    );
  }

  // Filer sidan hämtar men som inte skickats med. De stoppar inte bygget — appen
  // blir bara tyst trasig, vilket är värre: den ser färdig ut.
  const tystaSaknade = lokalaReferenser(startfil.content)
    .filter((r) => !ovriga.some((f) => f.path === r))
    .filter((r) => saknas.indexOf(r) === -1);
  if (tystaSaknade.length) {
    const en = tystaSaknade.length === 1;
    varningar.push(
      'Sidan hämtar ' + tystaSaknade.join(', ') + '. ' + (en ? 'Den filen' : 'De filerna') +
      ' är inte med, så bygget går igenom men ' +
      (en ? 'den delen av sidan blir tom' : 'de delarna av sidan blir tomma') +
      '. Ladda upp ' + (en ? 'den' : 'dem') + ' under "Ladda upp filer".',
    );
  }

  if (/<script\b[^>]*\bsrc\s*=\s*["']https?:/i.test(startfil.content)) {
    varningar.push(
      'Sidan laddar skript från internet. I Säker miljö blockeras externa anrop — ladda ' +
      'ner filen och skicka med den bland de uppladdade i stället.',
    );
  }

  return { filer: ut, varningar };
}
