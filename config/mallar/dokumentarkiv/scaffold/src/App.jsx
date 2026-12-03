import React, { useEffect, useState } from 'react';
import { list, create } from './lib/data.js';

// SLOT: byt collection-namn om du vill (lagras isolerat per app via ./data).
const COLLECTION = 'dokument';

function readAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(fr.result);
    fr.onerror = reject;
    fr.readAsDataURL(file);
  });
}

export default function App() {
  const [docs, setDocs] = useState([]);
  const [namn, setNamn] = useState('');
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function refresh() {
    try {
      setDocs(await list(COLLECTION, { limit: 100 }));
    } catch (e) {
      setError(String(e.message || e));
    }
  }
  useEffect(() => { refresh(); }, []);

  async function upload(e) {
    e.preventDefault();
    if (!file || busy) return;
    setBusy(true);
    setError('');
    try {
      const dataUrl = await readAsDataUrl(file); // base64 data-URL
      await create(COLLECTION, {
        namn: namn.trim() || file.name,
        filnamn: file.name,
        typ: file.type || 'application/octet-stream',
        storlek: file.size,
        data: dataUrl,
        skapad: new Date().toISOString(),
      });
      setNamn('');
      setFile(null);
      if (e.target.reset) e.target.reset();
      await refresh();
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  function download(doc) {
    const a = document.createElement('a');
    a.href = doc.data; // data-URL → laddas ner direkt, ingen extern hämtning
    a.download = doc.filnamn || doc.namn || 'fil';
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  return (
    <div className="wrap">
      {/* SLOT: anpassa rubrik/beskrivning till ert syfte. */}
      <h1>Dokumentarkiv</h1>
      <p className="sub">
        Ladda upp och ladda ner dokument. Allt lagras isolerat per app (./data) — inget lämnar organisationens server.
      </p>
      {error && <div className="card" style={{ borderColor: '#e0b4b4' }}>⚠ {error}</div>}

      <form className="card" onSubmit={upload}>
        <label>Namn (valfritt)</label>
        <input value={namn} onChange={(e) => setNamn(e.target.value)} placeholder="t.ex. Mötesanteckningar v.26" />
        <label>Fil</label>
        <input type="file" onChange={(e) => setFile(e.target.files[0] || null)} />
        <div style={{ marginTop: 12 }}>
          <button disabled={!file || busy}>{busy ? 'Laddar upp…' : 'Ladda upp'}</button>
        </div>
      </form>

      <div className="card">
        <div className="row">
          <strong>Dokument ({docs.length})</strong>
          <button
            type="button"
            onClick={refresh}
            style={{ background: '#fff', color: 'var(--accent)', border: '1px solid var(--line)' }}
          >
            Uppdatera
          </button>
        </div>
        <ul>
          {docs.length === 0 && <li className="muted">Inga dokument än.</li>}
          {docs.map((d) => (
            <li key={d.id} className="row">
              <span>
                {d.namn} <span className="muted">· {Math.round((d.storlek || 0) / 1024)} kB</span>
              </span>
              <button type="button" onClick={() => download(d)}>Ladda ner</button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
