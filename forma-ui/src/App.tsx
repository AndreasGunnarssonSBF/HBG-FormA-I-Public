import { lazy, Suspense, useEffect, useState } from 'react';
import { AnimatePresence, LazyMotion, m, useReducedMotion } from 'framer-motion';
import Header from './components/Header';
import Landing, { type TemplatePick } from './components/Landing';
import ErrorBoundary from './components/ErrorBoundary';
import {
  fetchIdentity, fetchAppSource, fetchFunktioner, hamtaOnboardingStatus, arOppenMiljo,
  type Chefsbekraftelse, type Identity, type AppItem, type OnboardingStatus,
} from './lib/api';
import { type Attachment } from './lib/attachments';
import { installGlobalErrorReporting, rensaStaleChunkFlagga } from './lib/obs';
import { titel, useProfil } from './lib/profil';
import { arUtloggad, installeraInloggningsvakt, lyssnaPaUtloggning } from './lib/inloggning';

// B6 del 3: animationsfeatures lazy-laddas i egen chunk (se lib/motion.ts) så den
// initiala bundlen förblir liten. strict-läge → komponenter måste använda `m.*` (ej motion.*).
const loadFeatures = () => import('./lib/motion').then((mod) => mod.default);

// B6 code-split: de tunga vyerna laddas först när de behövs. Workspace drar in
// CodeMirror (~750 kB) — den hamnar i en egen chunk så landing/Mina appar laddar lätt.
const Workspace = lazy(() => import('./components/Workspace'));
const MyApps = lazy(() => import('./components/MyApps'));
const AdminShares = lazy(() => import('./components/AdminShares'));
const GettingStarted = lazy(() => import('./components/GettingStarted'));
const EgressAdmin = lazy(() => import('./components/EgressAdmin'));
const AdminFloden = lazy(() => import('./components/AdminFloden'));
const AdminUtbildade = lazy(() => import('./components/AdminUtbildade'));
const Chat = lazy(() => import('./components/Chat'));
const ImportKod = lazy(() => import('./components/ImportKod'));
const Onboarding = lazy(() => import('./components/Onboarding'));

type View = 'home' | 'workspace' | 'myapps' | 'admin' | 'komigang' | 'egress' | 'chatt' | 'import' | 'floden' | 'onboarding' | 'utbildade';

// Tillgänglig laddnings-indikator för Suspense (skärmläsare via role=status).
function ViewLoading() {
  return (
    <div role="status" aria-live="polite" className="flex flex-1 items-center justify-center py-20 text-ink-2">
      Laddar…
    </div>
  );
}

// B0-skelett växte i B2–B6: landing -> workspace (/generate, /build) + Mina appar + admin.
// Identiteten hämtas en gång (B5.1) och styr nav/admin-grind (B5.6).
export default function App() {
  const profil = useProfil();
  const [view, setView] = useState<View>('home');
  const [prompt, setPrompt] = useState<string | null>(null);
  const [template, setTemplate] = useState<TemplatePick | undefined>(undefined);
  const [openLane, setOpenLane] = useState(false); // Skapa öppen lane-val (default: säker)
  const [attachments, setAttachments] = useState<Attachment[]>([]); // bifogade underlag (filuppladdning)
  // "Öppna & fortsätt redigera": en befintlig app:s källkod laddad in i Workspace.
  const [editApp, setEditApp] = useState<{ id: string; title: string; files: { path: string; content: string }[] } | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  // Förifylld ändring när en app öppnas för redigering (t.ex. "Flytta in backend" efter import).
  const [forslag, setForslag] = useState<string | undefined>(undefined);
  const [identity, setIdentity] = useState<Identity>({ user: null, is_admin: false });
  // Funktionsflaggor (admin kan stänga enskilda funktioner). Hämtas EN gång, som
  // identiteten, och skickas ned till bannern och promptrutan. Tom karta = allt på,
  // vilket också är svaret om policy inte går att nå — menyn ska aldrig tömmas av
  // ett tillfälligt nätverksfel. Se policy/app/funktioner.py.
  const [funktioner, setFunktioner] = useState<Record<string, boolean>>({});
  // Chatt är ett läge i samma promptruta, inte en egen sida. Frågan användaren skrev
  // på startsidan bärs in i chattvyn och skickas direkt — man ska inte behöva skriva om.
  const [chatQuestion, setChatQuestion] = useState<string | undefined>(undefined);
  const reduce = useReducedMotion(); // B6 del 3: stäng av vy-fade vid prefers-reduced-motion
  // Nya onboardingen (utvecklarpaketet 2026-11-09). null = gamla flödet eller okänt: då
  // står utbildningsspärren i Traefik för sig och appen beter sig som förut.
  const [onboarding, setOnboarding] = useState<OnboardingStatus | null>(null);
  const nyttFlode = !!onboarding?.nya_onboardingen;
  const last = nyttFlode && !onboarding!.utbildad;
  // Bekräftelsen av chefssamtalet för appen som just startas (nya flödet).
  const [chefsbekraftelse, setChefsbekraftelse] = useState<Chefsbekraftelse | undefined>(undefined);
  // Exempelprompt från Kom igång, som fylls i i skrivfältet.
  const [forifylld, setForifylld] = useState<string | undefined>(undefined);
  useEffect(() => {
    if (view !== 'home') setForifylld(undefined);
  }, [view]);

  // Utgången SSO-inloggning: en flik som stått öppen längre än cookien lever får
  // omdirigeringar i stället för svar. Visas som en banner i stället för "Kunde inte nå servern."
  const [utloggad, setUtloggad] = useState(arUtloggad);
  useEffect(() => {
    installeraInloggningsvakt();
    return lyssnaPaUtloggning(setUtloggad);
  }, []);

  useEffect(() => {
    installGlobalErrorReporting(); // B8: fånga globala fel + obehandlade rejektioner
    rensaStaleChunkFlagga();       // ny kod lever → nästa driftsättning får ladda om igen
    fetchIdentity().then(setIdentity).catch(() => {});
    fetchFunktioner().then(setFunktioner).catch(() => {});
    hamtaOnboardingStatus().then((s) => {
      setOnboarding(s);
      if (s?.nya_onboardingen && !s.utbildad) setView('onboarding');
    });
  }, []);

  // Den som inte är utbildad ser bara utbildningen. Servern stänger allt annat ändå;
  // det här gör att man aldrig hamnar på en vy som bara kan svara "nej".
  useEffect(() => {
    if (last && view !== 'onboarding') setView('onboarding');
  }, [last, view]);

  // Lane-medveten fliktitel: i öppna lanens byggvy heter verktyget "Skapa".
  useEffect(() => {
    document.title =
      view === 'workspace' && openLane ? titel('Skapa', profil) : titel('FormA(I)', profil);
  }, [view, openLane, profil]);

  // B5.4: mall-val bär ev. id + has_scaffold → Workspace förladdar skelettet.
  // lane = Skapa öppen lane-val (default säker; mallar startar alltid säkert).
  const startBuild = (p: string, picked?: TemplatePick, lane?: boolean, atts?: Attachment[], chef?: Chefsbekraftelse) => {
    setChefsbekraftelse(chef);
    setEditApp(null);
    setPrompt(p);
    // En "exakt" mall byggs direkt från skelettet — men bara om man inte skrivit om
    // startprompten eller bifogat något. Annars är det en vanlig mall: AI:n anpassar.
    const norm = (s?: string) => (s || '').replace(/\s+/g, ' ').trim();
    const exakt = !!picked?.exakt && norm(p) === norm(picked.startprompt) && !(atts && atts.length);
    setTemplate(picked ? { ...picked, exakt } : picked);
    // En exakt mall startar i öppna lanen bara om mallen själv är klassad öppen (demomallarna).
    // En exakt mall med personuppgifter (t.ex. Planner-förberedaren) byggs i säker lane.
    // Okänd klass → säker. Servern klassar ändå själv vid bygget (resolve_open_lane) och
    // tar ned lanen om innehållet säger något annat.
    const oppenMall = exakt && arOppenMiljo(picked?.dataklass);
    setOpenLane(oppenMall || !!lane);
    setAttachments(atts ?? []); // mallar/GettingStarted skickar inga → nollställ
    setView('workspace');
  };

  // Öppna en befintlig app för fortsatt redigering: hämta källkoden, ladda in den i
  // Workspace och behåll appens lane. Fel (t.ex. källkod ej kvar) visas i Mina appar.
  const openForEdit = async (app: AppItem, forslagText?: string) => {
    setEditError(null);
    setForslag(forslagText);
    try {
      const src = await fetchAppSource(app.project_id);
      if (!src.files.length) {
        setEditError(`Hittade ingen redigerbar källkod för "${app.title || app.project_id}".`);
        return;
      }
      setPrompt(null);
      setTemplate(undefined);
      setOpenLane(src.open_lane);
      setAttachments([]);
      setEditApp({ id: app.project_id, title: app.title || src.title || app.project_id, files: src.files });
      setView('workspace');
    } catch {
      setEditError('Kunde inte läsa appens källkod. Försök igen.');
    }
  };

  return (
    <LazyMotion features={loadFeatures} strict>
    {/* Arbetsytan är en fast ruta i fönstret: chatten, koden och förhandsvisningen
        scrollar var för sig. Utan detta växte sidan med den strömmande koden, headern
        rullade bort och användaren hamnade långt ner i dokumentet mitt i bygget
        (UX-anmärkningarna "Koden pushar ner fönstret" + "Vill vara kvar på toppen").
        Övriga vyer scrollar som vanligt — en startsida ska kunna vara längre än skärmen. */}
    <div
      className={
        'flex flex-col bg-paper text-ink ' +
        (view === 'workspace' ? 'h-dvh overflow-hidden' : 'min-h-full')
      }
    >
      <a
        href="#huvudinnehall"
        className="sr-only rounded-lg bg-accent px-4 py-2 text-on-accent focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50"
      >
        Hoppa till innehåll
      </a>
      <Header
        identity={identity}
        active={view}
        onHome={() => {
          setPrompt(null);
          setView('home');
        }}
        onChat={() => {
          setChatQuestion(undefined); // tom chatt när man går in via menyn
          setView('chatt');
        }}
        onMyApps={() => setView('myapps')}
        onGuide={() => setView('komigang')}
        onAdmin={() => setView('admin')}
        onEgress={() => setView('egress')}
        onFloden={() => setView('floden')}
        onUtbildade={() => setView('utbildade')}
        onOnboarding={nyttFlode ? () => setView('onboarding') : undefined}
        last={last}
        openLane={openLane}
        funktioner={funktioner}
      />
      {utloggad && (
        <div role="alert" className="flex flex-wrap items-center justify-center gap-3 border-b border-line bg-bris px-4 py-2 text-sm text-ink">
          <span>Din inloggning har gått ut. Logga in igen för att fortsätta.</span>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="rounded-lg bg-accent px-3 py-1 text-sm font-medium text-on-accent hover:bg-accent-dk"
          >
            Logga in igen
          </button>
        </div>
      )}
      <div id="huvudinnehall" tabIndex={-1} className="flex min-h-0 flex-1 flex-col outline-none">
        <ErrorBoundary>
        <Suspense fallback={<ViewLoading />}>
          <AnimatePresence mode="wait" initial={false}>
            <m.div
              key={view}
              className="flex min-h-0 flex-1 flex-col"
              initial={{ opacity: 0, y: reduce ? 0 : 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: reduce ? 0 : -8 }}
              transition={{ duration: reduce ? 0 : 0.18, ease: 'easeOut' }}
            >
              {view === 'onboarding' && onboarding ? (
                <Onboarding
                  status={onboarding}
                  onUtbildad={() => {
                    setOnboarding({ ...onboarding, utbildad: true, test_godkant: false });
                    setView('home');
                  }}
                  onTillBygg={() => setView('home')}
                />
              ) : view === 'workspace' && (prompt !== null || editApp) ? (
                <Workspace
                  chefsbekraftelse={chefsbekraftelse}
                  initialPrompt={prompt ?? ''}
                  templateId={template?.id}
                  hasScaffold={template?.hasScaffold ?? false}
                  exaktMall={template?.exakt ?? false}
                  isAdmin={identity.is_admin}
                  openLane={openLane}
                  attachments={attachments}
                  editApp={editApp ?? undefined}
                  forslag={forslag}
                  onBack={() => {
                    setPrompt(null);
                    setTemplate(undefined);
                    setEditApp(null);
                    setView('home');
                  }}
                />
              ) : view === 'myapps' ? (
                <MyApps onBuildNew={() => setView('home')} onEdit={openForEdit} editError={editError} />
              ) : view === 'komigang' ? (
                <GettingStarted
                  onStart={() => setView('home')}
                  onPickPrompt={(p) => {
                    // Till skrivfältet, inte rakt in i ett bygge: chefsbekräftelsen ska göras.
                    setForifylld(p);
                    setView('home');
                  }}
                  onImport={() => setView('import')}
                />
              ) : view === 'chatt' ? (
                <Chat
                  initialQuestion={chatQuestion}
                  attachments={attachments}
                  openLane={openLane}
                  onOpenLaneChange={setOpenLane}
                  onBack={() => {
                    setChatQuestion(undefined);
                    setAttachments([]);
                    setView('home');
                  }}
                />
              ) : view === 'import' ? (
                <ImportKod
                  onKlar={() => setView('myapps')}
                  onBack={() => setView('home')}
                  onFlyttaIn={(id, titel, text) => openForEdit({ project_id: id, title: titel } as AppItem, text)}
                />
              ) : view === 'egress' && identity.is_admin ? (
                <EgressAdmin />
              ) : view === 'utbildade' && identity.is_admin ? (
                <AdminUtbildade />
              ) : view === 'floden' && identity.is_admin ? (
                <AdminFloden />
              ) : view === 'admin' && identity.is_admin ? (
                <AdminShares />
              ) : (
                <Landing
                  onSubmit={startBuild}
                  onGuide={() => setView('komigang')}
                  onImport={() => setView('import')}
                  onChat={(fraga, lane, atts) => {
                    setOpenLane(lane);
                    setChatQuestion(fraga);
                    setAttachments(atts); // bilagorna följer med in i chatten
                    setView('chatt');
                  }}
                  funktioner={funktioner}
                  isAdmin={identity.is_admin}
                  nyttFlode={nyttFlode}
                  startText={forifylld}
                />
              )}
            </m.div>
          </AnimatePresence>
        </Suspense>
        </ErrorBoundary>
      </div>
    </div>
    </LazyMotion>
  );
}
