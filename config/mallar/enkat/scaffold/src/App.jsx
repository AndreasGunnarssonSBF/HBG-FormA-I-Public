import React, { useEffect, useState } from 'react';
import { list, create } from './lib/data.js';

// Enkät (dataklass: intern). Samla INTE in personuppgifter i fritextfält.
// Svar lagras i collection 'svar' via ./data. SLOT: ändra frågorna nedan.
const FRAGOR = [
  { id: 'omrade', typ: 'flerval', text: 'Vilket område gäller det?', val: ['Trafik', 'Miljö', 'Service'] },
  { id: 'kommentar', typ: 'fritext', text: 'Din synpunkt (skriv inga personuppgifter):' },
];

export default function App() {
  const [svar, setSvar] = useState({});
  const [alla, setAlla] = useState([]);
  const [klar, setKlar] = useState(false);

  async function ladda() { try { setAlla(await list('svar')); } catch (e) { /* tomt än */ } }
  useEffect(() => { ladda(); }, []);

  async function skicka() {
    await create('svar', { ...svar, ts: new Date().toISOString() });
    setKlar(true); setSvar({}); ladda();
  }

  // SLOT: anpassa sammanställningen (här: antal per flervalsalternativ).
  const sammanstallning = {};
  for (const s of alla) {
    const v = s.omrade; if (v) sammanstallning[v] = (sammanstallning[v] || 0) + 1;
  }

  return (
    <div className="wrap">
      <h1>Enkät</h1>
      <p className="sub">Dela din återkoppling. Inga personuppgifter, tack.</p>

      <section className="card">
        {FRAGOR.map((f) => (
          <div key={f.id}>
            <label>{f.text}</label>
            {f.typ === 'flerval' ? (
              <select value={svar[f.id] || ''} onChange={(e) => setSvar({ ...svar, [f.id]: e.target.value })}>
                <option value="">Välj…</option>
                {f.val.map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : (
              <textarea rows={3} value={svar[f.id] || ''} onChange={(e) => setSvar({ ...svar, [f.id]: e.target.value })} />
            )}
          </div>
        ))}
        <p style={{ marginTop: 14 }}><button onClick={skicka}>Skicka svar</button>{klar && <span className="muted"> Tack!</span>}</p>
      </section>

      <section className="card">
        <h2>Sammanställning ({alla.length} svar)</h2>
        <ul>
          {Object.entries(sammanstallning).map(([k, n]) => (
            <li key={k} className="row"><span>{k}</span><strong>{n}</strong></li>
          ))}
        </ul>
      </section>
    </div>
  );
}
