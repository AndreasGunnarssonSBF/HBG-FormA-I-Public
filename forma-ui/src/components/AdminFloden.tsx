// Flödesbeställningar — kön av önskade n8n-flöden, för den som bygger dem.
//
// VARFÖR VYN FINNS: knappen "Be oss bygga det i n8n" svarade "beställningen är noterad.
// Någon hör av sig" — och sedan skrevs raden till en fil som ingenting läste. Menyvalet
// "Automation (n8n)" pekade på n8n självt, inte på kön. Ett löfte utan mottagare är
// sämre än ingen knapp alls. Sedan 2026-09-16 mejlas en notis vid varje beställning;
// den här vyn är den andra halvan: en plats att faktiskt hantera dem.
//
// Härifrån går det att bygga flödet direkt (POST /automation/bygg med begaran_id, som
// samtidigt märker beställningen som påbörjad). Flödet landar ALLTID avaktiverat i n8n
// — se policy/app/flodesbygge.py för varför det är en hård regel.
import { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Sparkles, Loader2, ExternalLink, Check, X } from 'lucide-react';
import {
  byggFlode, hamtaFlodesbegaranden, sattFlodesstatus,
  hamtaN8nNyckel, sparaN8nNyckel, taBortN8nNyckel,
  type ByggtFlode, type Flodesbegaran, type N8nNyckelStatus,
} from '../lib/api';
import * as ADR from '../lib/adresser';

const N8N_URL = `${ADR.N8N}/home/workflows`;

type Filter = 'ny' | 'pabörjad' | 'klar' | 'alla';
const FILTER: { key: Filter; label: string }[] = [
  { key: 'ny', label: 'Nya' },
  { key: 'pabörjad', label: 'Påbörjade' },
  { key: 'klar', label: 'Klara' },
  { key: 'alla', label: 'Alla' },
];

const STATUSFARG: Record<string, string> = {
  ny: 'bg-sky-100 text-sky-900',
  'pabörjad': 'bg-sommar-bg text-ink',
  klar: 'bg-emerald-100 text-emerald-900',
  avvisad: 'bg-surface-2 text-ink-2',
};

function datum(v?: string): string {
  if (!v) return '–';
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString('sv-SE');
}

export default function AdminFloden() {
  const [filter, setFilter] = useState<Filter>('ny');
  const [rader, setRader] = useState<Flodesbegaran[] | null>(null);
  const [fel, setFel] = useState('');
  const [bygger, setBygger] = useState<string | null>(null);
  const [byggfel, setByggfel] = useState<Record<string, string>>({});
  const [byggt, setByggt] = useState<Record<string, ByggtFlode>>({});
  // Egen n8n-nyckel: avgör i VEMS n8n ett byggt flöde hamnar.
  const [nyckel, setNyckel] = useState<N8nNyckelStatus>({ finns: false });
  const [nyckelfalt, setNyckelfalt] = useState('');
  const [nyckelfel, setNyckelfel] = useState('');
  const [sparar, setSparar] = useState(false);

  useEffect(() => { void hamtaN8nNyckel().then(setNyckel); }, []);

  const ladda = useCallback(async () => {
    setRader(null);
    setFel('');
    try {
      setRader(await hamtaFlodesbegaranden(filter));
    } catch (e) {
      setFel(e instanceof Error ? e.message : 'Kunde inte hämta kön.');
      setRader([]);
    }
  }, [filter]);

  useEffect(() => { void ladda(); }, [ladda]);

  const bygg = async (b: Flodesbegaran) => {
    setBygger(b.id);
    setByggfel((f) => ({ ...f, [b.id]: '' }));
    const r = await byggFlode(b.prompt, b.id);
    setBygger(null);
    if (r.ok) {
      setByggt((v) => ({ ...v, [b.id]: r }));
      void ladda();                     // statusen är nu 'pabörjad' serverside
    } else {
      setByggfel((f) => ({ ...f, [b.id]: r.fel || 'Kunde inte bygga flödet.' }));
    }
  };

  const status = async (b: Flodesbegaran, ny: string) => {
    if (await sattFlodesstatus(b.id, ny)) void ladda();
  };

  return (
    <div className="mx-auto w-full max-w-5xl px-6 py-8">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink">Flödesbeställningar</h1>
          <p className="mt-1 max-w-2xl text-sm text-ink-2">
            När någon beskrivit något som hör hemma i n8n i stället för i en app hamnar
            beställningen här. Bygger du flödet härifrån landar det <b>avaktiverat</b> i
            n8n — läs igenom noderna och slå på det där.
          </p>
        </div>
        <a
          href={N8N_URL}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-white px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris"
        >
          <ExternalLink size={15} aria-hidden="true" /> Öppna n8n
        </a>
      </div>

      {/* Egen n8n-nyckel. Ligger här och inte under en inställningssida: det är här man
          bygger flöden, och det är först när man sett sitt flöde hamna i någon annans
          n8n som man förstår varför rutan finns. */}
      <section className="mt-5 rounded-2xl border border-line bg-white p-4 shadow-sm">
        <h2 className="text-sm font-semibold text-ink">Din n8n-nyckel</h2>
        {nyckel.finns ? (
          <>
            <p className="mt-1 text-xs leading-relaxed text-ink-2">
              Flöden du bygger hamnar i <b>din egen</b> n8n-vy. Nyckeln slutar på{' '}
              <code className="rounded bg-bris px-1">{nyckel.svans}</code>.
            </p>
            <button
              type="button"
              onClick={async () => { await taBortN8nNyckel(); setNyckel({ finns: false }); }}
              className="mt-2 rounded-lg border border-line px-3 py-1.5 text-sm text-ink-2 transition-colors hover:bg-bris"
            >
              Ta bort nyckeln
            </button>
          </>
        ) : (
          <>
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-ink-2">
              Utan egen nyckel byggs flödet med plattformens — och hamnar då i den vy som
              tillhör nyckelns ägare, inte i din. Skapa en nyckel i n8n under{' '}
              <b>Inställningar → n8n API</b> och klistra in den här. Den lämnar aldrig
              servern igen; vi visar bara de fyra sista tecknen.
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <input
                type="password"
                value={nyckelfalt}
                onChange={(e) => setNyckelfalt(e.target.value)}
                placeholder="Klistra in nyckeln från n8n"
                aria-label="n8n-nyckel"
                className="w-full max-w-md rounded-lg border border-line bg-bris/40 px-3 py-1.5 text-sm outline-none focus:border-accent focus:bg-white sm:w-80"
              />
              <button
                type="button"
                disabled={!nyckelfalt.trim() || sparar}
                onClick={async () => {
                  setSparar(true);
                  setNyckelfel('');
                  const r = await sparaN8nNyckel(nyckelfalt.trim());
                  setSparar(false);
                  if (r.ok) { setNyckelfalt(''); setNyckel(await hamtaN8nNyckel()); }
                  else setNyckelfel(r.fel || 'Kunde inte spara nyckeln.');
                }}
                className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent transition-opacity hover:opacity-90 disabled:opacity-50"
              >
                {sparar ? 'Sparar…' : 'Spara'}
              </button>
            </div>
            {nyckelfel && (
              <p className="mt-1.5 text-xs font-medium text-accent" role="alert">{nyckelfel}</p>
            )}
          </>
        )}
      </section>

      <div className="mt-5 flex flex-wrap items-center gap-2">
        {FILTER.map((f) => (
          <button
            key={f.key}
            type="button"
            onClick={() => setFilter(f.key)}
            className={`rounded-full px-3 py-1.5 text-sm font-medium transition-colors ${
              filter === f.key ? 'bg-accent text-on-accent' : 'text-ink-2 hover:bg-bris'
            }`}
          >
            {f.label}
          </button>
        ))}
        <button
          type="button"
          onClick={() => void ladda()}
          className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink-2 transition-colors hover:bg-bris"
        >
          <RefreshCw size={14} aria-hidden="true" /> Uppdatera
        </button>
      </div>

      {fel && (
        <p className="mt-4 rounded-xl border border-accent/40 bg-bris/60 px-3 py-2 text-sm text-accent" role="alert">
          {fel}
        </p>
      )}

      {rader === null && <p className="mt-6 text-sm text-ink-2">Hämtar…</p>}

      {rader !== null && rader.length === 0 && !fel && (
        <p className="mt-6 rounded-xl border border-line bg-white px-4 py-6 text-center text-sm text-ink-2">
          Inga beställningar {filter === 'alla' ? 'alls' : `med status “${filter}”`}.
        </p>
      )}

      <ul className="mt-4 space-y-3">
        {(rader || []).map((b) => (
          <li key={b.id} className="rounded-2xl border border-line bg-white p-4 shadow-sm">
            <div className="flex flex-wrap items-center gap-2 text-xs text-ink-2">
              <span className={`rounded-full px-2 py-0.5 font-medium ${STATUSFARG[b.status] || 'bg-surface-2 text-ink-2'}`}>
                {b.status}
              </span>
              <span>{b.av || 'okänd beställare'}</span>
              <span aria-hidden="true">·</span>
              <span>{datum(b.skapad)}</span>
              {b.kategorier?.length > 0 && (
                <>
                  <span aria-hidden="true">·</span>
                  <span>{b.kategorier.join(', ')}</span>
                </>
              )}
            </div>

            <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-ink">{b.prompt}</p>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void bygg(b)}
                disabled={bygger === b.id}
                className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent transition-opacity hover:opacity-90 disabled:opacity-50"
              >
                {bygger === b.id
                  ? <Loader2 size={14} className="animate-spin" aria-hidden="true" />
                  : <Sparkles size={14} aria-hidden="true" />}
                {bygger === b.id ? 'Bygger…' : 'Bygg flödet'}
              </button>
              {bygger === b.id && (
                <span className="text-xs text-ink-2">
                  Tar upp till ett par minuter — längre när bygget sker på organisationens egen server.
                </span>
              )}
              {b.status !== 'klar' && (
                <button
                  type="button"
                  onClick={() => void status(b, 'klar')}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink-2 transition-colors hover:bg-bris"
                >
                  <Check size={14} aria-hidden="true" /> Markera klar
                </button>
              )}
              {b.status !== 'avvisad' && (
                <button
                  type="button"
                  onClick={() => void status(b, 'avvisad')}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink-2 transition-colors hover:bg-bris"
                >
                  <X size={14} aria-hidden="true" /> Avvisa
                </button>
              )}
            </div>

            {byggfel[b.id] && (
              <p className="mt-2 text-xs font-medium text-accent" role="alert">{byggfel[b.id]}</p>
            )}

            {byggt[b.id] && (
              <div className="mt-2 rounded-xl border border-accent/30 bg-bris/40 px-3 py-2 text-xs text-ink">
                <b>Flödet är byggt — och avstängt.</b>{' '}
                {byggt[b.id].importerat
                  ? <>Det ligger i n8n som <i>{byggt[b.id].n8n_namn}</i>. Läs igenom noderna
                      och slå på det där.{' '}
                      {byggt[b.id].egen_nyckel === false && (
                        <b>Obs: det hamnade i plattformsnyckelns vy, inte i din — lägg in
                          din egen nyckel ovan så hamnar nästa flöde hos dig.</b>
                      )}</>
                  : <>Det kunde inte importeras automatiskt (nyckel saknas) — men det
                      validerade rent och går att importera för hand.</>}
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
