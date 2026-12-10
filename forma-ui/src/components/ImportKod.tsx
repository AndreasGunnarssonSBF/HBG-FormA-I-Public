import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, Upload, ClipboardPaste, Hammer, ShieldCheck, Sparkles, AlertTriangle,
  Check, Loader2, GitBranch } from 'lucide-react';
import { startBuild, getBuildStatus, publikAppUrl, publiceraUtkast, hamtaGithub, type BuildFile } from '../lib/api';
import { paketera, packaUppZip, valjUndermapp, BINAR_FIL, type ImportFil } from '../lib/paketera';
import KopieraLank from './KopieraLank';
import { backendNamn } from '../lib/backendNamn';

const API_BASE: string = (import.meta as any).env?.VITE_API_BASE ?? '';

interface Props {
  /** Gå till Mina appar när importen är klar. */
  onKlar: () => void;
  onBack: () => void;
  /** Öppna den importerade appen i arbetsytan, där flytten föreslås steg för steg. */
  onFlyttaIn?: (projectId: string, titel: string, forslag: string) => void;
}

function nyttProjektId(): string {
  try {
    return 'app-' + crypto.randomUUID().slice(0, 8);
  } catch {
    return 'app-' + Math.random().toString(36).slice(2, 10);
  }
}

/** Kataloger som aldrig ska läsas in: de installeras eller byggs på servern. */
const HOPPA_OVER = /(^|\/)(node_modules|dist|build|out|\.git|\.vite)(\/|$)/;

/**
 * Bygget i fyra steg, i den ordning de faktiskt händer på servern.
 *
 * Rapporterat 2026-09-21: *"Man ser inte att något händer efter att man tryckt på
 * byggknappen. Man får bara vänta."* Det stämde — enda återkopplingen var en grå
 * rad med texten "Bygger…" i upp till fem minuter. Ett bygge som ser dött ut blir
 * tryckt på igen, eller övergivet.
 *
 * Servern rapporterade hela tiden sitt steg i `stage`; gränssnittet läste det aldrig.
 */
const STEG = [
  { id: 'skickar', text: 'Skickar in koden' },
  { id: 'kontroll', text: 'Kontrollerar koden' },
  { id: 'bygger', text: 'Installerar och bygger på servern' },
  { id: 'provkor', text: 'Provkör och granskar' },
] as const;

/** Serverns `stage` → vilket av de fyra stegen som pågår. Okänt steg → behåll det vi har. */
function stegAvStage(stage: string | undefined, nuvarande: number): number {
  switch (stage) {
    case 'preflight': return 1;
    case 'ko': return 1;          // står i kö: steg 1 med kötext bredvid
    case 'build-runner': return 2;
    case 'smoke-test': return 3;
    case 'ok': return 3;          // runnern klar; kvar är granskning + registrering
    default: return nuvarande;
  }
}

/** "1 min 12 s" — sekunder ensamt säger inget om man missat när man tryckte. */
function forfluten(sek: number): string {
  if (sek < 60) return sek + ' s';
  return Math.floor(sek / 60) + ' min ' + String(sek % 60).padStart(2, '0') + ' s';
}

/** Läs en fil som text eller base64 beroende på typ — bilder får inte tolkas som UTF-8. */
function lasFil(f: File): Promise<ImportFil> {
  return new Promise((klar, fel) => {
    const r = new FileReader();
    // webkitRelativePath finns när användaren valt en HEL katalog; då behåller vi
    // mappstrukturen, annars pekar sidans egna länkar fel efter bygget.
    const path = ((f as any).webkitRelativePath as string) || f.name;
    r.onerror = () => fel(new Error('Kunde inte läsa ' + path));
    if (BINAR_FIL.test(f.name)) {
      r.onload = () => {
        const s = String(r.result || '');
        klar({ path, content: s.slice(s.indexOf(',') + 1), encoding: 'base64' });
      };
      r.readAsDataURL(f);
    } else {
      r.onload = () => klar({ path, content: String(r.result || '') });
      r.readAsText(f);
    }
  });
}

/**
 * "Har du redan kod?" — klistra in färdig HTML och få en körande app.
 *
 * ⚠️ Importen går genom `POST /apps/{id}/build`, precis som ett vanligt bygge, och
 * INTE förbi det. Beställarens krav, ordagrant: *"Allt som läggs in ifrån sidan måste
 * också synas i det fulla AI-registret."* En importerad app klassas, depscannas,
 * kodgranskas och registreras därför som alla andra. Att skriva filerna rakt till
 * disk hade varit enklare — och fel.
 */
export default function ImportKod({ onKlar, onBack, onFlyttaIn }: Props) {
  const [namn, setNamn] = useState('');
  const [html, setHtml] = useState('');
  const [uppladdade, setUppladdade] = useState<ImportFil[]>([]);
  const [openLane, setOpenLane] = useState(false);
  const [lage, setLage] = useState<'klistra' | 'filer' | 'github'>('klistra');
  const [githubAdress, setGithubAdress] = useState('');
  const [hamtar, setHamtar] = useState(false);
  const [hamtat, setHamtat] = useState<string | null>(null);
  const [bygger, setBygger] = useState(false);
  const [stegIdx, setStegIdx] = useState(0);
  const [ko, setKo] = useState<{ plats: number; total: number; eta: number | null } | null>(null);
  const [sekunder, setSekunder] = useState(0);
  const [fel, setFel] = useState<string | null>(null);
  const [klarId, setKlarId] = useState<string | null>(null);
  const [backends, setBackends] = useState<string[]>([]);
  // Bygget gick igenom men appen kraschade vid laddning och använder en extern backend
  // (2026-11-24, Base44-exporten Migdalor): då är det backenden som saknas, och vägen
  // vidare är densamma som för en byggd app — Flytta in backend.
  const [kraschId, setKraschId] = useState<string | null>(null);
  const filInput = useRef<HTMLInputElement>(null);

  const kallfiler: ImportFil[] = useMemo(() => (
    lage === 'klistra'
      ? (html.trim() ? [{ path: 'index.html', content: html }] : [])
      : uppladdade
  ), [lage, html, uppladdade]);

  const paket = useMemo(
    () => paketera(namn || 'Importerad app', kallfiler),
    [namn, kallfiler],
  );
  const kanBygga = paket.filer.length > 0 && !bygger;

  const valjFiler = async (lista: FileList | null) => {
    if (!lista || !lista.length) return;
    setFel(null);
    // Sålla FÖRE läsningen, inte efter. Väljer någon en projektmapp med node_modules
    // kvar är det tiotusentals filer — läser vi in dem först hänger webbläsaren, och
    // paketeringen kastar dem ändå. Samma lista som paketera.ts sållar på.
    const valda = [...lista].filter((f) => {
      const p = (((f as any).webkitRelativePath as string) || f.name).split('\\').join('/');
      return !HOPPA_OVER.test(p);
    });
    if (!valda.length) {
      setFel('Mappen innehöll bara filer vi hoppar över (node_modules, dist, .git).');
      return;
    }
    try {
      // En zip (GitHubs "Download ZIP") packas upp här i webbläsaren. Förut lästes den
      // som en enda textfil, och importen sa att det saknades en HTML-sida.
      const lasta = await Promise.all(valda.map(async (f) => {
        if (!/\.zip$/i.test(f.name)) return [await lasFil(f)];
        try {
          return await packaUppZip(await f.arrayBuffer());
        } catch {
          // Lämna zip-filen kvar som den är: paketera() känner igen den och säger
          // vad användaren ska göra i stället.
          return [{ path: f.name, content: '' }];
        }
      }));
      setUppladdade(lasta.flat());
    } catch (e: any) {
      setFel(e?.message || 'Kunde inte läsa filerna.');
    }
  };

  // GitHub-repo som källa (2026-11-23): servern hämtar repots zip från GitHub, och den packas
  // upp här precis som en vald ZIP. Bara publika repon; ett privat svarar med en rad om
  // hur man laddar ner det själv.
  const hamtaFranGithub = async () => {
    if (!githubAdress.trim() || hamtar) return;
    setFel(null);
    setHamtat(null);
    setHamtar(true);
    const r = await hamtaGithub(githubAdress.trim());
    if (!r.ok) {
      setHamtar(false);
      setFel(r.error);
      return;
    }
    try {
      const filer = valjUndermapp(await packaUppZip(r.data.zip), r.data.undermapp);
      if (!filer.length) {
        setFel(r.data.undermapp
          ? `Mappen ${r.data.undermapp} finns inte i repot, eller är tom.`
          : 'Repot var tomt.');
        return;
      }
      setUppladdade(filer);
      if (!namn.trim()) setNamn(r.data.repo.split('/')[1] || '');
      const gren = r.data.ref === 'HEAD' ? '' : `, grenen ${r.data.ref}`;
      setHamtat(`Hämtade ${filer.length} filer från ${r.data.repo}${gren}${r.data.undermapp ? `, mappen ${r.data.undermapp}` : ''}.`);
    } catch {
      setFel('Det GitHub skickade gick inte att packa upp.');
    } finally {
      setHamtar(false);
    }
  };

  // Publicera direkt från importen. Sedan utkastläget (2026-10-12) hamnar varje bygge
  // som ett utkast — också en import, som inte har någon arbetsyta att publicera ifrån.
  // Länken som visades efter importen gick därför till en adress som svarade "Appen är
  // inte publicerad än" (en pilotanvändare, 2026-10-15).
  const [publicerar, setPublicerar] = useState(false);
  const [publicerad, setPublicerad] = useState(false);
  const publicera = async () => {
    if (!klarId || publicerar) return;
    setPublicerar(true);
    setFel(null);
    const r = await publiceraUtkast(klarId);
    setPublicerar(false);
    if (!r.ok) {
      setFel(r.error || 'Det gick inte att publicera.');
      return;
    }
    setPublicerad(true);
  };

  // Sekundräknaren. Utan den går det inte att skilja "det arbetar" från "det hänger":
  // stegen kan stå still i minuter medan npm installerar.
  useEffect(() => {
    if (!bygger) return;
    const t = setInterval(() => setSekunder((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [bygger]);

  const bygg = async () => {
    if (!kanBygga) return;
    setBygger(true);
    setFel(null);
    setKraschId(null);
    setStegIdx(0);
    setKo(null);
    setSekunder(0);
    const id = nyttProjektId();
    const titel = namn.trim() || 'Importerad app';

    const r = await startBuild(id, paket.filer as BuildFile[], {
      title: titel,
      // Klassningen behöver veta vad appen ÄR. Inklistrad kod har ingen prompt att
      // gå på, så titeln blir underlaget — och den är användarens egna ord.
      description: titel,
      // Titeln säger inget om datan (LOGG #227: Planner-förberedaren blev öppen fast den
      // tar e-post till handläggare). Servern läser därför källkodens personfält, som bara
      // kan höja klassen. Inget extra steg för den som importerar.
      importerad: true,
      openLane,
    });
    if (!r.ok) {
      setBygger(false);
      setFel(r.error || 'Bygget kunde inte startas.');
      return;
    }

    setStegIdx(1);
    // Samma pollning som det vanliga bygget. Taket är generöst: en importerad sajt
    // kan vara stor, och ett avbrott här ser ut som ett fel fast bygget lever vidare.
    for (let i = 0; i < 150; i++) {
      await new Promise((vanta) => setTimeout(vanta, 2000));
      const s = await getBuildStatus(id);
      // Kön: `queue_position` är null när bygget är igång — frånvaro betyder alltså
      // "bygger nu", inte "ingen kö". Står man i kö ska det SÄGAS, annars ser en
      // väntan på någon annans bygge ut som att ens eget har hängt sig.
      setKo(
        s.queue_position != null
          ? { plats: s.queue_position, total: s.queue_total ?? 0, eta: s.queue_eta_sec ?? null }
          : null,
      );
      setStegIdx((n) => stegAvStage(s.stage, n));
      if (s.status === 'done') {
        setBygger(false);
        setBackends((s.backend_utanfor || []).map((b) => b.backend));
        setKlarId(id);
        return;
      }
      if (s.status === 'error') {
        setBygger(false);
        const ute = (s.backend_utanfor || []).map((b) => b.backend);
        if (s.stage === 'smoke-test' && ute.length > 0) {
          setBackends(ute);
          setKraschId(id);
        }
        setFel([s.error, ...(s.errors || [])].filter(Boolean).join(' ') ||
               'Bygget misslyckades. Se loggen i Mina appar.');
        return;
      }
    }
    setBygger(false);
    setFel('Bygget tog längre tid än väntat. Titta i Mina appar — det kan ha blivit klart ändå.');
  };

  if (klarId) {
    return (
      <main className="mx-auto w-full max-w-3xl flex-1 px-6 pb-16 pt-10">
        <div className="rounded-2xl border border-gran-line bg-gran-bg p-6">
          <h1 className="text-xl font-semibold text-gran">
            {publicerad ? 'Appen är publicerad' : 'Appen är byggd — som utkast'}
          </h1>
          <p className="mt-1.5 text-sm text-ink">
            Koden ligger nu som en vanlig app: klassad, granskad och synlig i AI-registret
            precis som allt annat som byggs här.
          </p>
          {publicerad ? (
            <KopieraLank
              url={publikAppUrl(klarId)}
              etikett="Adress (kräver inloggning tills appen publicerats öppet)"
              className="mt-4"
            />
          ) : (
            <>
              <p className="mt-3 text-sm text-ink">
                Bara du ser appen än. Titta igenom utkastet och tryck <b>Publicera</b> när
                det ser rätt ut — först då fungerar appens adress för andra.
              </p>
              <a
                href={`${API_BASE}/app/${encodeURIComponent(klarId)}/_utkast/`}
                target="_blank"
                rel="noreferrer"
                className="mt-2 inline-block text-sm text-accent hover:underline"
              >
                Förhandsvisa utkastet ↗
              </a>
            </>
          )}
          {backends.length > 0 && !publicerad && (
            <div className="mt-4 rounded-lg border border-sommar-line bg-sommar-bg px-4 py-3 text-sm text-ink">
              <p className="flex items-center gap-1.5 font-medium">
                <AlertTriangle size={15} aria-hidden="true" /> Appen använder {backendNamn(backends)}
              </p>
              <p className="mt-1">
                Det fungerar inte i FormA(I): appen får bara prata med organisationens server, och appens
                data ska ligga här. Flytten görs i steg i arbetsytan: anropen går sedan till FormA(I):s
                egen databas, inloggningen till ditt stadskonto och AI-anropen till plattformens AI.
                Du startar varje steg själv, och varje steg byggs i ett utkast som du tittar på först.
              </p>
              <p className="mt-1 text-ink-2">
                Data som redan ligger i den gamla tjänsten följer inte med. Exportera varje tabell som CSV
                och läs in den under Mina appar → Behörighet → Läs in data från en fil.
              </p>
              {onFlyttaIn && (
                <button
                  type="button"
                  onClick={() => onFlyttaIn(klarId, namn.trim() || 'Importerad app', '')}
                  className="mt-3 flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk"
                >
                  <Sparkles size={15} aria-hidden="true" /> Flytta in backend till FormA(I)
                </button>
              )}
            </div>
          )}
          {fel && (
            <div className="mt-4 rounded-lg border border-tegel-line bg-tegel-bg px-4 py-3 text-sm text-tegel">
              {fel}
            </div>
          )}
          <div className="mt-5 flex flex-wrap gap-2">
            {!publicerad && (
              <button
                type="button"
                onClick={publicera}
                disabled={publicerar}
                className="flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk disabled:opacity-40"
              >
                {publicerar && <Loader2 size={15} className="animate-spin" aria-hidden="true" />}
                Publicera
              </button>
            )}
            <button
              type="button"
              onClick={onKlar}
              className={publicerad
                ? 'rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk'
                : 'rounded-lg border border-line bg-white px-4 py-2 text-sm text-ink transition-colors hover:bg-bris'}
            >
              Till Mina appar
            </button>
            <button
              type="button"
              onClick={() => { setKlarId(null); setBackends([]); setPublicerad(false); setFel(null); setHtml(''); setUppladdade([]); setNamn(''); }}
              className="rounded-lg border border-line bg-white px-4 py-2 text-sm text-ink transition-colors hover:bg-bris"
            >
              Importera en till
            </button>
          </div>
        </div>
      </main>
    );
  }

  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-6 pb-16 pt-10">
      <button
        type="button"
        onClick={onBack}
        className="flex items-center gap-1.5 text-sm text-ink-2 transition-colors hover:text-accent"
      >
        <ArrowLeft size={15} aria-hidden="true" /> Tillbaka
      </button>

      <h1 className="mt-4 text-2xl font-semibold text-ink">Lägg in en sida du redan har</h1>
      <p className="mt-1.5 max-w-2xl text-sm text-ink">
        Har du HTML-kod sedan tidigare — till exempel en övning du byggt eller klistrat in
        i Google Sites — lägger du in den här precis som den är. <b>Ingen AI skriver om
        den.</b> Du får tillbaka en vanlig app i FormA(I), med egen adress och samma
        granskning som allt annat som byggs här.
      </p>

      {/* Två frågor användaren har innan hen vågar börja: "gäller det här mig?" och
          "vad måste jag ha?". Står de inte här ställs de aldrig — man backar bara. */}
      <div className="mt-4 grid max-w-2xl gap-3 sm:grid-cols-2">
        <div className="rounded-lg border border-line bg-white p-3">
          <p className="text-sm font-semibold text-ink">När passar det här?</p>
          <ul className="mt-1.5 space-y-1 text-xs text-ink-2">
            <li>· Du har en sida som redan fungerar och vill flytta hit den</li>
            <li>· Du har fått färdig kod av någon annan</li>
            <li>· Du har byggt något i ett annat verktyg</li>
          </ul>
        </div>
        <div className="rounded-lg border border-line bg-white p-3">
          <p className="text-sm font-semibold text-ink">Vad behöver du?</p>
          <ul className="mt-1.5 space-y-1 text-xs text-ink-2">
            <li>· Bara HTML-koden — klistra in den nedan</li>
            <li>· Har sidan egna bilder, stilar eller skript laddar du upp dem också</li>
            <li>· Är det ett helt kodprojekt (React/Vite) väljer du hela mappen — eller
              zip-filen du laddat ner från GitHub</li>
            <li>· Ligger projektet i ett publikt GitHub-repo räcker adressen</li>
            <li>· Du behöver inte kunna programmera för att göra det här</li>
          </ul>
        </div>
      </div>

      <div className="mt-6 inline-flex rounded-full border border-line bg-white p-1" role="group" aria-label="Välj hur koden lämnas">
        <button
          type="button"
          onClick={() => setLage('klistra')}
          aria-pressed={lage === 'klistra'}
          className={`flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors ${
            lage === 'klistra' ? 'bg-accent text-on-accent' : 'text-ink-2 hover:bg-bris'
          }`}
        >
          <ClipboardPaste size={15} aria-hidden="true" /> Klistra in HTML
        </button>
        <button
          type="button"
          onClick={() => setLage('filer')}
          aria-pressed={lage === 'filer'}
          className={`flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors ${
            lage === 'filer' ? 'bg-accent text-on-accent' : 'text-ink-2 hover:bg-bris'
          }`}
        >
          <Upload size={15} aria-hidden="true" /> Ladda upp filer
        </button>
        <button
          type="button"
          onClick={() => setLage('github')}
          aria-pressed={lage === 'github'}
          className={`flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors ${
            lage === 'github' ? 'bg-accent text-on-accent' : 'text-ink-2 hover:bg-bris'
          }`}
        >
          <GitBranch size={15} aria-hidden="true" /> Från GitHub
        </button>
      </div>

      <label htmlFor="import-namn" className="mt-6 block text-sm font-semibold text-ink">
        Vad ska appen heta?
      </label>
      <input
        id="import-namn"
        value={namn}
        onChange={(e) => setNamn(e.target.value)}
        placeholder="T.ex. Matematikverkstaden"
        className="mt-1.5 w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink"
      />

      {lage === 'klistra' ? (
        <>
          <label htmlFor="import-html" className="mt-5 block text-sm font-semibold text-ink">
            Klistra in HTML-koden
          </label>
          <textarea
            id="import-html"
            value={html}
            onChange={(e) => setHtml(e.target.value)}
            rows={12}
            spellCheck={false}
            placeholder="<!doctype html> …"
            className="mt-1.5 w-full rounded-lg border border-line bg-white px-3 py-2 font-mono text-xs text-ink"
          />
          <p className="mt-1 text-xs text-ink-2">{html.length.toLocaleString('sv-SE')} tecken</p>
        </>
      ) : lage === 'github' ? (
        <div className="mt-5">
          <label htmlFor="import-github" className="block text-sm font-semibold text-ink">
            Adressen till repot på GitHub
          </label>
          <div className="mt-1.5 flex gap-2">
            <input
              id="import-github"
              value={githubAdress}
              onChange={(e) => setGithubAdress(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); hamtaFranGithub(); } }}
              placeholder="https://github.com/organisationens-team/min-app"
              spellCheck={false}
              className="w-full rounded-lg border border-line bg-white px-3 py-2 font-mono text-xs text-ink"
            />
            <button
              type="button"
              onClick={hamtaFranGithub}
              disabled={!githubAdress.trim() || hamtar}
              className="flex shrink-0 items-center gap-1.5 rounded-lg bg-accent px-3.5 py-2 text-sm font-medium text-on-accent disabled:opacity-50"
            >
              {hamtar ? <Loader2 size={15} className="animate-spin" aria-hidden="true" /> : <GitBranch size={15} aria-hidden="true" />}
              {hamtar ? 'Hämtar …' : 'Hämta'}
            </button>
          </div>
          <p className="mt-1 text-xs text-ink-2">
            Lovable, Bolt, Replit, Base44 och v0 kan alla spara projektet i ett GitHub-repo. Pekar du på en
            mapp (<span className="font-mono">…/tree/main/frontend</span>) hämtas bara den. Repot måste vara
            publikt; ett privat repo laddar du ner som ZIP i GitHub och väljer under Ladda upp filer.
          </p>
          {hamtat && <p className="mt-2 text-xs text-ink" role="status">{hamtat}</p>}
          {uppladdade.length > 0 && (
            <ul className="mt-3 max-h-40 overflow-y-auto rounded-lg border border-line bg-surface-2 p-2 text-xs text-ink-2">
              {uppladdade.map((f) => <li key={f.path} className="font-mono">{f.path}</li>)}
            </ul>
          )}
        </div>
      ) : (
        <div className="mt-5">
          <input
            ref={filInput}
            type="file"
            multiple
            onChange={(e) => valjFiler(e.target.files)}
            className="block w-full text-sm text-ink file:mr-3 file:rounded-lg file:border file:border-line file:bg-white file:px-3 file:py-1.5 file:text-sm file:text-ink"
          />
          {/* Hela projektmappen. `webkitdirectory` är inte med i React:s typer, därav
              spridningen — attributet fungerar i alla webbläsare vi stödjer och är det
              enda sättet att få med mappstrukturen (webkitRelativePath). Utan det här
              går ett riktigt kodprojekt inte att lägga in: filväljaren ovan tappar
              vilken fil som låg i vilken mapp. */}
          <label className="mt-3 block text-sm font-medium text-ink">
            …eller välj en hel projektmapp
          </label>
          <input
            type="file"
            multiple
            {...({ webkitdirectory: '', directory: '' } as any)}
            onChange={(e) => valjFiler(e.target.files)}
            className="mt-1 block w-full text-sm text-ink file:mr-3 file:rounded-lg file:border file:border-line file:bg-white file:px-3 file:py-1.5 file:text-sm file:text-ink"
          />
          <p className="mt-1 text-xs text-ink-2">
            Har mappen en <span className="font-mono">package.json</span> och en{' '}
            <span className="font-mono">src/</span>-katalog byggs projektet som det är —
            sökvägar och allt. <span className="font-mono">node_modules</span> hoppas över.
            En <span className="font-mono">.zip</span> väljer du i rutan ovanför — den packas upp åt dig.
          </p>
          {uppladdade.length > 0 && (
            <ul className="mt-3 max-h-40 overflow-y-auto rounded-lg border border-line bg-surface-2 p-2 text-xs text-ink-2">
              {uppladdade.map((f) => <li key={f.path} className="font-mono">{f.path}</li>)}
            </ul>
          )}
        </div>
      )}

      {/* Lane-valet styr om appen får bädda in externa tjänster. Samma grind som vid
          ett vanligt bygge: klassningen kan dra tillbaka valet serverside. */}
      <p className="mt-6 text-sm font-semibold text-ink">Var ska appen köras?</p>
      <div className="mt-1.5 flex flex-wrap gap-2" role="radiogroup" aria-label="Välj läge">
        <button
          type="button"
          role="radio"
          aria-checked={!openLane}
          onClick={() => setOpenLane(false)}
          className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm transition-colors ${
            !openLane ? 'border-accent bg-bris/60 text-accent' : 'border-line bg-white text-ink-2 hover:bg-bris/40'
          }`}
        >
          <ShieldCheck size={15} aria-hidden="true" />
          <span className="font-medium">Forma</span>
          <span className="text-xs">Säker miljö</span>
        </button>
        <button
          type="button"
          role="radio"
          aria-checked={openLane}
          onClick={() => setOpenLane(true)}
          className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm transition-colors ${
            openLane ? 'border-accent bg-bris/60 text-accent' : 'border-line bg-white text-ink-2 hover:bg-bris/40'
          }`}
        >
          <Sparkles size={15} aria-hidden="true" />
          <span className="font-medium">Skapa</span>
          <span className="text-xs">Öppen miljö</span>
        </button>
      </div>
      <p className="mt-1.5 text-xs text-ink-2">
        Skapa krävs om sidan hämtar något utifrån — kartbilder, en video eller en övning
        från en annan tjänst. Bilder och kartplattor från webben fungerar direkt i Skapa.
        Bäddar sidan in en hel tjänst (en ruta från en annan sajt) måste tjänstens domän stå
        på den tillåtna listan; saknas den säger bygget ifrån, och dataskydd kan lägga till
        den. Beskriver appen personuppgifter byggs den i Forma oavsett vad du väljer — och
        där visas inga kartor utifrån.
      </p>

      {paket.varningar.length > 0 && (
        <div className="mt-6 rounded-lg border border-sommar-dot/40 bg-sommar-bg p-3">
          <p className="flex items-center gap-1.5 text-sm font-medium text-ink">
            <AlertTriangle size={15} aria-hidden="true" /> Läs det här först
          </p>
          <ul className="mt-1.5 space-y-1 text-xs text-ink">
            {paket.varningar.map((v) => <li key={v}>· {v}</li>)}
          </ul>
        </div>
      )}

      {paket.filer.length > 0 && (
        <details className="mt-4 rounded-lg border border-line bg-white p-3">
          <summary className="cursor-pointer text-sm text-ink">
            Så här paketeras koden ({paket.filer.length} filer)
          </summary>
          <ul className="mt-2 space-y-0.5 font-mono text-xs text-ink-2">
            {paket.filer.map((f) => <li key={f.path}>{f.path}</li>)}
          </ul>
          <p className="mt-2 text-xs text-ink-2">
            index.html i roten, dina övriga filer i public/, och en package.json med vite —
            det är precis vad byggkedjan behöver för att kunna bygga sidan.
          </p>
        </details>
      )}

      {fel && (
        <div className="mt-4 rounded-lg border border-tegel-line bg-tegel-bg px-4 py-3 text-sm text-tegel">
          {fel}
        </div>
      )}
      {kraschId && fel && backends.length > 0 && (
        <div className="mt-3 rounded-lg border border-sommar-line bg-sommar-bg px-4 py-3 text-sm text-ink">
          <p className="flex items-center gap-1.5 font-medium">
            <AlertTriangle size={15} aria-hidden="true" /> Appen byggdes men startar inte utan {backendNamn(backends)}
          </p>
          <p className="mt-1">
            Den hämtar sin inloggning eller sina data från {backendNamn(backends)}, som inte går att nå
            härifrån. Flytta in backend till FormA(I): databasen, inloggningen och AI-anropen, i steg
            som du startar själv i arbetsytan.
          </p>
          {onFlyttaIn && (
            <button
              type="button"
              onClick={() => onFlyttaIn(kraschId, namn.trim() || 'Importerad app', '')}
              className="mt-3 flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk"
            >
              <Sparkles size={15} aria-hidden="true" /> Flytta in backend till FormA(I)
            </button>
          )}
        </div>
      )}

      <div className="mt-6 flex items-center gap-3">
        <button
          type="button"
          onClick={bygg}
          disabled={!kanBygga}
          className="flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk disabled:opacity-40"
        >
          {bygger
            ? <Loader2 size={16} className="animate-spin" aria-hidden="true" />
            : <Hammer size={16} aria-hidden="true" />}
          {bygger ? 'Bygger…' : 'Bygg appen'}
        </button>
      </div>

      {/* Framstegsvisningen. `aria-live` gör att skärmläsare får varje steg uppläst —
          annars är sidan lika tyst för dem som den var för alla före 2026-09-21. */}
      {bygger && (
        <div
          className="mt-4 rounded-xl border border-line bg-white p-4"
          role="status"
          aria-live="polite"
        >
          <ol className="space-y-2">
            {STEG.map((s, i) => {
              const klar = i < stegIdx;
              const pagar = i === stegIdx;
              return (
                <li key={s.id} className="flex items-center gap-2 text-sm">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center">
                    {klar ? (
                      <Check size={15} className="text-gran" aria-hidden="true" />
                    ) : pagar ? (
                      <Loader2 size={15} className="animate-spin text-accent" aria-hidden="true" />
                    ) : (
                      <span className="h-1.5 w-1.5 rounded-full bg-line" aria-hidden="true" />
                    )}
                  </span>
                  <span className={pagar ? 'font-medium text-ink' : klar ? 'text-ink-2' : 'text-ink-2/60'}>
                    {s.text}
                  </span>
                  {pagar && ko && (
                    <span className="text-xs text-ink-2">
                      — väntar på ledig byggplats: plats {ko.plats}
                      {ko.total ? ' av ' + ko.total : ''}
                      {ko.eta ? ', ungefär ' + Math.ceil(ko.eta / 60) + ' min kvar' : ''}
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
          {/* Tiden som gått + en ärlig förväntan. Ett bygge som tar tre minuter är
              normalt; utan den raden känns det trasigt efter trettio sekunder. */}
          <p className="mt-3 border-t border-line pt-2.5 text-xs text-ink-2">
            {forfluten(sekunder)} har gått. Ett helt projekt tar oftast en till tre
            minuter — beroendena installeras om från grunden. Du kan lämna sidan öppen;
            stäng den inte.
          </p>
        </div>
      )}
    </main>
  );
}
