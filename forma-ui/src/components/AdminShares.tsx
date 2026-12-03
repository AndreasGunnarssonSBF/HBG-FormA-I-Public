import { useEffect, useState } from 'react';
import { Check, X, RefreshCw, ShieldCheck, Globe } from 'lucide-react';
import {
  listShares, decideShare, fetchPublishRequests, decidePublish, publikAppUrl,
  fetchKodAttGranska, godkannKod,
  type ShareItem, type PublishRequest, type KodAttGranska,
} from '../lib/api';
import KopieraLank from './KopieraLank';

const API_BASE: string = (import.meta as any).env?.VITE_API_BASE ?? '';

function fmtDate(v: string | null): string {
  if (!v) return '–';
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString('sv-SE');
}

type Filter = 'pending' | 'approved' | 'denied' | 'all';
// Samma regel som servern (sharing.py): klasserna som aldrig kan bli publika, och de
// där en admin kan intyga att innehållet är öppet.
const aldrigPublik = (p: PublishRequest) => ['personuppgift', 'känslig', 'kanslig'].includes(p.dataklass ?? '');
const klassMaBekraftas = (p: PublishRequest) => !aldrigPublik(p) && !['öppen', 'oppen'].includes(p.dataklass ?? '');

const FILTERS: { key: Filter; label: string }[] = [
  { key: 'pending', label: 'Väntar' },
  { key: 'approved', label: 'Godkända' },
  { key: 'denied', label: 'Nekade' },
  { key: 'all', label: 'Alla' },
];

// B5.5 admin: godkänn/neka delningsbegäranden (GET /shares, POST /shares/{id}/approve|deny).
// Admin-only: nås via nav-länk som bara visas när is_admin (identitet från Cloudflare Access).
export default function AdminShares() {
  const [filter, setFilter] = useState<Filter>('pending');
  const [shares, setShares] = useState<ShareItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  // F-45: publiceringsbegäranden — egen lista, eget beslut.
  const [publish, setPublish] = useState<PublishRequest[] | null>(null);
  const [publishBusy, setPublishBusy] = useState<string | null>(null);
  // Kvitto efter ett godkännande: adressen är det enda admin har att ge tillbaka.
  const [publicerad, setPublicerad] = useState<{ id: string; namn: string } | null>(null);
  // Appar som kodgranskningen stoppat. Motiveringen är per app.
  const [kod, setKod] = useState<KodAttGranska[]>([]);
  const [motivering, setMotivering] = useState<Record<string, string>>({});
  const [kodBusy, setKodBusy] = useState<string | null>(null);

  const load = () => {
    setShares(null);
    setError(null);
    listShares(filter === 'all' ? '' : filter)
      .then(setShares)
      .catch((e) => {
        setShares([]);
        setError(e?.message || 'Kunde inte hämta delningar.');
      });
    fetchPublishRequests('pending').then(setPublish).catch(() => setPublish([]));
    fetchKodAttGranska().then(setKod).catch(() => setKod([]));
  };

  useEffect(load, [filter]);

  const onGodkannKod = async (k: KodAttGranska) => {
    const text = (motivering[k.project_id] || '').trim();
    setKodBusy(k.project_id);
    const r = await godkannKod(k.project_id, text);
    setKodBusy(null);
    if (r.ok) load();
    else setError(r.error || 'Kunde inte spara granskningen.');
  };

  const onDecidePublish = async (p: PublishRequest, approve: boolean) => {
    const namn = p.title || p.project_id;
    const organisationen = p.publish_level === 'organisationen';
    const period = `${p.publish_months || 12} månader`;
    const bekrafta = !organisationen && klassMaBekraftas(p);
    if (approve && !window.confirm(organisationen
      ? `Öppna "${namn}" för hela organisationen i ${period}?\n\n` +
        'Alla med stadskonto kan då logga in och använda appen — även dess data. ' +
        'Granska innehållet först.\n\nNär perioden gått ut blir appen privat igen. Det går att återkalla tidigare.'
      : `Publicera "${namn}" öppet i ${period}?\n\n` +
        'Appen blir då nåbar för vem som helst med länken, utan inloggning — även utanför ' +
        'kommunen. Granska innehållet först.\n\n' +
        (bekrafta
          ? `Appen är klassad ${p.dataklass || 'utan dataklass'}. Du intygar att den bara har öppna uppgifter. ` +
            'Klassen ändras till öppen, och ditt namn skrivs i appens underlag.\n\n'
          : '') +
        'När perioden gått ut blir appen privat igen. Det går att återkalla tidigare.',
    )) return;
    setPublishBusy(p.project_id);
    const r = await decidePublish(p.project_id, approve, approve && bekrafta);
    setPublishBusy(null);
    if (r.ok) {
      // Godkänt → visa adressen. Avslag → inget kvitto (appen är kvar som intern).
      setPublicerad(approve ? { id: p.project_id, namn } : null);
      load();
    } else setError(r.error || 'Kunde inte spara beslutet.');
  };

  const onDecide = async (s: ShareItem, approve: boolean) => {
    setBusy(s.id);
    const ok = await decideShare(s.id, approve);
    setBusy(null);
    if (ok) load();
    else setError('Kunde inte uppdatera delningen.');
  };

  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-6 pb-16 pt-10">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold text-accent">
            <ShieldCheck size={22} aria-hidden="true" /> Delningar &amp; publicering
          </h1>
          <p className="mt-1 text-sm text-ink-2">
            Godkänn eller neka begäranden om att <b>dela</b> en app med namngivna personer,
            eller att <b>publicera</b> den öppet för vem som helst med länken.
          </p>
        </div>
        <button
          type="button"
          onClick={load}
          className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris"
        >
          <RefreshCw size={15} aria-hidden="true" /> Uppdatera
        </button>
      </div>

      {/* Efter ett godkännande försvinner raden ur listan nedan (den hämtar bara
          'pending'). Utan det här kvittot fick admin aldrig se adressen hen just
          skapade — och den som begärde publiceringen fick ingen länk. Rutan ligger
          kvar tills den stängs, så beslutet hinner bli ett meddelande. */}
      {publicerad && (
        <section className="mt-6 rounded-xl border border-gran-line bg-gran-bg p-4" aria-live="polite">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-gran">
            <Check size={16} aria-hidden="true" /> {publicerad.namn} är publicerad öppet
          </h2>
          <p className="mt-1 text-xs text-ink-2">
            Appen är nu nåbar för vem som helst med länken, utan inloggning. Skicka
            adressen till den som begärde publiceringen.
          </p>
          <KopieraLank url={publikAppUrl(publicerad.id)} className="mt-2.5" />
          <button
            type="button"
            onClick={() => setPublicerad(null)}
            className="mt-2.5 text-xs text-ink-2 underline transition-colors hover:text-accent"
          >
            Stäng
          </button>
        </section>
      )}

      {/* F-45: publiceringsbegäranden. Medvetet ÖVERST och i egen ram — en delning
          öppnar appen för en namngiven person, en publicering för hela internet.
          De två besluten ska inte se likadana ut. */}
      {publish !== null && publish.length === 0 && (
        <section className="mt-6 rounded-xl border border-line bg-white p-4">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Globe size={16} aria-hidden="true" /> Väntar på publicering (0)
          </h2>
          <p className="mt-1 text-xs text-ink-2">
            Ingen app väntar på att publiceras öppet just nu. Begär en ägare publicering
            under <b>Mina appar</b> dyker den upp här.
          </p>
        </section>
      )}

      {publish && publish.length > 0 && (
        <section className="mt-6 rounded-xl border border-sommar-dot/40 bg-sommar-bg p-4" aria-labelledby="publ-rubrik">
          <h2 id="publ-rubrik" className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Globe size={16} aria-hidden="true" />
            Väntar på publicering ({publish.length})
          </h2>
          <p className="mt-1 text-xs text-ink/80">
            Godkänner du blir appen nåbar för <b>vem som helst med länken, utan inloggning</b>.
            Kontrollera innehållet först — och att inget i appen hämtar interna uppgifter.
          </p>
          <ul className="mt-3 space-y-2">
            {publish.map((p) => (
              <li key={p.project_id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-sommar-dot/40 bg-white px-3 py-2">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-ink">{p.title || p.project_id}</p>
                  <p className="text-xs text-ink-2">
                    <b className="text-ink">{p.publish_level === 'organisationen' ? 'Hela organisationen' : 'Publik'}</b>
                    {' '}i {p.publish_months || 12} månader · dataklass {p.dataklass || 'saknas'} · begärd av {p.publish_requested_by || p.owner_email || '–'} · {fmtDate(p.publish_requested_at || null)}
                  </p>
                  {p.publish_level !== 'organisationen' && aldrigPublik(p) && (
                    <p className="mt-1 text-xs font-medium text-accent">Kan inte bli publik med den här klassen. Avslå begäran.</p>
                  )}
                  {p.publish_level !== 'organisationen' && klassMaBekraftas(p) && (
                    <p className="mt-1 text-xs font-medium text-ink">Godkänner du intygar du att appen bara har öppna uppgifter. Klassen blir då öppen.</p>
                  )}
                </div>
                {/* flex-wrap, inte shrink-0: på mobil sköt knappraden annars ut
                    "Publicera öppet" utanför skärmkanten. */}
                <div className="flex flex-wrap items-center gap-2">
                  <a
                    href={`${API_BASE}/app/${encodeURIComponent(p.project_id)}/`}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-lg border border-line bg-white px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris"
                  >
                    Granska appen ↗
                  </a>
                  <button
                    type="button"
                    onClick={() => onDecidePublish(p, false)}
                    disabled={publishBusy === p.project_id}
                    className="flex items-center gap-1.5 rounded-lg border border-line bg-white px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris disabled:opacity-40"
                  >
                    <X size={15} aria-hidden="true" /> Avslå
                  </button>
                  <button
                    type="button"
                    onClick={() => onDecidePublish(p, true)}
                    disabled={publishBusy === p.project_id || (p.publish_level !== 'organisationen' && aldrigPublik(p))}
                    className="flex items-center gap-1.5 rounded-lg bg-farled px-3 py-1.5 text-sm font-medium text-white transition-colors hover:brightness-90 disabled:opacity-40"
                  >
                    <Check size={15} aria-hidden="true" /> {p.publish_level === 'organisationen' ? 'Öppna för hela organisationen' : 'Publicera öppet'}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Kodgranskningen har stoppat de här apparna. Ägaren kan inte släppa dem själv,
          och ett släpp gäller bara de fynd som står här. */}
      {kod.length > 0 && (
        <section className="mt-6 rounded-xl border border-sommar-dot/40 bg-sommar-bg p-4" aria-labelledby="kod-rubrik">
          <h2 id="kod-rubrik" className="flex items-center gap-2 text-sm font-semibold text-ink">
            <ShieldCheck size={16} aria-hidden="true" /> Kod att granska ({kod.length})
          </h2>
          <p className="mt-1 text-xs text-ink/80">
            Kodgranskningen hittade allvarliga fynd och stoppade publiceringen. Släpp bara appen om
            du förstår fynden. Ditt namn och din motivering sparas. Vet du inte: be ägaren ta bort koden.
          </p>
          <ul className="mt-3 space-y-2">
            {kod.map((k) => {
              const text = motivering[k.project_id] || '';
              return (
                <li key={k.project_id} className="rounded-lg border border-sommar-dot/40 bg-white px-3 py-2">
                  <p className="text-sm font-medium text-ink">{k.title || k.project_id}</p>
                  <p className="text-xs text-ink-2">Ägare {k.owner_email || '–'} · stoppad för {k.begard?.av || '–'}</p>
                  <ul className="mt-2 space-y-1.5">
                    {k.findings.map((f, i) => (
                      <li key={i} className="text-xs text-ink">
                        <b>{f.file}:{f.line}</b> — {f.detail}
                        <code className="mt-0.5 block overflow-x-auto rounded bg-bris px-2 py-1 text-[11px]">{f.excerpt}</code>
                      </li>
                    ))}
                  </ul>
                  <label className="mt-2 block text-xs font-medium text-ink">
                    Varför är fynden godtagbara?
                    <textarea
                      value={text}
                      onChange={(e) => setMotivering({ ...motivering, [k.project_id]: e.target.value })}
                      rows={2}
                      className="mt-1 w-full rounded-lg border border-line px-2 py-1 text-sm font-normal"
                    />
                  </label>
                  <button
                    type="button"
                    onClick={() => onGodkannKod(k)}
                    disabled={kodBusy === k.project_id || text.trim().length < 10}
                    className="mt-2 flex items-center gap-1.5 rounded-lg bg-farled px-3 py-1.5 text-sm font-medium text-white transition-colors hover:brightness-90 disabled:opacity-40"
                  >
                    <Check size={15} aria-hidden="true" /> Släpp för publicering
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <div className="mt-6 flex flex-wrap gap-2">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            onClick={() => setFilter(f.key)}
            className={`rounded-lg px-3 py-1.5 text-sm transition-colors ${
              filter === f.key
                ? 'bg-accent font-medium text-on-accent'
                : 'border border-line text-ink hover:bg-bris'
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {error && (
        <div className="mt-6 rounded-lg border border-line bg-bris px-4 py-3 text-sm text-accent">
          {error}
        </div>
      )}

      {shares === null ? (
        <p className="mt-10 text-center text-ink-2">Laddar…</p>
      ) : shares.length === 0 ? (
        <div className="mt-10 rounded-2xl border border-dashed border-line bg-white px-6 py-12 text-center text-ink-2">
          Inga delningar {filter === 'pending' ? 'väntar på godkännande' : 'i denna vy'}.
        </div>
      ) : (
        <ul className="mt-6 flex flex-col gap-3">
          {shares.map((s) => {
            const pending = s.status === 'pending';
            return (
              <li key={s.id} className="rounded-xl border border-line bg-white p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm text-ink">
                      Dela{' '}
                      <a
                        href={`${API_BASE}/app/${encodeURIComponent(s.project_id)}/`}
                        target="_blank"
                        rel="noreferrer"
                        className="font-medium text-accent no-underline hover:underline"
                      >
                        {s.app_title || s.project_id}
                      </a>{' '}
                      med <span className="font-medium text-ink">{s.email}</span>
                      {/* Återdelning: en admin har redan godkänt samma person för samma
                          ägare. Inget automatiskt ja — den nya appen kan innehålla annan
                          data — men beslutet ska gå fort. */}
                      {pending && s.tidigare_godkand && (
                        <span
                          title="En admin har tidigare godkänt att den här personen får se en av ägarens appar. Granska ändå vad den här appen innehåller."
                          className="ml-2 inline-flex items-center rounded-full border border-gran-line bg-gran-bg px-2 py-0.5 text-[11px] font-medium text-gran"
                        >
                          Tidigare godkänd för samma ägare
                        </span>
                      )}
                    </p>
                    <p className="mt-0.5 text-xs text-ink-2">
                      Begärd av {s.requested_by || '–'} · {fmtDate(s.requested_at)}
                      {!pending && (
                        <>
                          {' '}
                          · {s.status === 'approved' ? 'Godkänd' : 'Nekad'} av {s.decided_by || '–'}
                          {s.decided_at ? ` (${fmtDate(s.decided_at)})` : ''}
                        </>
                      )}
                    </p>
                  </div>
                  {pending ? (
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => onDecide(s, true)}
                        disabled={busy === s.id}
                        className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk disabled:bg-none disabled:bg-surface-2 disabled:text-ink-3 disabled:shadow-none"
                      >
                        <Check size={15} aria-hidden="true" /> Godkänn
                      </button>
                      <button
                        type="button"
                        onClick={() => onDecide(s, false)}
                        disabled={busy === s.id}
                        className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink-2 transition-colors hover:bg-bris hover:text-accent disabled:opacity-40"
                      >
                        <X size={15} aria-hidden="true" /> Neka
                      </button>
                    </div>
                  ) : (
                    <span
                      className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        s.status === 'approved'
                          ? 'bg-bris text-accent'
                          : 'bg-line/40 text-ink-2'
                      }`}
                    >
                      {s.status === 'approved' ? 'Godkänd' : 'Nekad'}
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </main>
  );
}
