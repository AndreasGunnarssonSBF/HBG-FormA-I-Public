// Läs in data från en fil (CSV) till appens ./data (2026-11-23). Används i dialogen Behörighet.
// När en app flyttas in från Lovable, Bolt, Base44 eller Replit följer datan i den gamla tjänsten
// inte med; ägaren exporterar tabellen som CSV där och läser in den här. Servern (app-sandbox
// routers/dataimport.py) tolkar filen, kontrollerar den mot datamodellen och klassningen och
// visar en förhandsgranskning. Inget sparas förrän ägaren trycker "Läs in".
import { useState } from 'react';
import { Upload } from 'lucide-react';
import { dataimport, type Dataimport } from '../lib/api';
import { avkoda, samlingFranFilnamn } from '../lib/dataimport';

const MAX_BYTE = 6_000_000;

const TYPNAMN: Record<string, string> = {
  text: 'text', heltal: 'heltal', tal: 'tal', bool: 'ja/nej', datum: 'datum', lista: 'lista', objekt: 'objekt', valfri: 'valfritt',
};

interface Props {
  pid: string;
  samlingar: string[];
  onKlar: () => void;
}

export default function DataImport({ pid, samlingar, onKlar }: Props) {
  const [filnamn, setFilnamn] = useState('');
  const [text, setText] = useState('');
  const [samling, setSamling] = useState('');
  const [valda, setValda] = useState<string[] | undefined>(undefined);
  const [g, setG] = useState<Dataimport | null>(null);
  const [fel, setFel] = useState<string | null>(null);
  const [klart, setKlart] = useState<string | null>(null);
  const [upptagen, setUpptagen] = useState(false);

  const granska = async (csv = text, s = samling, kol = valda) => {
    if (!csv || !s.trim()) return;
    setUpptagen(true); setFel(null); setKlart(null);
    const r = await dataimport(pid, { samling: s.trim(), csv, kolumner: kol });
    setUpptagen(false);
    if (r.ok) setG(r.data); else { setG(null); setFel(r.error); }
  };

  const valjFil = async (f: File | undefined) => {
    setG(null); setFel(null); setKlart(null); setValda(undefined);
    if (!f) return;
    if (f.size > MAX_BYTE) { setFel('Filen är större än 6 MB. Dela upp den i flera filer.'); return; }
    const t = avkoda(await f.arrayBuffer());
    const s = samling || samlingFranFilnamn(f.name);
    setFilnamn(f.name); setText(t); setSamling(s);
    await granska(t, s, undefined);
  };

  const vaxla = async (rubrik: string, med: boolean) => {
    const nu = (g?.kolumner ?? []).filter((k) => (k.rubrik === rubrik ? med : k.med)).map((k) => k.rubrik);
    setValda(nu);
    await granska(text, samling, nu);
  };

  const lasIn = async () => {
    if (!g) return;
    setUpptagen(true); setFel(null);
    const r = await dataimport(pid, { samling: samling.trim(), csv: text, kolumner: valda, las_in: true });
    setUpptagen(false);
    if (!r.ok) { setFel(r.error); return; }
    if (r.data.avbruten) setFel(r.data.avbruten);
    setKlart(`${r.data.inlasta} ${r.data.inlasta === 1 ? 'post' : 'poster'} inlästa i "${r.data.samling}".`);
    setG(null); setText(''); setFilnamn(''); setValda(undefined);
    onKlar();
  };

  return (
    <section className="mt-6 border-t border-line pt-4" aria-labelledby="dataimport-titel">
      <h3 id="dataimport-titel" className="text-sm font-semibold text-ink">Läs in data från en fil (CSV)</h3>
      <p className="mt-0.5 text-xs text-ink-2">
        Har appen data i en annan tjänst, till exempel Supabase, Base44 eller ett Excelark? Exportera tabellen
        som CSV och läs in den här. Du ser först vad som kommer att sparas. Inget sparas förrän du trycker Läs in.
      </p>
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <label className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink hover:bg-bris">
          <Upload size={14} aria-hidden="true" />
          {filnamn || 'Välj fil'}
          <input
            type="file"
            accept=".csv,.tsv,.txt,text/csv"
            className="sr-only"
            onChange={(e) => { void valjFil(e.target.files?.[0]); e.target.value = ''; }}
          />
        </label>
        <label className="text-sm text-ink">
          Samling
          <input
            value={samling}
            list="dataimport-samlingar"
            onChange={(e) => setSamling(e.target.value)}
            onBlur={() => void granska()}
            placeholder="t.ex. bokningar"
            className="ml-2 w-48 rounded-lg border border-line px-2 py-1 text-sm"
          />
          <datalist id="dataimport-samlingar">
            {samlingar.map((s) => <option key={s} value={s} />)}
          </datalist>
        </label>
      </div>
      <p className="mt-1 text-xs text-ink-2">Samlingen ska heta som i appens kod, till exempel tabellens namn i den gamla tjänsten.</p>

      {upptagen && <p className="mt-2 text-sm text-ink-2" role="status">Läser filen…</p>}
      {fel && <div role="alert" className="mt-2 rounded-lg border border-line bg-bris px-3 py-2 text-sm text-accent">{fel}</div>}
      {klart && <div role="status" className="mt-2 rounded-lg border border-line px-3 py-2 text-sm text-ink">{klart}</div>}

      {g && (
        <div className="mt-3 rounded-lg border border-line p-3">
          <p className="text-sm text-ink">
            <b>{g.antal}</b> {g.antal === 1 ? 'post' : 'poster'} till <b>{g.samling}</b>
            {g.har_datamodell ? ', kontrollerade mot datamodellen.' : '. Samlingen har ingen datamodell; typerna är gissade.'}
          </p>
          <table className="mt-2 w-full text-xs">
            <thead>
              <tr className="text-left text-ink-2">
                <th className="py-1 font-normal">Med</th>
                <th className="py-1 font-normal">Kolumn → fält</th>
                <th className="py-1 font-normal">Typ</th>
                <th className="py-1 font-normal">Exempel</th>
              </tr>
            </thead>
            <tbody>
              {g.kolumner.map((k) => (
                <tr key={k.rubrik} className="border-t border-line align-top">
                  <td className="py-1">
                    <input
                      type="checkbox"
                      aria-label={`Ta med kolumnen ${k.rubrik}`}
                      checked={k.med}
                      disabled={upptagen}
                      onChange={(e) => void vaxla(k.rubrik, e.target.checked)}
                    />
                  </td>
                  <td className="py-1 pr-2 break-all">
                    {k.rubrik}{k.falt !== k.rubrik && <span className="text-ink-2"> → {k.falt}</span>}
                  </td>
                  <td className="py-1 pr-2">{TYPNAMN[k.typ] ?? k.typ}{k.kalla === 'gissad' ? '' : ' (modellen)'}</td>
                  <td className="py-1 break-all text-ink-2">{k.exempel.join(', ').slice(0, 80)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {g.stopp.map((s) => (
            <div key={s} role="alert" className="mt-2 rounded-lg border border-line bg-bris px-3 py-2 text-sm text-accent">{s}</div>
          ))}
          {g.fel.length > 0 && (
            <div role="alert" className="mt-2 rounded-lg border border-line bg-bris px-3 py-2 text-sm text-accent">
              Rätta filen och välj den igen. Inget har sparats.
              <ul className="mt-1 list-disc pl-5 text-xs">{g.fel.map((f) => <li key={f}>{f}</li>)}</ul>
            </div>
          )}
          {g.varningar.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-xs text-ink-2">{g.varningar.map((v) => <li key={v}>{v}</li>)}</ul>
          )}
          <p className="mt-2 text-xs text-ink-2">
            Posterna läggs till bredvid det som redan finns. Läser du in samma fil två gånger blir de dubbla.
          </p>
          <button
            type="button"
            onClick={() => void lasIn()}
            disabled={upptagen || !g.kan_lasas_in}
            className="mt-2 rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-dk disabled:opacity-50"
          >
            Läs in {g.antal} {g.antal === 1 ? 'post' : 'poster'}
          </button>
        </div>
      )}
    </section>
  );
}
