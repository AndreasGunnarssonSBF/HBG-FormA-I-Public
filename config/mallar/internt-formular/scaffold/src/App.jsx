import React, { useEffect, useState } from 'react';
import { list, create } from './lib/data.js';

// Internt formulär (dataklass: intern). Anmälningar lagras i collection 'anmalningar'
// via ./data. SLOT: ändra fälten och kategorierna nedan.
const KATEGORIER = ['Resurs', 'Behov', 'Övrigt'];
const TOM = { titel: '', beskrivning: '', kategori: KATEGORIER[0] };

export default function App() {
  const [form, setForm] = useState(TOM);
  const [poster, setPoster] = useState([]);
  const [sparar, setSparar] = useState(false);

  async function ladda() { try { setPoster(await list('anmalningar')); } catch (e) {} }
  useEffect(() => { ladda(); }, []);

  async function skicka(e) {
    e.preventDefault();
    if (!form.titel.trim()) return;
    setSparar(true);
    await create('anmalningar', { ...form, ts: new Date().toISOString() });
    setForm(TOM); setSparar(false); ladda();
  }

  return (
    <div className="wrap">
      <h1>Internt formulär</h1>
      <p className="sub">Skicka in en anmälan och se inskickade ärenden.</p>

      <form className="card" onSubmit={skicka}>
        <label>Titel</label>
        <input value={form.titel} onChange={(e) => setForm({ ...form, titel: e.target.value })} />
        <label>Beskrivning</label>
        <textarea rows={3} value={form.beskrivning} onChange={(e) => setForm({ ...form, beskrivning: e.target.value })} />
        <label>Kategori</label>
        <select value={form.kategori} onChange={(e) => setForm({ ...form, kategori: e.target.value })}>
          {KATEGORIER.map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
        <p style={{ marginTop: 14 }}><button disabled={sparar}>{sparar ? 'Sparar…' : 'Skicka anmälan'}</button></p>
      </form>

      <section className="card">
        <h2>Inskickade ({poster.length})</h2>
        <ul>
          {poster.map((p, i) => (
            <li key={p.id || i}><strong>{p.titel}</strong> <span className="muted">· {p.kategori}</span><br /><span className="muted">{p.beskrivning}</span></li>
          ))}
        </ul>
      </section>
    </div>
  );
}
