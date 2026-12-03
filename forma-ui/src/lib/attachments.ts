// Filuppladdning i prompten: extraherar TEXT ur användarens underlag (t.ex.
// intervjuresultat) och injicerar den i bygg-prompten så modellen kan bygga en
// app/visualisering ovanpå datan. Parsers (mammoth/pdfjs/exceljs) lazy-importeras
// FÖRST när en matchande fil laddas upp → initiala bundeln förblir liten.
//
// SÄKERHET: den extraherade texten hamnar i samma prompt som klassificeras
// serverside (app-sandbox generate.py descr = prompt). Persondata i ett underlag
// bouncar därför appen till säker lane precis som text man skriver för hand.

import { arSvg, rensaSvg } from './svg';
import { lasEtikett, type Etikett } from './etiketter';

export interface Attachment {
  name: string;
  text: string;
  chars: number;
  truncated: boolean; // texten kapades för att hålla prompt-budgeten
  etikett?: Etikett;  // Purview-känslighetsetikett, om filen har en (se etiketter.ts)
  // Exempelbild (2026-11-06, användartest punkt 4): en bild som visar hur appen ska se ut.
  // Data-URL (JPEG, krympt i webbläsaren). Ingen text — den läggs aldrig i prompttexten utan
  // skickas som bild till AI:n, och servern släpper bara fram den i öppna läget.
  bild?: string;
}

/** Bildfiler som kan bli exempelbilder. SVG räknas inte: den är text och läses som underlag. */
export const EXEMPELBILD_RE = /\.(png|jpe?g|webp|gif)$/i;
export function arExempelbild(file: File): boolean {
  return EXEMPELBILD_RE.test(file.name) || /^image\/(png|jpeg|webp|gif)$/.test(file.type || '');
}

/** Läs en bild som exempelbild till AI:n (krymps och kodas som JPEG, se skarmdump.ts). */
export async function lasExempelbild(file: File): Promise<Attachment> {
  if (file.size > MAX_FILE_BYTES) {
    throw new AnvandarFel(`för stor (max ${Math.round(MAX_FILE_BYTES / 1024 / 1024)} MB)`);
  }
  const { tillSkarmdump } = await import('./skarmdump');
  return { name: file.name, text: '', chars: 0, truncated: false, bild: await tillSkarmdump(file) };
}

/** Exempelbilderna som data-URL:er, i den form /generate tar emot (fältet `skarmdumpar`). */
export function exempelbilderFor(items: Attachment[]): string[] {
  return items.filter((a) => a.bild).map((a) => a.bild!);
}

/** Etiketterna på bilagorna i den form servern tar emot (fältet `etiketter` i /generate). */
export interface EtikettUt {
  fil: string;
  id: string;
  namn?: string;
  siteId?: string;
}

export function etiketterFor(items: Attachment[]): EtikettUt[] {
  return items
    .filter((a) => a.etikett)
    .map((a) => ({ fil: a.name, id: a.etikett!.id, namn: a.etikett!.namn, siteId: a.etikett!.siteId }));
}

// Samma besked oavsett om skyddet kommer från en känslighetsetikett eller ett lösenord —
// användaren gör samma sak i båda fallen, och vi kan inte alltid skilja dem åt.
const KRYPTERAD =
  'är krypterad eller lösenordsskyddad och kan inte läsas — ta bort skyddet i Office och ladda upp filen igen';

// Tak — LANE-BEROENDE, speglar serverns MAX_USER_CHARS_BY_MODEL (app-sandbox/app/generate.py).
//
// SÄKER lane: klassningen kan när som helst nedgradera bygget till den lokala modellen
// (formai-coder = Qwen3.8-27B, 65k tokens kontext) om innehållet visar sig vara persondata — och
// klienten vet INTE i förväg om den gör det. Därför måste säkra lanen hålla sig till det lokala
// taket: ~96k tecken ≈ 24k tokens. HÖJT 2026-08-17 från 48k, när modellbytet + q8_0-KV-cache
// dubblade det lokala fönstret 32k → 65k (serverns tak i generate.py: 120k tecken — vi ligger
// medvetet under det).
//
// ÖPPEN lane: går till formai-cloud (OpenAI GPT-5.5) sedan pilotbeslutet 2026-09-30 —
// serverns tak för den modellen är 200k tecken (generate.py). Var 400k när öppna lanen
// byggde med formai-frontier (Claude Opus, 1M kontext); att ligga kvar där hade släppt
// igenom underlag som servern sedan vägrar.
// OBS: beskriver användaren persondata bouncar klassningen ändå tillbaka till säker lane och
// det lokala taket gäller. Därför VARNAR vi över 96k i öppna lanen i stället för att blockera.
//
// Rå filstorlek kapas som ./files (15 MB).
export const MAX_FILE_BYTES = 15 * 1024 * 1024;
export const MAX_TOTAL_CHARS = 96_000;      // säker lane (och nedgraderade byggen)
export const OPEN_LANE_MAX_CHARS = 200_000; // öppen lane, = serverns formai-cloud-tak

/** Teckenbudget för användarens val av lane. Servern är sanningen — detta är vänlighet. */
export function laneBudget(openLane?: boolean): number {
  return openLane ? OPEN_LANE_MAX_CHARS : MAX_TOTAL_CHARS;
}

// Extraktionen kapar alltid mot det STÖRSTA taket, aldrig mot lanens. Annars skulle en fil
// som lästes i säkra lanen förbli stympad efter att användaren bytt till öppen lane.
// Lane-gränsen tillämpas i stället när prompten byggs och valideras.
const MAX_EXTRACT_CHARS = OPEN_LANE_MAX_CHARS;

// Textbaserade format vi läser rakt av som UTF-8 (utöver MIME-sniff nedan).
const TEXT_EXT = /\.(txt|csv|tsv|md|markdown|json|log|html?|xml|svg|ya?ml|rtf|js|ts|jsx|tsx|css|py|sql)$/i;

function extOf(name: string): string {
  const i = name.lastIndexOf('.');
  return i >= 0 ? name.slice(i).toLowerCase() : '';
}

function looksLikeText(file: File): boolean {
  if (TEXT_EXT.test(file.name)) return true;
  const t = file.type || '';
  return t.startsWith('text/') || t === 'application/json' || t === 'application/xml';
}

// Kollapsa överflödig whitespace så tabell-/PDF-extraktion inte äter budgeten på tomrum.
function tidy(s: string): string {
  return s.replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
}

async function readDocx(file: File): Promise<string> {
  const mammoth: any = await import('mammoth');
  const arrayBuffer = await file.arrayBuffer();
  const { value } = await mammoth.extractRawText({ arrayBuffer });
  return value || '';
}

async function readPdf(file: File): Promise<string> {
  const pdfjs: any = await import('pdfjs-dist');
  const workerUrl = (await import('pdfjs-dist/build/pdf.worker.min.mjs?url')).default;
  // `?typ=js`: fram till 2026-11-06 svarade nginx med fel innehållstyp på den här filen, och
  // svaret fick `immutable` i ett år. En webbläsare som redan försökt läsa en PDF har kvar det
  // trasiga svaret i sin cache — en ny adress tvingar fram en ny hämtning.
  pdfjs.GlobalWorkerOptions.workerSrc = `${workerUrl}?typ=js`;
  const data = new Uint8Array(await file.arrayBuffer());
  const doc = await pdfjs.getDocument({ data }).promise;
  const parts: string[] = [];
  for (let p = 1; p <= doc.numPages; p++) {
    const page = await doc.getPage(p);
    const content = await page.getTextContent();
    const line = content.items.map((it: any) => ('str' in it ? it.str : '')).join(' ');
    parts.push(line);
    // Sluta läsa när vi passerat budgeten (stora PDF:er) — resten kapas ändå.
    if (parts.join('\n').length > MAX_EXTRACT_CHARS) break;
  }
  return parts.join('\n');
}

// Ett cellvärde → CSV-fält. Citeras när det innehåller kommatecken, citattecken
// eller radbrytning; inbäddade citattecken dubbleras (RFC 4180). Det här gjorde
// SheetJS `sheet_to_csv` åt oss tidigare — nu gör vi det själva, se readXlsx.
function csvFalt(varde: unknown): string {
  if (varde === null || varde === undefined) return '';
  let text: string;
  if (varde instanceof Date) {
    text = varde.toISOString().slice(0, 10);          // datum som 2026-09-08
  } else if (typeof varde === 'object') {
    const o = varde as Record<string, unknown>;
    // ExcelJS ger objekt för formler, hyperlänkar och rich text.
    text = String(o.result ?? o.text ?? o.hyperlink ?? o.formula ??
      (Array.isArray(o.richText) ? (o.richText as { text: string }[]).map((r) => r.text).join('') : ''));
  } else {
    text = String(varde);
  }
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

// Kalkylblad → CSV-text per blad.
//
// BYTT FRÅN SheetJS (`xlsx`) 2026-09-08. Skälet är inte smak: npm-paketet `xlsx`
// är fryst på 0.18.5 — den version som har den kända prototype pollution-bristen
// (CVE-2023-30533, "high" i npm audit). SheetJS publicerar sina rättningar bara på
// sin egen CDN, så ingen `npm update` kan någonsin laga det. Se
// GENOMLYSNING_kod_2026-09-08.md, fynd #4.
//
// Filen läses fortfarande HELT i webbläsaren — den lämnar aldrig datorn förrän
// texten går med i prompten, precis som förut. Det är den egenskapen som gör att
// ett kalkylblad med persondata kan klassas innan något skickas vidare.
async function readXlsx(file: File): Promise<string> {
  const ExcelJS: any = await import('exceljs');
  const Workbook = ExcelJS.Workbook ?? ExcelJS.default?.Workbook;
  const wb = new Workbook();
  await wb.xlsx.load(await file.arrayBuffer());
  const parts: string[] = [];
  wb.eachSheet((sheet: any) => {
    const rader: string[] = [];
    sheet.eachRow({ includeEmpty: false }, (row: any) => {
      // row.values är 1-indexerad i ExcelJS (index 0 är alltid tomt).
      const celler = (row.values as unknown[]).slice(1).map(csvFalt);
      if (celler.some((c) => c !== '')) rader.push(celler.join(','));
    });
    if (rader.length) parts.push(`# ${sheet.name}\n${rader.join('\n')}`);
  });
  return parts.join('\n\n');
}

/** Fel vi själva formulerat, på svenska, avsett att visas för användaren. */
class AnvandarFel extends Error {}

// Extrahera text ur EN fil. Kastar med ett svenskt, användarvänligt felmeddelande
// vid ostödd typ, för stor fil eller parser-fel — anroparen visar det per fil.
export async function extractFile(file: File): Promise<Attachment> {
  if (file.size > MAX_FILE_BYTES) {
    throw new AnvandarFel(`för stor (max ${Math.round(MAX_FILE_BYTES / 1024 / 1024)} MB)`);
  }
  const ext = extOf(file.name);
  // Etiketten läses FÖRST och separat från texten. En krypterad fil stoppas här med ett
  // begripligt besked i stället för ett parserfel; en fil vars etikett inte går att läsa
  // behandlas som utan etikett (lasEtikett kastar aldrig).
  const etikettsvar = await lasEtikett(file);
  if (etikettsvar.typ === 'krypterad') throw new AnvandarFel(KRYPTERAD);
  const etikett = etikettsvar.typ === 'etikett' ? etikettsvar.etikett : undefined;
  let raw = '';
  try {
    if (ext === '.docx') raw = await readDocx(file);
    else if (ext === '.pdf') raw = await readPdf(file);
    else if (ext === '.xlsx' || ext === '.xlsm') raw = await readXlsx(file);
    // SVG är text (XML) trots image/svg+xml — läs den som text, utan inbäddade binärbilder.
    else if (arSvg(file.name, file.type)) raw = rensaSvg(await file.text());
    else if (looksLikeText(file)) raw = await file.text();
    else if (ext === '.doc') throw new AnvandarFel('gammalt Word-format (.doc) stöds inte — spara om som .docx');
    // .xls är det gamla binära Excel-formatet. SheetJS kunde läsa det; ExcelJS kan
    // inte, och SheetJS gick inte att behålla (se readXlsx). Hellre ett tydligt
    // besked om att spara om än en obegriplig parser-krasch.
    else if (ext === '.xls') throw new AnvandarFel('gammalt Excel-format (.xls) stöds inte — spara om som .xlsx');
    else throw new AnvandarFel('filtypen stöds inte — använd text, CSV, Word, PDF, Excel eller SVG');
  } catch (e) {
    // Bara VÅRA egna meddelanden når användaren. Tidigare gällde regeln "kortare än
    // 80 tecken", och då slank bibliotekens engelska fel igenom när de råkade vara
    // korta — en tom .xlsx gav t.ex. "End of data reached ... Corrupted zip ?".
    // En kommunal användare ska inte behöva läsa en zip-parsers interna text.
    if (e instanceof AnvandarFel) throw e;
    // pdfjs säger uttryckligen till när en PDF kräver lösenord.
    if ((e as { name?: string })?.name === 'PasswordException') throw new AnvandarFel(KRYPTERAD);
    throw new Error('kunde inte läsas — filen kan vara skadad, tom eller lösenordsskyddad');
  }

  const text = tidy(raw);
  if (!text) throw new Error('ingen läsbar text hittades');
  const truncated = text.length > MAX_EXTRACT_CHARS;
  const clipped = truncated ? text.slice(0, MAX_EXTRACT_CHARS) : text;
  return { name: file.name, text: clipped, chars: clipped.length, truncated, etikett };
}

// Bygg det block som injiceras i modell-prompten. Håller totalen under lanens budget
// över ALLA filer (kapar den sista som får plats). Returnerar '' om inga bilagor →
// anroparen lägger inte till något.
export function buildAttachmentBlock(alla: Attachment[], openLane?: boolean): string {
  const items = alla.filter((a) => !a.bild);   // exempelbilder går som bilder, inte som text
  if (!items.length) return '';
  const header =
    '\n\n=== BIFOGADE FILER (underlag från användaren) ===\n' +
    'Använd innehållet nedan som dataunderlag när du bygger appen (t.ex. för att skapa ' +
    'visualiseringen/tabellen). Basera appen på den FAKTISKA datan här — hitta inte på ' +
    'exempeldata om verklig data finns. Om en fil är kapad (markerat nedan): bygg ändå och ' +
    'notera för användaren att bara en del av filen kunde läsas.\n';
  let budget = laneBudget(openLane);
  const blocks: string[] = [];
  for (const a of items) {
    if (budget <= 0) break;
    const body = a.text.length > budget ? a.text.slice(0, budget) : a.text;
    const cut = a.truncated || body.length < a.text.length;
    budget -= body.length;
    blocks.push(`\n--- fil: ${a.name}${cut ? ' (kapad)' : ''} ---\n${body}`);
  }
  return header + blocks.join('\n');
}

// Promptbudget för det användaren SKRIVER/klistrar in. Bilagor kapas automatiskt
// (buildAttachmentBlock), men fri text gjorde det inte — en inklistrad intervjustudie
// gav en 24k-tokens prompt i ett 32k-fönster och bygget slutade med noll filer
// (gen-fail 2026-07-03). Taket delas med bilagorna: skriven text + bifogad text ska
// tillsammans rymmas. app-sandbox har en hård backstop per modell.

// Samma format som Landing visar på bilage-chipsen ("96k tecken").
function humanChars(n: number): string {
  return n >= 1000 ? `${Math.round(n / 100) / 10}k tecken` : `${n} tecken`;
}

export interface BudgetCheck {
  /** Blockerande: över lanens tak. Servern skulle avvisa anropet. */
  error: string | null;
  /** Icke-blockerande: ryms i öppna lanen, men INTE om klassningen bouncar till säker lane. */
  notice: string | null;
}

/** Hur mycket användarinnehåll finns det totalt (skriven text + bifogad text)? */
function totalChars(promptText: string, items: Attachment[], budget: number): number {
  return promptText.length + Math.min(items.reduce((n, a) => n + a.chars, 0), budget);
}

/**
 * Kontrollera underlaget mot lanens budget.
 *
 * Säker lane: hårt stopp vid 96k — klassningen kan nedgradera till den lokala modellen
 * och då är det taket som gäller.
 * Öppen lane: stopp först vid 200k (formai-cloud), men en VARNING redan över 96k —
 * beskriver användaren persondata bouncar bygget tillbaka till säker lane och kapas där.
 */
export function checkPromptBudget(
  promptText: string,
  items: Attachment[] = [],
  openLane?: boolean,
): BudgetCheck {
  const limit = laneBudget(openLane);
  const total = totalChars(promptText, items, limit);

  if (total > limit) {
    return {
      error:
        `Ditt underlag är för långt — ${humanChars(total)} av max ${humanChars(limit)}. ` +
        'AI:n får då inte plats att skriva själva appen. Korta ner texten, eller bifoga ' +
        'underlaget som fil — då kapas det automatiskt till det som ryms.',
      notice: null,
    };
  }

  if (openLane && total > MAX_TOTAL_CHARS) {
    return {
      error: null,
      notice:
        `Långt underlag (${humanChars(total)}). Det fungerar i Öppen miljö — men om din ` +
        'beskrivning innehåller personuppgifter byggs appen automatiskt i Säker miljö ' +
        `på servern, och där ryms bara ${humanChars(MAX_TOTAL_CHARS)}.`,
    };
  }

  return { error: null, notice: null };
}

export interface PromptBudget {
  /** Använt: skriven text + bifogad text (kapad till lanens tak). */
  used: number;
  /** Lanens tak i tecken. */
  limit: number;
  /** Tecken kvar innan taket (aldrig negativt). */
  remaining: number;
  /** Andel av taket [0..1+]. >1 = över taket (blockeras av checkPromptBudget). */
  ratio: number;
}

/**
 * Hur mycket av teckenbudgeten som är använd och hur mycket som är kvar.
 * Samma bokföring som checkPromptBudget — visas i prompt-rutan så användaren ser i
 * förväg att en för lång prompt inte kan hanteras, i stället för att få fel efteråt.
 */
export function promptBudgetInfo(
  promptText: string,
  items: Attachment[] = [],
  openLane?: boolean,
): PromptBudget {
  const limit = laneBudget(openLane);
  const used = totalChars(promptText, items, limit);
  return { used, limit, remaining: Math.max(0, limit - used), ratio: limit ? used / limit : 0 };
}
