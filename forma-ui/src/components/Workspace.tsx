import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Share2, Rocket, Eye, Code2, FileText, History, Undo2, Star, Upload, PencilLine, Paperclip, Send, X, ShieldCheck, Cloud, Image as BildIkon, PanelLeftClose, PanelLeftOpen, Maximize2, Minimize2 } from 'lucide-react';
import CodeMirror, { EditorView } from '@uiw/react-codemirror';
import { javascript } from '@codemirror/lang-javascript';
import { html } from '@codemirror/lang-html';
import { css } from '@codemirror/lang-css';
import StatusBar from './StatusBar';
import FlodesErbjudande from './FlodesErbjudande';
import {
  generateStream,
  startBuild,
  getBuildStatus,
  fetchScaffold,
  fetchProjectMd,
  shareApp,
  fetchVersions,
  revertToVersion,
  sparaVersion,
  fetchUtkastStatus,
  publiceraUtkast,
  slangUtkast,
  type UtkastStatus,
  fetchAppSource,
  TESTDATA_MENING,
  TESTDATA_RE,
  listaBilder,
  laddaUppBild,
  taBortBild,
  bildBlock,
  BILD_TYPER,
  type AppBild,
  type AppVersion,
  type GenEvent,
  type ChatMsg,
  type ScaffoldFile,
  loggaChefsbekraftelse,
  type Chefsbekraftelse,
  hamtaFlyttaIn,
  flyttaInGrund,
  type FlyttaInPlan,
  type FlyttaInSteg,
  hamtaRegistretsNamn,
} from '../lib/api';
import { namnForBygge } from '../lib/appnamn';
import { stegEfter, stegRubrik, type GenSteg } from '../lib/gensteg';
import { backendNamn } from '../lib/backendNamn';
import { buildAttachmentBlock, checkPromptBudget, etiketterFor, exempelbilderFor, extractFile, type Attachment, type EtikettUt } from '../lib/attachments';
import { etikettText } from '../lib/etiketter';
import { MAX_SKARMDUMPAR, bilderIUrklipp, tillSkarmdump } from '../lib/skarmdump';
import { useProfil } from '../lib/profil';

interface Props {
  initialPrompt: string;
  templateId?: string;
  hasScaffold?: boolean;
  // Mallens skelett är den färdiga appen och startprompten är orörd: bygg skelettet direkt,
  // utan modell. Samma app varje gång (demomallen). Ändringar efteråt går via chatten som vanligt.
  exaktMall?: boolean;
  isAdmin?: boolean;
  openLane?: boolean; // Skapa öppen lane: tillåt allowlistade embeds (resolveras serverside)
  attachments?: Attachment[]; // filuppladdning: underlag vars text injiceras i första bygg-prompten
  // "Öppna & fortsätt redigera": en befintlig app:s källkod laddas in i stället för ett
  // nytt bygge. Filerna sås in som syntetisk chatt-historik så modellen ser dem och kan ändra.
  editApp?: { id: string; title: string; files: { path: string; content: string }[] };
  // Förifylld ändring i chattrutan när en befintlig app öppnas. (Flytta in backend föreslås
  // sedan 2026-11-24 i steg av arbetsytan själv, inte som förifylld text.)
  forslag?: string;
  // Chefsbekräftelsen från skrivfältet (nya flödet). Loggas en gång, när en NY app
  // startas — inte när en befintlig app redigeras vidare: bekräftelsen hör till
  // beslutet att bygga appen, inte till varje ändring av den.
  chefsbekraftelse?: Chefsbekraftelse;
  onBack: () => void;
}

// Bygg ett boltArtifact av befintliga filer — exakt formatet modellen själv producerar,
// så den känner igen "sina" filer som nuvarande tillstånd och kan skriva om dem.
function boltArtifactOf(title: string, files: { path: string; content: string }[]): string {
  const blocks = files
    .map((f) => `<boltAction type="file" filePath="${f.path}">\n${f.content}\n</boltAction>`)
    .join('\n');
  return `<boltArtifact id="app" title="${title}">\n${blocks}\n</boltArtifact>`;
}

// En mall kan ha färdiga statiska sidor i public/ (Beccas godbitar: ~300 sparade sidor, 3,6 MB).
// De byggs som vanligt men läggs inte i modellens text – de spränger prompten. Modellen får en
// rad om att de finns, så att en ändring i chatten inte skriver om dem.
function utanSparadeSidor(files: { path: string; content: string }[]): { path: string; content: string }[] {
  const sidor = files.filter((f) => /^public\/.+\.(html|css|svg)$/i.test(f.path));
  if (sidor.length < 20) return files;
  const ovriga = files.filter((f) => !sidor.includes(f));
  return [...ovriga, {
    path: 'public/SPARADE_SIDOR.txt',
    content: `${sidor.length} färdiga statiska sidor ligger i public/ (visas inte här). Rör dem inte; de byggs som de är.`,
  }];
}

// Filer i appen som ett byggfel nämner (Flytta in i steg: de följer med till lagningen).
function filerIFel(fel: string[], finns: string[]): string[] {
  const text = fel.join('\n');
  return finns.filter((p) => text.includes(p));
}

// Visningstext i chatten: strippa bolt-block (de hör till modellen, inte människan).
// Vanliga svar innehåller ingen fil-XML (filer kommer som separata events) → no-op där.
function chatText(content: string): string {
  return content
    .replace(/<boltArtifact[\s\S]*?<\/boltArtifact>/g, '')
    .replace(/<boltAction[\s\S]*?<\/boltAction>/g, '')
    // Under strömningen är sista blocket ÖPPET — sluttaggen har inte kommit än, så
    // reglerna ovan missar det och råkoden rann ut i chattbubblan medan filen skrevs
    // ("Koden pushar ner fönstret"). Klipp allt från en oavslutad start-tagg och framåt;
    // filerna visas i fil-listan, inte som text.
    .replace(/<bolt(?:Artifact|Action)\b[\s\S]*$/, '')
    // Testdata-meningen läggs till av FormA(I) på varje ändring, inte av användaren.
    .replace(/\n*Bygg med påhittade testdata[^\n]*$/i, '')
    .trim();
}

// Modellval för LLM-admins (speglar bolt LOGG #2). PILOTBESLUT 2026-09-30: STANDARD i
// BÅDA lanes = formai-cloud (OpenAI GPT-5.5, USA). Förut var säkra lanen låst till den
// lokala modellen även när innehållet var öppet — byggena tog 6–7 min och höll GPU:n.
// Klassningsgrinden (guard-model) byter fortfarande ned till den lokala modellen så fort
// klassen inte är öppen, och badgen visar alltid den effektiva modellen. Icke-admins är
// låsta till standarden (väljaren visas inte).
const OPEN_MODEL = 'formai-cloud';
const LOCAL_MODEL = 'formai-coder'; // organisationens egen server — dit klassningen nedgraderar icke-öppet
const MODELS: { id: string; label: string }[] = [
  { id: 'formai-cloud', label: 'GPT-5.5 (moln, USA – endast öppet material)' },
  { id: 'formai-frontier', label: 'Claude Opus (moln, USA – endast öppet material)' },
  { id: 'formai-coder', label: 'Lokal AI (egen server)' },
];

// B5.4: bygg modell-prompten ovanpå ett kod-skelett (speglar A4 _scaffold_prompt i
// e2e_mallar.py). Modellen får skelettet + instruktion att bara skriva om de filer den
// ändrar; orörda skelettfiler behålls (merge sker i fil-mappen, model vinner per sökväg).
function scaffoldPrompt(startprompt: string, scaffold: ScaffoldFile[]): string {
  const blocks = utanSparadeSidor(scaffold).map((f) => `--- ${f.path} ---\n${f.content}`).join('\n');
  return (
    `${startprompt}\n\n` +
    "Du får ett FÄRDIGT, byggbart Vite + React-skelett nedan. UPPGIFT: ändra/utöka BARA det som " +
    "behövs för beskrivningen ovan och fyll i platserna märkta 'SLOT:'. Behåll skelettets struktur, " +
    "relativa bas (base:'./') och att det bygger. Lägg INTE till nya npm-beroenden om det inte krävs. " +
    'Skriv om HELA filer du ändrar som <boltAction type="file" filePath="src/...">-block med ' +
    'relativa sökvägar. Returnera bara de filer du faktiskt ändrar eller lägger till.\n\n' +
    '=== BEFINTLIGT SKELETT ===\n' +
    blocks
  );
}

// En bubbla i vyn. `dold` = meddelandet SKICKAS till modellen men visas inte: så ligger
// reparationsprompten ("Bygget misslyckades med följande fel … skriv om ENDAST de filer
// …"). Den syntes förut i chatten — maskineri som fick användaren att tro att hon själv
// förväntades göra något med det (åtgärdslistan punkt 6).
type VyMsg = ChatMsg & { dold?: boolean };

type Tab = 'preview' | 'code' | 'overview' | 'history';
type Status = 'generating' | 'done' | 'error';

// Förhandsvisningen först (åtgärdslistan punkt 2). Koden öppnades förvalt, så det
// användaren fick se av sitt bygge var en fil-lista — inte appen. Kod är kvar, men som
// sekundär flik för den som vill titta.
const TABS: { id: Tab; label: string; icon: typeof Eye }[] = [
  { id: 'preview', label: 'Förhandsvisning', icon: Eye },
  { id: 'code', label: 'Kod', icon: Code2 },
  { id: 'overview', label: 'Översikt', icon: FileText },
  { id: 'history', label: 'Historik', icon: History },
];

// Vyval som ska följa med mellan besöken (2026-10-27, en pilotanvändare: "en väldigt liten vy att arbeta i
// då det är många saker runtomkring"). Webbläsarens lagring kan saknas (privat fönster,
// blockerad) — då gäller standardvalet och vyn fungerar ändå.
function lasVyval(nyckel: string): boolean {
  try { return window.localStorage.getItem(nyckel) === '1'; } catch { return false; }
}
function sparaVyval(nyckel: string, pa: boolean) {
  try { window.localStorage.setItem(nyckel, pa ? '1' : '0'); } catch { /* bara bekvämlighet */ }
}

// Samma filtyper som startfältet erbjuder (speglar ACCEPT i Landing.tsx).
const ACCEPT =
  '.txt,.csv,.tsv,.md,.markdown,.json,.log,.html,.xml,.svg,.yaml,.yml,.rtf,.pdf,.docx,.xlsx,.xlsm,' +
  'text/*,image/svg+xml,application/pdf,' +
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document,' +
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
// Bilder som ska SYNAS i appen — bara i öppna läget (se app-sandbox/app/bilder.py).
const BILD_ACCEPT = '.png,.jpg,.jpeg,.gif,.webp,.svg,image/png,image/jpeg,image/gif,image/webp,image/svg+xml';

function newProjectId(): string {
  try {
    return 'app-' + crypto.randomUUID().slice(0, 8);
  } catch {
    return 'app-' + Math.random().toString(36).slice(2, 10);
  }
}

// A1 (GENOMGANG): fallback-namn ur prompten när modellen inte gav en artefakt-titel,
// så appar inte alla heter "Min nya app".
function deriveName(prompt: string): string {
  const t = (prompt || '').trim().replace(/\s+/g, ' ');
  if (!t) return 'Min nya app';
  return t.length > 48 ? t.slice(0, 48).trimEnd() + '…' : t;
}

// Byggloggen kommer från vite/esbuild i en terminal → full av ANSI-escapes, och med
// serverns absoluta sökvägar. Båda är brus för en användare (åtgärdslistan punkt 6).
// eslint-disable-next-line no-control-regex
const ANSI = /\u001b\[[0-9;]*m/g;

function stadaLogg(text: string): string {
  return text
    .replace(ANSI, '')
    .replace(/\/(?:app|apps|build|src)\/[\w./-]*?\/(?=src\/|index\.html)/g, '')  // serverns sökväg
    .trim();
}

// "src/App.jsx:175:12: ERROR: Unexpected ..." → "Byggfel i src/App.jsx, rad 175."
// Går det inte att tyda: ge tillbaka första raden städad, hellre än ingenting.
function lasbartFel(rad: string): string {
  const ren = stadaLogg(rad);
  const m = ren.match(/([\w./-]+\.(?:jsx?|tsx?|css|html))(?::(\d+))?/);
  if (m) return `Byggfel i ${m[1]}${m[2] ? `, rad ${m[2]}` : ''}.`;
  return ren.split('\n')[0].slice(0, 160) || 'Bygget misslyckades.';
}

// Vilken fil skriver modellen just nu? Sista boltAction-taggen som ännu inte stängts.
// Ger fil-listan ett ärligt "skrivs"-läge i stället för att filer bara poppar upp klara.
function filSomSkrivs(content: string): string | null {
  const i = content.lastIndexOf('<boltAction');
  if (i === -1) return null;
  const rest = content.slice(i);
  if (rest.includes('</boltAction>')) return null; // blocket är färdigt
  return rest.match(/filePath="([^"]+)"/)?.[1] ?? null;
}

function tidpunkt(sek?: number): string {
  if (!sek) return 'Okänd tidpunkt';
  return new Date(sek * 1000).toLocaleString('sv-SE', {
    day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
  });
}

// Kodvyn ska gå att LÄSA utan att zooma ut (användartest 2026-11-06, punkt 2): datafiler
// har rader på flera tusen tecken, och utan radbrytning syntes bara början av varje rad med
// en vågrät rullist längst ner. Radbrytning + 14 px text. Att redigera själv är inte i fokus.
const LASBAR_KOD = [
  EditorView.lineWrapping,
  EditorView.theme({
    '&': { fontSize: '14px' },
    '.cm-content': { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', lineHeight: '1.6' },
    '.cm-gutters': { fontSize: '12px' },
  }),
];

function langExt(path: string) {
  const p = path.toLowerCase();
  if (p.endsWith('.css')) return [css(), ...LASBAR_KOD];
  if (p.endsWith('.html')) return [html(), ...LASBAR_KOD];
  return [javascript({ jsx: true, typescript: p.endsWith('.ts') || p.endsWith('.tsx') }), ...LASBAR_KOD];
}

export default function Workspace({ initialPrompt, templateId, hasScaffold, exaktMall, isAdmin, openLane, attachments, editApp, forslag, chefsbekraftelse, onBack }: Props) {
  const profil = useProfil();
  // Öppna spårets modell kommer från installationen (FORMAI_OPEN_MODEL via /profil);
  // utan värde gäller OPEN_MODEL. En installation utan molnnycklar sätter den lokala.
  const oppenModell = profil.oppenModell || OPEN_MODEL;
  const modellval = MODELS.some((m) => m.id === oppenModell)
    ? MODELS : [{ id: oppenModell, label: oppenModell }, ...MODELS];
  const [tab, setTab] = useState<Tab>('preview');
  // Mer yta åt appen: chatten kan fällas in, förklaringsraderna kortas och
  // förhandsvisningen visas i helskärm. Helskärmen sparas inte — den ska man inte
  // hamna i av misstag nästa gång.
  const [chattDold, setChattDold] = useState(() => lasVyval('forma.chattDold'));
  // Förklaringarna under statusraden är hopfällda från start (användartest 2026-11-06, punkt 7).
  const [visaForklaring, setVisaForklaring] = useState(() => lasVyval('forma.visaForklaring'));
  const [helskarm, setHelskarm] = useState(false);
  const vaxlaChatt = () => setChattDold((v) => { sparaVyval('forma.chattDold', !v); return !v; });
  const vaxlaForklaring = () => setVisaForklaring((v) => { sparaVyval('forma.visaForklaring', !v); return !v; });
  useEffect(() => {
    if (!helskarm) return;
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setHelskarm(false); };
    window.addEventListener('keydown', esc);
    return () => window.removeEventListener('keydown', esc);
  }, [helskarm]);
  const [selectedModel, setSelectedModel] = useState<string>(oppenModell);
  // Har admin RÖRT väljaren? Innan dess ska lane-valet styra, inte en hårdkodad default.
  const modellValdManuellt = useRef(false);
  const [scaffoldNote, setScaffoldNote] = useState<string>('');
  const [messages, setMessages] = useState<VyMsg[]>([]);
  const [files, setFiles] = useState<Record<string, string>>({});
  const [order, setOrder] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>('generating');
  const [model, setModel] = useState<string>('');
  // Tid sedan AI:n började skriva (2026-11-30). Organisationens egen modell tar 2–5 minuter för en
  // ny app, och utan en klocka ser en tyst minut ut som att det hängt sig.
  const [skrivSedan, setSkrivSedan] = useState<number | null>(null);
  const [nuTid, setNuTid] = useState(() => Date.now());
  useEffect(() => {
    if (status !== 'generating') { setSkrivSedan(null); return; }
    setSkrivSedan((s) => s ?? Date.now());
    const t = window.setInterval(() => setNuTid(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [status]);
  const skrivSek = skrivSedan ? Math.max(0, Math.round((nuTid - skrivSedan) / 1000)) : 0;
  const skrivTid = skrivSek < 60 ? `${skrivSek} s` : `${Math.floor(skrivSek / 60)} min ${String(skrivSek % 60).padStart(2, '0')} s`;
  // Serverns klassning av beskrivningen. Kommer med 'start' och 'done' (generate.py).
  const [klass, setKlass] = useState<string>('');
  const [draft, setDraft] = useState(editApp ? (forslag ?? '') : '');
  const [publishing, setPublishing] = useState(false);
  const [buildMsg, setBuildMsg] = useState('');
  // Planen före koden / kontrollen efter (organisationens egen modell, 'steg' i SSE). Visas där
  // köbeskedet står, tills token-strömmen eller filerna kommer. Ref:en gör att varje token
  // inte behöver en ny rendering bara för att nolla ett steg som redan är nollat.
  const [genSteg, setGenSteg] = useState<GenSteg>(null);
  const genStegRef = useRef<GenSteg>(null);
  const sattGenSteg = (s: GenSteg) => {
    if (s === genStegRef.current) return;
    genStegRef.current = s;
    setGenSteg(s);
  };
  // Servern klippte historiken för att samtalet skulle rymmas i modellen.
  const [historikNotis, setHistorikNotis] = useState('');
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [overview, setOverview] = useState('');
  const [shareOpen, setShareOpen] = useState(false);
  const [shareEmail, setShareEmail] = useState('');
  const [shareMsg, setShareMsg] = useState('');
  const [shareBusy, setShareBusy] = useState(false);
  const published = previewUrl !== null;
  // Filen modellen håller på med just nu (öppet block i sista assistent-svaret).
  const skrivsNu =
    status === 'generating' ? filSomSkrivs(messages[messages.length - 1]?.content ?? '') : null;

  const [appTitle, setAppTitle] = useState<string>('');
  const startedRef = useRef(false);
  // Redigeringsläge → återanvänd appens id så ombyggnaden ersätter samma app (ej en ny).
  const projectId = useRef(editApp?.id ?? newProjectId());
  const appName = appTitle || deriveName(initialPrompt);
  // Byggd med "Bygg med testdata" på startsidan (klassningens alternativ C, 2026-11-06).
  const testdataApp = TESTDATA_RE.test(initialPrompt);

  // A2 (GENOMGANG) reparationsloop: bygg-/genererings-loopen är async, så vi speglar
  // filer/ordning/meddelanden i refs (skrivs synkront i händelsehanteraren) → loopen
  // läser ALLTID senaste värdet, inte en stale closure.
  const filesRef = useRef<Record<string, string>>({});
  const orderRef = useRef<string[]>([]);
  const messagesRef = useRef<VyMsg[]>([]);
  // Gen-fail: modellen kan strömma ren text UTAN att skriva några fil-block (t.ex. när
  // prompten är så lång att den äter kontexten). Servern loggade det som warn, men UI:t
  // visade "klart" med noll filer → bygget såg lyckat ut fast ingenting hände
  // (Marias bygge 2026-07-03). Vi räknar filer PER körning och larmar + erbjuder omkörning.
  const runFilesRef = useRef(0);
  const lastRunRef = useRef<{ history: ChatMsg[]; firstPrompt?: string; forceModel?: string; etiketter?: EtikettUt[]; filer?: string[] } | null>(null);
  const [genFailed, setGenFailed] = useState(false);
  // Gen-fail för att svaret kapades vid taket (inte för att AI:n svarade i text) —
  // kräver ett annat råd: be om mindre i taget, inte "korta ner beskrivningen".
  const [genAvkortad, setGenAvkortad] = useState(false);
  const [followupError, setFollowupError] = useState('');
  // Flytta in backend i steg (2026-11-24). Servern räknar ut vad som återstår ur källkoden;
  // planen hämtas när appen öppnas och efter varje bygge, och nästa steg föreslås i chatten.
  // En stor app ryms inte i den lokala modellen i ett svar (Migdalor: 94 filer).
  const [flytta, setFlytta] = useState<FlyttaInPlan | null>(null);
  const [flyttaBusy, setFlyttaBusy] = useState(false);
  const [flyttaFel, setFlyttaFel] = useState('');
  // Filerna i steget som körs: lagningen efter ett byggfel skickar dem och filerna som felen
  // nämner, i stället för hela appen.
  const stegFilerRef = useRef<string[] | null>(null);
  const laddaFlyttaIn = async () => {
    const p = await hamtaFlyttaIn(projectId.current);
    setFlytta(p && p.steg.length ? p : null);
  };
  // Handredigering i kodfliken: filer användaren själv skrivit i sedan senaste AI-körning
  // eller bygge. Vi håller reda på dem av två skäl: (1) markera i fillistan så ingen tror
  // att ändringen redan är publicerad, (2) mata in dem i nästa följdfråga — annars skriver
  // modellen om ovanpå SIN gamla version och handändringen försvinner tyst.
  const [editedPaths, setEditedPaths] = useState<string[]>([]);
  const editedRef = useRef<Set<string>>(new Set());
  // Räknare för autobygget: ökas när en generering skrivit filer klart (se handleEvent).
  const [autoBuildTick, setAutoBuildTick] = useState(0);
  // Städad bygglogg, visas hopfälld bakom "Visa teknisk logg" när ett bygge fallerat.
  const [byggLogg, setByggLogg] = useState('');
  // Versionshistorik: en återställningspunkt per lyckat bygge. Tom lista = appen har
  // aldrig byggts klart, och då visas ingen flik alls.
  const [versions, setVersions] = useState<AppVersion[]>([]);
  const [revertBusy, setRevertBusy] = useState<number | null>(null);
  const [versionMsg, setVersionMsg] = useState('');
  // Utkastläget (2026-10-12): byggen hamnar i ett utkast som bara ägaren ser. Kollegorna
  // ser appen först när ägaren trycker "Publicera ändringar".
  const [utkastSt, setUtkastSt] = useState<UtkastStatus | null>(null);
  const [publicerar, setPublicerar] = useState(false);
  const [publiceratMsg, setPubliceratMsg] = useState('');
  const [slanger, setSlanger] = useState(false);
  // Bilagor i ITERATIONEN (åtgärdslistan punkt 7). Skickas med nästa följdfråga och
  // töms sedan — de hör till den ändringen, inte till hela samtalet.
  const [itAttachments, setItAttachments] = useState<Attachment[]>([]);
  const [itFilFel, setItFilFel] = useState('');
  const filInputRef = useRef<HTMLInputElement>(null);
  // Skrivrutan växer med texten (upp till 40 % av fönstret; CSS-taket gäller ovanför).
  const draftRef = useRef<HTMLTextAreaElement>(null);
  // Höjden räknades förut BARA när texten ändrades. Ändrades bredden i stället — chatten
  // fälldes ut, fönstret ändrade storlek, en banderoll försvann — stod rutan kvar på en höjd
  // uträknad för en annan bredd, och en lång ändringsprompt syntes som en rad eller två
  // (användartest 2026-11-06, punkt 3). Nu räknas den om även när rutans bredd ändras.
  const mataSkrivruta = () => {
    const el = draftRef.current;
    if (!el || !el.offsetParent) return;      // dold (infälld chatt) → mät när den syns
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight + 2, Math.round(window.innerHeight * 0.45))}px`;
  };
  useEffect(mataSkrivruta, [draft]);
  useEffect(() => {
    const el = draftRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    let bredd = el.clientWidth;
    const ro = new ResizeObserver(() => {
      if (el.clientWidth === bredd) return;    // höjdändringen vi själva gjorde → ingen loop
      bredd = el.clientWidth;
      mataSkrivruta();
    });
    ro.observe(el);
    window.addEventListener('resize', mataSkrivruta);
    return () => { ro.disconnect(); window.removeEventListener('resize', mataSkrivruta); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Bilder i appen (öppna läget, 2026-10-05): laddas upp DIREKT till servern och läggs in
  // i appen vid varje bygge. Modellen får bara veta vilka som finns (bildBlock i nästa fråga).
  const [bilder, setBilder] = useState<AppBild[]>([]);
  const [nyaBilder, setNyaBilder] = useState<string[]>([]);
  const [bildBesked, setBildBesked] = useState('');
  useEffect(() => {
    void listaBilder(projectId.current).then(setBilder);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const laddaUpp = async (f: File) => {
    if (!openLane) {
      setItFilFel('Bilder kan bara läggas i appar i Öppen miljö.');
      return;
    }
    try {
      const r = await laddaUppBild(projectId.current, f, true);
      setBilder(r.bilder);
      setNyaBilder((prev) => (prev.includes(r.bild.namn) ? prev : [...prev, r.bild.namn]));
      setBildBesked(`${r.bild.namn} är uppladdad. Skriv var den ska synas, t.ex. "lägg loggan i sidhuvudet".`);
    } catch (e) {
      setItFilFel(e instanceof Error ? e.message : `Kunde inte ladda upp ${f.name}.`);
    }
  };
  const taBort = async (namn: string) => {
    try {
      setBilder(await taBortBild(projectId.current, namn));
      setNyaBilder((prev) => prev.filter((n) => n !== namn));
      setBildBesked(`${namn} är borttagen. Be AI:n ta bort den ur appen också, annars blir det en trasig bild.`);
    } catch (e) {
      setItFilFel(e instanceof Error ? e.message : `Kunde inte ta bort ${namn}.`);
    }
  };

  const laggTillFiler = async (filer: File[]) => {
    setItFilFel('');
    setBildBesked('');
    for (const f of filer) {
      if (BILD_TYPER.test(f.name)) {
        await laddaUpp(f);
        continue;
      }
      try {
        const a = await extractFile(f);
        setItAttachments((prev) => (prev.some((x) => x.name === a.name) ? prev : [...prev, a]));
      } catch (e) {
        setItFilFel(e instanceof Error ? e.message : `Kunde inte läsa ${f.name}.`);
      }
    }
  };
  // Skärmdumpar som AI:n får TITTA på (klistras in med Ctrl+V). Skilt från gemet, som lägger
  // bilder I appen. Bara öppna läget; följer bara med nästa fråga. Se lib/skarmdump.ts.
  const [skarmdumpar, setSkarmdumpar] = useState<string[]>([]);
  const klistraIn = async (e: React.ClipboardEvent) => {
    const filer = bilderIUrklipp(e.clipboardData);
    if (!filer.length) return;            // vanlig text → klistras in som vanligt
    e.preventDefault();
    await visaForAI(filer);
  };
  // Samma väg för en vald bildfil (knappen "Visa AI:n en bild", 2026-11-06). Ctrl+V var
  // enda sättet, och det hittade ingen i användartestet ("det går inte att lägga in bilder
  // som exempel på hur det visuellt ska se ut").
  const exempelInputRef = useRef<HTMLInputElement>(null);
  const visaForAI = async (filer: File[]) => {
    if (!openLane) {
      setItFilFel('AI:n kan bara titta på bilder i appar i Öppen miljö. Beskriv i ord vad du vill ändra.');
      return;
    }
    setItFilFel('');
    for (const f of filer) {
      try {
        const data = await tillSkarmdump(f);
        setSkarmdumpar((prev) => (prev.length >= MAX_SKARMDUMPAR ? prev : [...prev, data]));
      } catch (err) {
        setItFilFel(err instanceof Error ? err.message : 'Skärmdumpen kunde inte läsas.');
      }
    }
  };
  const MAX_REPAIR = 3; // max antal auto-lagningsförsök efter ett misslyckat bygge (Lovable-likt: iterera tills det funkar)
  // Samma begärda modell i båda lanes (GPT-5.5); servern nedgraderar icke-öppet till lokalt.
  // Lanen styr fortfarande prompten, embeds och CSP — inte längre modellen.
  const laneModel = oppenModell;

  /** Beskedet om VAR appen byggdes, på vanlig svenska.
   *
   *  Sanningen är `model` (vad som faktiskt kördes) och `klass` (varför) — båda kommer
   *  från servern, inte från något användaren klickade på. Vi låtsas därför aldrig om
   *  ett val hen inte gjort; vi berättar vad som hände.
   *
   *  formai-coder är den lokala modellen på organisationens server. Allt annat är moln. */
  const laneNotis = (() => {
    if (!model) return null;
    const lokalt = model === LOCAL_MODEL;
    if (lokalt) {
      // Persondata är det vanligaste skälet och det enda som behöver ett LÖFTE, inte
      // bara en förklaring: det är därför meningen slutar i vad det innebär för datan.
      const persondata = klass === 'personuppgift' || klass === 'känslig';
      return {
        sakert: true,
        rubrik: 'Byggd på den säkra delen.',
        // Den korta raden i statusraden. Skälet (texten nedan) fälls ut bakom "Varför?".
        kort: 'Byggd på organisationens egen server',
        // ⚠️ ORDVALET ÄR INTE KOSMETIK. "Din beskrivning innehåller personuppgifter" är
        // ett PÅSTÅENDE OM ANVÄNDAREN, och det är ofta falskt: klassningen läser ORD, så
        // en app som HANDLAR om dataskydd ("DPIA-assistent", "personuppgifter") flaggas
        // fast inga personuppgifter finns någonstans. En användare fick det beskedet
        // 2026-09-25 medan hon beskrev en kortlista över AI-verktyg. Säg vad systemet
        // såg och vad det gjorde — anklaga inte den som skrev.
        text: persondata
          ? 'Beskrivningen nämner ord som personuppgifter, så appen byggdes av organisationens '
            + 'egen AI-modell på organisationens egen server — även om inga personuppgifter '
            + 'faktiskt förekommer. Ingenting av det du skrev har lämnat organisationen.'
          : 'Appen byggdes av organisationens egen AI-modell på organisationens egen server. Ingenting av '
            + 'det du skrev har lämnat organisationen.',
      };
    }
    return {
      sakert: false,
      rubrik: 'Byggd på den öppna delen.',
      kort: testdataApp
        ? 'Byggd med molnmodell — med påhittade testdata'
        : 'Byggd med molnmodell — inga personuppgifter i beskrivningen',
      text: 'Beskrivningen nämnde inga personuppgifter, så en kraftfullare molnmodell '
        + 'fick bygga appen — det går snabbare och ger ett bättre resultat. Skriver du in '
        + 'personuppgifter i nästa version flyttas bygget automatiskt till organisationens egen server.',
    };
  })();

  // Handredigering: skriv i SAMMA refs som strömmen använder → "Kör på server" laddar
  // upp exakt det som står i editorn, utan mellansteg. Guarden gör funktionen till en
  // no-op när CodeMirror rapporterar ett värde vi själva just satte (modellens ström).
  const editFile = (path: string, content: string) => {
    if (filesRef.current[path] === content) return;
    filesRef.current = { ...filesRef.current, [path]: content };
    setFiles({ ...filesRef.current });
    editedRef.current.add(path);
    setEditedPaths([...editedRef.current]);
  };

  const appendAssistant = (text: string) =>
    setMessages((prev) => {
      const c = [...prev];
      const i = c.length - 1;
      if (i >= 0 && c[i].role === 'assistant') c[i] = { ...c[i], content: c[i].content + text };
      messagesRef.current = c;
      return c;
    });

  const handleEvent = (e: GenEvent) => {
    sattGenSteg(stegEfter(genStegRef.current, e));
    // Planen eller kontrollen pågår: texten visas av genSteg ovan, inget mer att göra här.
    if (e.type === 'steg') return;
    // Kö framför organisationens egen modell: den bygger en app i taget. Utan den här raden
    // sitter den som väntar framför en tom skärm i flera minuter och tror att det
    // hängt sig — samma tystnad vi tog bort i öppna lanen.
    if (e.type === 'queue') {
      setBuildMsg(
        `${e.message || 'Du står i kö.'} Beräknad väntan ${formateraVantan(e.eta_sec)}.`,
      );
      return;
    }
    if (e.type === 'start') {
      setModel(e.model || '');
      setKlass(e.klass || '');
      setBuildMsg('');
      setHistorikNotis(e.notis || '');
    }
    else if (e.type === 'token') appendAssistant(e.text || '');
    else if (e.type === 'file' && e.path) {
      const path = e.path;
      // Modellen vinner per sökväg (merge ovanpå ev. skelett/tidigare bygge).
      filesRef.current = { ...filesRef.current, [path]: e.content || '' };
      if (!orderRef.current.includes(path)) orderRef.current = [...orderRef.current, path];
      // Modellen har nu skrivit om filen (den fick handändringen i historiken) →
      // markeringen "ändrad av mig" gäller inte längre.
      if (editedRef.current.delete(path)) setEditedPaths([...editedRef.current]);
      runFilesRef.current += 1;
      setFiles({ ...filesRef.current });
      setOrder([...orderRef.current]);
      setSelected((prev) => prev ?? path);
    } else if (e.type === 'done') {
      // Bara FÖRSTA bygget får namnge appen. Vid en ändring rubricerar modellen sitt svar
      // efter ändringen ("Uppdatera kontroll 5.2"), och det blev appens namn i Mina appar
      // och hos alla den delats med (2026-10-16).
      if (e.title) { const t = e.title; setAppTitle((prev) => prev || t); }
      // Svaret kapades vid taket och INGEN fil blev klar → ändringen försvann. Måste
      // fångas även när appen har filer sedan tidigare: annars ser det ut som "klart"
      // fast ingenting hände (2026-10-14/15: sju körningar, noll ändringar).
      if (e.avkortad && runFilesRef.current === 0) {
        setGenFailed(true);
        setGenAvkortad(true);
        setStatus('error');
        setBuildMsg('Svaret blev för långt och kapades innan ändringen hann skrivas klart — inget ändrades i appen.');
        appendAssistant(
          '\n\n⚠ Mitt svar blev för långt och kapades innan jag hann skriva klart, så ' +
          'ingenting ändrades i appen. Försök igen — hjälper inte det, be om en ändring ' +
          'i taget (t.ex. bara en vy eller en sektion).',
        );
      } else if (runFilesRef.current === 0 && orderRef.current.length === 0) {
        // Noll filer i körningen OCH inget att visa sedan tidigare → tyst generingsmiss.
        // (En följdfråga som bara besvaras i text är däremot helt legitim.)
        setGenAvkortad(false);
        setGenFailed(true);
        setStatus('error');
        setBuildMsg(
          'AI:n svarade i text i stället för att skriva appens filer — inget bygge skapades. ' +
          'Försök igen, gärna med en kortare beskrivning.',
        );
        appendAssistant(
          '\n\n⚠ Jag skrev ingen kod den här gången — bara text. Det händer oftast när ' +
          'beskrivningen är väldigt lång. Klicka "Försök igen" nedan, eller korta ner ' +
          'underlaget och skicka på nytt.',
        );
      } else {
        // Kapat men några filer hann bli klara: bygg ändå (reparationsloopen tar en
        // saknad import), men säg att sista filen kan saknas.
        if (e.avkortad) {
          appendAssistant(
            '\n\n⚠ Mitt svar kapades innan jag hann skriva klart. Det som blev färdigt ' +
            'byggs nu, men en del av ändringen kan saknas — kontrollera förhandsvisningen.',
          );
        }
        setStatus('done');
        // Åtgärdslistan punkt 2: bygg av dig själv när koden är klar. Att vänta på ett
        // klick var den mest sannolika platsen att ge upp på — den enda instruktionen om
        // "Kör på server" låg i sista meningen av ett chattmeddelande som redan scrollat
        // förbi. Räknaren, inte en boolean: varje NY färdig generering ska bygga om.
        if (runFilesRef.current > 0) setAutoBuildTick((t) => t + 1);
      }
    } else if (e.type === 'error') {
      setStatus('error');
      appendAssistant(e.message ? '\n\n⚠ ' + e.message : '\n\n⚠ Något gick fel.');
    }
  };

  // Returnerar ett promise som resolvar när strömmen tagit slut (efter done/error) →
  // bygg-loopen kan await:a en regenerering. filesRef är då redan uppdaterad.
  const run = (
    history: VyMsg[],
    firstPrompt?: string,
    forceModel?: string,
    doljSistaFragan = false,   // reparationsprompten: skicka, men visa inte
    etiketter?: EtikettUt[],   // Purview-etiketter på just den här turens bilagor
    bilder?: string[],         // skärmdumpar som AI:n får se, bara med den här frågan
    filer?: string[],          // Flytta in i steg: bara de här filerna ur appen till modellen
  ): Promise<void> => {
    setStatus('generating');
    sattGenSteg(null);
    runFilesRef.current = 0;
    lastRunRef.current = { history, firstPrompt, forceModel, etiketter, filer };
    setGenFailed(false);
    // OBS: buildMsg nollas INTE här — reparationsloopen sätter sin statustext strax före
    // run() och den ska stå kvar medan modellen lagar. Nollas i stället av anroparen.
    const synligHistorik = doljSistaFragan
      ? history.map((m, i) => (i === history.length - 1 ? { ...m, dold: true } : m))
      : history;
    const withAssistant: VyMsg[] = [...synligHistorik, { role: 'assistant' as const, content: '' }];
    setMessages(withAssistant);
    messagesRef.current = withAssistant;
    // Icke-admin → standarden (cloud-eu); admin → vald modell (guard-model kan ändå nedgradera).
    // forceModel tvingar en specifik modell oavsett admin/val — auto-lagningsloopen använder det
    // för att ALLTID laga byggfel med EU-modellen (lokala formai-coder klarar inte byggfel). Serverns
    // klassningsgrind nedgraderar ändå till lokal om innehållet skulle vara person-/känsligt.
    // ⚠️ Admins fick FÖRR alltid väljarens default (formai-coder) medan vanliga användare
    // fick lane-modellen. Följden: den som testar plattformen mest fick den långsammaste
    // modellen i öppna lanen — utan att förstå varför, eftersom klassningen sa 'öppen'
    // och guard-model föreslog frontier. Nu styr lane-valet tills admin RÖR väljaren.
    // Grinden är oförändrad: säger klassningen personuppgift nedgraderas det ändå.
    const adminModell = modellValdManuellt.current ? selectedModel : laneModel;
    const useModel = forceModel ?? (isAdmin ? adminModell : laneModel);
    const opts = firstPrompt
      ? { projectId: projectId.current, prompt: firstPrompt, model: useModel, openLane, etiketter, skarmdumpar: bilder }
      : {
          projectId: projectId.current,
          messages: history.map(({ role, content }) => ({ role, content })),
          model: useModel,
          openLane,
          etiketter,
          skarmdumpar: bilder,
          filer,
        };
    // Bryts strömmen utan done/error får stegtexten inte bli stående.
    return generateStream(opts, handleEvent).finally(() => sattGenSteg(null));
  };

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    // "Öppna & fortsätt redigera": ladda befintliga filer + så in dem som syntetisk historik
    // (en assistent-tur med appens boltArtifact) så modellen ser nuläget. Inget auto-bygge.
    if (editApp) {
      filesRef.current = Object.fromEntries(editApp.files.map((f) => [f.path, f.content]));
      orderRef.current = editApp.files.map((f) => f.path);
      setFiles({ ...filesRef.current });
      setOrder([...orderRef.current]);
      setSelected(editApp.files[0]?.path ?? null);
      setAppTitle(editApp.title);
      const seed: ChatMsg[] = [
        { role: 'user', content: `Fortsätt på min befintliga app "${editApp.title}".` },
        {
          role: 'assistant',
          content:
            'Appen är inläst och redo att redigera. Skriv vad du vill ändra så uppdaterar jag den — ' +
            'ändringen byggs i ett utkast som du tittar på och sedan publicerar med "Publicera ändringar".\n\n' +
            boltArtifactOf(editApp.title, editApp.files),
        },
      ];
      setMessages(seed);
      messagesRef.current = seed;
      setStatus('done');
      // Förhandsvisningen visar UTKASTET (faller tillbaka på den publicerade om utkast saknas).
      setPreviewUrl(`/app/${encodeURIComponent(editApp.id)}/_utkast/`);
      fetchProjectMd(editApp.id).then(setOverview).catch(() => {});
      void laddaVersioner(true);
      void laddaFlyttaIn();
      return;
    }
    (async () => {
      let firstPrompt = initialPrompt;
      // B5.4: mall med kod-skelett → förladda fil-trädet och bygg prompten ovanpå skelettet.
      if (hasScaffold && templateId) {
        const scaffold = await fetchScaffold(templateId);
        if (scaffold.length) {
          filesRef.current = Object.fromEntries(scaffold.map((f) => [f.path, f.content]));
          orderRef.current = scaffold.map((f) => f.path);
          setFiles({ ...filesRef.current });
          setOrder([...orderRef.current]);
          setSelected(scaffold.find((f) => f.path === 'src/App.jsx')?.path ?? scaffold[0].path);
          if (exaktMall) {
            // Färdig app: ingen generering. Filerna sås in som en assistent-tur i modellens
            // eget format (samma grepp som "Öppna & fortsätt redigera"), så att en ändring
            // i chatten efteråt utgår från exakt den här koden. Sedan bygget direkt.
            const titel = /<title>([^<]{1,80})<\/title>/i
              .exec(scaffold.find((f) => f.path === 'index.html')?.content ?? '')?.[1]?.trim() || deriveName(initialPrompt);
            setAppTitle(titel);
            setScaffoldNote(`Färdig mall · ${scaffold.length} filer · byggs utan AI-generering`);
            const seed: VyMsg[] = [
              { role: 'user', content: initialPrompt },
              {
                role: 'assistant',
                content:
                  `Mallen "${titel}" är en färdig app – den byggs nu på servern precis som den är, ` +
                  'utan att AI:n skriver om den. Bygget kontrolleras som alla andra: rök-test, ' +
                  'kodgranskning och beroendekontroll. Vill du ändra något efteråt: skriv det här i chatten.\n\n' +
                  'Bygget hamnar i utkastet — titta i förhandsvisningen och tryck på Publicera ändringar när du är nöjd.\n\n' +
                  boltArtifactOf(titel, utanSparadeSidor(scaffold)),
              },
            ];
            setMessages(seed);
            messagesRef.current = seed;
            setStatus('done');
            if (chefsbekraftelse) await loggaChefsbekraftelse(projectId.current, chefsbekraftelse);
            setAutoBuildTick((t) => t + 1);
            return;
          }
          setScaffoldNote(`Mall förinläst · ${scaffold.length} skelettfiler`);
          firstPrompt = scaffoldPrompt(initialPrompt, scaffold);
        }
      }
      // Filuppladdning: injicera den extraherade texten i MODELLENS prompt (klassificeras
      // serverside som resten av prompten). Chatten visar ren text + en diskret bilaga-notis.
      const atts = attachments ?? [];
      firstPrompt += buildAttachmentBlock(atts, openLane);
      const textBilagor = atts.filter((a) => !a.bild);
      const exempel = exempelbilderFor(atts);
      const shownNote = (textBilagor.length
        ? `\n\n📎 Bifogade underlag: ${textBilagor.map((a) => a.name).join(', ')}`
        : '')
        + (exempel.length
          ? `\n\n[${exempel.length === 1 ? 'En exempelbild bifogad' : `${exempel.length} exempelbilder bifogade`}]`
          : '');
      // Visa ren prompt (+ bilaga-notis) i chatten; modellen får skelett-/bilage-augmenterad prompt.
      // Exempelbilderna (startsidans +) följer med som bilder. Servern släpper bara fram dem i
      // öppna läget och säger annars till i chatten (generate.py, bifoga_skarmdumpar).
      // Chefsbekräftelsen loggas FÖRE bygget startar, så att raden finns även om bygget
      // kraschar: den säger att personen intygade något, inte att bygget lyckades.
      // loggaChefsbekraftelse sväljer sina egna fel — den får aldrig stoppa ett bygge.
      if (chefsbekraftelse) await loggaChefsbekraftelse(projectId.current, chefsbekraftelse);
      run([{ role: 'user', content: initialPrompt + shownNote }], firstPrompt, undefined, false, etiketterFor(atts), exempel);
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Kör om senaste genereringen oförändrad (efter en gen-fail). Modellen är samplad med
  // temperatur > 0 → ett nytt försök på samma prompt ger ofta filer.
  const retryGeneration = () => {
    const last = lastRunRef.current;
    if (!last || status === 'generating') return;
    setBuildMsg('');
    run(last.history, last.firstPrompt, last.forceModel, false, last.etiketter, undefined, last.filer);
  };

  const sendFollowup = () => {
    // Bara en bild uppladdad, ingen text? Då är frågan underförstådd.
    const text = draft.trim()
      || (nyaBilder.length ? 'Använd de nyss uppladdade bilderna i appen där de passar bäst.' : '')
      || (skarmdumpar.length ? 'Titta på bilden: gör appen som den visar, eller rätta det som ser fel ut.' : '');
    if ((!text && !itAttachments.length) || status === 'generating') return;
    // Historiken får en notering — själva bilden skickas bara med den här frågan.
    const skarmNot = skarmdumpar.length === 1
      ? '\n\n[En bild bifogad]'
      : skarmdumpar.length > 1 ? `\n\n[${skarmdumpar.length} bilder bifogade]` : '';
    // Bifogade filer i iterationen läggs i frågan, precis som på startsidan.
    const bilageBlock = buildAttachmentBlock(itAttachments, openLane);
    const etiketter = etiketterFor(itAttachments);
    // Handredigerade filer har modellen aldrig sett — de finns bara i filesRef. Sås in
    // som en assistent-tur i modellens eget artefaktformat (samma grepp som "Öppna &
    // fortsätt redigera"), annars utgår den från sin egen gamla version av filen.
    const handEdits = orderRef.current
      .filter((p) => editedRef.current.has(p))
      .map((p) => ({ path: p, content: filesRef.current[p] ?? '' }));
    const history: ChatMsg[] = [
      ...messages.filter((m) => m.content.trim().length > 0),
      ...(handEdits.length
        ? [
            {
              role: 'assistant' as const,
              content:
                'Användaren har redigerat följande filer för hand. Detta är filernas ' +
                'nuvarande innehåll — utgå från det.\n\n' +
                boltArtifactOf(appName, handEdits),
            },
          ]
        : []),
      // Bildblocket följer med VARJE fråga när appen har bilder — annars glömmer modellen
      // dem när historiken kortas, och skriver om en sidhuvudlogga till en platshållare.
      // Testdata-appen (2026-11-06): meningen följer med varje ändring, så att klassningen av
      // ändringen bedömer faktiska uppgifter och inte ord. Den döljs i chatten (chatText).
      { role: 'user', content: text + skarmNot + bilageBlock + bildBlock(bilder, nyaBilder)
          + (testdataApp ? `\n\n${TESTDATA_MENING}` : '') },
    ];
    // Promptbudget: BARA det användaren skriver/bifogar NU — samma bokföring som startsidan
    // och som servern (app-sandbox generate.py, ändrat där 2026-09-25). Historiken (din
    // första text + appens hela kod i varje svar) är vår bokföring: servern kortar den
    // själv. Räknades historiken här fick man "underlaget är för långt" på en enda mening
    // efter första bygget — samma text som startsidan just godtagit (anmält 2026-10-02).
    const overBudget = checkPromptBudget(text, itAttachments, openLane).error;
    if (overBudget) {
      setFollowupError(overBudget);
      return;
    }
    setFollowupError('');
    stegFilerRef.current = null;   // en egen ändring, inte ett steg i flytten
    setDraft('');
    setItAttachments([]);   // bilagorna hörde till den här ändringen
    setNyaBilder([]);       // nu vet modellen om dem
    setBildBesked('');
    setItFilFel('');
    setBuildMsg('');
    const bilderNu = skarmdumpar;
    setSkarmdumpar([]);
    run(history, undefined, undefined, false, etiketter, bilderNu);
  };

  // Versionen som koden i den här fliken bygger på (2026-10-21). Ett bygge skickar HELA
  // källkoden; en gammal flik skrev tyst över en nyare version. Servern nekar (409) när historiken
  // har en nyare topp. Uppdateras BARA när fliken vet att den har den senaste koden: när appen
  // läses in, efter ett eget bygge, och efter släng/återgång (då koden synkas hem).
  // undefined = okänd (ny app) → ingen kontroll.
  const basVersion = useRef<number | null | undefined>(undefined);

  const laddaVersioner = async (uppdateraBas = false) => {
    setVersions(await fetchVersions(projectId.current));
    const st = await fetchUtkastStatus(projectId.current);
    setUtkastSt(st);
    if (uppdateraBas && st) basVersion.current = st.utkast_version ?? null;
  };

  // Gör utkastet live. Bygget har redan skett — det här är en filkopiering, så det går fort.
  const handlePubliceraUtkast = async () => {
    if (publicerar || publishing) return;
    setPublicerar(true);
    setPubliceratMsg('');
    const r = await publiceraUtkast(projectId.current);
    setPublicerar(false);
    if (!r.ok) {
      setPubliceratMsg(r.error || 'Det gick inte att publicera.');
      return;
    }
    setPubliceratMsg('Publicerat! Nu ser alla som har tillgång till appen den här versionen.');
    await laddaVersioner();
  };

  // Spara en version som "bra" — den gallras då aldrig, hur många byggen som än följer.
  const handleSpara = async (v: { version: number; sparad?: boolean; namn?: string }) => {
    setVersionMsg('');
    let namn = '';
    if (!v.sparad) {
      const svar = window.prompt('Ge versionen ett namn så du känner igen den (valfritt):', '');
      if (svar === null) return; // avbröt
      namn = svar;
    } else if (!window.confirm(`Sluta spara version ${v.version}? Den gallras då som de andra när den blir för gammal.`)) {
      return;
    }
    const r = await sparaVersion(projectId.current, v.version, !v.sparad, namn);
    if (!r.ok) {
      setVersionMsg(r.error || 'Det gick inte att spara versionen.');
      return;
    }
    await laddaVersioner();
    setVersionMsg(v.sparad ? `Version ${v.version} är inte längre sparad.` : `Version ${v.version} är sparad och försvinner inte.`);
  };

  // Efter "Återgå hit" eller "Släng utkastet" ligger annan kod på servern än den som står i
  // chatten. Läs hem den till editorn OCH lägg den som en dold assistent-tur i chatten —
  // annars utgår modellen vid nästa ändring från den kod som just kastades (historiken
  // bär varje tidigare svars filer). Returnerar false om koden inte gick att läsa.
  const synkaKoden = async (orsak: string): Promise<boolean> => {
    try {
      const src = await fetchAppSource(projectId.current);
      filesRef.current = Object.fromEntries(src.files.map((f) => [f.path, f.content]));
      orderRef.current = src.files.map((f) => f.path);
      setFiles({ ...filesRef.current });
      setOrder([...orderRef.current]);
      setSelected(src.files[0]?.path ?? null);
      editedRef.current.clear();
      setEditedPaths([]);
      const tur: VyMsg = {
        role: 'assistant',
        dold: true,
        content: `${orsak} Detta är appens nuvarande filer — utgå från dem, inte från tidigare versioner i samtalet.\n\n`
          + boltArtifactOf(appName, src.files),
      };
      setMessages((prev) => {
        const c = [...prev, tur];
        messagesRef.current = c;
        return c;
      });
      return true;
    } catch {
      return false;
    }
  };

  // Släng utkastet: källkod och förhandsvisning tillbaka till den publicerade versionen.
  const handleSlangUtkast = async () => {
    if (slanger || publishing || publicerar) return;
    if (!window.confirm('Släng ändringarna i utkastet och gå tillbaka till den publicerade versionen?\n\n'
      + 'Utkastet finns kvar i Historik om du ångrar dig.')) return;
    setSlanger(true);
    setPubliceratMsg('');
    const r = await slangUtkast(projectId.current);
    if (!r.ok) {
      setSlanger(false);
      setPubliceratMsg(r.error || 'Det gick inte att slänga utkastet.');
      return;
    }
    const ok = await synkaKoden('Användaren har slängt utkastet; appen är tillbaka på den publicerade versionen.');
    setPreviewUrl(`/app/${encodeURIComponent(projectId.current)}/_utkast/?v=${Date.now()}`);
    await laddaVersioner(ok);
    setSlanger(false);
    setPubliceratMsg(ok
      ? 'Utkastet är slängt — du är tillbaka på den publicerade versionen.'
      : 'Utkastet är slängt, men koden kunde inte läsas in i editorn. Ladda om sidan innan du ändrar vidare.');
    setTab('preview');
  };

  // Återgå till en tidigare version. Servern kopierar tillbaka både källkod och bygge,
  // så appen är live på den gamla koden direkt — inget nytt bygge, ingen ny väntan.
  // Vi hämtar hem källkoden efteråt så att editorn visar det som faktiskt körs nu.
  const handleRevert = async (v: number) => {
    if (revertBusy !== null || publishing) return;
    setRevertBusy(v);
    setVersionMsg('');
    const r = await revertToVersion(projectId.current, v);
    if (!r.ok) {
      setVersionMsg(r.error || 'Återgången gick inte.');
      setRevertBusy(null);
      return;
    }
    if (!(await synkaKoden(`Användaren har gått tillbaka till version ${v}.`))) {
      // Appen ÄR återställd även om vi inte kunde läsa hem koden — säg det, göm det inte.
      setVersionMsg('Appen är återställd, men koden kunde inte läsas in i editorn. Ladda om sidan.');
    }
    // Cache-bust: iframen visar annars kvar den kod som just ersattes.
    setPreviewUrl(`/app/${encodeURIComponent(projectId.current)}/_utkast/?v=${Date.now()}`);
    await laddaVersioner(true);
    setVersionMsg(`Version ${v} ligger nu i ditt utkast — kollegorna ser den inte än. Tryck "Publicera ändringar" om den ska bli live. Ångrade du fel? Gå tillbaka till versionen under.`);
    setRevertBusy(null);
    setTab('preview');
  };

  // Ett bygge: ladda upp aktuella filer, poll:a status. Returnerar resultatet
  // (url vid klart; errors/error vid fel) i stället för att skriva UI direkt.
  // "2 minuter" är begripligt; "97 sekunder" låter exakt och är det inte — siffran är
  // ett snitt av de senaste byggena, inte ett löfte.
  const formateraVantan = (sek?: number | null): string => {
    if (!sek || sek < 45) return 'under en minut';
    return `ca ${Math.round(sek / 60)} minut${Math.round(sek / 60) === 1 ? '' : 'er'}`;
  };

  // Etiketten i Historik: ändringen som ledde till bygget. Förut fick ALLA versioner appens
  // namn som etikett, och det gick inte att se vilken som var vilken (rapporterat 2026-10-12).
  const versionsEtikett = (attempt: number): string => {
    const senaste = [...messagesRef.current].reverse().find((m) => m.role === 'user');
    let t = (senaste?.content || '').replace(/\s+/g, ' ').trim();
    if (t.length > 140) t = t.slice(0, 137) + '…';
    if (editedRef.current.size > 0) t = t ? `${t} + egna ändringar i koden` : 'Egna ändringar i koden';
    if (attempt > 0) t = `${t || 'Bygge'} (efter automatisk lagning)`;
    return t;
  };

  const buildOnce = async (attempt = 0): Promise<{ ok: boolean; url?: string; errors?: string[]; error?: string; logg?: string; gammalBas?: boolean }> => {
    const list = orderRef.current.map((p) => ({ path: p, content: filesRef.current[p] ?? '', encoding: 'utf8' }));
    // Namnet kan ha bytts i Mina appar sedan fliken öppnades. Registrets namn vinner (samma
    // regel som servern), så att rubriken och klassningens beskrivning inte bär det gamla.
    const namn = namnForBygge(await hamtaRegistretsNamn(projectId.current), projectId.current, appName);
    if (namn !== appName) setAppTitle(namn);
    const started = await startBuild(projectId.current, list,
      { title: namn, openLane, note: versionsEtikett(attempt), basVersion: basVersion.current,
        // Publiceringen klassar appen på det här fältet. Utan meningen klassades en testdata-app
        // på sitt namn ("Elevfrånvaro" → personuppgift) och nästa ändring gick lokalt.
        description: testdataApp ? `${namn}. ${TESTDATA_MENING}` : undefined });
    if (!started.ok) return { ok: false, error: started.error || 'okänt fel', gammalBas: started.gammalBas };
    const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
    for (let i = 0; i < 180; i++) {
      await sleep(2500);
      const s = await getBuildStatus(projectId.current);
      if (s.status === 'done' && s.url) {
        // Ett namnbyte medan bygget pågick står kvar i registret – visa det namnet.
        const efter = namnForBygge(await hamtaRegistretsNamn(projectId.current), projectId.current, namn);
        if (efter !== namn) setAppTitle(efter);
        return { ok: true, url: s.url };
      }
      if (s.status === 'error') return { ok: false, errors: s.errors, error: s.error, logg: s.log_tail };
      // Kö: servern bygger högst ett par appar samtidigt. Står man och väntar ska det
      // SÄGAS — annars ser väntan ut som en hängning, och det var precis vad en
      // pilotanvändare rapporterade innan kön fanns.
      setBuildMsg(
        s.queue_position
          ? `Du står i kö: plats ${s.queue_position} av ${s.queue_total}. ` +
            `Beräknad väntan ${formateraVantan(s.queue_eta_sec)}. Bygget startar av sig självt.`
          : 'Bygger på servern … kan ta några minuter första gången.',
      );
    }
    return { ok: false, error: 'Bygget tog för lång tid — försök igen.' };
  };

  // A2: "Kör på server" med reparationsloop. Misslyckas bygget med strukturerade fel
  // matas de tillbaka till modellen ("skriv om endast dessa filer"), filerna mergas och
  // vi bygger om — upp till MAX_REPAIR gånger. Startfel/timeout (utan fellista) lagas ej.
  const handlePublish = async () => {
    if (orderRef.current.length === 0 || publishing) return;
    setPublishing(true);
    setByggLogg('');
    setPreviewUrl(null);
    setTab('preview');
    for (let attempt = 0; attempt <= MAX_REPAIR; attempt++) {
      setBuildMsg(attempt === 0 ? 'Laddar upp och bygger på servern …' : 'Bygger om efter automatisk lagning …');
      const r = await buildOnce(attempt);
      if (r.ok) {
        setPreviewUrl(r.url!);
        setBuildMsg('');
        setPublishing(false);
        editedRef.current.clear(); // allt som stod i editorn är nu byggt (i utkastet)
        setPubliceratMsg('');
        setEditedPaths([]);
        fetchProjectMd(projectId.current).then(setOverview); // A3: översikt finns efter publicering
        void laddaVersioner(true);  // bygget blev en ny återställningspunkt — och den nya basen
        stegFilerRef.current = null;
        void laddaFlyttaIn();       // återstår något att flytta in? Då föreslås nästa steg.
        return;
      }
      // En nyare version finns (annan flik/supporten). Inget att laga — fliken måste läsa in
      // den senaste koden, annars skriver den över den.
      if (r.gammalBas) {
        setBuildMsg(r.error || 'Appen har ändrats sedan du öppnade den. Öppna den på nytt från Mina appar.');
        setPublishing(false);
        return;
      }
      const errs = r.errors && r.errors.length ? r.errors : [r.error || 'okänt fel'];
      // Slut på försök, eller inget strukturerat fel att laga (startfel/timeout) → ge upp.
      if (attempt >= MAX_REPAIR || !r.errors) {
        setBuildMsg(
          lasbartFel(errs[0]) +
            (attempt > 0 ? ' Jag kunde inte rätta det automatiskt — be om en ändring i chatten.' : ''),
        );
        setByggLogg(stadaLogg([...(r.errors ?? []), r.logg ?? ''].filter(Boolean).join('\n')));
        setPublishing(false);
        void laddaFlyttaIn();
        return;
      }
      // Mata felen tillbaka till modellen och bygg om. Visa det i chatten (transparent).
      setBuildMsg(
        `${lasbartFel(errs[0])} Jag försöker rätta det själv (försök ${attempt + 1} av ${MAX_REPAIR}).`,
      );
      setByggLogg(stadaLogg([...(r.errors ?? []), r.logg ?? ''].filter(Boolean).join('\n')));
      const repairMsg =
        'Bygget misslyckades med följande fel:\n- ' +
        errs.join('\n- ') +
        '\n\nSkriv om ENDAST de filer som behövs för att åtgärda felen ovan. Returnera hela filer som ' +
        '<boltAction type="file" filePath="…">-block med relativa sökvägar. Ändra inget annat.';
      const history: ChatMsg[] = [
        ...messagesRef.current.filter((m) => m.content.trim().length > 0),
        { role: 'user', content: repairMsg },
      ];
      // Sista argumentet: DÖLJ reparationsprompten i vyn. Den ska till modellen, inte
      // till användaren — se VyMsg.
      // I ett steg av flytten: stegets filer och filerna som felen nämner, inte hela appen.
      const stegFiler = stegFilerRef.current;
      const lagaFiler = stegFiler
        ? [...new Set([...filerIFel(errs, orderRef.current), ...stegFiler])]
        : undefined;
      await run(history, undefined, laneModel, true, undefined, undefined, lagaFiler);
      setTab('preview');
    }
    setPublishing(false);
  };

  // Autobygget. Ligger som effekt och inte inne i handleEvent för att `publishing` ska
  // läsas färskt: reparationsloopen kör en egen generering som också slutar med "done",
  // och den får INTE starta ett andra bygge ovanpå det som redan pågår.
  useEffect(() => {
    if (autoBuildTick === 0 || publishing) return;
    void handlePublish();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoBuildTick]);

  // Ett steg i flytten. Grunden kommer färdig från servern (ingen AI) och byggs direkt;
  // övriga steg går till modellen med bara stegets filer.
  const korFlyttaSteg = async (s: FlyttaInSteg, totalt: number) => {
    if (status === 'generating' || publishing || flyttaBusy) return;
    setFlyttaFel('');
    setBuildMsg('');
    if (s.typ === 'grund') {
      setFlyttaBusy(true);
      try {
        const filer = await flyttaInGrund(projectId.current);
        if (!filer.length) {
          setFlyttaFel('Det fanns inget att byta utan AI.');
          await laddaFlyttaIn();
          return;
        }
        for (const f of filer) {
          filesRef.current = { ...filesRef.current, [f.path]: f.content };
          if (!orderRef.current.includes(f.path)) orderRef.current = [...orderRef.current, f.path];
        }
        setFiles({ ...filesRef.current });
        setOrder([...orderRef.current]);
        const bilder = flytta?.bilder_att_ladda_upp ?? [];
        const tur: VyMsg[] = [
          ...messagesRef.current,
          { role: 'user', content: `Flytta in backend till FormA(I), steg 1 av ${totalt}: ${s.rubrik.toLowerCase()}.` },
          {
            role: 'assistant',
            content:
              `Klart, utan AI: ${filer.length} filer är ändrade. Appens anrop går nu till FormA(I) i stället för ` +
              'till den gamla plattformen: data till appens egen databas (./data), inloggningen till ditt ' +
              'stadskonto (./me), filer till ./files och AI-frågor till ./ai/chat. Sidorna ser ut och fungerar ' +
              'som förut; de använder samma anrop genom en ny klient (formaiClient.js).' +
              (bilder.length
                ? ` Appen visade ${bilder.length === 1 ? 'en bild' : `${bilder.length} bilder`} från den gamla ` +
                  `plattformens lagring (${bilder.join(', ')}). Ladda upp ${bilder.length === 1 ? 'den' : 'dem'} ` +
                  'med samma namn med gemet här nedanför, så syns de igen.'
                : '') +
              ' Data som redan ligger i den gamla tjänsten följer inte med. Exportera den som CSV och läs in ' +
              'den under Mina appar → Behörighet → "Läs in data från en fil". Nu bygger jag utkastet.\n\n' +
              boltArtifactOf(appName, filer),
          },
        ];
        setMessages(tur);
        messagesRef.current = tur;
        stegFilerRef.current = filer.map((f) => f.path);
        setFlytta(null);
        setAutoBuildTick((t) => t + 1);
      } catch (e) {
        setFlyttaFel(e instanceof Error ? e.message : 'Steget kunde inte göras.');
      } finally {
        setFlyttaBusy(false);
      }
      return;
    }
    stegFilerRef.current = s.filer;
    setFlytta(null);
    const history: ChatMsg[] = [
      ...messagesRef.current.filter((m) => m.content.trim().length > 0),
      { role: 'user', content: s.prompt || `Flytta in backend till FormA(I): ${s.rubrik.toLowerCase()}.` },
    ];
    await run(history, undefined, undefined, false, undefined, undefined, s.filer);
  };

  // A4: dela den publicerade appen (ägaren delar; aktiveras efter admin-godkännande).
  const doShare = async () => {
    const email = shareEmail.trim();
    if (!email || shareBusy) return;
    setShareBusy(true);
    setShareMsg('');
    const r = await shareApp(projectId.current, email);
    setShareBusy(false);
    if (r.ok) {
      setShareMsg(r.info || 'Delning begärd. Väntar på admin-godkännande.');
      setShareEmail('');
    } else {
      setShareMsg(r.error || 'Kunde inte dela appen.');
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center justify-between gap-4 border-b border-line bg-white px-5 py-2.5">
        <div className="flex items-center gap-3">
          <button onClick={onBack} aria-label="Tillbaka" className="flex h-8 w-8 items-center justify-center rounded-lg text-ink-2 transition-colors hover:bg-bris">
            <ArrowLeft size={18} aria-hidden="true" />
          </button>
          <span className="max-w-[14rem] truncate text-sm font-medium text-ink" title={appName}>{appName}</span>
          {isAdmin && (
            <label className="flex items-center gap-1.5 text-xs text-ink-2">
              <span className="hidden sm:inline">Modell</span>
              <select
                value={modellValdManuellt.current ? selectedModel : laneModel}
                onChange={(e) => { modellValdManuellt.current = true; setSelectedModel(e.target.value); }}
                aria-label="Välj AI-modell"
                className="rounded-lg border border-line bg-white px-2 py-1 text-xs text-ink outline-none focus:border-accent"
              >
                {modellval.map((m) => (
                  <option key={m.id} value={m.id}>{m.label}{m.id === oppenModell ? ' – standard' : ''}</option>
                ))}
              </select>
            </label>
          )}
          {/* Modellnamnet ("formai-coder", "formai-cloud") säger inget för den som inte byggt
              systemet — statusraden säger samma sak på svenska. Bara admins ser det
              (användartest 2026-11-06, punkt 7). */}
          {model && isAdmin && (
            <span
              title="Modellen som faktiskt kördes (kan ha nedgraderats för känslig data)"
              className="rounded-full bg-bris px-2 py-0.5 text-xs text-accent"
            >
              {model}
            </span>
          )}
          {scaffoldNote && (
            <span className="hidden rounded-full border border-line px-2 py-0.5 text-xs text-ink-2 sm:inline">
              {scaffoldNote}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => { setShareMsg(''); setShareOpen(true); }}
            disabled={!utkastSt?.har_live}
            title={utkastSt?.har_live ? 'Dela appen med en kollega' : 'Publicera appen först — då finns det något att dela'}
            className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris disabled:opacity-50"
          >
            <Share2 size={15} aria-hidden="true" /> Dela
          </button>
          <button
            onClick={handlePublish}
            disabled={publishing || order.length === 0}
            title={editedPaths.length
              ? `${editedPaths.length} fil(er) du ändrat för hand är inte byggda än`
              : 'Bygg utkastet igen (sker annars automatiskt efter varje ändring)'}
            className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris disabled:opacity-50"
          >
            <Rocket size={15} aria-hidden="true" /> {publishing ? 'Bygger…' : 'Bygg om'}
            {editedPaths.length > 0 && !publishing && (
              <span className="rounded-full bg-white/25 px-1.5 text-xs" aria-label={`${editedPaths.length} ändrade filer`}>
                {editedPaths.length}
              </span>
            )}
          </button>
          <button
            onClick={handlePubliceraUtkast}
            disabled={!utkastSt?.opublicerat || publicerar || publishing}
            title={utkastSt?.opublicerat
              ? 'Gör utkastet live — då ser alla som har tillgång till appen den här versionen'
              : 'Inga opublicerade ändringar'}
            className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-sm text-on-accent transition-colors hover:bg-accent-dk disabled:opacity-50"
          >
            <Upload size={15} aria-hidden="true" /> {publicerar ? 'Publicerar…' : 'Publicera ändringar'}
          </button>
        </div>
      </div>

      {/* EN rad överst i stället för tre (användartest 2026-11-06, punkt 7: "för mycket
          information som syns samtidigt"). Här stod tre band på varandra: var appen byggdes
          (två meningar), utkastläget (två meningar) och statusraden "Klar – utkastet är byggt"
          som sa samma sak som utkastbandet. Nu: ett kort besked om VAR (organisationens server eller
          molnmodell) och om UTKASTET, och förklaringarna bakom "Varför?".

          Var appen byggdes är fortfarande ett besked och inte ett verktygstips — beställaren
          bad om det ("det kan stå att appen är byggd på den säkra delen"). Det står kvar i
          klartext; det är bara skälet som fälls ut. Statusraden visas bara medan något
          pågår eller har gått fel. */}
      {(laneNotis || published) && (
        <div aria-live="polite" className="border-b border-line bg-white px-4 py-1.5 text-xs leading-relaxed text-ink-2">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {laneNotis && (
              <span className="flex min-w-0 items-center gap-1.5">
                <span className="shrink-0 text-accent">
                  {laneNotis.sakert
                    ? <ShieldCheck size={14} aria-hidden="true" />
                    : <Cloud size={14} aria-hidden="true" />}
                </span>
                <b className="font-medium text-ink">{laneNotis.kort}</b>
              </span>
            )}
            {published && (
              <span className="flex min-w-0 items-center gap-1.5">
                <PencilLine size={13} className="shrink-0 text-accent" aria-hidden="true" />
                {publiceratMsg
                  ? <b className="font-medium text-ink">{publiceratMsg}</b>
                  : utkastSt?.opublicerat
                    ? (
                      <span>
                        <span className="mr-1 rounded bg-sommar-bg px-1.5 py-px text-[11px] font-medium text-ink">Utkast</span>
                        {utkastSt.har_live
                          ? 'Du har ändringar som inte är publicerade.'
                          : 'Inte publicerad än — bara du ser appen.'}
                      </span>
                    )
                    : utkastSt?.har_live
                      ? 'Allt är publicerat.'
                      : 'Utkast — bara du ser appen.'}
              </span>
            )}
            <button
              type="button"
              onClick={vaxlaForklaring}
              aria-expanded={visaForklaring}
              className="shrink-0 text-ink-2 underline hover:text-accent"
            >
              {visaForklaring ? 'Dölj förklaring' : 'Varför?'}
            </button>
            <span className="ml-auto flex shrink-0 items-center gap-3">
              {published && utkastSt?.opublicerat && utkastSt.har_live && (
                <button
                  type="button"
                  onClick={handleSlangUtkast}
                  disabled={slanger || publishing || publicerar}
                  title="Kasta ändringarna i utkastet och gå tillbaka till den publicerade versionen"
                  className="font-medium text-tegel underline disabled:opacity-50"
                >
                  {slanger ? 'Slänger …' : 'Släng utkastet'}
                </button>
              )}
              {published && utkastSt?.har_live && (
                <a
                  href={`/app/${encodeURIComponent(projectId.current)}/`}
                  target="_blank"
                  rel="noreferrer"
                  className="font-medium text-accent underline"
                >
                  Öppna den publicerade appen
                </a>
              )}
            </span>
          </div>
          {visaForklaring && (
            <div className="mt-1 space-y-1 pb-1 text-ink">
              {laneNotis && <p>{laneNotis.text}</p>}
              {published && (
                <p>
                  Du arbetar i ett utkast. Varje ändring byggs automatiskt och syns i
                  förhandsvisningen — bara för dig. Kollegorna ser appen först när du trycker{' '}
                  <b>Publicera ändringar</b>.
                </p>
              )}
            </div>
          )}
        </div>
      )}

      {(status !== 'done' || publishing || !published || buildMsg.startsWith('Bygget misslyckades')) && (
        <StatusBar
          status={status}
          publishing={publishing}
          fileCount={order.length}
          model={model}
          buildMsg={buildMsg}
          steg={genSteg}
          published={published}
          opublicerat={!!utkastSt?.opublicerat}
        />
      )}

      {/* min-h-0 på griden: utan den växer raden med sitt innehåll i stället för att låta
          panelerna scrolla — det var därför den strömmande koden tryckte ner hela sidan. */}
      <div className={`grid min-h-0 flex-1 grid-cols-1 ${chattDold ? '' : 'lg:grid-cols-[380px_1fr]'}`}>
        {/* Infälld chatt döljs med CSS, inte genom att tas bort: det man håller på att skriva
            och chatthistorikens scroll ska finnas kvar när den fälls ut igen. */}
        <section className={`min-h-0 flex-col border-r border-line bg-paper ${chattDold ? 'hidden' : 'flex'}`} aria-label="Chatt">
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
            {messages.map((m, i) =>
              m.dold ? null : m.role === 'user' ? (
                <div key={i} className="ml-auto max-w-[85%] rounded-xl rounded-tr-sm bg-bris px-3.5 py-2.5 text-sm text-ink">
                  {chatText(m.content)}
                </div>
              ) : (
                <div key={i} className="max-w-[90%] whitespace-pre-wrap rounded-xl rounded-tl-sm border border-line bg-white px-3.5 py-2.5 text-sm text-ink">
                  {chatText(m.content) || (status === 'generating' ? '…' : '')}
                </div>
              ),
            )}

            {/* Fil-listan ersätter råkoden i chatten (åtgärdslistan punkt 3, och
                prototypens "Ge inte mera info om koden än detta"): en rad per fil med
                status. `skrivsNu` läses ur den öppna boltAction-taggen i strömmen — den
                filen håller modellen på med just nu. */}
            {order.length > 0 && (
              <ul className="space-y-px overflow-hidden rounded-xl border border-line bg-white text-sm">
                {order.map((f) => {
                  const skrivs = f === skrivsNu;
                  return (
                    <li
                      key={f}
                      className={
                        'flex items-center justify-between gap-2 px-3 py-1.5 ' +
                        (skrivs ? 'bg-sommar-bg' : '')
                      }
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <span className={skrivs ? 'text-sommar-dot' : 'text-accent'} aria-hidden="true">
                          {skrivs ? '◐' : '✓'}
                        </span>
                        <span className="truncate font-mono text-xs text-ink">{f}</span>
                      </span>
                      <span className="shrink-0 text-xs text-ink-2">{skrivs ? 'skrivs' : 'klar'}</span>
                    </li>
                  );
                })}
                {skrivsNu && !order.includes(skrivsNu) && (
                  <li className="flex items-center justify-between gap-2 bg-sommar-bg px-3 py-1.5">
                    <span className="flex min-w-0 items-center gap-2">
                      <span className="text-sommar-dot" aria-hidden="true">◐</span>
                      <span className="truncate font-mono text-xs text-ink">{skrivsNu}</span>
                    </span>
                    <span className="shrink-0 text-xs text-ink-2">skrivs</span>
                  </li>
                )}
              </ul>
            )}
            {/* Gen-fail: modellen skrev ingen kod → tydlig utväg i stället för tyst "klart". */}
            {genFailed && status !== 'generating' && (
              <div className="rounded-xl border border-accent/30 bg-bris/60 p-3" role="alert">
                <p className="text-sm text-ink">
                  {genAvkortad
                    ? 'Ingenting ändrades — svaret blev för långt och kapades. Försök igen; blir ' +
                      'det fel igen, be om en ändring i taget.'
                    : 'Inga filer skapades. Ett nytt försök brukar räcka — blir det fel igen, korta ' +
                      'ner beskrivningen eller bifoga underlaget som fil i stället.'}
                </p>
                <button
                  type="button"
                  onClick={retryGeneration}
                  className="mt-2 rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent transition-opacity hover:opacity-90"
                >
                  Försök igen
                </button>
              </div>
            )}
          </div>
          {/* sticky bottom: fältet ska ligga kvar längst ner i kolumnen även när listan
              växer (åtgärdslistan punkt 3) — det trycktes förut ur bild av innehållet. */}
          <div className="sticky bottom-0 shrink-0 border-t border-line bg-paper p-3">
            {followupError && (
              <p className="mb-2 text-xs text-accent" role="alert">{followupError}</p>
            )}
            {/* Bifogade filer i iterationen (punkt 7): utan gem går det inte att börja
                från en mall och sedan lägga till sin egen data. Samma gem, samma gränser
                och samma extraktion som startfältet. */}
            {skarmdumpar.length > 0 && (
              <div className="mb-2 rounded-lg border border-sommar-dot/50 bg-sommar-bg px-2.5 py-2 text-xs text-ink">
                <div className="flex flex-wrap gap-2">
                  {skarmdumpar.map((d, i) => (
                    <div key={i} className="relative">
                      <img src={d} alt={`Skärmdump ${i + 1}`} className="h-16 w-auto rounded border border-line" />
                      <button
                        type="button"
                        onClick={() => setSkarmdumpar((prev) => prev.filter((_, j) => j !== i))}
                        aria-label={`Ta bort skärmdump ${i + 1}`}
                        className="absolute -right-1.5 -top-1.5 rounded-full border border-line bg-white p-0.5 text-ink-2 hover:text-accent"
                      >
                        <X size={11} aria-hidden="true" />
                      </button>
                    </div>
                  ))}
                </div>
                <p className="mt-1.5">
                  <b>Bilden skickas till AI-tjänsten med din fråga</b> — som exempel, den blir inte en del av appen. Se till att den inte visar
                  personuppgifter — namn, personnummer, adresser eller ärenden om enskilda. Ta bort den
                  med krysset annars.
                </p>
              </div>
            )}
            {itAttachments.length > 0 && (
              <ul className="mb-2 flex flex-wrap gap-1.5">
                {itAttachments.map((a) => (
                  <li key={a.name} className="inline-flex items-center gap-1 rounded-lg border border-line bg-white px-2 py-1 text-xs text-ink-2">
                    <Paperclip size={12} aria-hidden="true" />
                    <span className="max-w-[12rem] truncate">{a.name}</span>
                    {a.etikett && (
                      <span
                        className="rounded border border-line bg-bris/50 px-1 text-[11px] text-ink"
                        title="Känslighetsetikett från Microsoft Purview. Visas som information – den ändrar inte klassningen i dag."
                      >
                        {etikettText(a.etikett)}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => setItAttachments((prev) => prev.filter((x) => x.name !== a.name))}
                      aria-label={`Ta bort ${a.name}`}
                      className="text-ink-2 transition-colors hover:text-accent"
                    >
                      <X size={12} aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {bilder.length > 0 && (
              <div className="mb-2">
                <p className="mb-1 text-xs text-ink-2">Bilder i appen</p>
                <ul className="flex flex-wrap gap-1.5">
                  {bilder.map((b) => (
                    <li key={b.namn} className="inline-flex items-center gap-1 rounded-lg border border-line bg-white px-2 py-1 text-xs text-ink-2">
                      <BildIkon size={12} aria-hidden="true" />
                      <span className="max-w-[12rem] truncate" title={b.sokvag}>{b.namn}</span>
                      {nyaBilder.includes(b.namn) && <span className="rounded bg-bris px-1 text-[11px] text-ink">ny</span>}
                      <button
                        type="button"
                        onClick={() => void taBort(b.namn)}
                        aria-label={`Ta bort bilden ${b.namn}`}
                        className="text-ink-2 transition-colors hover:text-accent"
                      >
                        <X size={12} aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {/* Flytta in backend: nästa steg, tills appen inte använder någon extern backend. */}
            {flytta && status !== 'generating' && !publishing && (
              <div className="mb-2 rounded-xl border border-accent/30 bg-bris/60 px-3 py-2 text-xs text-ink" role="status">
                <p>
                  <b>Appen använder fortfarande {backendNamn(flytta.backends)}.</b>{' '}
                  {flytta.steg.length === 1 ? 'Ett steg kvar' : `${flytta.steg.length} steg kvar`} att flytta in
                  till FormA(I). Nästa: {flytta.steg[0].rubrik.toLowerCase()}
                  {flytta.steg[0].typ === 'grund'
                    ? ' (utan AI, går på någon sekund)'
                    : ` (${flytta.steg[0].filer.length} ${flytta.steg[0].filer.length === 1 ? 'fil' : 'filer'})`}.
                  {' '}Varje steg byggs i utkastet.
                </p>
                {flyttaFel && <p className="mt-1 text-accent" role="alert">{flyttaFel}</p>}
                <div className="mt-1.5 flex items-center gap-3">
                  <button
                    type="button"
                    disabled={flyttaBusy}
                    onClick={() => void korFlyttaSteg(flytta.steg[0], flytta.steg.length)}
                    className="rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-on-accent transition-opacity hover:opacity-90 disabled:opacity-50"
                  >
                    {flyttaBusy ? 'Förbereder …' : 'Flytta in nästa steg'}
                  </button>
                  <button type="button" onClick={() => setFlytta(null)} className="underline hover:text-accent">
                    Inte nu
                  </button>
                </div>
              </div>
            )}
            {historikNotis && (
              <div className="mb-2 rounded-xl border border-sommar-line bg-sommar-bg px-3 py-2 text-xs text-ink">
                <b>Vi kortade ner chatthistoriken.</b>{' '}
                {historikNotis}
                <button
                  type="button"
                  onClick={() => setHistorikNotis('')}
                  className="ml-1 underline hover:text-accent"
                >
                  Dölj
                </button>
              </div>
            )}
            {/* Flödes-erbjudandet, samma ruta som på startsidan. Frågan om schema,
                e-post och att hämta utifrån kommer ofta först NÄR appen står där och
                någon vill att den ska köra av sig själv. Utan rutan är bygg-modellens
                nej-lista ("appen har ingen internetåtkomst") allt man får — sann, men
                utan väg vidare. Rapporterat 2026-09-18. Läser utkastet medan det
                skrivs och blockerar ingenting. */}
            <FlodesErbjudande
              text={draft}
              isAdmin={isAdmin}
              appId={projectId.current}
              kontext="chatt"
            />
            <div className="mt-2 flex items-end gap-2 rounded-xl border border-line bg-white px-3 py-2">
              <input
                ref={filInputRef}
                type="file"
                accept={openLane ? `${ACCEPT},${BILD_ACCEPT}` : ACCEPT}
                multiple
                className="hidden"
                onChange={(e) => {
                  void laggTillFiler(Array.from(e.target.files ?? []));
                  e.target.value = ''; // samma fil ska gå att välja igen
                }}
              />
              <button
                type="button"
                onClick={() => filInputRef.current?.click()}
                disabled={status === 'generating'}
                aria-label="Bifoga fil"
                title={openLane
                  ? 'Bifoga Excel, CSV, PDF eller Word som underlag – eller en bild som ska synas i appen (PNG, JPG, GIF, WebP, SVG, max 5 MB)'
                  : 'Bifoga Excel, CSV, PDF eller Word – upp till 5 MB och 10 000 rader'}
                className="pb-1 text-ink-2 transition-colors hover:text-accent disabled:opacity-40"
              >
                <Paperclip size={16} aria-hidden="true" />
              </button>
              {openLane && (
                <>
                  <input
                    ref={exempelInputRef}
                    type="file"
                    accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
                    multiple
                    className="hidden"
                    onChange={(e) => {
                      void visaForAI(Array.from(e.target.files ?? []));
                      e.target.value = '';
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => exempelInputRef.current?.click()}
                    disabled={status === 'generating' || skarmdumpar.length >= MAX_SKARMDUMPAR}
                    aria-label="Visa AI:n en bild"
                    title="Visa AI:n en bild: en skiss, en skärmdump eller ett exempel på hur appen ska se ut. Bilden blir inte en del av appen. (Du kan också klistra in med Ctrl+V.)"
                    className="pb-1 text-ink-2 transition-colors hover:text-accent disabled:opacity-40"
                  >
                    <Eye size={16} aria-hidden="true" />
                  </button>
                </>
              )}
              <textarea
                ref={draftRef}
                value={draft}
                rows={3}
                onChange={(e) => setDraft(e.target.value)}
                onPaste={(e) => { void klistraIn(e); }}
                // Enter skickar, Shift+Enter ger ny rad — det alla förutsätter
                // (åtgärdslistan, mindre fixar).
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    sendFollowup();
                  }
                }}
                placeholder="Be om en ändring…"
                aria-label="Be om en ändring"
                disabled={status === 'generating'}
                // Tre rader från start, växer med texten upp till 40 % av fönstret och går att
                // dra större. Var en rad hög ("rutan känns väldigt liten", anmält 2026-10-02).
                className="max-h-[45vh] min-h-[4.5rem] flex-1 resize-y overflow-y-auto bg-transparent text-sm leading-relaxed text-ink outline-none placeholder:text-ink-2/70 disabled:opacity-50"
              />
              <button onClick={sendFollowup} aria-label="Skicka" disabled={status === 'generating'} className="pb-1 text-accent disabled:opacity-40">
                <Send size={17} aria-hidden="true" />
              </button>
            </div>
            {itFilFel && <p className="mt-1.5 text-xs text-accent" role="alert">{itFilFel}</p>}
            {bildBesked && <p className="mt-1.5 text-xs text-ink" role="status">{bildBesked}</p>}
            {/* Påminnelsen (beslut 2026-10-05). Klassningen läser text, inte bilder — ett
                ansikte eller en skärmbild ur ett ärende syns inte för den. */}
            {openLane && (
              <p className="mt-1.5 text-xs text-ink-2">
                <BildIkon size={12} aria-hidden="true" className="mr-1 inline align-[-2px]" />
                <Paperclip size={11} aria-hidden="true" className="inline align-[-1px]" /> bifogar PDF, Word, Excel, CSV eller en bild som ska <i>synas i appen</i> (max 5 MB).{' '}
                <Eye size={11} aria-hidden="true" className="inline align-[-1px]" /> visar AI:n en bild som <i>exempel</i>.{' '}
                <b className="font-medium text-ink">Inga bilder på personer eller ur ärenden.</b>
              </p>
            )}
          </div>
        </section>

        {/* Helskärm = samma element med fast placering över hela fönstret. Iframen byts inte
            ut, så appen i förhandsvisningen laddas inte om och tappar inte det man gjort i den. */}
        <section
          className={`flex min-h-0 flex-col bg-white ${helskarm ? 'fixed inset-0 z-50' : ''}`}
          aria-label="Resultat"
        >
          <div className="flex items-center gap-1 border-b border-line px-3">
            {!helskarm && (
              <button
                type="button"
                onClick={vaxlaChatt}
                aria-pressed={chattDold}
                title={chattDold ? 'Visa chatten igen' : 'Fäll in chatten och ge appen mer plats'}
                className="mr-1 flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm text-ink-2 transition-colors hover:bg-bris hover:text-ink"
              >
                {chattDold
                  ? <><PanelLeftOpen size={16} aria-hidden="true" /> Visa chatten</>
                  : <PanelLeftClose size={16} aria-label="Fäll in chatten" />}
              </button>
            )}
            {TABS.filter((t) => t.id !== 'history' || versions.length > 0).map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                onClick={() => setTab(id)}
                className={
                  'flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-sm transition-colors ' +
                  (tab === id ? 'border-accent font-medium text-accent' : 'border-transparent text-ink-2 hover:text-ink')
                }
              >
                <Icon size={15} aria-hidden="true" /> {label}
                {id === 'code' && order.length > 0 && (
                  <span className="ml-1 rounded-full bg-bris px-1.5 text-xs text-accent">{order.length}</span>
                )}
              </button>
            ))}
            {(helskarm || (tab === 'preview' && previewUrl)) && (
              <button
                type="button"
                onClick={() => setHelskarm((v) => !v)}
                title={helskarm ? 'Tillbaka till arbetsvyn (Esc)' : 'Visa appen över hela skärmen'}
                className={`ml-auto flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm transition-colors ${
                  helskarm ? 'bg-accent text-on-accent hover:bg-accent-dk' : 'text-ink-2 hover:bg-bris hover:text-ink'
                }`}
              >
                {helskarm
                  ? <><Minimize2 size={15} aria-hidden="true" /> Avsluta helskärm</>
                  : <><Maximize2 size={15} aria-hidden="true" /> Helskärm</>}
              </button>
            )}
          </div>

          <div className="min-h-0 flex-1">
            {tab === 'code' && (
              <div className="grid h-full min-h-[360px] grid-cols-[200px_1fr]">
                <ul className="space-y-0.5 overflow-y-auto border-r border-line p-2 text-sm">
                  {order.length === 0 && <li className="px-2 py-1 text-ink-2">Inga filer än…</li>}
                  {order.map((f) => (
                    <li key={f}>
                      <button
                        onClick={() => setSelected(f)}
                        className={'flex w-full items-center gap-1 rounded px-2 py-1 text-left ' + (selected === f ? 'bg-bris text-accent' : 'text-ink-2 hover:bg-bris/60')}
                      >
                        <span className="min-w-0 flex-1 truncate">{f}</span>
                        {editedPaths.includes(f) && (
                          <span className="shrink-0 text-accent" title="Ändrad – inte publicerad än" aria-label="ändrad, inte publicerad än">
                            ●
                          </span>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
                <div className="flex min-h-0 flex-col">
                  {selected ? (
                    <>
                      {/* Statusrad: säger om filen går att skriva i, och om det jag skrivit är publicerat. */}
                      <div className="flex items-center justify-between gap-3 border-b border-line px-3 py-1.5 text-xs">
                        <span className="truncate text-ink-2">{selected}</span>
                        {status === 'generating' ? (
                          <span className="shrink-0 text-ink-2">Låst medan AI:n skriver …</span>
                        ) : editedPaths.includes(selected) ? (
                          <span className="shrink-0 font-medium text-accent">Ändrad av dig – klicka "Bygg om" och sedan "Publicera ändringar"</span>
                        ) : (
                          <span className="shrink-0 text-ink-2">Du kan skriva direkt i koden</span>
                        )}
                      </div>
                      <div className="min-h-0 flex-1 overflow-auto">
                        <CodeMirror
                          value={files[selected] ?? ''}
                          extensions={langExt(selected)}
                          editable={status !== 'generating'} // AI:n strömmar in filer → låst, annars skriver vi över varandra
                          onChange={(v) => editFile(selected, v)}
                          basicSetup={{ lineNumbers: true }}
                        />
                      </div>
                    </>
                  ) : (
                    <p className="p-4 text-sm text-ink-2">Välj en fil till vänster.</p>
                  )}
                </div>
              </div>
            )}
            {tab === 'preview' &&
              (previewUrl ? (
                <iframe title="Förhandsvisning" src={previewUrl} className="h-full min-h-[360px] w-full border-0" />
              ) : (
                <div className="flex h-full min-h-[360px] items-center justify-center p-6 text-center">
                  <div className="max-w-md">
                    <p className="text-sm font-medium text-ink">
                      {publishing
                        ? 'Bygger på servern …'
                        : status === 'generating'
                          ? (stegRubrik(genSteg) ?? 'Skriver appen')
                          : 'Förhandsvisning'}
                    </p>
                    <p className="mt-1 text-sm text-ink-2">
                      {(status === 'generating' && !publishing && genSteg?.text) ||
                        buildMsg ||
                        (status === 'generating'
                          ? `${order.length} ${order.length === 1 ? 'fil' : 'filer'} klara. Ytan fylls så fort bygget är igång.`
                          : 'Appen byggs automatiskt när koden är klar. Inget byggs i din webbläsare.')}
                    </p>
                    {status === 'generating' && !publishing && !buildMsg && skrivSedan && (
                      <p className="mt-2 text-xs text-ink-2" aria-live="off">
                        {`Har skrivit i ${skrivTid}.`}
                        {model === LOCAL_MODEL &&
                          ' Organisationens egen AI-modell bygger, och en ny app tar oftast 2–5 minuter. Du kan lämna sidan öppen och göra annat under tiden.'}
                      </p>
                    )}
                    {/* Byggloggen bakom en lucka (åtgärdslistan punkt 6): ANSI-koder,
                        serverns sökvägar och esbuilds utskrifter hör hemma hos den som
                        felsöker — inte i vyn hos den som bara ville ha en app. */}
                    {byggLogg && !publishing && (
                      <details className="mt-4 text-left">
                        <summary className="cursor-pointer text-xs text-ink-2 underline-offset-2 hover:underline">
                          Visa teknisk logg
                        </summary>
                        <pre className="mt-2 max-h-48 overflow-auto rounded-lg border border-line bg-paper p-2 text-left font-mono text-[11px] leading-relaxed text-ink-2">
                          {byggLogg}
                        </pre>
                      </details>
                    )}
                  </div>
                </div>
              ))}
            {tab === 'overview' &&
              (overview ? (
                <div className="min-h-[360px] overflow-auto p-5">
                  <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-ink">{overview}</pre>
                </div>
              ) : (
                <div className="flex h-full min-h-[360px] items-center justify-center p-6 text-center">
                  <p className="max-w-sm text-sm text-ink-2">
                    {published
                      ? 'Översikten skapas vid publiceringen — laddar …'
                      : 'Här visas appens översikt (sammanfattning + datahantering/klassning) när du har publicerat appen med "Publicera ändringar".'}
                  </p>
                </div>
              ))}

            {tab === 'history' && (
              <div className="min-h-[360px] overflow-auto p-5">
                <p className="mb-3 text-sm text-ink-2">
                  Varje gång utkastet byggs hamnar en version här. <b>Utkast</b> är den du ser i
                  förhandsvisningen, <b>Live</b> den som kollegorna ser. De 30 senaste behålls — tryck
                  <b> Spara</b> på en version du är nöjd med så försvinner den aldrig. "Återgå hit"
                  lägger versionen i ditt utkast; den blir live först när du publicerar.
                </p>
                {versionMsg && (
                  <p role="status" className="mb-3 rounded-lg bg-bris px-3 py-2 text-sm text-accent">{versionMsg}</p>
                )}
                <ul className="space-y-2">
                  {versions.map((v) => (
                    <li
                      key={v.version}
                      className="flex items-center gap-3 rounded-lg border border-line px-3 py-2.5"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="flex items-center gap-2 text-sm text-ink">
                          <span className="font-medium">Version {v.version}</span>
                          {v.live && (
                            <span className="rounded-full bg-gran-bg px-2 py-0.5 text-xs text-gran">Live</span>
                          )}
                          {v.utkast && !v.live && (
                            <span className="rounded-full bg-sommar-bg px-2 py-0.5 text-xs text-ink">Utkast</span>
                          )}
                          {v.sparad && (
                            <span className="rounded-full bg-bris px-2 py-0.5 text-xs text-accent">
                              Sparad{v.namn ? `: ${v.namn}` : ''}
                            </span>
                          )}
                        </p>
                        <p className="truncate text-xs text-ink-2">
                          {tidpunkt(v.created_at)}
                          {v.note ? ` · ${v.note}` : ''}
                        </p>
                      </div>
                      <button
                        onClick={() => handleSpara(v)}
                        aria-pressed={!!v.sparad}
                        title={v.sparad ? 'Sluta spara versionen' : 'Spara versionen så att den aldrig försvinner'}
                        className="flex shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink hover:bg-bris"
                      >
                        <Star size={14} aria-hidden="true" className={v.sparad ? 'fill-current text-accent' : ''} />
                        {v.sparad ? 'Sparad' : 'Spara'}
                      </button>
                      {!v.current && (
                        <button
                          onClick={() => handleRevert(v.version)}
                          disabled={revertBusy !== null || publishing}
                          className="flex shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink hover:bg-bris disabled:opacity-50"
                        >
                          <Undo2 size={14} aria-hidden="true" />
                          {revertBusy === v.version ? 'Återgår …' : 'Återgå hit'}
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </section>
      </div>

      {shareOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="dela-app-titel"
          className="fixed inset-0 z-40 flex items-center justify-center bg-black/50 p-4"
          onClick={() => setShareOpen(false)}
        >
          <div
            className="w-full max-w-md rounded-2xl border border-line bg-white p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 id="dela-app-titel" className="text-lg font-semibold text-accent">Dela app</h2>
            <p className="mt-1 text-sm text-ink-2">
              Ange e-postadressen till kollegan du vill dela appen med. Delningen aktiveras när en
              administratör har godkänt den.
            </p>
            <input
              type="email"
              value={shareEmail}
              onChange={(e) => setShareEmail(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && doShare()}
              placeholder={`namn@${profil.mejldoman}`}
              aria-label="E-postadress"
              className="mt-3 w-full rounded-lg border border-line px-3 py-2 text-sm text-ink outline-none focus:border-accent"
            />
            {shareMsg && <p className="mt-2 text-sm text-ink-2">{shareMsg}</p>}
            <div className="mt-4 flex justify-end gap-2">
              <button
                onClick={() => setShareOpen(false)}
                className="rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris"
              >
                Stäng
              </button>
              <button
                onClick={doShare}
                disabled={shareBusy || !shareEmail.trim()}
                className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-sm text-on-accent transition-colors hover:bg-accent-dk disabled:opacity-50"
              >
                <Share2 size={15} aria-hidden="true" /> {shareBusy ? 'Delar…' : 'Dela'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
