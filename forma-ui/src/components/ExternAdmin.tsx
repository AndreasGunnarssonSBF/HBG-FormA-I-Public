// Admin: externa källor som öppna appar läser via ./extern (steg 5, 2026-11-20).
// Bara läsning här: en källa läggs till eller ändras i repot (config/externa_kallor.yaml),
// eftersom det är en säkerhetsgräns som ska granskas som kod.
import { useEffect, useState } from 'react';
import { Database } from 'lucide-react';
import { hamtaExternaKallor, type ExternAdmin as Data } from '../lib/api';

export default function ExternAdmin() {
  const [d, setD] = useState<Data | null>(null);
  const [fel, setFel] = useState<string | null>(null);

  useEffect(() => {
    void hamtaExternaKallor().then((r) => (r.ok ? setD(r.data) : setFel(r.error)));
  }, []);

  return (
    <section className="mt-12 border-t border-line pt-8" aria-labelledby="extern-titel">
      <h2 id="extern-titel" className="flex items-center gap-2 text-lg font-semibold text-accent">
        <Database size={18} aria-hidden="true" /> Externa datakällor (./extern)
      </h2>
      <p className="mt-1 text-sm text-ink-2">
        Appar klassade öppen kan läsa de här källorna via sin egen server: bara läsning, bara JSON,
        inga personuppgifter i anropen. En källa läggs till i repot ({'config/externa_kallor.yaml'})
        efter avstämning med juristen, inte här.
      </p>
      {fel && <p role="alert" className="mt-3 text-sm text-accent">{fel}</p>}
      {d && (
        <>
          <p className="mt-3 text-sm text-ink">
            Proxyn är <b>{d.pa ? 'på' : 'avstängd'}</b> för alla öppna appar.
          </p>
          {d.katalogfel.length > 0 && (
            <ul className="mt-2 rounded-lg border border-line bg-bris px-3 py-2 text-sm text-accent">
              {d.katalogfel.map((f) => <li key={f}>Katalogfel: {f}</li>)}
            </ul>
          )}
          <ul className="mt-3 space-y-2">
            {d.kallor.map((k) => {
              const idag = d.statistik.find((s) => s.kalla === k.id && s.dag === new Date().toISOString().slice(0, 10));
              return (
                <li key={k.id} className="rounded-lg border border-line p-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium text-ink">{k.namn} <span className="text-xs text-ink-2">({k.id})</span></span>
                    <span className="text-xs text-ink-2">{k.aktiv ? 'Aktiv' : 'Avstängd'}{k.har_nyckel ? ' · nyckel på servern' : ''}</span>
                  </div>
                  <p className="mt-1 text-xs text-ink-2">{k.beskrivning}</p>
                  <p className="mt-1 text-xs text-ink-2">
                    Ägare: {k.agare || '–'} · Licens: {k.licens || '–'} · Högst {k.per_app_per_min} anrop/min per app ·
                    cache {Math.round(k.cache_sek / 60)} min
                  </p>
                  <p className="mt-1 text-xs text-ink">
                    I dag: {idag ? `${idag.anrop} hämtningar, ${idag.cache} ur cache, ${idag.stoppade} stoppade, ${idag.fel} fel` : 'inga anrop'}
                  </p>
                </li>
              );
            })}
          </ul>
          <p className="mt-2 text-xs text-ink-2">Räknarna nollställs när app-sandbox startas om.</p>
        </>
      )}
    </section>
  );
}
