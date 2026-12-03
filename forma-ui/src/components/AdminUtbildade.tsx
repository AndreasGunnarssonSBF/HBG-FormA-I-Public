// Utbildade och förbindelser — admin (2026-11-11).
//
// VARFÖR VYN FINNS: listan över vilka som klarat utbildningen fanns bara som rådata på
// utbildning.formai.example/completions, och intygandena om chefssamtal bara som en fil på
// servern. Konsekvensbedömningen (v1.2) säger att förbindelsen loggas med vem och när; då
// ska den också gå att läsa utan att någon loggar in på servern.
//
// Tre flikar, en per källa: utbildningstjänsten, app-sandbox och policy. Alla tre kräver admin
// på servern; att menyn bara visas för admins är bekvämlighet, inte skydd.
import { useEffect, useMemo, useState } from 'react';
import { Download, GraduationCap, RefreshCw } from 'lucide-react';
import {
  hamtaChefsbekraftelser, hamtaUtbildade, hamtaVillkorsgodkannanden,
  type ChefsRad, type UtbildadRad, type VillkorRad,
} from '../lib/api';

type Flik = 'utbildade' | 'chef' | 'villkor';

function tid(v?: string | null): string {
  if (!v) return '–';
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString('sv-SE', { dateStyle: 'short', timeStyle: 'short' });
}

function status(r: UtbildadRad): string {
  if (r.spar === 'granskare') return 'Granskarutbildning';
  if (r.spar === 'byggare:test') return 'Testet klart, förbindelsen inte godkänd';
  if (!r.giltig) return 'Utgången';
  if (r.forbindelse_tid) return 'Förbindelse godkänd';
  return 'Gamla utbildningen (före förbindelsen)';
}

// Semikolon och BOM: så öppnas filen rätt i svenskt Excel.
function laddaNer(namn: string, kolumner: string[], rader: (string | number)[][]) {
  const cell = (v: string | number) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const text = '﻿' + [kolumner, ...rader].map((r) => r.map(cell).join(';')).join('\r\n');
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = namn;
  a.click();
  URL.revokeObjectURL(url);
}

const th = 'border-b border-line-2 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-ink-2';
const td = 'border-b border-line px-3 py-2 align-top text-sm text-ink';

export default function AdminUtbildade() {
  const [flik, setFlik] = useState<Flik>('utbildade');
  const [sok, setSok] = useState('');
  const [utb, setUtb] = useState<UtbildadRad[] | null>(null);
  const [giltigDagar, setGiltigDagar] = useState<number>(365);
  const [chef, setChef] = useState<ChefsRad[] | null>(null);
  const [villkor, setVillkor] = useState<VillkorRad[] | null>(null);
  const [fel, setFel] = useState<Record<Flik, string>>({ utbildade: '', chef: '', villkor: '' });

  const ladda = () => {
    setUtb(null); setChef(null); setVillkor(null);
    void hamtaUtbildade().then((r) => {
      if (r.ok) { setUtb(r.data.rader); setGiltigDagar(r.data.giltig_dagar); } else { setUtb([]); setFel((f) => ({ ...f, utbildade: r.error })); }
    });
    void hamtaChefsbekraftelser().then((r) => {
      if (r.ok) setChef(r.data.rader); else { setChef([]); setFel((f) => ({ ...f, chef: r.error })); }
    });
    void hamtaVillkorsgodkannanden().then((r) => {
      if (r.ok) setVillkor(r.data.consents); else { setVillkor([]); setFel((f) => ({ ...f, villkor: r.error })); }
    });
  };
  useEffect(ladda, []);

  const s = sok.trim().toLowerCase();
  const utbF = useMemo(() => (utb ?? []).filter((r) => !s || r.user?.toLowerCase().includes(s)), [utb, s]);
  const chefF = useMemo(() => (chef ?? []).filter((r) => !s || `${r.user} ${r.app_titel ?? ''} ${r.app_id}`.toLowerCase().includes(s)), [chef, s]);
  const villkorF = useMemo(() => (villkor ?? []).filter((r) => !s || r.user?.toLowerCase().includes(s)), [villkor, s]);

  const medForbindelse = (utb ?? []).filter((r) => r.spar === 'byggare' && r.forbindelse_tid && r.giltig).length;
  const utbildadeNu = new Set((utb ?? []).filter((r) => r.spar === 'byggare' && r.giltig).map((r) => r.user)).size;

  const exportera = () => {
    const dag = new Date().toISOString().slice(0, 10);
    if (flik === 'utbildade') {
      laddaNer(`utbildade-${dag}.csv`, ['E-post', 'Status', 'Utbildning', 'Klar', 'Resultat', 'Förbindelse godkänd', 'Förbindelsens version'],
        utbF.map((r) => [r.user, status(r), r.version, tid(r.klar), r.antal ? `${r.ratt}/${r.antal}` : '', tid(r.forbindelse_tid), r.forbindelse_version ?? '']));
    } else if (flik === 'chef') {
      laddaNer(`chefssamtal-${dag}.csv`, ['E-post', 'App', 'App-id', 'Tid', 'Textens version'],
        chefF.map((r) => [r.user, r.app_titel ?? '', r.app_id, tid(r.tid), r.version]));
    } else {
      laddaNer(`villkor-${dag}.csv`, ['E-post', 'Villkorsversion', 'Godkänt'], villkorF.map((r) => [r.user, r.version, tid(r.accepted_at)]));
    }
  };

  const flikar: { key: Flik; label: string; antal: number | null }[] = [
    { key: 'utbildade', label: 'Utbildning och förbindelse', antal: utb?.length ?? null },
    { key: 'chef', label: 'Chefssamtal per app', antal: chef?.length ?? null },
    { key: 'villkor', label: 'Villkor (före 11 nov)', antal: villkor?.length ?? null },
  ];

  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-4 pb-16 pt-8 sm:px-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold text-accent">
            <GraduationCap size={22} aria-hidden="true" /> Utbildade och förbindelser
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-ink-2">
            Vilka som klarat utbildningen och godkänt förbindelsen, vilka som intygat samtal med chefen
            för en ny app, och vilka som godkände den tidigare villkorssidan. Bara administratörer ser
            listorna. En utbildning gäller i {giltigDagar} dagar.
          </p>
          {utb && (
            <p className="mt-2 text-sm text-ink">
              <b>{utbildadeNu}</b> har tillgång i dag, varav <b>{medForbindelse}</b> med godkänd förbindelse.
            </p>
          )}
        </div>
        <button type="button" onClick={ladda}
          className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris">
          <RefreshCw size={15} aria-hidden="true" /> Uppdatera
        </button>
      </div>

      <div className="mt-6 flex flex-wrap items-center gap-2" role="tablist" aria-label="Listor">
        {flikar.map((f) => (
          <button key={f.key} type="button" role="tab" aria-selected={flik === f.key} onClick={() => setFlik(f.key)}
            className={`rounded-lg px-3 py-1.5 text-sm transition-colors ${flik === f.key ? 'bg-accent font-medium text-on-accent' : 'border border-line text-ink hover:bg-bris'}`}>
            {f.label}{f.antal !== null ? ` (${f.antal})` : ''}
          </button>
        ))}
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <label className="flex-1 min-w-[14rem]">
          <span className="sr-only">Sök</span>
          <input type="search" value={sok} onChange={(e) => setSok(e.target.value)}
            placeholder={flik === 'chef' ? 'Sök på e-post eller app' : 'Sök på e-post'}
            className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink" />
        </label>
        <button type="button" onClick={exportera}
          className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-2 text-sm text-ink transition-colors hover:bg-bris">
          <Download size={15} aria-hidden="true" /> Ladda ner (CSV)
        </button>
      </div>

      {fel[flik] && <p role="alert" className="mt-4 rounded-lg border border-line bg-bris px-4 py-3 text-sm text-accent">{fel[flik]}</p>}

      <div className="mt-4 overflow-x-auto rounded-xl border border-line bg-surface" role="tabpanel">
        {flik === 'utbildade' && (
          utb === null ? <p role="status" className="p-6 text-ink-2">Laddar…</p> : (
            <table className="w-full border-collapse">
              <thead><tr>
                <th scope="col" className={th}>E-post</th><th scope="col" className={th}>Status</th>
                <th scope="col" className={th}>Klar</th><th scope="col" className={th}>Resultat</th>
                <th scope="col" className={th}>Förbindelse godkänd</th><th scope="col" className={th}>Version</th>
              </tr></thead>
              <tbody>
                {utbF.map((r) => (
                  <tr key={`${r.user}-${r.spar}-${r.version}`}>
                    <td className={td}>{r.user}</td><td className={td}>{status(r)}</td>
                    <td className={td}>{tid(r.klar)}</td>
                    <td className={td}>{r.antal ? `${r.ratt} av ${r.antal}` : '–'}</td>
                    <td className={td}>{tid(r.forbindelse_tid)}</td>
                    <td className={`${td} text-ink-2`}>{r.version}{r.forbindelse_version ? ` · ${r.forbindelse_version}` : ''}</td>
                  </tr>
                ))}
                {utbF.length === 0 && <tr><td colSpan={6} className="p-6 text-center text-ink-2">Inga träffar.</td></tr>}
              </tbody>
            </table>
          ))}
        {flik === 'chef' && (
          chef === null ? <p role="status" className="p-6 text-ink-2">Laddar…</p> : (
            <table className="w-full border-collapse">
              <thead><tr>
                <th scope="col" className={th}>E-post</th><th scope="col" className={th}>App</th>
                <th scope="col" className={th}>Intygat</th><th scope="col" className={th}>Textens version</th>
              </tr></thead>
              <tbody>
                {chefF.map((r, i) => (
                  <tr key={`${r.app_id}-${r.tid}-${i}`}>
                    <td className={td}>{r.user}</td>
                    <td className={td}>{r.app_titel ?? <span className="text-ink-2">{r.app_id}{r.app_finns ? '' : ' (finns inte längre)'}</span>}</td>
                    <td className={td}>{tid(r.tid)}</td><td className={`${td} text-ink-2`}>{r.version}</td>
                  </tr>
                ))}
                {chefF.length === 0 && <tr><td colSpan={4} className="p-6 text-center text-ink-2">Inga intyganden ännu.</td></tr>}
              </tbody>
            </table>
          ))}
        {flik === 'villkor' && (
          villkor === null ? <p role="status" className="p-6 text-ink-2">Laddar…</p> : (
            <table className="w-full border-collapse">
              <caption className="px-3 py-2 text-left text-xs text-ink-2">
                Villkorssidan ersattes av förbindelsen den 11 november 2026. Listan visar vilka som godkände den innan dess.
              </caption>
              <thead><tr>
                <th scope="col" className={th}>E-post</th><th scope="col" className={th}>Godkänt</th>
                <th scope="col" className={th}>Villkorsversion</th>
              </tr></thead>
              <tbody>
                {villkorF.map((r) => (
                  <tr key={`${r.user}-${r.version}`}>
                    <td className={td}>{r.user}</td><td className={td}>{tid(r.accepted_at)}</td>
                    <td className={`${td} text-ink-2`}>{r.version}</td>
                  </tr>
                ))}
                {villkorF.length === 0 && <tr><td colSpan={3} className="p-6 text-center text-ink-2">Inga träffar.</td></tr>}
              </tbody>
            </table>
          ))}
      </div>
    </main>
  );
}
