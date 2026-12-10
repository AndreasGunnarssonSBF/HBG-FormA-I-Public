import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Plus,
  Mic,
  ArrowUp,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Paperclip,
  X,
  Loader2,
  Sparkles,
  LayoutGrid,
  Layers,
  MessageSquare,
  Server,
  Cloud,
  // "Skapa bild": lucide-ikonen heter Image — döpt om så den inte skuggar webbläsarens
  // globala Image-konstruktor i den här modulen.
  Image as ImageIcon,
  Coins,
  // Trygghet & kontroll-sektionen
  Landmark,
  Lock,
  Ban,
  FileSearch,
  // Mall-ikoner (lucide-namn från config/mallar/index.yaml)
  Accessibility,
  AlertTriangle,
  Book,
  BookOpen,
  Calendar,
  CalendarClock,
  Camera,
  CheckSquare,
  Clipboard,
  ClipboardCheck,
  ClipboardList,
  Clock,
  FileQuestion,
  FileText,
  FormInput,
  Languages,
  List,
  Mail,
  PenLine,
  PenTool,
  PieChart,
  QrCode,
  RefreshCw,
  PlayCircle,
  ScrollText,
  ShieldCheck,
  Square,
  Tags,
  Users,
  Check,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { TEMPLATES } from '../lib/templates';
import { fetchTemplates, forhandsvisaKlass, improvePrompt, skapaBild,
  type KlassForhandsvisning,
  CHEFSBEKRAFTELSE_TEXT, CHEFSBEKRAFTELSE_VERSION, diktera, type Chefsbekraftelse } from '../lib/api';
import FlodesErbjudande from './FlodesErbjudande';
import { arExempelbild, buildAttachmentBlock, checkPromptBudget, extractFile, laneBudget, lasExempelbild, promptBudgetInfo, type Attachment } from '../lib/attachments';
import { inklistradBilaga } from '../lib/inklistrat';
import { etikettText } from '../lib/etiketter';
import GuidedTour, { type TourStep } from './GuidedTour';
import VadGaller from './VadGaller';
import { audioBaseFor, buildTour, tourMeta, type TourId } from '../lib/tours';
import { useProfil } from '../lib/profil';

export interface TemplatePick {
  id: string;
  hasScaffold: boolean;
  // Skelettet är den färdiga appen: byggs direkt utan modell om startprompten är orörd.
  exakt?: boolean;
  startprompt?: string;
  // Mallens dataklass. Avgör om en exakt mall får starta i öppna lanen (bara 'öppen').
  dataklass?: string;
}

/* Här låg LANES: texterna till korten "Forma" och "Skapa". Korten togs bort 2026-09-11
   (beställaren: "det är ingen som kommer förstå vad det är för val man gör"), och med
   dem behovet av att beskriva två lägen för någon som inte hade bett om att välja.

   Skillnaden mellan lägena finns kvar i systemet och förklaras nu där den märks:
   klassningsrutan under promptfältet medan man skriver, och laneNotis i Workspace när
   appen är byggd. */

interface Props {
  onSubmit: (prompt: string, template?: TemplatePick, openLane?: boolean, attachments?: Attachment[], chef?: Chefsbekraftelse) => void;
  // Nya onboardingen (utvecklarpaketet 2026-11-09): skrivfältet har bara +, röst och Bygg
  // appen, och varje ny app kräver bekräftelsen av samtalet med chefen. Förhandsvisning
  // tills juristen granskat texterna; övriga ser rutan som förut.
  nyttFlode?: boolean;
  // Text som fylls i från början (ett exempel ur Kom igång). Bygget startar inte av sig
  // självt: chefsbekräftelsen ska göras även då.
  startText?: string;
  onGuide?: () => void;
  /** "Har du redan kod?" - importvagen: forbi modellen, men inte forbi registret. */
  onImport?: () => void;
  // Chatt är inte en egen sida utan ett läge i SAMMA ruta: väljaren i skickraden
  // avgör om texten blir en app eller ett svar. Lanen (säker/öppen) följer med och
  // styr chattens avsikt precis som den styr byggets.
  onChat?: (fraga: string, openLane: boolean, attachments: Attachment[]) => void;
  // Funktionsflaggor (/funktioner): styr vilka lägen väljaren erbjuder. Saknat id = på,
  // så en tom karta ger alla lägen. Se policy/app/funktioner.py.
  funktioner?: Record<string, boolean>;
  // Admin får BYGGA flödet direkt; övriga beställer det. Skillnaden är inte behörighet
  // utan ansvar: flödet landar avaktiverat i n8n och någon ska läsa igenom det och slå
  // på det — och det är samma person som byggde det.
  isAdmin?: boolean;
}

// Klassnamn i klarspråk. Servern svarar med policyns egna nycklar; en användare
// ska inte behöva läsa "personuppgift" i gemener för att förstå vad som gäller.
const KLASSNAMN: Record<string, string> = {
  'öppen': 'öppen information',
  'intern': 'intern information',
  'personuppgift': 'personuppgifter',
  'känslig': 'känsliga personuppgifter',
};

// Lägena i promptrutan: samma ruta, tre utfall. `fid` kopplar läget till sin
// funktionsflagga — stänger en admin av Chatt eller Bildskaparen försvinner läget ur
// väljaren, och servern svarar 404 även om någon anropar endpointen direkt
// (policy/app/funktioner.py). 'bygg' har ingen flagga att stänga och är alltid kvar.
type Lage = 'bygg' | 'chatta' | 'bild';

const LAGEN: { id: Lage; fid: string; icon: LucideIcon; label: string; hint: string; kort: string }[] = [
  { id: 'bygg', fid: 'bygg', icon: LayoutGrid, kort: 'Bygg',
    label: 'Bygg en app', hint: 'Gör beskrivningen till ett färdigt verktyg.' },
  { id: 'chatta', fid: 'chatt', icon: MessageSquare, kort: 'Chatta',
    label: 'Chatta', hint: 'Ställ en fråga och få ett svar — inget byggs.' },
  { id: 'bild', fid: 'bild', icon: ImageIcon, kort: 'Skapa bild',
    label: 'Skapa bild', hint: 'Beskriv en bild så ritar AI:n den. Molnmodell, kostar per bild.' },
];

// Meningen som beskriver varje läge i texten under rutan. Ligger här och inte inbakat i
// JSX:en för att raden ska kunna byggas av BARA de lägen som faktiskt är påslagna —
// annars hade texten lovat en chatt som admin nyss stängt av.
const LAGE_FORKLARING: Record<Lage, string> = {
  bygg: 'gör din text till en färdig app.',
  chatta: 'ger dig ett vanligt AI-svar, utan att bygga något.',
  bild: 'ritar en bild efter din beskrivning — molnmodell, kostar per bild.',
};

// Vilka filer filväljaren erbjuder (extraheras till text i attachments.ts).
const ACCEPT =
  '.txt,.csv,.tsv,.md,.markdown,.json,.log,.html,.xml,.svg,.yaml,.yml,.rtf,.pdf,.docx,.xlsx,.xlsm,' +
  'text/*,image/svg+xml,application/pdf,' +
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document,' +
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,' +
  // Exempelbilder (2026-11-06): visar AI:n hur appen ska se ut. Bara öppna läget släpper
  // fram dem till AI:n (servern, generate.py) — annars får man veta det i byggvyn.
  '.png,.jpg,.jpeg,.webp,.gif,image/png,image/jpeg,image/webp,image/gif';
const MAX_EXEMPELBILDER = 3;   // = serverns MAX_SKARMDUMPAR

function humanChars(n: number): string {
  return n >= 1000 ? `${Math.round(n / 100) / 10}k tecken` : `${n} tecken`;
}

interface Card {
  id: string;
  label: string;
  prompt: string;
  hasScaffold: boolean;
  exakt?: boolean;
  dataklass?: string;
  description?: string;
  guidance?: string; // "Välj den här när…" — vägledning i klarspråk
  category?: string;
  icon?: string;
}

// Mall-ikoner: backend levererar lucide-namn (PascalCase). Vi importerar bara de som
// faktiskt används (tree-shaken) och slår upp komponenten per namn; okänt → Sparkles.
const ICONS: Record<string, LucideIcon> = {
  Accessibility,
  AlertTriangle,
  Book,
  BookOpen,
  Calendar,
  CalendarClock,
  Camera,
  CheckSquare,
  Clipboard,
  ClipboardCheck,
  ClipboardList,
  Clock,
  FileQuestion,
  FileText,
  FormInput,
  Languages,
  LayoutGrid,
  List,
  Mail,
  Mic,
  PenLine,
  PenTool,
  PieChart,
  QrCode,
  RefreshCw,
  ScrollText,
  ShieldCheck,
  Tags,
  Users,
};

function iconFor(name?: string): LucideIcon {
  return (name && ICONS[name]) || Sparkles;
}

// Färgsystem: organisationens palett, inte en egen. Tidigare fick varje mall-kategori en
// egen nyans ur Tailwinds standardpalett (violett/turkos/rosa …) — nio kulörer som
// inte finns i Exempelbys identitet, på en sida som nu inte ens har kvar
// kategorifiltret som gjorde färgkodningen begriplig. Organisationens grundregel är max tre
// färger per enhet.
//
// Därför: ikonytorna är EN yta (Bris) med accenten som ikonfärg. Färg bär betydelse
// bara där den betyder något — status: gul = pågår, grön = klart, röd = fel.
// Nycklarna är kvar så att anropsställena (mallar, trygghetskort) inte behöver ändras.
type Hue = 'slate' | 'violet' | 'sky' | 'indigo' | 'emerald' | 'amber' | 'orange' | 'teal' | 'pink';

const IKON_YTA = 'bg-bris text-accent group-hover:bg-bris-solid';
const CHIP = 'border-line bg-surface text-ink-2 hover:bg-bris';
const CHIP_AKTIV = 'bg-accent';

const HUE_STYLE: Record<Hue, { chip: string; active: string; icon: string }> = {
  slate: { chip: CHIP, active: CHIP_AKTIV, icon: IKON_YTA },
  violet: { chip: CHIP, active: CHIP_AKTIV, icon: IKON_YTA },
  sky: { chip: CHIP, active: CHIP_AKTIV, icon: IKON_YTA },
  indigo: { chip: CHIP, active: CHIP_AKTIV, icon: IKON_YTA },
  emerald: { chip: CHIP, active: CHIP_AKTIV, icon: IKON_YTA },
  amber: { chip: CHIP, active: CHIP_AKTIV, icon: IKON_YTA },
  orange: { chip: CHIP, active: CHIP_AKTIV, icon: IKON_YTA },
  teal: { chip: CHIP, active: CHIP_AKTIV, icon: IKON_YTA },
  pink: { chip: CHIP, active: CHIP_AKTIV, icon: IKON_YTA },
};

// Kategori (config/mallar/index.yaml `kategori:`) -> nyans. Okänd/ny kategori -> slate.
const CATEGORY_HUE: Record<string, Hue> = {
  'Generella': 'slate',
  'Agenter (AI)': 'violet',
  'Arbetsmarknad & Social': 'sky',
  'Intern Administration': 'indigo',
  'Miljö & Hälsa': 'emerald',
  'Skola & Fritid': 'amber',
  'Stadsbyggnad': 'orange',
  'Tvärfunktionell': 'teal',
  'Vård & Omsorg': 'pink',
};

function hueFor(category?: string): Hue {
  return (category && CATEGORY_HUE[category]) || 'slate';
}

// Statiska mallar som fallback om backend-hämtningen (B5.2) misslyckas → aldrig tom sida.
const FALLBACK: Card[] = TEMPLATES.map((t) => ({
  id: t.id,
  label: t.label,
  prompt: t.prompt,
  hasScaffold: false,
  category: 'Generella',
}));

// Trygghet & kontroll — i klarspråk för icke-tekniker (GENOMGANG). Speglar de faktiska
// skydden: pilot-drift, automatisk PII-detektion (classification.py auto_classify), röda
// linjer mot beskrivningen (redlines.py), statisk kodgranskning (codereview.py), runtime-CSP
// (apparna kan inte ringa hem), åtkomstgrind, AI-register/loggning. Håll texten i synk med
// vad som faktiskt körs — ingen av punkterna får överdriva infrastrukturen eller skydden.
const SAFETY: { icon: LucideIcon; hue: Hue; title: string; text: string }[] = [
  { icon: Landmark, hue: 'slate', title: 'Allt byggs på Pilot-servern',
    text: 'Inget skickas i smyg till okända molntjänster – du har koll på var det händer.' },
  { icon: Lock, hue: 'violet', title: 'Personuppgifter upptäcks automatiskt',
    text: 'Om appen beskriver personuppgifter (namn, personnummer, hälsa m.m.) klassas den om automatiskt och byggs bara med en lokal AI-modell på Pilot-servern – aldrig i molnet.' },
  { icon: ShieldCheck, hue: 'amber', title: 'Förbjuden användning stoppas automatiskt',
    text: 'Varje app kontrolleras mot förbjudna användningar (EU:s AI-regler och organisationens egna gränser) innan den publiceras.' },
  { icon: FileSearch, hue: 'emerald', title: 'Koden granskas automatiskt',
    text: 'Innan en app publiceras skannas hela koden efter risker – hårdkodade lösenord, insmugglad körbar kod och försök att skicka data till okända adresser. Träffar måste granskas av en människa innan publicering.' },
  { icon: Ban, hue: 'sky', title: 'Apparna kan inte ringa hem',
    text: 'En färdig app kan inte skicka vidare information till okända sidor på internet.' },
  { icon: Users, hue: 'teal', title: 'Du bestämmer vem som ser appen',
    text: 'Bara du och de du väljer att dela med kommer åt den.' },
  { icon: ClipboardList, hue: 'indigo', title: 'Allt registreras och kan granskas',
    text: 'Varje app finns i organisationens AI-register med sin känslighetsnivå, och fel loggas så att de snabbt kan rättas.' },
];

// Startsida (B6.4 redesign): gradient-hero + glas-promptkort + kort-galleri med ikoner
// och kategorifilter. Mall-chips drivs av policy /templates (B5.2); fallback vid fel.
export default function Landing({ onSubmit, onGuide, onImport, onChat, funktioner, isAdmin, nyttFlode, startText }: Props) {
  const profil = useProfil();
  const [value, setValue] = useState(startText ?? '');
  // Bekräftelsen av chefssamtalet (paketet avsnitt 6). Aldrig förifylld; gäller bara den
  // app som startas härifrån. Komponenten monteras om för varje ny app, så den nollställs.
  const [chefTid, setChefTid] = useState<string | null>(null);
  const [chefPaminn, setChefPaminn] = useState(false);
  const chefRef = useRef<HTMLInputElement>(null);
  // Diktering: inspelningen blir text på organisationens egen server (POST /diktera).
  const [spelarIn, setSpelarIn] = useState(false);
  const [tolkar, setTolkar] = useState(false);
  const [dikteringFel, setDikteringFel] = useState('');
  const inspelning = useRef<MediaRecorder | null>(null);
  // Vad skickraden gör med texten: bygga en app, chatta, eller skapa en bild. Chatt är
  // det billigare och vanligaste ärendet, men bygget är husets syfte — därför är 'bygg'
  // default. 'bild' är tredje läget: bildskaparen låg tidigare på en egen sida (/bild),
  // men det är samma rörelse för användaren — skriv en beskrivning, tryck skicka.
  const [mode, setMode] = useState<Lage>('bygg');
  const [modeOpen, setModeOpen] = useState(false);
  const modeRef = useRef<HTMLDivElement>(null);
  // Bildläget: resultatet visas i en panel under rutan (som AI-förslaget), inte på en
  // egen sida — hela poängen är att man aldrig lämnar promptrutan.
  const [bildLaddar, setBildLaddar] = useState(false);
  const [bilder, setBilder] = useState<string[]>([]);
  const [bildMarkning, setBildMarkning] = useState('');
  const [bildFel, setBildFel] = useState('');
  // Vad texten (+ bilagorna) klassas som just nu, enligt servern.
  const [klass, setKlass] = useState<KlassForhandsvisning | null>(null);
  const [cards, setCards] = useState<Card[]>(FALLBACK);
  const [activeCat, setActiveCat] = useState('Alla');
  const [tplOpen, setTplOpen] = useState(false); // mallar STÄNGDA som default; öppnas via knappen
  // Trygghetskorten hopfällda som default (åtgärdslistan punkt 5) — rundturen fäller ut dem.
  const [safetyOpen, setSafetyOpen] = useState(false);
  // Lanen är inte längre ett val användaren gör — klassningen sätter den (se effekten
  // längre ned). Default är säker: fail-closed, så ett uteblivet klassningssvar aldrig
  // kan skicka något till molnet. Tidigare fanns `laneVald`/`laneForeslagen` för att
  // hålla isär "användaren klickade" från "vi föreslog"; med väljaren borta finns bara
  // ett fall kvar.
  const [openLane, setOpenLane] = useState(false);
  const [tour, setTour] = useState<TourId | null>(null); // vilken guidad rundtur som spelas (null = ingen)
  // Chefsbekräftelsen gäller alla som bygger en ny app (beslut 2026-11-11), men bara
  // bygget: chatt och bild skapar ingen app. Under rundturen visas fältet öppet, eftersom
  // turen visar hur rutan ser ut när man skriver.
  const chefKravs = mode === 'bygg';
  const chefLast = chefKravs && !chefTid && tour === null;
  // Filuppladdning i prompten: bifogade underlag (text extraherad i attachments.ts).
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [attachError, setAttachError] = useState('');
  const [attaching, setAttaching] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  // Vald mall: att klicka en mall FYLLER I prompt-rutan (i stället för att direkt starta ett
  // bygge, vilket förvirrade användare). Valet minns bara mallens id/skelett så att ett ev.
  // kod-skelett fortfarande förladdas när användaren sedan trycker Bygg.
  const [selectedTpl, setSelectedTpl] = useState<{ label: string; pick: TemplatePick } | null>(null);
  // Prompt-hjälp: låt AI:n skriva om utkastet till en tydligare, mer komplett bygg-beskrivning.
  // Känsligt utkast bearbetas lokalt (samma klassningsgrind som bygget). Förslaget visas i en
  // panel under rutan; användaren väljer att använda det eller avbryta.
  const [improving, setImproving] = useState(false);
  const [suggestion, setSuggestion] = useState<string | null>(null);
  const [improveError, setImproveError] = useState('');

  async function doImprove() {
    const text = value.trim();
    if (!text || improving) return;
    setImproving(true);
    setImproveError('');
    setSuggestion(null);
    const res = await improvePrompt(text, openLane);
    setImproving(false);
    if (res.ok && res.improved) setSuggestion(res.improved);
    else setImproveError(res.reason || 'Kunde inte förbättra just nu.');
  }

  // Prompt-rutan växer med texten. Två fasta rader räckte inte: mallarnas startprompter är
  // flera meningar långa och användaren kunde inte läsa sin egen beskrivning. Rutan startar
  // på ~4 rader (min-h i klassen) och växer till 40 % av fönsterhöjden, sedan scroll.
  const autoGrow = useCallback(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, Math.round(window.innerHeight * 0.4))}px`;
  }, []);

  const pickTemplate = (t: Card) => {
    setValue(t.prompt);
    setSelectedTpl({
      label: t.label,
      pick: { id: t.id, hasScaffold: t.hasScaffold, exakt: !!t.exakt, startprompt: t.prompt, dataklass: t.dataklass },
    });
    // Låt användaren se och redigera texten innan bygget startar.
    requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (el) {
        el.focus();
        el.setSelectionRange(el.value.length, el.value.length);
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    });
  };

  // Sätt markören i prompt-rutan direkt vid start så det syns tydligt VAR man skriver.
  // preventScroll: placera bara markören — hoppa inte förbi hero-sektionen vid inladdning.
  useEffect(() => {
    textareaRef.current?.focus({ preventScroll: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Höjden räknas om när texten ändras (även när mallar/rundturen fyller i den) och när
  // fönstret ändrar storlek (taket är relativt fönsterhöjden).
  useEffect(autoGrow, [value, autoGrow]);
  useEffect(() => {
    window.addEventListener('resize', autoGrow);
    return () => window.removeEventListener('resize', autoGrow);
  }, [autoGrow]);

  useEffect(() => {
    fetchTemplates()
      .then((tpls) => {
        if (tpls.length) {
          setCards(
            tpls.map((t) => ({
              id: t.id,
              label: t.namn,
              prompt: t.startprompt,
              hasScaffold: t.has_scaffold,
              exakt: !!t.exakt,
              dataklass: t.dataklass,
              description: t.beskrivning,
              guidance: t.nar,
              category: t.kategori || 'Övrigt',
              icon: t.ikon,
            })),
          );
        }
      })
      .catch(() => {
        /* behåll fallback */
      });
  }, []);

  const categories = useMemo(() => {
    const set = new Set<string>();
    cards.forEach((c) => c.category && set.add(c.category));
    return ['Alla', ...Array.from(set).sort((a, b) => a.localeCompare(b, 'sv'))];
  }, [cards]);

  const visible = activeCat === 'Alla' ? cards : cards.filter((c) => c.category === activeCat);

  // Extrahera text ur valda filer (dedupe på namn). Fel per fil samlas och visas;
  // parsers lazy-laddas först här → ingen kostnad förrän någon faktiskt bifogar.
  const onFilesPicked = async (list: FileList | null) => {
    if (!list || !list.length) return;
    setAttachError('');
    setAttaching(true);
    const added: Attachment[] = [];
    const errors: string[] = [];
    for (const file of Array.from(list)) {
      if (attachments.some((a) => a.name === file.name) || added.some((a) => a.name === file.name)) continue;
      try {
        if (arExempelbild(file)) {
          const antal = [...attachments, ...added].filter((a) => a.bild).length;
          if (antal >= MAX_EXEMPELBILDER) {
            errors.push(`${file.name}: högst ${MAX_EXEMPELBILDER} exempelbilder åt gången`);
            continue;
          }
          added.push(await lasExempelbild(file));
        } else {
          added.push(await extractFile(file));
        }
      } catch (e) {
        errors.push(`${file.name}: ${e instanceof Error ? e.message : 'kunde inte läsas'}`);
      }
    }
    const next = [...attachments, ...added];
    setAttachments(next);
    const total = next.reduce((n, a) => n + a.chars, 0);
    if (total > laneBudget(openLane)) {
      errors.push('Mycket text bifogad — bara en del av innehållet skickas med till AI:n.');
    }
    setAttachError(errors.join(' · '));
    setAttaching(false);
    if (fileInputRef.current) fileInputRef.current.value = ''; // tillåt att välja samma fil igen
  };

  // Lång inklistrad text läggs som en bilaga och inte i rutan (src/lib/inklistrat.ts).
  // Rutan är beskrivningen av appen och läses ord för ord; en inklistrad webbsida är underlag.
  const [klistradNotis, setKlistradNotis] = useState('');
  const onPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    if (mode === 'bild' || chefLast) return;   // bildskaparen tar bara text; låst ruta tar inget
    const b = inklistradBilaga(e.clipboardData.getData('text/plain'), attachments.map((a) => a.name),
      laneBudget(openLane));
    if (!b) return;
    e.preventDefault();
    setAttachments((prev) => [...prev, b]);
    setKlistradNotis(
      `Den långa texten lades som en bilaga, ${b.name}. Den räknas som underlag, inte som din beskrivning. ` +
      'Skriv i rutan vad appen ska göra med den.',
    );
  };

  const removeAttachment = (name: string) => {
    setAttachments((prev) => prev.filter((a) => a.name !== name));
    setAttachError('');
  };

  // Promptbudget: för långt underlag spränger modellens kontext → bygget ger noll filer.
  // LANE-BEROENDE: säkra lanen stoppar vid 96k (klassningen kan nedgradera till lokal modell),
  // öppna lanen först vid 400k men varnar över 96k — persondata bouncar tillbaka till säker lane.
  const { error: budgetError, notice: budgetNotice } = checkPromptBudget(value, attachments, openLane);
  const budget = promptBudgetInfo(value, attachments, openLane);

  // Väljaren visar bara påslagna lägen. Stängs det valda läget av medan sidan står
  // öppen faller vi tillbaka till Bygg, som inte går att stänga.
  const tillgangligaLagen = useMemo(
    // Bilden är ett gruppverktyg (policy/app/funktionsgrupper.py): den visas bara på ett
    // uttryckligt ja, inte medan svaret dröjer.
    () => LAGEN.filter((l) => (l.fid === 'bild' ? funktioner?.bild === true : funktioner?.[l.fid] !== false)),
    [funktioner],
  );
  useEffect(() => {
    // Nya flödet har ingen lägesväljare: rutan bygger appar och inget annat. Låset här
    // är det som gör att resten av filen kan lita på mode === 'bygg'.
    if (nyttFlode) { if (mode !== 'bygg') setMode('bygg'); return; }
    if (!tillgangligaLagen.some((l) => l.id === mode)) setMode('bygg');
  }, [tillgangligaLagen, mode, nyttFlode]);

  const valtLage = LAGEN.find((l) => l.id === mode) ?? LAGEN[0];

  // Bildläget: samma endpoint som den fristående /bild-sidan (POST /images). Där sitter
  // innehållssäkerheten, persondatagrinden, AI-märkningen och kostnadsföringen — vi går
  // aldrig runt den. Resultatet visas under rutan; man stannar kvar i promptrutan.
  const skapaBildNu = async () => {
    const text = value.trim();
    if (!text || bildLaddar) return;
    setBildLaddar(true);
    setBildFel('');
    setBilder([]);
    setBildMarkning('');
    const r = await skapaBild(text);
    setBildLaddar(false);
    if (r.ok) {
      setBilder(r.bilder);
      setBildMarkning(r.disclosure || '');
    } else {
      setBildFel(r.reason || 'Kunde inte skapa bild.');
    }
  };

  // Markören sist i textrutan. Används när fokus kommer tillbaka från kryssrutan och
  // efter en diktering — annars hamnar markören först och nästa tecken skrivs in före
  // det man redan har.
  const fokusSist = () => {
    const ta = textareaRef.current;
    if (!ta) return;
    ta.focus();
    const slut = ta.value.length;
    ta.setSelectionRange(slut, slut);
  };

  // Fokus flyttas EFTER att chefskortet försvunnit, inte inne i kryssrutans onChange.
  // Klickar man på etikettens text lägger webbläsaren tillbaka fokus på kryssrutan när
  // klicket är färdigt — och ett ögonblick senare finns den rutan inte kvar i sidan.
  // Då står fokus på <body> och tangentbordet har tappat sin plats högst upp på sidan.
  // Uppmätt i förhandsvisningen 2026-11-10: activeElement blev BODY. Effekten kör efter
  // att React bytt ut innehållet, så skrivfältet finns när vi tar tag i det.
  useEffect(() => {
    if (chefTid) fokusSist();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chefTid]);

  // Diktering. Knappen spelar in i webbläsaren; ljudet blir text på organisationens egen
  // server (lokal whisper) och läggs SIST i rutan — man dikterar ofta en bit i taget
  // och ska inte tappa det som redan står där. Inget ljud sparas någonstans.
  const startaDiktering = async () => {
    setDikteringFel('');
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setDikteringFel('Den här webbläsaren kan inte spela in ljud. Skriv i rutan i stället.');
      return;
    }
    let strom: MediaStream;
    try {
      strom = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      // Nekad mikrofon är det vanliga felet — och det kan bara användaren åtgärda.
      setDikteringFel('Vi fick inte tillgång till mikrofonen. Tillåt mikrofonen i webbläsaren och försök igen.');
      return;
    }
    let rec: MediaRecorder;
    try {
      rec = new MediaRecorder(strom);
    } catch {
      strom.getTracks().forEach((t) => t.stop());
      setDikteringFel('Den här webbläsaren kan inte spela in ljud. Skriv i rutan i stället.');
      return;
    }
    const bitar: Blob[] = [];
    rec.ondataavailable = (e) => { if (e.data.size) bitar.push(e.data); };
    rec.onstop = async () => {
      // Släpp mikrofonen direkt. Webbläsarens röda lampa ska slockna när man tryckt
      // stopp, inte när servern har svarat.
      strom.getTracks().forEach((t) => t.stop());
      inspelning.current = null;
      setSpelarIn(false);
      if (!bitar.length) { setDikteringFel('Inspelningen blev tom. Försök igen.'); return; }
      setTolkar(true);
      const r = await diktera(new Blob(bitar, { type: rec.mimeType || 'audio/webm' }));
      setTolkar(false);
      if (!r.ok) { setDikteringFel(r.error); return; }
      const text = r.text.trim();
      if (!text) { setDikteringFel('Vi hörde ingenting. Försök igen.'); return; }
      setValue((v) => (v.trim() ? `${v.trimEnd()} ${text}` : text));
      fokusSist();
    };
    inspelning.current = rec;
    rec.start();
    setSpelarIn(true);
  };

  const stoppaDiktering = () => {
    // Allt som händer efter stoppet ligger i onstop ovan.
    const rec = inspelning.current;
    if (rec && rec.state === 'recording') rec.stop();
    else { inspelning.current = null; setSpelarIn(false); }
  };

  // Lämnar man sidan mitt i en inspelning ska mikrofonen släppas.
  useEffect(() => () => {
    const rec = inspelning.current;
    if (rec && rec.state === 'recording') rec.stop();
    rec?.stream.getTracks().forEach((t) => t.stop());
  }, []);

  const submit = () => {
    const text = value.trim();
    if (budgetError) return;
    // Bild tar bara texten — bilagor och mallar hör till bygget.
    if (mode === 'bild') {
      void skapaBildNu();
      return;
    }
    // Chatten tar texten OCH bilagorna. Den kastade tidigare bort bifogade filer, så
    // den som laddat upp ett underlag och sedan bytte till "Chatta" fick svar om ett
    // dokument AI:n aldrig sett (UX-anmärkning "Behålla dokument när man går till chat").
    // Mallar hör fortfarande bara till bygget. Lanen följer med: öppen → molnmodell,
    // säker → lokal. Klassningen kan fortfarande tvinga ned den — och den räknar nu på
    // bilagorna också, se förhandsvisningen nedan.
    if (mode === 'chatta' && onChat) {
      // Chatten kan inte titta på bilder → bara textbilagorna följer med.
      const textBilagor = attachments.filter((a) => !a.bild);
      if (text || textBilagor.length) onChat(text, openLane, textBilagor);
      return;
    }
    // Röd linje: rutan säger redan att det inte får byggas. Servern säger samma sak.
    if (klass?.blockerad) return;
    // Chefsbekräftelsen: medarbetarens eget intygande om att bygget är
    // förankrat. Inget popup-fönster — vi pekar på kryssrutan som redan står på sidan
    // och skickar ingenting. Ett modalt fönster här hade tagit bort blicken från både
    // texten och rutan man ska kryssa i.
    if (chefKravs && !chefTid) {
      setChefPaminn(true);
      chefRef.current?.focus();
      return;
    }
    if (text || attachments.length) {
      onSubmit(
        text,
        selectedTpl?.pick,
        openLane,
        attachments,
        chefTid ? { tid: chefTid, version: CHEFSBEKRAFTELSE_VERSION } : undefined,
      );
    }
  };

  // Klassnings-förhandsvisning: säg VAD texten klassas som och VARFÖR redan i rutan,
  // innan man trycker skicka. Bilagorna räknas med — de avgör klassen precis lika
  // mycket som prompten, och en visning som bara läser textrutan hade kunnat säga
  // "öppen" om en bifogad lista med personnummer.
  useEffect(() => {
    // Visningen måste räkna på exakt det som skickas, annars klassar den fel underlag.
    // Bygg OCH chatt skickar bilagorna (chatten sedan 2026-09-09); bild skickar bara
    // textrutan. En bifogad lista med personnummer ska alltså slå igenom i chatten med.
    const underlag = (mode === 'bild'
      ? value
      // Samma format som bygget skickar (buildAttachmentBlock): servern skiljer beskrivning
      // från underlag och bedömer löptext på faktiska uppgifter. Annars gick visningen isär.
      : value + buildAttachmentBlock(attachments, true)).trim();
    if (!underlag) { setKlass(null); return; }
    const ctrl = new AbortController();
    const t = setTimeout(async () => {
      const r = await forhandsvisaKlass({
        text: underlag,
        // Fråga alltid "skulle det här FÅ gå öppet?" — svaret är det vi behöver för att
        // välja lane åt användaren. (Förr skickades det manuella valet när ett sådant
        // fanns; nu finns bara automatiken.)
        oppetLage: true,
        lage: mode === 'chatta' ? 'chatt' : mode === 'bild' ? 'bild' : 'bygg',
        signal: ctrl.signal,
      });
      if (!ctrl.signal.aborted) setKlass(r);
    }, 500); // hinner skriva färdigt en mening innan vi frågar
    return () => { clearTimeout(t); ctrl.abort(); };
  }, [value, attachments, mode]);

  // HÄR väljs lanen. Klassningen säger om texten kvalificerar för öppet; gör den det
  // byggs appen där, annars på organisationens egen server. Skriver någon in persondata mitt i
  // meningen slår den tillbaka direkt — det är därför den lyssnar på varje ändring och
  // inte bara på submit.
  //
  // Sedan lane-väljaren togs bort (2026-09-11) är det här hela beslutet. Användaren ser
  // resultatet i klassningsrutan under promptfältet, och får det förklarat igen i
  // byggvyn när appen är klar. Bild har egna regler (alltid moln, aldrig persondata).
  useEffect(() => {
    if (mode === 'bild') return;
    const kvalificerar = !!klass && klass.klass === 'öppen' && !klass.tvingad && !klass.blockerad;
    setOpenLane(kvalificerar);
  }, [klass, mode]);

  // Stäng lägesmenyn vid klick utanför / Escape.
  useEffect(() => {
    if (!modeOpen) return;
    const utanfor = (e: MouseEvent) => {
      if (modeRef.current && !modeRef.current.contains(e.target as Node)) setModeOpen(false);
    };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setModeOpen(false); };
    document.addEventListener('mousedown', utanfor);
    document.addEventListener('keydown', esc);
    return () => {
      document.removeEventListener('mousedown', utanfor);
      document.removeEventListener('keydown', esc);
    };
  }, [modeOpen]);

  // Guidad rundtur: driver de RIKTIGA skärmelementen steg för steg, med säkerheten invävd.
  // Städar efter sig (återställer prompt/lane/mallval) när den stängs.
  const TOUR_EXAMPLE = 'Bygg ett internt formulär där medarbetare kan anmäla en förbättringsidé, med fält för avdelning och en beskrivning.';
  const TOUR_SKAPA_EXAMPLE = 'Bygg en publik sida om organisationens sommarlovsaktiviteter, med en karta över platserna och ett bildgalleri.';
  const TOUR_PERSONDATA = 'Ett formulär där invånare lämnar namn, personnummer och uppgifter om sin hälsa.';
  const startTour = (id: TourId) => {
    setValue(''); setSelectedTpl(null); setOpenLane(false); setTplOpen(true); setTour(id);
  };
  const closeTour = () => { setTour(null); setValue(''); setSelectedTpl(null); setOpenLane(false); };

  // Texten till varje steg ligger i src/tours.json (samma fil som rösten spelas in från).
  // Här bidrar vi bara med vilket element som spotlightas och vad steget gör.
  // Steg 3 och 4 pekade förr på lane-väljaren. Den finns inte längre (2026-09-11) —
  // nu spotlightas klassningsrutan i stället, som är där samma sak FAKTISKT syns:
  // först en öppen beskrivning (moln), sedan en med personuppgifter (lokalt).
  // Turen visar alltså skillnaden genom att skriva, inte genom att klicka i ett val.
  // Texterna i tours.json är omskrivna därefter, och rösten omgenererad (scripts/tour-tts).
  const komIgangSteps: TourStep[] = buildTour('kom-igang', [
    { placement: 'center' },
    { target: '[data-tour="prompt"]', onEnter: () => setValue(TOUR_EXAMPLE) },
    { target: '[data-tour="counter"]' },
    { target: '[data-tour="klass"]', onEnter: () => setValue(TOUR_SKAPA_EXAMPLE) },
    { target: '[data-tour="klass"]', onEnter: () => setValue(TOUR_PERSONDATA) },
    { target: '[data-tour="templates"]', onEnter: () => setTplOpen(true) },
    { target: '[data-tour="template-card"]', onEnter: () => { const t = visible[0] || cards[0]; if (t) pickTemplate(t); } },
    { target: '[data-tour="safety"]', onEnter: () => setSafetyOpen(true) },
    { target: '[data-tour="build"]', onEnter: () => setValue(TOUR_EXAMPLE) },
    { placement: 'center' },
  ]);

  // Rundturen "skapa" är pensionerad. Hela dess premiss var att visa hur man BYTER
  // till öppet läge — ett val som inte finns kvar. Dess steg om personuppgifter lever
  // vidare som steg 4 ovan. Texten och ljudet ligger kvar i tours.json respektive
  // public/tour-audio/skapa/ tills någon bestämmer om öppna lanen ska förklaras
  // någon annanstans; inget i gränssnittet startar den.
  // Mallarna visas bara för admins sedan 2026-11-06 — då ska rundturen inte peka
  // på dem heller. Rösten följer med rätt steg tack vare `ljud` (se buildTour).
  const tourSteps = isAdmin
    ? komIgangSteps
    : komIgangSteps.filter((s) => s.target !== '[data-tour="templates"]' && s.target !== '[data-tour="template-card"]');

  return (
    <div className="relative flex flex-1 flex-col overflow-x-clip">

      <main className="relative flex flex-1 flex-col items-center px-6 pb-24 pt-8">
      {/* INGENTING OVANFÖR PROMPTRUTAN. (Beställaren 2026-09-11, efter att ha testat i
          skarpt läge: "det viktigaste av allt är att promptfönstret syns med en gång
          när man kommer in på sidan" — hen fick scrolla för att hitta det.)

          Här låg ett gradient-hero (rubrik + rad + knapp) och under det lane-korten
          Forma/Skapa. Båda är borta. Hero:n hade redan bantats en gång av samma skäl;
          den andra gången vinner man inte på att banta mer, utan på att ta bort.

          Rubriken finns kvar för skärmläsare och som sidans h1 — en sida utan h1 är
          ett WCAG-fel, och rubriknivåerna är det man navigerar med. Den syns bara
          inte, för den stal höjden från det enda man kommer hit för att göra. */}
      <h1 className="sr-only">Bygg något för {profil.ort || 'din organisation'}</h1>

      {/* Lane-valet (korten "Forma" och "Skapa") låg här. BORTTAGET 2026-09-11.
          Beställaren: "det är ingen som kommer förstå vad det är för val man gör".
          Hen har rätt — valet var vårt systems indelning, inte användarens fråga.

          Ingenting går förlorat: automatiken fanns redan (se effekten som lyssnar på
          `klass` längre upp). Klassningen väljer lane, och skyddet var aldrig beroende
          av klicket — beskriver du personuppgifter byggs appen lokalt oavsett vad
          någon valt. Det som HÄNDE syns i stället på två ställen där det betyder
          något: klassningsrutan under promptfältet medan man skriver, och en tydlig
          rad i byggvyn när appen är klar. */}

      {/* Promptkortet — sidans tyngdpunkt.
          Första försöket tog bara bort hero:n, och då blev sidan platt: promptrutan var
          ett blekt kort på blek botten, lika tungt som mallistan och trygghetsraden.
          "Det står inte ut var man ska bygga" (beställaren 2026-09-11).

          Tyngden byggs nu UTAN att lägga något ovanför rutan:
          · frågan är en riktig rubrik (h2) och inte en liten etikett — det är sidans
            enda rubrik som syns, så den får bära,
          · kortet lyfts med ram i accentfärg, djup skugga och en mjuk glöd bakom sig,
          · skrivytan är VIT inuti kortet (den var tonad, vilket fick den att läsas som
            avstängd i stället för som den plats man ska skriva på),
          · skicka-knappen är större och har ordet på sig — en ensam pil är ingen
            uppmaning. */}
      <div className="relative mt-4 w-full max-w-prompt">
        {/* Glöden ligger BAKOM kortet och är avsiktligt hög och mjuk: den ger blicken en
            riktning utan att ta höjd, eftersom den inte är ett eget element i flödet. */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -inset-x-12 -top-14 bottom-0 -z-10 bg-[radial-gradient(65%_75%_at_50%_10%,rgba(0,122,122,0.16),transparent_72%)]"
        />
        {/* Chefsbekräftelsen (paketet avsnitt 6). Medarbetarens EGET intygande om att
            bygget är förankrat — inte ett godkännande som någon annan klickar i.

            Den låg först under klassningen, intill Bygg-knappen, som sista sak att läsa.
            Den placeringen var fel: man skrev en genomtänkt beskrivning och fick FÖRST
            DÄREFTER veta att en ruta måste kryssas. Samma misstag som flödes-erbjudandet
            en gång gjorde (se kommentaren vid FlodesErbjudande) — att säga nej efter att
            någon lagt ned arbete läses som att verktyget krånglar, inte som ett villkor.

            Nu är det steg 1 av 2, före skrivfältet, och skrivfältet är släckt tills rutan
            är ikryssad. Villkoret syns alltså innan man investerat något. Ingen modal: ett
            popup-fönster hade täckt både texten och rutan. Aldrig förifylld; tiden sätts i
            webbläsaren och servern stämplar om med sin egen när den loggar. */}
        {/* Kortet försvinner när rutan fylls i (2026-11-10). Villkoret ska synas
            INNAN man investerat något, men när det väl är uppfyllt är det ingen nyhet
            längre — då är det bara en gul ruta som tagit översta platsen från det man
            faktiskt kom för. Kvar blir en nedtonad rad under skrivfältet, längre ned. */}
        {chefLast && (
          <div
            data-tour="chefsbekraftelse"
            className={`mb-4 rounded-2xl border-2 p-4 transition-colors sm:p-5 ${
              chefPaminn ? 'border-accent bg-accent/5' : 'border-accent/40 bg-white'
            }`}
          >
            <p className="mb-2.5 flex items-center gap-2 text-sm font-semibold text-ink">
              <span
                aria-hidden="true"
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent text-xs font-bold text-on-accent"
              >
                1
              </span>
              Innan du börjar skriva
            </p>
            <label className="flex cursor-pointer items-start gap-3 sm:gap-3.5">
              <input
                ref={chefRef}
                type="checkbox"
                checked={false}
                onChange={() => {
                  setChefTid(new Date().toISOString());
                  setChefPaminn(false);
                  // Fokus flyttas inte här utan i effekten ovan — se kommentaren där.
                }}
                className="mt-0.5 h-6 w-6 shrink-0 cursor-pointer accent-accent"
              />
              <span className="text-[15px] leading-relaxed text-ink">
                {CHEFSBEKRAFTELSE_TEXT}
              </span>
            </label>
            <p
              className={`mt-2.5 pl-[2.25rem] text-sm sm:pl-[2.375rem] ${
                chefPaminn ? 'font-semibold text-accent' : 'text-ink-2'
              }`}
              role={chefPaminn ? 'alert' : undefined}
            >
              {chefPaminn
                ? 'Kryssa i rutan ovan för att kunna beskriva och bygga appen.'
                : 'Kryssa i rutan så öppnas skrivfältet nedanför.'}
            </p>
          </div>
        )}

        <h2
          id="prompt-rubrik"
          className={`mb-3 px-1 text-2xl font-bold tracking-tight text-ink transition-opacity sm:text-3xl ${
            chefLast ? 'opacity-45' : ''
          }`}
        >
          {/* Siffran försvinner med steg 1. En ensam tvåa utan etta ovanför är inte
              en ordning, bara en siffra som ser ut att betyda något. */}
          {chefLast && (
            <span
              aria-hidden="true"
              className="mr-2 inline-flex h-6 w-6 shrink-0 translate-y-[-2px] items-center justify-center rounded-full bg-line align-middle text-xs font-bold text-ink-2"
            >
              2
            </span>
          )}
          {mode === 'bild' ? 'Vad ska bilden föreställa?' : mode === 'chatta' ? 'Vad vill du fråga?' : 'Vad vill du bygga?'}
          <span className="mt-1 block text-sm font-normal text-ink-2">
            Skriv i vanligt språk – en mening räcker för att börja.
          </span>
        </h2>
        <label htmlFor="promptbox" className="sr-only">
          {mode === 'bild' ? 'Beskriv bilden' : mode === 'chatta' ? 'Skriv din fråga' : 'Beskriv appen du vill bygga'}
        </label>
        {/* Släckt tills steg 1 är gjort: villkoret ska synas INNAN man skriver, inte
            efteråt. Vi tonar ned hela kortet och stänger av fälten — men lämnar det
            synligt, så att man ser vad som väntar och förstår att det är en ordning,
            inte ett fel. */}
        <div
          data-tour="prompt"
          className={`rounded-3xl border-2 bg-white p-3 transition-all ${
            chefLast
              ? 'border-line opacity-55 shadow-none'
              : 'border-accent/30 shadow-[0_10px_40px_-12px_rgba(0,122,122,0.35)] focus-within:border-accent/60 focus-within:shadow-[0_14px_50px_-10px_rgba(0,122,122,0.45)]'
          }`}
        >
          {selectedTpl && (
            <div className="mb-1 px-2">
              <span className="inline-flex items-center gap-1 rounded-full bg-bris px-2 py-0.5 text-xs text-accent">
                <LayoutGrid size={11} aria-hidden="true" /> Mall: {selectedTpl.label}
                <button
                  type="button"
                  onClick={() => setSelectedTpl(null)}
                  aria-label="Koppla bort vald mall (texten behålls)"
                  className="ml-0.5 rounded transition-colors hover:text-ink"
                >
                  <X size={12} aria-hidden="true" />
                </button>
              </span>
            </div>
          )}
          <textarea
            id="promptbox"
            ref={textareaRef}
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
              if (!e.target.value.trim()) setSelectedTpl(null);
            }}
            onPaste={onPaste}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            rows={4}
            // Klickar man i det släckta fältet ska man få veta VARFÖR det inte går, och
            // hamna där åtgärden finns — inte bara mötas av en ruta som inte svarar.
            readOnly={chefLast}
            // onMouseDown och inte onFocus: flyttas fokus tillbaka när man TABBAR hit kommer
            // tangentbordet aldrig förbi fältet, och lägesväljaren efter det blir onåbar.
            onMouseDown={(e) => {
              if (chefLast) {
                e.preventDefault();
                setChefPaminn(true);
                chefRef.current?.focus();
              }
            }}
            placeholder={
            chefLast
              ? 'Kryssa i rutan ovanför först, så öppnas den här rutan.'
              : mode === 'chatta'
              ? 'Ställ en fråga till AI:n…'
              : mode === 'bild'
                ? `T.ex. en akvarell av ${profil.ort || 'organisationen'} i soluppgång, lugn stämning`
                : openLane
                  ? 'Beskriv appen du vill skapa…'
                  : 'Be FormA(I) att bygga ett internt formulär för…'
          }
            aria-label={
              mode === 'chatta'
                ? 'Skriv din fråga'
                : mode === 'bild'
                  ? 'Beskriv bilden du vill skapa'
                  : 'Beskriv appen du vill bygga'
            }
            className="w-full min-h-[7.5rem] max-h-[40vh] overflow-y-auto resize-none rounded-xl border border-transparent bg-white px-4 py-3.5 text-lg leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-2 focus:border-transparent focus:outline-none focus:ring-0"
          />

          {/* Bifogade underlag (filuppladdning): chips med filnamn + storlek, går att ta bort.
              Texten extraheras i webbläsaren och skickas med prompten till AI:n. */}
          {budgetError && (
            <p className="px-2 pb-1 text-xs text-accent" role="alert">{budgetError}</p>
          )}
          {/* Dikteringen säger till i text, inte bara med en färg på knappen. */}
          {(spelarIn || tolkar) && (
            <p className="px-2 pb-1 text-xs text-ink-2" role="status">
              {spelarIn ? 'Spelar in… tryck på stoppknappen när du är klar.' : 'Skriver ut det du sa…'}
            </p>
          )}
          {dikteringFel && (
            <p className="px-2 pb-1 text-xs text-accent" role="alert">{dikteringFel}</p>
          )}
          {/* Icke-blockerande: ryms i öppna lanen, men inte om klassningen bouncar till säker lane. */}
          {!budgetError && budgetNotice && (
            <p className="px-2 pb-1 text-xs text-ink-2" role="status">{budgetNotice}</p>
          )}

          {(attachments.length > 0 || attachError) && (
            <div className="px-2 pb-1">
              {attachments.length > 0 && (
                <ul className="flex flex-wrap gap-1.5">
                  {attachments.map((a) => (
                    <li
                      key={a.name}
                      className="flex items-center gap-1.5 rounded-lg border border-line bg-bris/50 py-1 pl-2 pr-1 text-xs text-ink"
                    >
                      {a.bild
                        ? <img src={a.bild} alt="" className="h-6 w-auto shrink-0 rounded border border-line" />
                        : <Paperclip size={12} className="shrink-0 text-accent" aria-hidden="true" />}
                      <span className="max-w-[12rem] truncate font-medium" title={a.name}>{a.name}</span>
                      <span className="text-ink-2">
                        {a.bild ? 'exempelbild' : `${humanChars(a.chars)}${a.truncated ? ' · kapad' : ''}`}
                      </span>
                      {a.etikett && (
                        <span
                          className="rounded border border-line bg-white px-1 text-[11px] text-ink"
                          title="Känslighetsetikett från Microsoft Purview. Visas som information – den ändrar inte klassningen i dag."
                        >
                          {etikettText(a.etikett)}
                        </span>
                      )}
                      <button
                        type="button"
                        onClick={() => removeAttachment(a.name)}
                        aria-label={`Ta bort ${a.name}`}
                        className="flex h-5 w-5 items-center justify-center rounded text-ink-2 transition-colors hover:bg-bris hover:text-accent"
                      >
                        <X size={13} aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {attachError && (
                <p className="mt-1.5 text-xs text-accent" role="alert">{attachError}</p>
              )}
              {klistradNotis && attachments.some((a) => a.name.startsWith('Inklistrad ')) && (
                <p className="mt-1.5 text-xs text-ink-2" role="status">{klistradNotis}</p>
              )}
              {/* Påminnelsen vid varje bild (beslut 2026-10-21). Klassningen läser text, inte
                  bilder — ett ansikte eller en skärmbild ur ett ärende syns inte för den. */}
              {attachments.some((a) => a.bild) && (
                <p className="mt-1.5 text-xs text-ink">
                  <b>Exempelbilden visas för AI:n så att den ser hur appen ska se ut.</b>{' '}
                  {mode === 'chatta'
                    ? 'Chatten kan inte titta på bilder — byt till Bygg, eller beskriv i ord.'
                    : 'Det fungerar i Öppen miljö. Bilden får inte visa personuppgifter — namn, ansikten, personnummer eller ärenden om enskilda.'}
                </p>
              )}
            </div>
          )}

          <div className="mt-1 flex items-center justify-between">
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept={ACCEPT}
              onChange={(e) => onFilesPicked(e.target.files)}
              className="hidden"
              aria-hidden="true"
              tabIndex={-1}
            />
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={attaching || chefLast}
                aria-label="Bifoga fil (PDF, Word, Excel, CSV, text eller en exempelbild)"
                title="Bifoga underlag (PDF, Word .docx, Excel .xlsx, CSV eller text) — eller en bild (PNG, JPG) som visar hur appen ska se ut"
                className="flex h-9 w-9 items-center justify-center rounded-full border border-line text-ink-2 transition-colors hover:bg-bris disabled:opacity-50"
              >
                {attaching ? <Loader2 size={18} className="animate-spin" aria-hidden="true" /> : <Plus size={18} aria-hidden="true" />}
              </button>
              {/* Prompt-hjälp: låt AI:n skriva om utkastet till en tydligare beskrivning.
                  Göms i nya flödet: där är skrivfältet avskalat till en handling — skriv
                  eller tala in, bekräfta chefssamtalet, bygg. */}
              {!nyttFlode && (
              <button
                type="button"
                onClick={doImprove}
                disabled={improving || !value.trim()}
                title="Låt AI:n förbättra din beskrivning så bygget blir bättre"
                className="flex items-center gap-1.5 rounded-full border border-line px-3 py-1.5 text-sm font-medium text-accent transition-colors hover:bg-bris disabled:opacity-40"
              >
                {improving ? <Loader2 size={15} className="animate-spin" aria-hidden="true" /> : <Sparkles size={15} aria-hidden="true" />}
                <span className="hidden sm:inline">{improving ? 'Förbättrar…' : 'Förbättra'}</span>
              </button>
              )}
            </div>
            <div className="flex items-center gap-2">
              {/* Teckenräknare: visar hur mycket som ryms innan lanens tak (attachments.ts).
                  Förvarnar om en för lång prompt i stället för att låta servern avvisa den. */}
              {budget.used > 0 && (
                <span
                  data-tour="counter"
                  aria-live="polite"
                  title={`${humanChars(budget.used)} av ${humanChars(budget.limit)} använda`}
                  className={`hidden tabular-nums text-xs sm:inline ${
                    budget.ratio >= 1
                      ? 'font-semibold text-accent'
                      : budget.ratio > 0.85
                        ? 'text-accent'
                        : 'text-ink-2'
                  }`}
                >
                  {humanChars(budget.remaining)} kvar
                </span>
              )}
              {/* Lägesväljare: samma ruta, tre utfall. Chatt och bildskaparen låg tidigare
                  som egna sidor i menyn — men det är samma rörelse för användaren, så
                  valet hör hemma här intill skicka-knappen. Avstängda lägen filtreras
                  bort (tillgangligaLagen); Bygg finns alltid kvar.
                  Göms i nya flödet: rutan bygger appar, och chatten har ett eget val i
                  menyn. Läget låses till 'bygg' i en effekt nedan. */}
              {!nyttFlode && (
              <div ref={modeRef} className="relative">
                <button
                  type="button"
                  onClick={() => setModeOpen((o) => !o)}
                  aria-haspopup="menu"
                  aria-expanded={modeOpen}
                  title={
                    mode === 'bygg' ? 'Skickar texten till bygget'
                      : mode === 'chatta' ? 'Skickar texten till chatten'
                        : 'Skickar texten till bildskaparen'
                  }
                  className="flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-sm font-medium text-accent transition-colors hover:bg-bris"
                >
                  <valtLage.icon size={14} aria-hidden="true" />
                  {valtLage.kort} <ChevronDown size={15} aria-hidden="true" />
                </button>
                {modeOpen && (
                  <div
                    role="menu"
                    // Smalare på mobil: menyn är högerankrad mot en knapp nära kanten och
                    // klipptes mot vänsterkanten vid 375 px.
                    className="absolute bottom-full right-0 z-20 mb-2 w-56 overflow-hidden rounded-xl border border-line bg-white py-1 shadow-lg sm:w-64"
                  >
                    {tillgangligaLagen.map(({ id, icon: Icon, label, hint }) => (
                      <button
                        key={id}
                        type="button"
                        role="menuitemradio"
                        aria-checked={mode === id}
                        onClick={() => { setMode(id); setModeOpen(false); textareaRef.current?.focus(); }}
                        className={`flex w-full items-start gap-2.5 px-3 py-2 text-left transition-colors hover:bg-bris ${mode === id ? 'bg-bris/60' : ''}`}
                      >
                        <Icon size={16} className="mt-0.5 shrink-0 text-accent" aria-hidden="true" />
                        <span>
                          <span className="block text-sm font-medium text-ink">{label}</span>
                          <span className="block text-xs text-ink-2">{hint}</span>
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
              )}
              {/* Dikteringen. Knappen fanns men gjorde ingenting — den satt där som en
                  ikon och lovade något sidan inte kunde. Nu spelar den in i webbläsaren
                  och ljudet blir text på organisationens egen server (POST /diktera, lokal
                  whisper). Inget ljud sparas. */}
              <button
                type="button"
                onClick={spelarIn ? stoppaDiktering : startaDiktering}
                disabled={tolkar || chefLast}
                aria-pressed={spelarIn}
                aria-label={spelarIn ? 'Stoppa inspelningen och skriv ut texten' : 'Diktera: spela in och få texten skriven'}
                title={spelarIn ? 'Stoppa inspelningen' : 'Diktera — tala in din beskrivning'}
                className={`flex h-9 w-9 items-center justify-center rounded-full transition-colors disabled:opacity-50 ${
                  spelarIn
                    ? 'bg-accent text-on-accent'
                    : 'text-ink-2 hover:bg-bris'
                }`}
              >
                {tolkar
                  ? <Loader2 size={18} className="animate-spin" aria-hidden="true" />
                  : spelarIn
                    ? <Square size={16} aria-hidden="true" />
                    : <Mic size={18} aria-hidden="true" />}
              </button>
              {/* Uppmaningen. En ensam pil i en liten cirkel såg ut som en dekoration
                  bredvid mikrofonen; nu står handlingen skriven på knappen och den är
                  sidans tyngsta element efter skrivytan. Ikonen ensam på mobil. */}
              <button
                type="button"
                data-tour="build"
                onClick={submit}
                aria-label={mode === 'bild' ? 'Skapa bild' : mode === 'chatta' ? 'Skicka fråga' : 'Bygg appen'}
                /* Släckt knapp behåller FORMEN och färgen, bara nedtonad. Den grå
                   disabled-varianten gjorde sidans enda uppmaning till ett dött element
                   precis när blicken letade efter var man gör något — och tom ruta är
                   det första man möter. */
                className="flex h-11 items-center justify-center gap-2 rounded-full bg-gradient-to-br from-accent to-accent-dk px-3 text-sm font-semibold text-on-accent shadow-md transition-all hover:shadow-lg sm:px-5 disabled:cursor-not-allowed disabled:opacity-45 disabled:shadow-none"
                disabled={
                  mode === 'chatta'
                    ? !value.trim()
                    : mode === 'bild'
                      // Blockerad prompt (persondata) stoppas redan här — servern säger
                      // ändå nej, och en knapp som gör ett dyrt anrop för att få ett nej
                      // är sämre än en knapp som är släckt.
                      ? !value.trim() || bildLaddar || !!klass?.blockerad
                      // Nya flödet kräver dessutom en beskrivning (en bilaga räcker inte;
                      // bygget ska utgå från egna ord). Chefsbekräftelsen krävs av alla.
                      : (nyttFlode ? !value.trim() : !value.trim() && attachments.length === 0)
                        || !!budgetError || !!klass?.blockerad || !chefTid
                }
              >
                {bildLaddar
                  ? <Loader2 size={18} className="animate-spin" aria-hidden="true" />
                  : <ArrowUp size={18} aria-hidden="true" />}
                <span className="hidden sm:inline">
                  {mode === 'bild' ? 'Skapa bild' : mode === 'chatta' ? 'Fråga' : 'Bygg appen'}
                </span>
              </button>
            </div>
          </div>
        </div>

        {/* Klassningen, medan man skriver. Den har alltid styrt vart texten går; nu
            syns den medan man fortfarande kan ändra sig. Servern räknar — se api.ts. */}
        {klass && (klass.klass || klass.blockerad) && (
          <div
            data-tour="klass"
            aria-live="polite"
            className={`mt-2 flex items-start gap-2 rounded-xl border px-3 py-2 text-xs leading-relaxed ${
              klass.blockerad
                ? 'border-accent/40 bg-bris/60 text-accent'
                : klass.tvingad
                  ? 'border-sommar-dot/40 bg-sommar-bg text-ink'
                  : 'border-line bg-white text-ink-2'
            }`}
          >
            <span className="mt-0.5 shrink-0">
              {klass.blockerad
                ? <Ban size={14} aria-hidden="true" />
                : klass.lokal
                  ? <Server size={14} aria-hidden="true" />
                  : mode === 'bild'
                    ? <Coins size={14} aria-hidden="true" />
                    : <Cloud size={14} aria-hidden="true" />}
            </span>
            <span>
              {klass.blockerad ? (
                <>
                  <b>
                    {mode === 'bild'
                      ? 'Den här bilden går inte att skapa.'
                      : mode === 'chatta'
                        ? 'Det här går inte att fråga om.'
                        : 'Det här går inte att bygga.'}
                  </b>{' '}
                  {klass.orsak}
                </>
              ) : (
                <>
                  Klassas som <b className="text-ink">{KLASSNAMN[klass.klass!] ?? klass.klass}</b>
                  {' — '}
                  {/* Bild har ingen lokal väg: bildmodellen ligger alltid i molnet och varje
                      bild kostar pengar. Det ska stå INNAN man trycker, inte efteråt. */}
                  {mode === 'bild'
                    ? 'bilden skapas av en molnmodell och kostar per bild. Beskriv inga personuppgifter.'
                    : klass.lokal
                      ? 'svaret tas fram lokalt på organisationens egen server. Inget lämnar huset.'
                      : 'svaret tas fram av en molnmodell, som är snabbare och skalar bättre.'}
                  {klass.tvingad && (
                    <>
                      {' '}
                      <b>Du valde Öppen miljö, men klassningen drog ned det</b> — därför blir det
                      lokalt ändå.
                    </>
                  )}
                  {klass.orsak && <span className="mt-0.5 block opacity-80">{klass.orsak}</span>}
                </>
              )}
            </span>
          </div>
        )}


        {/* Testdata (2026-11-06): blir beskrivningen gul eller känslig enbart på grund av
            ORD — inga personnummer, mejladresser, namn eller tabeller — kan man bygga med
            påhittade uppgifter i stället och stanna i öppna läget. Servern räknar ut om knappen
            faktiskt hjälper (testdata_hjalper); den lovar aldrig något som inte händer. */}
        {mode === 'bygg' && klass && !klass.blockerad && klass.testdata_hjalper && klass.testdata_mening && (
          <div className="mt-2 rounded-xl border border-sommar-dot/40 bg-sommar-bg px-3 py-2.5 text-xs leading-relaxed text-ink">
            <b>Vill du bygga i Öppen miljö?</b> Bygg med påhittade testdata i stället för riktiga
            uppgifter. AI:n hittar då på namn och exempeldata, och appen byggs med den snabbare
            molnmodellen. Ta bort riktiga personuppgifter ur texten och underlaget först.
            <button
              type="button"
              onClick={() => {
                const mening = klass?.testdata_mening;
                if (mening) setValue((v) => `${v.trimEnd()}\n\n${mening}`);
              }}
              className="mt-2 block rounded-lg bg-accent px-3 py-1.5 font-medium text-on-accent hover:bg-accent-dk"
            >
              Bygg med testdata
            </button>
          </div>
        )}
        {mode === 'bygg' && klass && !klass.blockerad && klass.testdata && klass.klass === 'öppen' && (
          <p className="mt-2 rounded-xl border border-line bg-white px-3 py-2 text-xs leading-relaxed text-ink-2">
            <b className="text-ink">Testdata.</b> AI:n bygger med påhittade uppgifter. Mata inte in riktiga
            personuppgifter i appen förrän den är granskad för det — hör av dig till FormA(I)-teamet.
          </p>
        )}

        {/* Kvittot på steg 1, efter att kortet försvunnit. Nedtonat och under skrivfältet:
            det är inget man behöver läsa igen, men det ska gå att se VAD man intygade och
            att ta tillbaka det. Utan "Ångra" blir ett felklick ett intygande man inte kan
            backa — och intygandet följer med bygget till loggen hos app-sandbox.
            role="status" gör att skärmläsaren hör att steget klarades, trots att kortet
            den nyss läste upp är borta ur sidan. */}
        {/* Behållaren finns hela tiden, innehållet tillkommer. En live-region som skapas
            i samma ögonblick som sin text annonseras inte pålitligt — skärmläsaren hann
            aldrig se regionen tomt först och uppfattar därför ingen förändring. */}
        {chefKravs && (
          <div role="status" aria-live="polite">
            {/* Löpande text, inte en flex-rad: i mobil blev kryssmarkeringen annars
                ensam kvar på första raden med texten under. Nu hänger den ihop med
                "Bekräftat" och raden bryts där språket bryter. */}
            {chefTid && (
              <p className="mt-2 px-1 text-xs leading-relaxed text-ink-2">
                <Check
                  size={14}
                  aria-hidden="true"
                  className="mr-1 inline-block translate-y-[-1px] align-middle text-sommar-dot"
                />
                Bekräftat {new Date(chefTid).toLocaleDateString('sv-SE')} — du och din chef är
                överens om att appen är rimlig att lägga tid på.{' '}
                <button
                  type="button"
                  onClick={() => {
                    setChefTid(null);
                    setChefPaminn(false);
                  }}
                  className="rounded underline underline-offset-2 hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                >
                  Ångra
                </button>
              </p>
            )}
          </div>
        )}

        {/* Flödes-erbjudandet. Kommer FÖRE bygget med flit: att låta någon skriva en
            genomtänkt kravspec och sedan säga nej är fel ordning — slutsatsen blir
            "verktyget är svagt" i stället för "uppgiften hörde hemma i n8n".
            Rapporterat i drift 2026-09-10. Rutan blockerar ingenting; Bygg fungerar
            precis som förut bredvid den.
            Samma ruta finns i byggchatten (Workspace) sedan 2026-09-18 — frågan om
            schema och e-post kommer ofta först när appen redan står där. */}
        {/* Bara i byggläget: chatt och bild beskriver inga flöden. Läser prompt OCH
            bilagor, men bygger på enbart prompten — precis som Bygg-knappen. */}
        <FlodesErbjudande
          text={mode === 'bygg' ? [value, ...attachments.map((a) => a.text)].join(' ') : ''}
          byggText={value}
          isAdmin={isAdmin}
        />

        {/* Förklaring till lägesväljaren. Utan den ser knappen ut som en etikett, inte
            som ett val — folk hittade aldrig chatten. Texten säger vad SAMTLIGA påslagna
            lägen gör och vilket som är valt just nu. */}
        {/* Nedtonad med flit: den här förklaringen ligger direkt under kortet och var
            tre rader lika mörk text som allt annat — den konkurrerade med det den skulle
            stötta. Innehållet är kvar (utan den hittade ingen chatten), vikten är borta. */}
        {/* Förklaringen av lägena göms i nya flödet — där finns ingen lägesväljare att
            förklara. Raden om bifogade filer står kvar: den gäller oavsett flöde, och
            utan den vet man inte vad + tar emot. */}
        <p className="mt-3 px-1 text-[11px] leading-relaxed text-ink-2">
          {/* Chattens väg in i nya flödet. Lägesväljaren är borta och menyposten finns
              bara för admins (paketets "tre val", beslut 2026-11-09) — utan den
              här raden hade chatten varit omöjlig att nå för alla andra. Den ligger
              bland de lugna raderna under rutan, inte som en knapp som konkurrerar med
              Bygg: att ställa en fråga är det mindre vanliga ärendet här. */}
          {nyttFlode && onChat && (
            <>
              Vill du bara fråga något i stället för att bygga?{' '}
              <button
                type="button"
                onClick={() => onChat(value.trim(), openLane, attachments.filter((a) => !a.bild))}
                className="font-medium text-accent underline transition-colors hover:text-accent-dk"
              >
                Öppna chatten
              </button>
              {value.trim() ? ' — texten du skrivit följer med.' : '.'}
              <br />
            </>
          )}
          {!nyttFlode && (
            <>
              Med knappen{' '}
              <span className="inline-flex items-center gap-1 rounded border border-line px-1.5 align-middle font-medium text-accent">
                <valtLage.icon size={11} aria-hidden="true" />
                {valtLage.kort}
              </span>{' '}
              ovanför väljer du vad som händer:{' '}
              {tillgangligaLagen.map((l) => (
                <span key={l.id}>
                  <b className={mode === l.id ? 'text-ink' : undefined}>{l.kort}</b>{' '}
                  {LAGE_FORKLARING[l.id]}{' '}
                </span>
              ))}
              {/* Vilka filer som går (användartest 2026-11-06, punkt 5: "behöver bli tydligare
                  vilken typ av dokument man kan ladda upp"). Stod förut bara i ett verktygstips. */}
              <br />
            </>
          )}
          Med <b>+</b> bifogar du underlag: PDF, Word (.docx), Excel (.xlsx), CSV eller text — och
          bilder (PNG, JPG) som visar hur appen ska se ut.
        </p>

        {/* Rundturen. Låg tidigare som två av tre knappar i hero:n; de tre slogs ihop
            till en (åtgärdslistan punkt 5) och rundturerna hade då blivit oåtkomliga —
            de driver landningssidans EGNA element och kan därför inte startas från
            någon annan vy. Nu en diskret rad intill fältet, och den startar den tur
            som hör till valt läge: Säker → grunderna, Öppen → Skapa. */}
        {/* EN instruktionslänk, inte två. "Ny här?"-knappen i hero:n och den här raden
            sa samma sak på två ställen; beställaren 2026-09-11: "skulle hålla mig till
            en, antingen rundtur eller ny här". Den som blev kvar är den som ligger
            intill det man håller på med — allt annat instruktionsmaterial finns under
            Hjälp i menyn.

            Importvägen flyttade hit underifrån lane-korten. Den hör inte till
            instruktionerna, men den hör till "innan du skriver" — och ovanför
            promptrutan får ingenting ligga längre. */}
        {/* Hjälpraden ligger i en egen tonad remsa. Löst placerad text under kortet
            gjorde att allt nedanför promptrutan flöt ihop till ett enda grått fält —
            "för platt för att kunna se att det är olika områden" (beställaren
            2026-09-11). Varje zon under rutan har nu en egen yta. */}
        <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1.5 rounded-xl bg-bris/60 px-3.5 py-2.5 text-xs text-ink-2">
          <button
            type="button"
            onClick={() => startTour('kom-igang')}
            className="inline-flex items-center gap-1.5 font-semibold text-accent underline-offset-2 hover:underline"
          >
            <PlayCircle size={14} aria-hidden="true" />
            {tourMeta('kom-igang').knapp}
          </button>
          {onImport && (
            <span>
              Har du redan en färdig sida?{' '}
              <button
                type="button"
                onClick={onImport}
                className="font-medium text-accent underline transition-colors hover:text-accent-dk"
              >
                Lägg in den som den är
              </button>{' '}
              — ingen AI skriver om den.
            </span>
          )}
        </div>

        {/* Mallarna satt i en vänsterbar, långt från rutan man faktiskt skriver i — och
            därmed utanför blicken när man stod och funderade på vad man skulle skriva.
            Beställarens UX-genomgång 2026-09-09: flytta ner dem under promptrutan.
            Hopfällbara, så att Trygghet-sektionen fortfarande syns utan att scrolla långt.

            Egen vit yta med ram, samma form som trygghetsblocket nedanför: de två är
            jämbördiga "det här kan du också göra"-zoner och ska läsas som två kort,
            inte som lös text.

            Bara för admins sedan 2026-11-06: mallarna ska inte synas för den
            vanliga användaren. Admins behåller dem för demo och support. */}
        {isAdmin && (
        <section
          data-tour="templates"
          className="mt-8 w-full rounded-2xl border border-line bg-white px-4 py-3.5 shadow-sm"
          aria-label="Mallar"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
              <LayoutGrid size={15} className="text-accent" aria-hidden="true" /> Eller börja från en mall
            </h2>
            <button
              type="button"
              onClick={() => setTplOpen((o) => !o)}
              aria-expanded={tplOpen}
              className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-accent transition-colors hover:bg-bris"
            >
              {tplOpen ? 'Dölj' : `Visa ${cards.length}`}
              <ChevronDown
                size={14}
                className={`transition-transform ${tplOpen ? 'rotate-180' : ''}`}
                aria-hidden="true"
              />
            </button>
          </div>

          {tplOpen && (
            <>
              <p className="mt-1.5 text-xs leading-relaxed text-ink-2">
                En mall fyller bara i en beskrivning åt dig. Du kan ändra den innan du bygger.
              </p>
              {/* Kategori-chipsen är borttagna (åtgärdslistan punkt 5): tio filterknappar
                  tog mer plats än mallarna de filtrerade. Filtrering får komma tillbaka
                  när det finns tillräckligt många mallar att filtrera mellan. */}
              <ul className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {visible.map((t, idx) => {
                  const Icon = iconFor(t.icon);
                  return (
                    <li key={t.id} data-tour={idx === 0 ? 'template-card' : undefined}>
                      <button
                        type="button"
                        onClick={() => pickTemplate(t)}
                        aria-label={`Använd mall: ${t.label}. Beskrivningen fylls i i rutan så du kan ändra den innan du bygger.`}
                        title={t.guidance || undefined}
                        className="group flex h-full w-full items-start gap-2.5 rounded-xl border border-line bg-white p-2.5 text-left transition-colors hover:border-accent/40 hover:bg-bris/40"
                      >
                        <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg transition-colors ${HUE_STYLE[hueFor(t.category)].icon}`}>
                          <Icon size={16} aria-hidden="true" />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center gap-1.5">
                            <span className="truncate text-sm font-medium text-ink">{t.label}</span>
                            {t.hasScaffold && <Layers size={11} className="shrink-0 text-accent" aria-hidden="true" />}
                          </span>
                          {t.description && <span className="mt-0.5 line-clamp-2 block text-xs text-ink-2">{t.description}</span>}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </section>
        )}

        {/* Bildläget: status, fel och resultat — allt under samma ruta man skrev i.
            AI-märkningen kommer från servern (transparency.mark_image_payload) och visas
            alltid intill bilden; den får aldrig tappas bort på vägen till skärmen. */}
        {bildLaddar && (
          <p className="mt-2 flex items-center gap-2 px-1 text-xs text-ink-2" role="status" aria-live="polite">
            <Loader2 size={14} className="animate-spin" aria-hidden="true" />
            Skapar bild… det kan ta en stund.
          </p>
        )}
        {bildFel && (
          <p className="mt-2 px-1 text-xs text-accent" role="alert">{bildFel}</p>
        )}
        {bilder.length > 0 && (
          <div className="mt-2 rounded-2xl border border-accent/30 bg-bris/40 p-3">
            <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-accent">
              <ImageIcon size={14} aria-hidden="true" /> AI-genererad bild
            </div>
            <div className="flex flex-wrap gap-3">
              {bilder.map((src, i) => (
                <figure key={src.slice(0, 64) + i} className="m-0">
                  <img
                    src={src}
                    alt="AI-genererad bild utifrån din beskrivning"
                    className="max-h-80 w-auto rounded-xl border border-line"
                  />
                  <figcaption className="mt-1">
                    <a
                      href={src}
                      download={`forma-bild-${i + 1}.png`}
                      className="text-xs font-medium text-accent underline"
                    >
                      Ladda ner
                    </a>
                  </figcaption>
                </figure>
              ))}
            </div>
            {bildMarkning && <p className="mt-2 text-xs text-ink-2">{bildMarkning}</p>}
          </div>
        )}

        {/* Prompt-hjälp: fel + AI-förbättrat förslag under rutan. */}
        {improveError && (
          <p className="mt-2 px-1 text-xs text-accent" role="alert">{improveError}</p>
        )}
        {suggestion && (
          <div className="mt-2 rounded-2xl border border-accent/30 bg-bris/40 p-3">
            <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-accent">
              <Sparkles size={14} aria-hidden="true" /> AI-förbättrat förslag
            </div>
            <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink">{suggestion}</p>
            <div className="mt-2.5 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => { setValue(suggestion); setSuggestion(null); textareaRef.current?.focus(); }}
                className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent transition-opacity hover:opacity-90"
              >
                Använd förslaget
              </button>
              <button
                type="button"
                onClick={() => setSuggestion(null)}
                className="rounded-lg border border-line px-3 py-1.5 text-sm text-ink-2 transition-colors hover:bg-bris"
              >
                Behåll min text
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Innan du bygger — omfattning, gränser och ansvar (en pilotanvändares förslag del 2, 2026-10-08).
          Före Trygghet: det här är vad DU behöver veta, trygghetskorten är vad VI gör. */}
      <VadGaller behovPa={funktioner?.behovsprocess === true} />

      {/* Trygghet & kontroll — klarspråk, för icke-tekniker */}
      {/* Sju trygghetskort låg utfällda mellan promptfältet och resten av sidan och sköt
          ner allt annat (åtgärdslistan punkt 5). De är kvar — de förklarar det som gör
          FormA(I) körbart i en kommun — men hopfällda bakom en rad. Öppnas av rundturen
          och av den som vill veta. `open` styr <details>, så innehållet finns i DOM:en
          för skärmläsare och för sidsökning. */}
      {/* Samma bredd som mallkortet ovanför (max-w-prompt, inte max-w-5xl): två zoner
          som är jämbördiga ska ha samma kantlinje, annars läses den bredare som en
          bakgrund och den smalare som innehåll. */}
      <details data-tour="safety" open={safetyOpen} onToggle={(e) => setSafetyOpen((e.currentTarget as HTMLDetailsElement).open)} className="mt-4 w-full max-w-prompt" aria-labelledby="trygghet-rubrik">
        <summary className="flex cursor-pointer list-none items-center gap-2 rounded-2xl border border-line bg-white px-4 py-3 text-sm text-ink-2 shadow-sm transition-colors hover:bg-bris/50">
          <ShieldCheck size={16} className="shrink-0 text-accent" aria-hidden="true" />
          <span id="trygghet-rubrik" className="font-medium text-ink">Trygghet &amp; kontroll</span>
          <span className="hidden sm:inline">— så håller vi koll på det som skapas</span>
          <ChevronDown size={15} className={`ml-auto shrink-0 transition-transform ${safetyOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
        </summary>
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {SAFETY.map(({ icon: Icon, hue, title, text }) => (
            <div key={title} className="flex items-start gap-3 rounded-2xl border border-line bg-white p-4 shadow-sm">
              <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${HUE_STYLE[hue].icon}`}>
                <Icon size={19} aria-hidden="true" />
              </span>
              <span className="min-w-0">
                <span className="block font-semibold text-ink">{title}</span>
                <span className="mt-1 block text-sm text-ink-2">{text}</span>
              </span>
            </div>
          ))}
        </div>
      </details>
    </main>
    <GuidedTour
      key={tour ?? 'ingen'}
      steps={tourSteps}
      open={tour !== null}
      onClose={closeTour}
      audioBase={audioBaseFor(tour ?? 'kom-igang')}
    />
    </div>
  );
}
