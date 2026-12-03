import { useEffect, useMemo, useState } from 'react';
import { Globe, Plus, Trash2, RotateCcw, RefreshCw, ShieldCheck, PlayCircle } from 'lucide-react';
import { fetchEgress, updateEgress, type EgressConfig } from '../lib/api';
import GuidedTour, { type TourStep } from './GuidedTour';
import ExternAdmin from './ExternAdmin';
import { audioBaseFor, buildTour, tourMeta } from '../lib/tours';

// DS-Admin: redigera egress-allowlisten för Skapa (öppen lane). Domäner som apparna får
// bädda in (frame-src). script-src + connect-src förblir alltid 'self' (ingen kod/exfil).
// Backend gatar på DS-Admin; nås via admin-menyn. Ändringar slår igenom direkt (CSP/grind
// byggs per request).
export default function EgressAdmin() {
  const [cfg, setCfg] = useState<EgressConfig | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [tourOpen, setTourOpen] = useState(false); // guidad rundtur för administratörer

  const load = () => {
    setCfg(null);
    setError(null);
    fetchEgress().then(setCfg).catch((e) => setError(e?.message || 'Kunde inte hämta domänlistan.'));
  };
  useEffect(load, []);

  const addedSet = useMemo(() => new Set(cfg?.added ?? []), [cfg]);

  const apply = async (action: 'add' | 'remove', domain: string) => {
    setBusy(true);
    setError(null);
    const res = await updateEgress(action, domain);
    setBusy(false);
    if (res.ok && res.config) {
      setCfg(res.config);
      if (action === 'add') setInput('');
    } else {
      setError(res.error || 'Kunde inte uppdatera.');
    }
  };

  const onAdd = (e: React.FormEvent) => {
    e.preventDefault();
    const d = input.trim();
    if (d) apply('add', d);
  };

  // Guidad rundtur för DS-Admin: internetreglerna på den här sidan, plus var klassning
  // och gallring sköts (de är automatiska — därför centrerade bubblor utan target).
  // Texten ligger i src/tours.json, samma källa som den inspelade rösten.
  const tourSteps: TourStep[] = buildTour('ds-admin', [
    { placement: 'center' },
    { target: '[data-tour="egress-add"]' },
    { target: '[data-tour="egress-list"]' },
    { target: '[data-tour="egress-removed"]' },
    { placement: 'center' },
    { placement: 'center' },
    { placement: 'center' },
  ]);

  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-6 pb-16 pt-10">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold text-accent">
            <Globe size={22} aria-hidden="true" /> Tillåtna domäner (Skapa öppen lane)
          </h1>
          <p className="mt-1 max-w-2xl text-sm text-ink-2">
            Domäner som öppna appar får <strong>bädda in</strong> (Spotify, YouTube, kartor m.m.).
            Att köra extern kod eller skicka data ut är fortsatt blockerat i alla appar. Ändringar
            gäller direkt. <span className="text-accent">Stäm av tillägg med dataskydd/jurist.</span>
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setTourOpen(true)}
          className="flex shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris"
        >
          <PlayCircle size={15} aria-hidden="true" /> {tourMeta('ds-admin').knapp}
        </button>
        <button
          type="button"
          onClick={load}
          className="flex shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris"
        >
          <RefreshCw size={15} aria-hidden="true" /> Uppdatera
        </button>
        </div>
      </div>

      {/* Lägg till domän */}
      <form data-tour="egress-add" onSubmit={onAdd} className="mt-6 flex flex-wrap items-center gap-2">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="lägg till domän, t.ex. example.com"
          aria-label="Ny domän"
          className="min-w-[16rem] flex-1 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none focus:border-accent"
        />
        <button
          type="submit"
          disabled={busy || !input.trim()}
          className="flex items-center gap-1.5 rounded-lg bg-gradient-to-br from-accent to-accent-dk px-4 py-2 text-sm font-medium text-on-accent transition-all hover:shadow-md disabled:bg-none disabled:bg-surface-2 disabled:text-ink-3 disabled:shadow-none"
        >
          <Plus size={15} aria-hidden="true" /> Lägg till
        </button>
      </form>

      {error && (
        <div className="mt-4 rounded-lg border border-line bg-bris px-4 py-3 text-sm text-accent">
          {error}
        </div>
      )}

      {cfg === null && !error ? (
        <p className="mt-10 text-center text-ink-2">Laddar…</p>
      ) : cfg ? (
        <>
          <div className="mt-6 flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-ink-2">
            <ShieldCheck size={16} className="text-accent" aria-hidden="true" />
            Tillåtna nu ({cfg.effective.length})
          </div>
          <ul data-tour="egress-list" className="mt-3 flex flex-wrap gap-2">
            {cfg.effective.map((d) => (
              <li
                key={d}
                className="flex items-center gap-1.5 rounded-full border border-line bg-white py-1 pl-3 pr-1 text-sm text-ink"
              >
                <span>{d}</span>
                {addedSet.has(d) && (
                  <span className="rounded-full bg-bris px-1.5 text-[10px] font-medium text-accent">
                    tillagd
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => apply('remove', d)}
                  disabled={busy}
                  aria-label={`Ta bort ${d}`}
                  title={`Ta bort ${d}`}
                  className="flex h-6 w-6 items-center justify-center rounded-full text-ink-2 transition-colors hover:bg-bris hover:text-accent disabled:opacity-40"
                >
                  <Trash2 size={14} aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>

          {cfg.removed.length > 0 && (
            <>
              <div className="mt-8 text-sm font-semibold uppercase tracking-wide text-ink-2">
                Bortplockade standarddomäner ({cfg.removed.length})
              </div>
              <ul data-tour="egress-removed" className="mt-3 flex flex-wrap gap-2">
                {cfg.removed.map((d) => (
                  <li
                    key={d}
                    className="flex items-center gap-1.5 rounded-full border border-dashed border-line bg-bris/40 py-1 pl-3 pr-1 text-sm text-ink-2 line-through"
                  >
                    <span>{d}</span>
                    <button
                      type="button"
                      onClick={() => apply('add', d)}
                      disabled={busy}
                      aria-label={`Återställ ${d}`}
                      title={`Återställ ${d}`}
                      className="flex h-6 w-6 items-center justify-center rounded-full text-ink-2 transition-colors hover:bg-white hover:text-accent disabled:opacity-40"
                    >
                      <RotateCcw size={14} aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}

          <p className="mt-8 text-xs text-ink-2">
            Fonter/CSS-CDN tillåts också ({cfg.font_cdn.length + cfg.style_cdn.length} st, t.ex.{' '}
            {cfg.style_cdn.slice(0, 2).join(', ')}). De redigeras i koden ({'egress.py'}).
          </p>
        </>
      ) : null}

      <ExternAdmin />

      <GuidedTour steps={tourSteps} open={tourOpen} onClose={() => setTourOpen(false)} audioBase={audioBaseFor('ds-admin')} />
    </main>
  );
}
