import React, { useMemo, useRef, useState } from 'react';
import { readWorkbook, writeKortTable } from './lib/xlsx.js';
import { toIsoDate } from './lib/dates.js';
import {
  parseDelimited, guessHeaderRow, toRecords, guessMapping, buildCards,
  namesWithoutEmail, checkCard, withOkopplade, TOMT_MAPPNING
} from './lib/cards.js';
import { suggestMapping, improveCards, AiError } from './lib/ai.js';

const STEG = ['Läs in', 'Koppla kolumner', 'Granska kort', 'Exportera'];
const AI_GRUPP = 5;

const EXEMPEL = [
  ['Årsavstämning GIS 2027', '', '', '', ''],
  ['Verksamhet', 'Behov', 'Kommentar', 'Klart senast', 'Handläggare'],
  ['Miljöförvaltningen', 'Uppdatera lager för förorenad mark', 'Nya provpunkter från 2026', '2027-03-31', 'Anna Andersson'],
  ['Skolförvaltningen', 'Karta över skolvägar', 'Inför läsåret 27/28, ska kunna skrivas ut i A3', '15/5/2027', 'Bo Berg'],
  ['Stadsbyggnad – bygglov', 'Koppla detaljplaner till kartvyn', '', '2027-02-28', 'anna.andersson@exempel.se'],
  ['Fastighetsförvaltningen', 'Ny export av lokalinventering', 'Excel varje kvartal', 'snart', 'Bo Berg; Cia Ceder']
];

export default function App() {
  const [steg, setSteg] = useState(0);
  const [sheets, setSheets] = useState([]);
  const [sheetIdx, setSheetIdx] = useState(0);
  const [headerRow, setHeaderRow] = useState(0);
  const [klistrat, setKlistrat] = useState('');
  const [mapping, setMapping] = useState(TOMT_MAPPNING);
  const [namn, setNamn] = useState({});
  const [kort, setKort] = useState([]);
  const [fore, setFore] = useState(null);
  const [instruktion, setInstruktion] = useState('');
  const [nyaTitlar, setNyaTitlar] = useState(true);
  const [busy, setBusy] = useState('');
  const [fel, setFel] = useState('');
  const [info, setInfo] = useState('');
  const stopp = useRef(false);

  const rows = sheets[sheetIdx]?.rows || [];
  const { headers, records } = useMemo(() => toRecords(rows, headerRow), [rows, headerRow]);
  const saknarEpost = useMemo(() => namesWithoutEmail(records, mapping), [records, mapping]);
  const problem = useMemo(() => Object.fromEntries(kort.map((k) => [k.id, checkCard(k)])), [kort]);
  const valda = kort.filter((k) => k.med);
  const valdaMedFel = valda.filter((k) => problem[k.id]?.length);

  function laddaRader(nyaSheets) {
    setSheets(nyaSheets);
    setSheetIdx(0);
    const hr = guessHeaderRow(nyaSheets[0].rows);
    setHeaderRow(hr);
    setMapping(guessMapping(toRecords(nyaSheets[0].rows, hr).headers));
    setNamn({});
    setKort([]);
    setFore(null);
    setFel('');
  }

  async function onFile(e) {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setFel('');
    try {
      if (/\.xlsx$/i.test(file.name)) laddaRader(await readWorkbook(await file.arrayBuffer()));
      else if (/\.(csv|txt|tsv)$/i.test(file.name)) laddaRader([{ name: file.name, rows: parseDelimited(await file.text()) }]);
      else setFel('Välj en .xlsx- eller .csv-fil. Gamla .xls-filer kan du spara om som .xlsx i Excel.');
      setInfo(`Läste in ${file.name}.`);
    } catch (err) {
      setFel(err.message || String(err));
    }
  }

  function onPaste() {
    const r = parseDelimited(klistrat);
    if (!r.length) return setFel('Klistra in några rader från Excel först.');
    laddaRader([{ name: 'Inklistrat', rows: r }]);
    setInfo('Läste in de inklistrade raderna.');
  }

  function bytBlad(i) {
    setSheetIdx(i);
    const hr = guessHeaderRow(sheets[i].rows);
    setHeaderRow(hr);
    setMapping(guessMapping(toRecords(sheets[i].rows, hr).headers));
  }

  function bytRubrikrad(i) {
    setHeaderRow(i);
    setMapping(guessMapping(toRecords(rows, i).headers));
  }

  async function aiKoppling() {
    setBusy('AI föreslår koppling …');
    setFel('');
    try {
      const forslag = await suggestMapping(headers);
      if (!forslag.titel.length) throw new AiError('AI:n hittade ingen kolumn för titel.');
      setMapping((m) => ({ ...m, ...forslag }));
      setInfo('AI:n har föreslagit en koppling. Kontrollera den innan du går vidare.');
    } catch (err) {
      setFel(err.message);
    } finally {
      setBusy('');
    }
  }

  function skapaKort() {
    setKort(buildCards(records, mapping, namn));
    setFore(null);
    setSteg(2);
  }

  async function aiForbattra() {
    const mal = kort.filter((k) => k.med && (k.Titel || k.kalla));
    if (!mal.length) return;
    stopp.current = false;
    setFore(kort);
    setFel('');
    let klara = 0;
    let misslyckade = 0;
    for (let i = 0; i < mal.length; i += AI_GRUPP) {
      if (stopp.current) break;
      const grupp = mal.slice(i, i + AI_GRUPP);
      setBusy(`AI förbättrar kort ${i + 1}–${Math.min(i + AI_GRUPP, mal.length)} av ${mal.length} …`);
      try {
        const svar = await improveCards(grupp, { egenInstruktion: instruktion });
        const perId = Object.fromEntries(svar.map((s) => [s.id, s]));
        klara += svar.length;
        misslyckade += grupp.length - svar.length;
        setKort((prev) => prev.map((k) => {
          const s = perId[k.id];
          if (!s) return k;
          const lista = s.checklista.length ? `\n\nChecklista:\n${s.checklista.map((c) => `- ${c}`).join('\n')}` : '';
          return {
            ...k,
            Titel: nyaTitlar && s.titel ? s.titel : k.Titel,
            Beskrivning: withOkopplade(`${s.beskrivning}${lista}${k.kalla ? `\n\nUnderlag:\n${k.kalla}` : ''}`.trim(), k.okopplade)
          };
        }));
      } catch (err) {
        misslyckade += grupp.length;
        if (err instanceof AiError && /FormA|nå AI/.test(err.message)) { setFel(err.message); break; }
      }
    }
    setBusy('');
    setInfo(`AI:n förbättrade ${klara} kort${misslyckade ? `, ${misslyckade} gick inte (de är oförändrade)` : ''}. Läs igenom innan du exporterar.`);
  }

  function andra(id, falt, varde) {
    setKort((prev) => prev.map((k) => (k.id === id ? { ...k, [falt]: varde } : k)));
  }

  function exportera() {
    const blob = writeKortTable(valda);
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    // Alltid samma namn: när filen ersätts i Teams behåller den sitt id, så flödet behöver aldrig pekas om.
    a.download = 'Planner-import.xlsx';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
    setInfo(`Filen med ${valda.length} kort är nedladdad.`);
  }

  const kanGaVidare = [sheets.length > 0 && records.length > 0, mapping.titel.length > 0, valda.length > 0 && !valda.some((k) => !k.Titel.trim())];

  return (
    <div className="wrap">
      <header>
        <h1>Planner-förberedaren</h1>
        <p className="sub">Gör om ett Excel-ark till en färdig importfil: ett Planner-kort per rad. Korten skapas sedan av Power Automate-flödet.</p>
      </header>

      <nav className="steg">
        {STEG.map((s, i) => (
          <button key={s} className={i === steg ? 'aktiv' : ''} disabled={i > 0 && !kanGaVidare.slice(0, i).every(Boolean)} onClick={() => (i === 2 && !kort.length ? skapaKort() : setSteg(i))}>
            <span className="nr">{i + 1}</span>{s}
          </button>
        ))}
      </nav>

      {fel && <div className="meddelande fel" role="alert">{fel}</div>}
      {info && !fel && <div className="meddelande">{info}</div>}
      {busy && <div className="meddelande busy">{busy} {busy.startsWith('AI förbättrar') && <button className="lank" onClick={() => { stopp.current = true; }}>Avbryt</button>}</div>}

      {steg === 0 && (
        <section className="card">
          <h2>1. Läs in underlaget</h2>
          <div className="tva">
            <div>
              <label htmlFor="fil">Excel- eller CSV-fil</label>
              <input id="fil" type="file" accept=".xlsx,.csv,.txt,.tsv" onChange={onFile} />
              <p className="muted small">Filen läses bara i din webbläsare. Inget sparas i FormA(I).</p>
            </div>
            <div>
              <label htmlFor="klistra">… eller klistra in rader från Excel</label>
              <textarea id="klistra" rows={4} value={klistrat} onChange={(e) => setKlistrat(e.target.value)} placeholder="Markera raderna i Excel (med rubrikraden), kopiera och klistra in här" />
              <div className="row">
                <button onClick={onPaste} disabled={!klistrat.trim()}>Läs in inklistrat</button>
                <button className="sekundar" onClick={() => { laddaRader([{ name: 'Exempel', rows: EXEMPEL }]); setInfo('Exempeldata inläst.'); }}>Prova med exempeldata</button>
              </div>
            </div>
          </div>

          {sheets.length > 0 && (
            <>
              <div className="tva">
                {sheets.length > 1 && (
                  <div>
                    <label htmlFor="blad">Kalkylblad</label>
                    <select id="blad" value={sheetIdx} onChange={(e) => bytBlad(Number(e.target.value))}>
                      {sheets.map((s, i) => <option key={s.name + i} value={i}>{s.name} ({s.rows.length} rader)</option>)}
                    </select>
                  </div>
                )}
                <div>
                  <label htmlFor="rubrik">Rubrikraden är</label>
                  <select id="rubrik" value={headerRow} onChange={(e) => bytRubrikrad(Number(e.target.value))}>
                    {rows.slice(0, 20).map((r, i) => (
                      <option key={i} value={i}>Rad {i + 1}: {(r || []).filter(Boolean).slice(0, 4).join(' | ').slice(0, 70) || '(tom)'}</option>
                    ))}
                  </select>
                </div>
              </div>
              <p className="muted">{records.length} rader med {headers.length} kolumner. Så här ser de första ut:</p>
              <Forhandsvisning headers={headers} records={records.slice(0, 5)} />
              <div className="row slut"><button onClick={() => setSteg(1)} disabled={!records.length}>Nästa: koppla kolumner →</button></div>
            </>
          )}
        </section>
      )}

      {steg === 1 && (
        <section className="card">
          <div className="row">
            <h2>2. Koppla kolumner till kortet</h2>
            <button className="sekundar" onClick={aiKoppling} disabled={!!busy}>Låt AI föreslå</button>
          </div>
          <p className="muted small">AI:n ser bara kolumnrubrikerna, inte innehållet.</p>

          <Flerval label="Titel (obligatorisk) – flera kolumner sätts ihop med –" headers={headers} value={mapping.titel} onChange={(v) => setMapping({ ...mapping, titel: v })} />
          <Flerval label="Beskrivning – kolumner som hamnar i kortets anteckningar" headers={headers} value={mapping.beskrivning} onChange={(v) => setMapping({ ...mapping, beskrivning: v })} />

          <div className="tva">
            <ValjEllerFast label="Startdatum" headers={headers} kolumn={mapping.startdatum} fast={mapping.fastStart} typ="date"
              onKolumn={(v) => setMapping({ ...mapping, startdatum: v })} onFast={(v) => setMapping({ ...mapping, fastStart: v })} />
            <ValjEllerFast label="Förfallodatum" headers={headers} kolumn={mapping.forfallodatum} fast={mapping.fastForfallo} typ="date"
              onKolumn={(v) => setMapping({ ...mapping, forfallodatum: v })} onFast={(v) => setMapping({ ...mapping, fastForfallo: v })} />
            <ValjEllerFast label="Ansvarig" headers={headers} kolumn={mapping.ansvarig} fast={mapping.fastAnsvarig} typ="email" platshallare="namn@kommun.example"
              onKolumn={(v) => setMapping({ ...mapping, ansvarig: v })} onFast={(v) => setMapping({ ...mapping, fastAnsvarig: v })} />
            <ValjEllerFast label="Bucket" headers={headers} kolumn={mapping.bucket} fast={mapping.fastBucket} typ="text" platshallare="t.ex. Att göra"
              onKolumn={(v) => setMapping({ ...mapping, bucket: v })} onFast={(v) => setMapping({ ...mapping, fastBucket: v })} />
          </div>

          {saknarEpost.length > 0 && (
            <div className="ruta">
              <h3>Fyll i e-post för personerna</h3>
              <p className="muted small">Planner behöver e-postadresser. Fyll i en gång per person. Lämnar du tomt får kortet ingen ansvarig, och namnet skrivs i beskrivningen i stället.</p>
              <div className="namnlista">
                {saknarEpost.map((n) => (
                  <label key={n} className="namnrad">
                    <span>{n}</span>
                    <input type="email" value={namn[n] || ''} placeholder="fornamn.efternamn@kommun.example" onChange={(e) => setNamn({ ...namn, [n]: e.target.value.trim() })} />
                  </label>
                ))}
              </div>
            </div>
          )}

          {records[0] && mapping.titel.length > 0 && <ExempelKort k={buildCards(records.slice(0, 1), mapping, namn)[0]} />}

          <div className="row">
            <button className="sekundar" onClick={() => setSteg(0)}>← Tillbaka</button>
            <button onClick={skapaKort} disabled={!mapping.titel.length}>Skapa {records.length} kort →</button>
          </div>
        </section>
      )}

      {steg === 2 && (
        <section className="card">
          <h2>3. Granska och förbättra korten</h2>
          <div className="ruta">
            <h3>Förbättra med AI (valfritt)</h3>
            <p className="muted small">AI:n skriver en tydlig beskrivning och en checklista per kort. Ansvarig skickas inte, och e-postadresser och telefonnummer i texten maskas. Underlaget ligger kvar längst ner i beskrivningen.</p>
            <label className="kryss"><input type="checkbox" checked={nyaTitlar} onChange={(e) => setNyaTitlar(e.target.checked)} /> Låt AI:n skriva om titlarna också</label>
            <label htmlFor="instr">Egen instruktion till AI:n</label>
            <input id="instr" value={instruktion} onChange={(e) => setInstruktion(e.target.value)} placeholder="t.ex. Börja varje titel med verksamhetens namn" />
            <div className="row">
              <button onClick={aiForbattra} disabled={!!busy || !valda.length}>Förbättra {valda.length} kort med AI</button>
              {fore && !busy && <button className="sekundar" onClick={() => { setKort(fore); setFore(null); setInfo('AI:ns ändringar är ångrade.'); }}>Ångra AI</button>}
            </div>
          </div>

          <p className={valdaMedFel.length ? 'varning' : 'muted'}>
            {valda.length} av {kort.length} kort är valda. {valdaMedFel.length ? `${valdaMedFel.length} behöver kontrolleras (markerade i rött).` : 'Inga problem hittades.'}
          </p>
          <div className="tabellwrap">
            <table className="kort">
              <thead><tr><th>Med</th><th>Titel</th><th>Beskrivning</th><th>Start</th><th>Förfaller</th><th>Ansvarig</th><th>Bucket</th></tr></thead>
              <tbody>
                {kort.map((k) => (
                  <React.Fragment key={k.id}>
                    <tr className={(k.med ? '' : 'av ') + (problem[k.id]?.length && k.med ? 'harfel' : '')}>
                      <td><input type="checkbox" aria-label={`Ta med kort ${k.id}`} checked={k.med} onChange={(e) => andra(k.id, 'med', e.target.checked)} /></td>
                      <td><textarea rows={2} value={k.Titel} onChange={(e) => andra(k.id, 'Titel', e.target.value)} /></td>
                      <td><textarea rows={3} value={k.Beskrivning} onChange={(e) => andra(k.id, 'Beskrivning', e.target.value)} /></td>
                      <td><Datum value={k.Startdatum} onChange={(v) => andra(k.id, 'Startdatum', v)} /></td>
                      <td><Datum value={k.Forfallodatum} onChange={(v) => andra(k.id, 'Forfallodatum', v)} /></td>
                      <td><input value={k.Ansvarig} onChange={(e) => andra(k.id, 'Ansvarig', e.target.value)} /></td>
                      <td><input value={k.Bucket} onChange={(e) => andra(k.id, 'Bucket', e.target.value)} /></td>
                    </tr>
                    {k.med && problem[k.id]?.length > 0 && <tr className="felrad"><td /><td colSpan={6}>{problem[k.id].join(' · ')}</td></tr>}
                  </React.Fragment>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row">
            <button className="sekundar" onClick={() => setSteg(1)}>← Tillbaka</button>
            <button onClick={() => setSteg(3)} disabled={!kanGaVidare[2]}>Nästa: exportera →</button>
          </div>
        </section>
      )}

      {steg === 3 && (
        <section className="card">
          <h2>4. Exportera till Power Automate</h2>
          <p><strong>{valda.length} kort</strong> blir en Excel-fil med tabellen <code>Kort</code> och kolumnerna Titel, Beskrivning, Startdatum, Forfallodatum, Ansvarig och Bucket.</p>
          {valdaMedFel.length > 0 && <p className="varning">{valdaMedFel.length} kort har varningar. Flödet kan stoppa på dem. Gå tillbaka och rätta, eller exportera ändå.</p>}
          <button onClick={exportera} disabled={!valda.length}>Ladda ner Excel-filen</button>
          <div className="ruta">
            <h3>Så skapar du korten</h3>
            <ol>
              <li>Ladda upp <code>Planner-import.xlsx</code> i teamets kanal (fliken Filer) och välj <em>Ersätt</em> om filen redan finns. Då hittar flödet den utan ändringar.</li>
              <li>Byt plan i flödet om korten ska till en annan plan än förra gången.</li>
              <li>Kör flödet <em>Excel till Planner</em> (Power Automate → Mina flöden → Kör).</li>
              <li>Kör flödet först på en kopia med 2–3 rader, sedan på hela filen.</li>
              <li>Kör det bara en gång per fil, annars blir det dubbla kort.</li>
            </ol>
          </div>
          <div className="row"><button className="sekundar" onClick={() => setSteg(2)}>← Tillbaka</button></div>
        </section>
      )}
    </div>
  );
}

function Forhandsvisning({ headers, records }) {
  return (
    <div className="tabellwrap">
      <table className="forhand">
        <thead><tr>{headers.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{records.map((r, i) => <tr key={i}>{headers.map((h) => <td key={h}>{r[h]}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

function Flerval({ label, headers, value, onChange }) {
  const toggle = (h) => onChange(value.includes(h) ? value.filter((x) => x !== h) : [...value, h]);
  return (
    <fieldset className="flerval">
      <legend>{label}</legend>
      {headers.map((h) => (
        <label key={h} className={`chip ${value.includes(h) ? 'pa' : ''}`}>
          <input type="checkbox" checked={value.includes(h)} onChange={() => toggle(h)} />
          {value.includes(h) && value.length > 1 && <span className="ordning">{value.indexOf(h) + 1}</span>}{h}
        </label>
      ))}
    </fieldset>
  );
}

function ValjEllerFast({ label, headers, kolumn, fast, typ, platshallare, onKolumn, onFast }) {
  const id = `f-${label}`;
  return (
    <div>
      <label htmlFor={id}>{label}</label>
      <select id={id} value={kolumn} onChange={(e) => onKolumn(e.target.value)}>
        <option value="">— Ingen kolumn (samma för alla kort) —</option>
        {headers.map((h) => <option key={h} value={h}>{h}</option>)}
      </select>
      {!kolumn && <input type={typ} value={fast} placeholder={platshallare} aria-label={`${label} för alla kort`} onChange={(e) => onFast(e.target.value)} />}
    </div>
  );
}

function Datum({ value, onChange }) {
  const [text, setText] = useState(value);
  React.useEffect(() => setText(value), [value]);
  return (
    <input value={text} placeholder="ÅÅÅÅ-MM-DD" onChange={(e) => setText(e.target.value)}
      onBlur={() => { const iso = toIsoDate(text); onChange(iso === null ? text : iso); }} />
  );
}

function ExempelKort({ k }) {
  return (
    <div className="exempel">
      <div className="muted small">Så blir första kortet</div>
      <div className="kortvy">
        <strong>{k.Titel || '(ingen titel)'}</strong>
        {k.Beskrivning && <p>{k.Beskrivning}</p>}
        <div className="meta">
          {k.Bucket && <span>Bucket: {k.Bucket}</span>}
          {k.Startdatum && <span>Start: {k.Startdatum}</span>}
          {k.Forfallodatum && <span>Förfaller: {k.Forfallodatum}</span>}
          {k.Ansvarig && <span>Ansvarig: {k.Ansvarig}</span>}
        </div>
      </div>
    </div>
  );
}
