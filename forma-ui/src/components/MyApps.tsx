import { useEffect, useState } from 'react';
import { AnimatePresence, m, useReducedMotion } from 'framer-motion';
import { Eye, Pencil, PenLine, Trash2, Archive, RotateCcw, Plus, RefreshCw, Share2, X, PlayCircle, Globe, Lock, UserCheck, Building2, KeyRound, ShieldCheck } from 'lucide-react';
import BehorighetDialog from './BehorighetDialog';
import { APPNAMN_MAX, appnamnFel, arNyttNamn, rensaAppnamn } from '../lib/appnamn';
import {
  listApps,
  deleteApp,
  setAppStatus,
  shareApp,
  overlatApp,
  bytAppnamn,
  requestPublish,
  sankAtkomst,
  hamtaKlassning,
  klassEtikett,
  klassFarg,
  arOppenMiljo,
  miljoEtikett,
  publikAppUrl,
  fetchUtkastStatus,
  listAppShares,
  revokeAppShare,
  shareForslag,
  type AppItem,
  type Klassning,
  type ShareForslag,
  type ShareItem,
} from '../lib/api';
import GuidedTour, { type TourStep } from './GuidedTour';
import KopieraLank from './KopieraLank';
import { audioBaseFor, buildTour, tourMeta } from '../lib/tours';
import { useProfil } from '../lib/profil';

interface Props {
  onBuildNew: () => void;
  onEdit: (app: AppItem) => void;       // "Öppna & fortsätt redigera" → laddar appen i Workspace
  editError?: string | null;            // fel vid inläsning av källkod (visas överst)
}

const API_BASE: string = (import.meta as any).env?.VITE_API_BASE ?? '';

// " t.o.m. 13 apr 2027" för en nivå med tidsgräns; tom sträng utan gräns.
function tillText(v?: string | null): string {
  if (!v) return '';
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return '';
  return ` t.o.m. ${d.toLocaleDateString('sv-SE', { day: 'numeric', month: 'short', year: 'numeric' })}`;
}

function fmtDate(v: string | null): string {
  if (!v) return '–';
  const d = new Date(v);
  if (!Number.isNaN(d.getTime())) return d.toLocaleDateString('sv-SE');
  return v;
}

const KLASS_STIL: Record<string, string> = {
  'grön': 'border-gran-line bg-gran-bg text-gran',
  gul: 'border-sommar-line bg-sommar-bg text-ink',
  'röd': 'border-tegel-line bg-tegel-bg text-tegel',
  'grå': 'border-line-2 bg-surface-2 text-ink-2',
};

const PRICK: Record<string, string> = {
  'grön': 'bg-gran',
  gul: 'bg-sommar-dot',
  'röd': 'bg-tegel',
  'grå': 'bg-ink-3',
};

/** Dataklassens trafikljus. Säger vad appen HANTERAR — inte hur den mår i drift. */
function KlassChip({ klass }: { klass?: string | null }) {
  const farg = klassFarg(klass);
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${KLASS_STIL[farg]}`}
      title={
        (klass ? `Dataklass: ${klass}.` : 'Appen har ingen dataklass satt än.') +
        ' Beskriver vad appen hanterar — inte vem som kommer åt den. Åtkomsten står i märket till höger.'
      }
    >
      <span className={`h-2 w-2 shrink-0 rounded-full ${PRICK[farg]}`} aria-hidden="true" />
      {klassEtikett(klass)}
    </span>
  );
}

/** Miljön appen körs i (utvecklarpaketet §7). Egen etikett bredvid dataklassen,
 *  INTE ihopslagen med den: klassen säger vad appen hanterar, miljön var den körs.
 *  Att visa dem som ett enda märke hade dolt att en app kan vara internklassad och
 *  ändå köra i säkra miljön — vilket är det normala.
 *
 *  Diskretare än klasschippen med flit. Dataklassen är det man måste läsa; miljön
 *  är en följd av den och ska inte konkurrera om blicken. */
function MiljoChip({ klass }: { klass?: string | null }) {
  const oppen = arOppenMiljo(klass);
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border border-line bg-bris/60 px-2.5 py-0.5 text-xs font-medium text-ink-2"
      title={
        oppen
          ? 'Öppen miljö: byggd med molnmodellen, och appen får hämta in godkänt innehåll utifrån.'
          : 'Säker miljö: byggd med organisationens egen modell på organisationens server, utan anslutningar utåt.'
      }
    >
      {oppen
        ? <Globe size={12} className="shrink-0" aria-hidden="true" />
        : <Lock size={12} className="shrink-0" aria-hidden="true" />}
      {miljoEtikett(klass)}
    </span>
  );
}

// B5.3: Mina appar. Listar GET /apps; öppna (preview-iframe), arkivera/återuppta, radera.
// På skapa returnerar /apps alla appar (admin-nyckel injiceras av nginx); ägarfiltrering
// tänds när SSO-identiteten finns (auth-bryggan).
export default function MyApps({ onBuildNew, onEdit, editError }: Props) {
  const profil = useProfil();
  const [apps, setApps] = useState<AppItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [preview, setPreview] = useState<AppItem | null>(null);
  // En app som ALDRIG publicerats har bara ett utkast, och /app/<id>/ svarar då "Appen
  // är inte publicerad än". Förhandsvisningen visade den sidan i stället för appen —
  // en nyss importerad app såg trasig ut (en pilotanvändare, 2026-10-15). Utkastet visas bara för
  // ägaren och admins, så det används enbart när det inte finns något publicerat att visa.
  const [baraUtkast, setBaraUtkast] = useState(false);
  useEffect(() => {
    setBaraUtkast(false);
    if (!preview) return;
    let aktuell = true;
    void fetchUtkastStatus(preview.project_id).then((s) => {
      if (aktuell && s && s.har_utkast && !s.har_live) setBaraUtkast(true);
    });
    return () => { aktuell = false; };
  }, [preview]);
  const previewSrc = preview
    ? `${API_BASE}/app/${encodeURIComponent(preview.project_id)}/${baraUtkast ? '_utkast/' : ''}`
    : '';
  // AB.5: dela-dialog. `share` = appen som delas; `shareEmail`/`shareMsg` håller formulärtillstånd.
  const [share, setShare] = useState<AppItem | null>(null);
  // Åtkomstdialogen (2026-10-13): nivå + period, och "sänk direkt".
  const [atkomstApp, setAtkomstApp] = useState<AppItem | null>(null);
  const [onskadNiva, setOnskadNiva] = useState<'organisationen' | 'publik'>('organisationen');
  const [onskadPeriod, setOnskadPeriod] = useState<3 | 6 | 12>(6);
  const [atkomstMsg, setAtkomstMsg] = useState<string | null>(null);
  // Behörighet per post, steg 2 (2026-11-20): vem ser vad INNE i appen.
  const [behorighetApp, setBehorighetApp] = useState<AppItem | null>(null);
  const [shareEmail, setShareEmail] = useState('');
  const [shareMsg, setShareMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [sharing, setSharing] = useState(false);
  // Vem appen är delad med, och vem ägaren tidigare delat appar med (2026-10-16).
  // Utan listan kunde Sara inte se att hennes ombyggda app saknade delningen den
  // gamla hade — hon trodde att kollegan kom in.
  const [delningar, setDelningar] = useState<ShareItem[] | null>(null);
  const [forslag, setForslag] = useState<ShareForslag[]>([]);
  const [tourOpen, setTourOpen] = useState(false); // guidad rundtur: publicera & dela
  // Motiveringar per app: undefined = inte hämtad, null = hämtningen misslyckades.
  // Hämtas först när användaren frågar — en lista med 30 appar ska inte göra 30
  // anrop för text ingen bett om.
  const [varfor, setVarfor] = useState<Record<string, Klassning | null>>({});

  const visaVarfor = (pid: string) => {
    setVarfor((prev) => {
      if (pid in prev) {                      // redan öppen → fäll ihop
        const kopia = { ...prev };
        delete kopia[pid];
        return kopia;
      }
      void hamtaKlassning(pid).then((k) => setVarfor((p) => ({ ...p, [pid]: k })));
      return { ...prev, [pid]: null };
    });
  };
  const reduce = useReducedMotion(); // B6 del 3: dämpa modal-animationen vid reduced-motion

  const load = () => {
    setError(null);
    // Auth-bryggan: ägar-scopad lista (bara mina appar). Identiteten sätts serverside.
    listApps({ mine: true })
      .then((a) => setApps(a))
      .catch((e) => {
        setApps([]);
        setError(e?.message || 'Kunde inte hämta dina appar.');
      });
  };

  useEffect(load, []);

  // B6 a11y: Escape stänger dela-modalen (WCAG 2.1.2, ingen tangentbordsfälla).
  useEffect(() => {
    if (!share) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShare(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [share]);

  const onDelete = async (app: AppItem) => {
    // Säg vem som tappar åtkomsten. Delningarna följer inte med till en ny app — den som
    // raderar för att börja om måste veta att hen får dela den nya igen.
    const berorda = (await listAppShares(app.project_id))
      .filter((s) => s.status === 'approved' || s.status === 'pending')
      .map((s) => s.email);
    const varning = berorda.length
      ? `\n\n${berorda.join(', ')} förlorar åtkomsten. Bygger du en ny app i stället får du dela den på nytt — FormA(I) föreslår då samma personer.`
      : '';
    if (!window.confirm(`Radera "${app.title || app.project_id}"? Detta går inte att ångra.${varning}`)) return;
    setBusy(app.project_id);
    const ok = await deleteApp(app.project_id);
    setBusy(null);
    if (ok) {
      if (preview?.project_id === app.project_id) setPreview(null);
      load();
    } else {
      setError('Kunde inte radera appen.');
    }
  };

  /**
   * Överlåt appen. Ingen admin behöver godkänna — man ger bort sitt eget.
   * Två steg med flit: adressen skrivs in, och SEDAN får man se vad man tappar.
   * Efteråt ligger appen kvar i listan märkt "Delad med dig" — därför säger
   * kvittensen det, annars ser det ut som att appen försvann.
   */
  const onOverlat = async (app: AppItem) => {
    const namn = app.title || app.project_id;
    const mail = window.prompt(
      `Överlåt "${namn}" till vem?\n\nSkriv personens e-postadress i organisationen.`, '');
    if (!mail || !mail.trim()) return;
    const till = mail.trim();
    if (!window.confirm(
      `Överlåt "${namn}" till ${till}?\n\n` +
      `${till} blir ägare och får redigera, dela, publicera och radera appen.\n` +
      'Du behåller åtkomst via en delning, men tappar de rättigheterna.')) return;
    setBusy(app.project_id);
    const r = await overlatApp(app.project_id, till);
    setBusy(null);
    if (r.ok) {
      load();
    } else {
      setError(r.error || 'Kunde inte överlåta appen.');
    }
  };

  /**
   * Byt namn på appen – det namn som syns här i Mina appar. Samma enkla fält som Överlåt.
   * Att be AI:n i Bygg om ett nytt namn ändrar bara appens kod, inte det här namnet.
   * Det nya namnet sätts i listan direkt, och listan hämtas sedan om.
   */
  const onBytNamn = async (app: AppItem) => {
    const nu = app.title || app.project_id;
    let svar: string | null = nu;
    // Fel namn (tomt, för långt): säg varför och låt användaren rätta i samma fält.
    for (;;) {
      svar = window.prompt(`Nytt namn på "${nu}" (högst ${APPNAMN_MAX} tecken):`, svar ?? nu);
      if (!arNyttNamn(svar, nu)) return;          // avbrutet eller oförändrat
      const fel = appnamnFel(svar ?? '');
      if (!fel) break;
      window.alert(fel);
    }
    const titel = rensaAppnamn(svar ?? '');
    setBusy(app.project_id);
    const r = await bytAppnamn(app.project_id, titel);
    setBusy(null);
    if (r.ok) {
      const nytt = r.app?.title || titel;
      setApps((prev) => prev?.map((a) => (a.project_id === app.project_id ? { ...a, title: nytt } : a)) ?? prev);
      if (preview?.project_id === app.project_id) setPreview({ ...preview, title: nytt });
      load();
    } else {
      setError(r.error || 'Kunde inte byta namn på appen.');
    }
  };

  const onToggleArchive = async (app: AppItem) => {
    const action = app.status === 'archived' ? 'resume' : 'archive';
    setBusy(app.project_id);
    const ok = await setAppStatus(app.project_id, action);
    setBusy(null);
    if (ok) load();
    else setError('Kunde inte ändra status.');
  };

  // Åtkomstnivåer (2026-10-13). Att HÖJA (hela organisationen / publik) är en begäran som en
  // admin godkänner, för en period; att SÄNKA gör ägaren direkt.
  const oppnaAtkomst = (app: AppItem) => {
    setAtkomstApp(app);
    setOnskadNiva(app.visibility === 'organisationen' ? 'publik' : 'organisationen');
    setOnskadPeriod(6);
    setAtkomstMsg(null);
  };

  const begarAtkomst = async () => {
    if (!atkomstApp) return;
    setBusy(atkomstApp.project_id);
    const r = await requestPublish(atkomstApp.project_id, onskadNiva, onskadPeriod);
    setBusy(null);
    if (r.ok) { setAtkomstApp(null); load(); }
    else setAtkomstMsg(r.error || 'Kunde inte skicka begäran.');
  };

  const sank = async (niva: 'organisationen' | 'intern') => {
    if (!atkomstApp) return;
    if (!window.confirm(niva === 'intern'
      ? 'Gör appen privat igen? Då kommer bara du, de du delat med och admins in — direkt.'
      : 'Begränsa appen till organisationens anställda? Den kräver då inloggning med stadskonto — direkt.')) return;
    setBusy(atkomstApp.project_id);
    const r = await sankAtkomst(atkomstApp.project_id, niva);
    setBusy(null);
    if (r.ok) { setAtkomstApp(null); load(); }
    else setAtkomstMsg(r.error || 'Kunde inte ändra åtkomsten.');
  };

  const laddaDelningar = (pid: string) => {
    setDelningar(null);
    void listAppShares(pid).then(setDelningar);
    void shareForslag(pid).then(setForslag);
  };

  const openShare = (app: AppItem) => {
    setShare(app);
    setShareEmail('');
    setShareMsg(null);
    setForslag([]);
    laddaDelningar(app.project_id);
  };

  const delaMed = async (email: string) => {
    if (!share || !email) return;
    setSharing(true);
    setShareMsg(null);
    const r = await shareApp(share.project_id, email);
    setSharing(false);
    setShareMsg({ ok: r.ok, text: r.ok ? r.info || 'Delning begärd.' : r.error || 'Kunde inte dela.' });
    if (r.ok) {
      setShareEmail('');
      laddaDelningar(share.project_id);
      load();   // räknaren på kortet
    }
  };

  const onShareSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await delaMed(shareEmail.trim());
  };

  const taBortDelning = async (email: string) => {
    if (!share) return;
    if (!window.confirm(`Ta bort ${email} från "${share.title || share.project_id}"? Personen kommer inte in längre.`)) return;
    setSharing(true);
    const ok = await revokeAppShare(share.project_id, email);
    setSharing(false);
    if (!ok) { setShareMsg({ ok: false, text: 'Kunde inte ta bort delningen.' }); return; }
    laddaDelningar(share.project_id);
    load();
  };

  // Guidad rundtur: vad som händer EFTER bygget — testa, ändra, dela, arkivera.
  // Texten ligger i src/tours.json (samma källa som den inspelade rösten). Rundturen
  // spotlightar den första appens knappar, så den kräver att listan har minst en app.
  const startTour = () => { setPreview(null); setShare(null); setTourOpen(true); };
  const closeTour = () => { setTourOpen(false); setPreview(null); };
  const tourSteps: TourStep[] = buildTour('publicera', [
    { placement: 'center' },
    { target: '[data-tour="apps-list"]' },
    { target: '[data-tour="app-open"]' },
    { target: '[data-tour="preview"]', onEnter: () => { if (apps && apps.length) setPreview(apps[0]); } },
    { target: '[data-tour="app-edit"]' },
    { target: '[data-tour="app-share"]' },
    { target: '[data-tour="app-archive"]' },
    { placement: 'center' },
  ]);

  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-6 pb-16 pt-10">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl bg-gradient-to-br from-band-dk via-band to-band-dk px-6 py-7">
        <div>
          <h1 className="text-2xl font-semibold text-white">Mina appar</h1>
          <p className="mt-1 text-sm text-white/80">
            Appar du har byggt — och appar andra har delat med dig.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {apps !== null && apps.length > 0 && (
            <button
              type="button"
              onClick={startTour}
              className="flex items-center gap-1.5 rounded-lg border border-white/25 px-3 py-1.5 text-sm text-white transition-colors hover:bg-white/10"
            >
              <PlayCircle size={15} aria-hidden="true" /> {tourMeta('publicera').knapp}
            </button>
          )}
          <button
            type="button"
            onClick={load}
            className="flex items-center gap-1.5 rounded-lg border border-white/25 px-3 py-1.5 text-sm text-white transition-colors hover:bg-white/10"
          >
            <RefreshCw size={15} aria-hidden="true" /> Uppdatera
          </button>
          <button
            type="button"
            onClick={onBuildNew}
            className="flex items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-sm font-medium text-accent transition-colors hover:bg-white/90"
          >
            <Plus size={15} aria-hidden="true" /> Bygg ny app
          </button>
        </div>
      </div>

      {error && (
        <div className="mt-6 rounded-lg border border-line bg-bris px-4 py-3 text-sm text-accent">
          {error}
        </div>
      )}

      {editError && (
        <div className="mt-6 rounded-lg border border-line bg-bris px-4 py-3 text-sm text-accent">
          {editError}
        </div>
      )}

      {apps === null ? (
        <p className="mt-10 text-center text-ink-2">Laddar…</p>
      ) : apps.length === 0 ? (
        <div className="mt-10 rounded-2xl border border-dashed border-line bg-white px-6 py-12 text-center">
          <p className="text-ink">Du har inga appar än.</p>
          <button
            type="button"
            onClick={onBuildNew}
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk"
          >
            <Plus size={16} aria-hidden="true" /> Bygg din första app
          </button>
        </div>
      ) : (
        <div className="mt-8 grid gap-8 lg:grid-cols-[1fr_1.1fr]">
          <ul data-tour="apps-list" className="flex flex-col gap-3">
            {apps.map((app, idx) => {
              const archived = app.status === 'archived';
              // Delad med mig: jag får öppna den, inte äga den.
              const delad = !!app.delad_med_mig;
              // Rundturen spotlightar den första appens knappar (data-tour bara på idx 0).
              const t = (name: string) => (idx === 0 ? name : undefined);
              return (
                <li
                  key={app.project_id}
                  className={`rounded-xl border bg-white p-4 transition-colors ${
                    preview?.project_id === app.project_id ? 'border-accent' : 'border-line'
                  }`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate font-medium text-ink">{app.title || app.project_id}</p>
                      {/* Dataklassens trafikljus (beställarbeslut 2026-09-09). Färgen
                          säger VAD appen hanterar; "Varför?" hämtar motiveringen från
                          policy, som äger klassningsreglerna. */}
                      <div className="mt-1.5 flex flex-wrap items-center gap-2">
                        <KlassChip klass={app.dataklass} />
                        <MiljoChip klass={app.dataklass} />
                        <button
                          type="button"
                          onClick={() => visaVarfor(app.project_id)}
                          aria-expanded={varfor[app.project_id] !== undefined}
                          className="text-xs font-medium text-accent underline-offset-2 hover:underline"
                        >
                          Varför?
                        </button>
                      </div>
                      {varfor[app.project_id] !== undefined && (
                        <p className="mt-1.5 max-w-prose text-xs leading-relaxed text-ink-2">
                          {varfor[app.project_id] === null
                            ? 'Kunde inte hämta motiveringen just nu.'
                            : (
                              <>
                                {varfor[app.project_id]!.overstyrd && (
                                  <span className="font-medium text-tegel">⚠ </span>
                                )}
                                {varfor[app.project_id]!.innebord}{' '}
                                <span className="text-ink-3">{varfor[app.project_id]!.motivering}</span>
                              </>
                            )}
                        </p>
                      )}
                      <p className="mt-0.5 text-xs text-ink-2">
                        Skapad {fmtDate(app.created_at)}
                        {app.owner_email ? ` · ${app.owner_email}` : ''}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      {/* F-45: synligheten ska synas utan att man behöver testa länken. */}
                      {app.visibility === 'publik' ? (
                        <span
                          title="Nåbar för vem som helst med länken, utan inloggning"
                          className="flex items-center gap-1 rounded-full border border-sommar-dot/40 bg-sommar-bg px-2 py-0.5 text-[11px] font-medium text-ink"
                        >
                          <Globe size={11} aria-hidden="true" /> Publik{tillText(app.atkomst_till)}
                        </span>
                      ) : app.visibility === 'organisationen' ? (
                        <span
                          title="Alla med stadskonto kan logga in och använda appen"
                          className="flex items-center gap-1 rounded-full border border-line bg-bris/50 px-2 py-0.5 text-[11px] font-medium text-ink"
                        >
                          <Building2 size={11} aria-hidden="true" /> Hela organisationen{tillText(app.atkomst_till)}
                        </span>
                      ) : (
                        <span
                          title="Bara du, de du delat med och admins kan öppna appen"
                          className="flex items-center gap-1 rounded-full border border-line px-2 py-0.5 text-[11px] font-medium text-ink-2"
                        >
                          <Lock size={11} aria-hidden="true" /> Privat
                        </span>
                      )}
                      {app.publish_status === 'pending' && (
                        <span
                          title="Begäran väntar på admin-godkännande"
                          className="rounded-full border border-line bg-bris/50 px-2 py-0.5 text-[11px] font-medium text-accent"
                        >
                          Väntar: {app.publish_level === 'organisationen' ? 'hela organisationen' : 'publik'} · {app.publish_months || 12} mån
                        </span>
                      )}
                      {archived && (
                        <span className="rounded-full bg-bris px-2 py-0.5 text-[11px] font-medium text-accent">
                          Arkiverad
                        </span>
                      )}
                      {!delad && app.delningar && (app.delningar.aktiva > 0 || app.delningar.vantar > 0) && (
                        <button
                          type="button"
                          onClick={() => openShare(app)}
                          title="Visa vem appen är delad med"
                          className="flex items-center gap-1 rounded-full border border-line px-2 py-0.5 text-[11px] font-medium text-ink-2 hover:bg-bris"
                        >
                          <Share2 size={11} aria-hidden="true" />
                          {app.delningar.aktiva > 0 && <>Delad med {app.delningar.aktiva}</>}
                          {app.delningar.aktiva > 0 && app.delningar.vantar > 0 && ' · '}
                          {app.delningar.vantar > 0 && <>{app.delningar.vantar} väntar</>}
                        </button>
                      )}
                      {delad && (
                        <span
                          title={'Delad med dig av ' + (app.owner_email || 'ägaren')}
                          className="flex items-center gap-1 rounded-full border border-line bg-bris/50 px-2 py-0.5 text-[11px] font-medium text-accent"
                        >
                          <Share2 size={11} aria-hidden="true" /> Delad med dig
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      data-tour={t('app-open')}
                      onClick={() => setPreview(app)}
                      className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk"
                    >
                      <Eye size={15} aria-hidden="true" /> Öppna
                    </button>
                    {/* Ägarknapparna. En delad app är någon annans: servern nekar
                        redigering, delning, publicering och radering med 403. */}
                    {!delad && (
                      <>
                      <button
                        type="button"
                        data-tour={t('app-edit')}
                        onClick={() => onEdit(app)}
                        disabled={archived}
                        title={archived ? 'Återuppta appen för att redigera' : 'Öppna i byggaren och fortsätt redigera'}
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris disabled:opacity-40"
                      >
                        <Pencil size={15} aria-hidden="true" /> Redigera
                      </button>
                      <button
                        type="button"
                        onClick={() => onBytNamn(app)}
                        disabled={busy === app.project_id}
                        title="Byt det namn som syns här i Mina appar"
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris disabled:opacity-40"
                      >
                        <PenLine size={15} aria-hidden="true" /> Byt namn
                      </button>
                      <button
                        type="button"
                        data-tour={t('app-archive')}
                        onClick={() => onToggleArchive(app)}
                        disabled={busy === app.project_id}
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris disabled:opacity-40"
                      >
                        {archived ? (
                          <>
                            <RotateCcw size={15} aria-hidden="true" /> Återuppta
                          </>
                        ) : (
                          <>
                            <Archive size={15} aria-hidden="true" /> Arkivera
                          </>
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() => onOverlat(app)}
                        disabled={busy === app.project_id}
                        title="Lämna över appen till någon annan — hen får redigera, dela och radera"
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris disabled:opacity-40"
                      >
                        <UserCheck size={15} aria-hidden="true" /> Överlåt
                      </button>
                      <button
                        type="button"
                        data-tour={t('app-share')}
                        onClick={() => openShare(app)}
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris"
                      >
                        <Share2 size={15} aria-hidden="true" /> Dela
                      </button>
                      {/* Åtkomst: vem kommer in, hur länge — och sänk direkt. */}
                      <button
                        type="button"
                        onClick={() => oppnaAtkomst(app)}
                        disabled={busy === app.project_id || archived}
                        title="Välj vem som kommer in i appen: privat, hela organisationen eller publik"
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris disabled:opacity-40"
                      >
                        <KeyRound size={15} aria-hidden="true" /> Åtkomst
                      </button>
                      {/* Behörighet: vem ser och ändrar vad inne i appen (regler per samling + roller). */}
                      <button
                        type="button"
                        onClick={() => setBehorighetApp(app)}
                        disabled={busy === app.project_id || archived}
                        title="Välj vem som ser och ändrar det appen sparar, och vilka som har roller"
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris disabled:opacity-40"
                      >
                        <ShieldCheck size={15} aria-hidden="true" /> Behörighet
                      </button>
                      <button
                        type="button"
                        onClick={() => onDelete(app)}
                        disabled={busy === app.project_id}
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink-2 transition-colors hover:bg-bris hover:text-accent disabled:opacity-40"
                      >
                        <Trash2 size={15} aria-hidden="true" /> Radera
                      </button>
                      </>
                    )}
                  </div>
                  {/* F-45: den publika adressen ska SYNAS. Chippet "Publik" ovan sa
                      att appen var öppen, men ägaren fick aldrig veta vilken länk hen
                      skulle skicka till användarna — enda vägen var att gissa den. */}
                  {app.visibility === 'publik' && (
                    <KopieraLank
                      url={publikAppUrl(app.project_id)}
                      etikett="Publik adress — fungerar utan inloggning"
                      className="mt-3 border-t border-line pt-3"
                    />
                  )}
                  {app.visibility === 'organisationen' && (
                    <KopieraLank
                      url={publikAppUrl(app.project_id)}
                      etikett="Adress för hela organisationen — kräver inloggning med stadskonto"
                      className="mt-3 border-t border-line pt-3"
                    />
                  )}
                </li>
              );
            })}
          </ul>

          <div data-tour="preview" className="lg:sticky lg:top-24 lg:self-start">
            {preview ? (
              <div className="overflow-hidden rounded-2xl border border-line bg-white">
                <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-2">
                  <span className="truncate text-sm font-medium text-ink">
                    {preview.title || preview.project_id}
                    {baraUtkast && (
                      <span className="ml-2 text-xs font-normal text-ink-2">
                        utkast — inte publicerad än (öppna och tryck Publicera)
                      </span>
                    )}
                  </span>
                  <a
                    href={previewSrc}
                    target="_blank"
                    rel="noreferrer"
                    className="shrink-0 text-sm text-accent no-underline hover:underline"
                  >
                    Öppna i ny flik ↗
                  </a>
                </div>
                <iframe
                  title={`Förhandsvisning ${preview.title || preview.project_id}`}
                  src={previewSrc}
                  className="h-[460px] w-full border-0"
                />
              </div>
            ) : (
              <div className="flex h-[460px] items-center justify-center rounded-2xl border border-dashed border-line bg-white text-sm text-ink-2">
                Välj en app och klicka <span className="mx-1 font-medium text-ink">Öppna</span> för förhandsvisning.
              </div>
            )}
          </div>
        </div>
      )}

      <AnimatePresence>
        {share && (
          <m.div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4"
            onClick={() => setShare(null)}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: reduce ? 0 : 0.15 }}
          >
            <m.div
              role="dialog"
              aria-modal="true"
              aria-labelledby="dela-titel"
              className="w-full max-w-md rounded-2xl border border-line bg-white p-6 shadow-xl"
              onClick={(e) => e.stopPropagation()}
              initial={{ opacity: 0, scale: reduce ? 1 : 0.96, y: reduce ? 0 : 8 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: reduce ? 1 : 0.96, y: reduce ? 0 : 8 }}
              transition={{ duration: reduce ? 0 : 0.18, ease: 'easeOut' }}
            >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="dela-titel" className="text-lg font-semibold text-accent">Dela app</h2>
                <p className="mt-0.5 truncate text-sm text-ink-2">{share.title || share.project_id}</p>
                {/* Klass OCH miljö i delningsdialogen (utvecklarpaketet §7): den som
                    delar vidare ska se vad appen hanterar och var den körs, utan att
                    behöva gå tillbaka till listan. Det är här beslutet tas. */}
                <span className="mt-2 flex flex-wrap items-center gap-1.5">
                  <KlassChip klass={share.dataklass} />
                  <MiljoChip klass={share.dataklass} />
                </span>
              </div>
              <button
                type="button"
                onClick={() => setShare(null)}
                aria-label="Stäng"
                className="shrink-0 rounded-lg p-1 text-ink-2 transition-colors hover:bg-bris hover:text-accent"
              >
                <X size={18} aria-hidden="true" />
              </button>
            </div>

            {/* Vem har åtkomst nu? Visas alltid — även "ingen" är ett besked. */}
            <div className="mt-4">
              <h3 className="text-sm font-medium text-ink">Delad med</h3>
              {delningar === null ? (
                <p className="mt-1 text-xs text-ink-2">Hämtar…</p>
              ) : delningar.length === 0 ? (
                <p className="mt-1 text-xs text-ink-2">Ingen än — bara du och admins kommer in.</p>
              ) : (
                <ul className="mt-1.5 space-y-1">
                  {delningar.map((d) => (
                    <li key={d.id} className="flex items-center justify-between gap-2 rounded-lg border border-line px-2.5 py-1.5 text-sm">
                      <span className="min-w-0 truncate text-ink" title={d.email}>{d.email}</span>
                      <span className="flex shrink-0 items-center gap-2">
                        <span className={`text-xs ${d.status === 'approved' ? 'text-gran' : d.status === 'pending' ? 'text-accent' : 'text-tegel'}`}>
                          {d.status === 'approved' ? 'Har åtkomst' : d.status === 'pending' ? 'Väntar på godkännande' : 'Nekad'}
                        </span>
                        <button
                          type="button"
                          onClick={() => void taBortDelning(d.email)}
                          disabled={sharing}
                          aria-label={`Ta bort ${d.email}`}
                          title="Ta bort"
                          className="rounded p-0.5 text-ink-2 hover:bg-bris hover:text-tegel disabled:opacity-40"
                        >
                          <X size={14} aria-hidden="true" />
                        </button>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Dela = enskilda personer. Hela organisationen och publik väljs under Åtkomst – leta inte här
                (2026-12-01: en användare letade efter "hela Exempelby" i Dela och hittade det inte). */}
            {share.visibility === 'organisationen' || share.visibility === 'publik' ? (
              <p className="mt-4 flex items-start gap-2 rounded-lg border border-line bg-bris/40 px-3 py-2.5 text-xs text-ink-2">
                {share.visibility === 'publik'
                  ? <Globe size={14} className="mt-0.5 shrink-0 text-accent" aria-hidden="true" />
                  : <Building2 size={14} className="mt-0.5 shrink-0 text-accent" aria-hidden="true" />}
                <span>
                  Appen är redan öppen för {share.visibility === 'publik' ? 'alla, utan inloggning' : 'hela organisationen – alla med stadskonto'}
                  {tillText(share.atkomst_till)}. Här delar du med enskilda personer utöver det.
                </span>
              </p>
            ) : share.status !== 'archived' && (
              <div className="mt-4 flex items-center justify-between gap-3 rounded-lg border border-line bg-bris/40 px-3 py-2.5">
                <p className="flex items-start gap-2 text-xs text-ink-2">
                  <Building2 size={14} className="mt-0.5 shrink-0 text-accent" aria-hidden="true" />
                  <span>
                    {share.publish_status === 'pending'
                      ? <>En begäran om att öppna appen för {share.publish_level === 'publik' ? 'alla' : 'hela organisationen'} väntar redan på en administratör.</>
                      : <>Vill du öppna appen för <b className="text-ink">hela organisationen</b>? Det gör du under Åtkomst – en administratör godkänner.</>}
                  </span>
                </p>
                <button
                  type="button"
                  onClick={() => { const a = share; setShare(null); oppnaAtkomst(a); }}
                  className="flex shrink-0 items-center gap-1.5 rounded-lg border border-line bg-white px-2.5 py-1 text-xs font-medium text-accent hover:bg-bris"
                >
                  <KeyRound size={13} aria-hidden="true" /> Åtkomst
                </button>
              </div>
            )}

            {/* Tidigare mottagare — även från appar som raderats. Ett klick skapar en
                vanlig begäran; en admin godkänner fortfarande. */}
            {forslag.length > 0 && (
              <div className="mt-4 rounded-lg border border-line bg-bris/40 px-3 py-2.5">
                <p className="text-xs text-ink-2">Du har tidigare delat appar med:</p>
                <ul className="mt-1.5 space-y-1">
                  {forslag.map((f) => (
                    <li key={f.email} className="flex items-center justify-between gap-2 text-sm">
                      <span className="min-w-0">
                        <span className="block truncate text-ink" title={f.email}>{f.email}</span>
                        {f.app && <span className="block truncate text-xs text-ink-2">senast {f.app}</span>}
                      </span>
                      <button
                        type="button"
                        onClick={() => void delaMed(f.email)}
                        disabled={sharing}
                        className="shrink-0 rounded-lg border border-line bg-white px-2.5 py-1 text-xs font-medium text-accent hover:bg-bris disabled:opacity-40"
                      >
                        Dela även denna
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <form onSubmit={onShareSubmit} className="mt-4">
              <label htmlFor="share-email" className="block text-sm font-medium text-ink">
                E-postadress att dela med
              </label>
              <input
                id="share-email"
                type="email"
                required
                autoFocus
                value={shareEmail}
                onChange={(e) => setShareEmail(e.target.value)}
                placeholder={`namn@${profil.mejldoman}`}
                className="mt-1.5 w-full rounded-lg border border-line px-3 py-2 text-sm text-ink outline-none focus:border-accent"
              />
              <p className="mt-2 text-xs text-ink-2">
                Delningen aktiveras först när en administratör har godkänt den.
              </p>

              {shareMsg && (
                <div className="mt-3 rounded-lg border border-line bg-bris px-3 py-2 text-sm text-accent">
                  {shareMsg.text}
                </div>
              )}

              <div className="mt-5 flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShare(null)}
                  className="rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris"
                >
                  Stäng
                </button>
                <button
                  type="submit"
                  disabled={sharing || !shareEmail.trim()}
                  className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk disabled:bg-none disabled:bg-surface-2 disabled:text-ink-3 disabled:shadow-none"
                >
                  <Share2 size={15} aria-hidden="true" /> {sharing ? 'Delar…' : 'Dela'}
                </button>
              </div>
            </form>
            </m.div>
          </m.div>
        )}
      </AnimatePresence>

      {/* Åtkomstdialogen (2026-10-13). Tre nivåer, och tidsgräns på de två öppna. */}
      <AnimatePresence>
        {atkomstApp && (
          <m.div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4"
            onClick={() => setAtkomstApp(null)}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: reduce ? 0 : 0.15 }}
          >
            <m.div
              role="dialog"
              aria-modal="true"
              aria-labelledby="atkomst-titel"
              className="w-full max-w-lg rounded-2xl border border-line bg-white p-6 shadow-xl"
              onClick={(e) => e.stopPropagation()}
              initial={{ opacity: 0, scale: reduce ? 1 : 0.96, y: reduce ? 0 : 8 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: reduce ? 1 : 0.96, y: reduce ? 0 : 8 }}
              transition={{ duration: reduce ? 0 : 0.18, ease: 'easeOut' }}
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h2 id="atkomst-titel" className="text-lg font-semibold text-accent">Vem kommer in i appen?</h2>
                  <p className="mt-0.5 truncate text-sm text-ink-2">{atkomstApp.title || atkomstApp.project_id}</p>
                </div>
                <button
                  type="button"
                  onClick={() => setAtkomstApp(null)}
                  aria-label="Stäng"
                  className="shrink-0 rounded-lg p-1 text-ink-2 transition-colors hover:bg-bris hover:text-accent"
                >
                  <X size={18} aria-hidden="true" />
                </button>
              </div>

              <p className="mt-4 rounded-lg bg-bris/60 px-3 py-2 text-sm text-ink">
                <b>Just nu: </b>
                {atkomstApp.visibility === 'publik'
                  ? <>Publik — vem som helst med länken, utan inloggning{tillText(atkomstApp.atkomst_till) || ' (ingen tidsgräns)'}.</>
                  : atkomstApp.visibility === 'organisationen'
                    ? <>Hela organisationen — alla med stadskonto{tillText(atkomstApp.atkomst_till)}.</>
                    : <>Privat — du, de du delat med och admins.</>}
                {atkomstApp.publish_status === 'pending' && (
                  <><br />Begäran om {atkomstApp.publish_level === 'organisationen' ? 'hela organisationen' : 'publik'} i {atkomstApp.publish_months || 12} månader väntar på en administratör.</>
                )}
              </p>

              {atkomstApp.visibility !== 'publik' && atkomstApp.publish_status !== 'pending' && (
                <fieldset className="mt-4">
                  <legend className="text-sm font-medium text-ink">Begär bredare åtkomst</legend>
                  {atkomstApp.visibility !== 'organisationen' && (
                    <label className="mt-2 flex items-start gap-2 rounded-lg border border-line p-3 text-sm">
                      <input type="radio" name="niva" checked={onskadNiva === 'organisationen'} onChange={() => setOnskadNiva('organisationen')} className="mt-0.5" />
                      <span><b>Hela organisationen</b> — alla anställda med stadskonto kan logga in och använda appen och dess data.</span>
                    </label>
                  )}
                  {atkomstApp.publik_stoppad && (
                    <p className="mt-2 rounded-lg border border-line bg-bris px-3 py-2 text-sm text-ink">
                      Appen var publik, men dess dataklass ({atkomstApp.dataklass || 'saknas'}) håller den
                      stängd nu. Bara appar med öppna uppgifter får ligga ute utan inloggning.
                    </p>
                  )}
                  {/* Servern nekar begäran för de här klasserna: visa det innan man väljer. */}
                  {['personuppgift', 'känslig', 'kanslig'].includes(atkomstApp.dataklass ?? '') ? (
                    <p className="mt-2 rounded-lg border border-line p-3 text-sm text-ink-2">
                      <b>Publik</b> går inte: appen är klassad {atkomstApp.dataklass}.
                    </p>
                  ) : (
                    <label className="mt-2 flex items-start gap-2 rounded-lg border border-line p-3 text-sm">
                      <input type="radio" name="niva" checked={onskadNiva === 'publik'} onChange={() => setOnskadNiva('publik')} className="mt-0.5" />
                      <span>
                        <b>Publik</b> — vem som helst med länken, utan inloggning, även utanför organisationen. Bara för innehåll som tål att ligga öppet på internet.
                        {atkomstApp.dataklass !== 'öppen' && atkomstApp.dataklass !== 'oppen' && (
                          <> Appen är inte klassad öppen, så en admin måste också intyga att den bara har öppna uppgifter.</>
                        )}
                      </span>
                    </label>
                  )}
                  <label className="mt-3 block text-sm text-ink">
                    Hur länge?{' '}
                    <select
                      value={onskadPeriod}
                      onChange={(e) => setOnskadPeriod(Number(e.target.value) as 3 | 6 | 12)}
                      className="ml-1 rounded-lg border border-line px-2 py-1 text-sm"
                    >
                      <option value={3}>3 månader</option>
                      <option value={6}>6 månader</option>
                      <option value={12}>12 månader</option>
                    </select>
                  </label>
                  <p className="mt-2 text-xs text-ink-2">
                    En administratör godkänner först. När perioden gått ut blir appen privat igen av sig
                    själv. Du får ett mejl två veckor innan, så att du hinner begära en ny period om
                    appen ska fortsätta vara öppen.
                  </p>
                  <button
                    type="button"
                    onClick={begarAtkomst}
                    disabled={busy === atkomstApp.project_id}
                    className="mt-3 flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk disabled:opacity-50"
                  >
                    Skicka till administratör
                  </button>
                </fieldset>
              )}

              {atkomstApp.visibility !== 'intern' && (
                <div className="mt-5 border-t border-line pt-4">
                  <p className="text-sm font-medium text-ink">Begränsa direkt</p>
                  <p className="mt-0.5 text-xs text-ink-2">Gäller på en gång — inget godkännande behövs för att stänga.</p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {atkomstApp.visibility === 'publik' && (
                      <button
                        type="button"
                        onClick={() => sank('organisationen')}
                        disabled={busy === atkomstApp.project_id}
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink hover:bg-bris disabled:opacity-50"
                      >
                        <Building2 size={14} aria-hidden="true" /> Bara hela organisationen
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => sank('intern')}
                      disabled={busy === atkomstApp.project_id}
                      className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink hover:bg-bris disabled:opacity-50"
                    >
                      <Lock size={14} aria-hidden="true" /> Gör privat
                    </button>
                  </div>
                </div>
              )}

              {atkomstMsg && (
                <div className="mt-3 rounded-lg border border-line bg-bris px-3 py-2 text-sm text-accent">{atkomstMsg}</div>
              )}
            </m.div>
          </m.div>
        )}
      </AnimatePresence>

      <BehorighetDialog app={behorighetApp} onClose={() => setBehorighetApp(null)} />

      <GuidedTour steps={tourSteps} open={tourOpen} onClose={closeTour} audioBase={audioBaseFor('publicera')} />
    </main>
  );
}
