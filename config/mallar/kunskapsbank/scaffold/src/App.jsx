import React, { useEffect, useState } from 'react';
import { list, create } from './lib/data.js';
import { embed, chat, cosine } from './lib/ai.js';

// SLOT: byt collection-namn vid behov (lagras isolerat per app via ./data).
const COLLECTION = 'kunskap';

export default function App() {
  const [docs, setDocs] = useState([]);
  const [text, setText] = useState('');
  const [kalla, setKalla] = useState('');
  const [fraga, setFraga] = useState('');
  const [svar, setSvar] = useState('');
  const [sources, setSources] = useState([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  async function refresh() {
    try {
      setDocs(await list(COLLECTION, { limit: 200 }));
    } catch (e) {
      setError(String(e.message || e));
    }
  }
  useEffect(() => { refresh(); }, []);

  async function add(e) {
    e.preventDefault();
    const t = text.trim();
    if (!t || busy) return;
    setBusy('add');
    setError('');
    try {
      const [vec] = await embed(t); // SLOT: chunka långa texter i flera stycken om du vill
      await create(COLLECTION, {
        text: t,
        kalla: kalla.trim() || 'Okänd källa',
        embedding: vec,
        skapad: new Date().toISOString(),
      });
      setText('');
      setKalla('');
      await refresh();
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy('');
    }
  }

  async function ask(e) {
    e.preventDefault();
    const q = fraga.trim();
    if (!q || busy) return;
    setBusy('ask');
    setError('');
    setSvar('');
    setSources([]);
    try {
      const [qv] = await embed(q);
      const ranked = docs
        .filter((d) => Array.isArray(d.embedding))
        .map((d) => ({ d, score: cosine(qv, d.embedding) }))
        .sort((a, b) => b.score - a.score)
        .slice(0, 3);
      const context = ranked.map((r, i) => `[${i + 1}] (${r.d.kalla}) ${r.d.text}`).join('\n\n');
      const content = await chat([
        {
          role: 'system',
          content:
            'Du svarar ENDAST utifrån nedanstående utdrag ur organisationens kunskapsbank. Hänvisa till källa med [n]. ' +
            'Om svaret saknas i utdragen, säg det tydligt.',
        },
        { role: 'user', content: `Utdrag:\n${context}\n\nFråga: ${q}` },
      ]);
      setSvar(content || '(tomt svar)');
      setSources(ranked.map((r, i) => ({ n: i + 1, kalla: r.d.kalla, score: r.score })));
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy('');
    }
  }

  return (
    <div className="wrap">
      {/* SLOT: anpassa rubrik/beskrivning till ert syfte. */}
      <h1>Kunskapsbank</h1>
      <p className="sub">
        Lägg in text/stycken och ställ frågor. AI:n svarar grundat i ditt material (RAG) med källhänvisning
        — allt körs på organisationens server.
      </p>
      {error && <div className="card" style={{ borderColor: '#e0b4b4' }}>⚠ {error}</div>}

      <form className="card" onSubmit={ask}>
        <label>Fråga kunskapsbanken</label>
        <input value={fraga} onChange={(e) => setFraga(e.target.value)} placeholder="t.ex. Vad gäller vid skyfall?" />
        <div style={{ marginTop: 12 }}>
          <button disabled={!fraga.trim() || !!busy}>{busy === 'ask' ? 'Söker…' : 'Fråga'}</button>
        </div>
        {svar && (
          <div style={{ marginTop: 14 }}>
            <div className="answer">{svar}</div>
            {sources.length > 0 && (
              <div className="src">
                Källor: {sources.map((s) => `[${s.n}] ${s.kalla} (${s.score.toFixed(2)})`).join('  ·  ')}
              </div>
            )}
          </div>
        )}
      </form>

      <form className="card" onSubmit={add}>
        <label>Lägg till kunskap (text)</label>
        <textarea value={text} onChange={(e) => setText(e.target.value)} placeholder="Klistra in ett stycke text…" />
        <label>Källa (valfritt)</label>
        <input value={kalla} onChange={(e) => setKalla(e.target.value)} placeholder="t.ex. Riktlinje dagvatten 2025" />
        <div style={{ marginTop: 12 }}>
          <button disabled={!text.trim() || !!busy}>{busy === 'add' ? 'Indexerar…' : 'Lägg till'}</button>
        </div>
      </form>

      <div className="card">
        <strong>Indexerat ({docs.length} stycken)</strong>
        <ul>
          {docs.length === 0 && <li className="muted">Inget indexerat än.</li>}
          {docs.map((d) => (
            <li key={d.id}>
              <span className="muted">{d.kalla}:</span> {String(d.text).slice(0, 120)}…
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
