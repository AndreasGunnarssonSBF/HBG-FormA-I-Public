import React, { useMemo, useState } from 'react';

// Dashboard (dataklass: intern). Inga personuppgifter — aggregerad verksamhetsdata.
// SLOT: byt TESTDATA mot riktig källa via ./data (t.ex. list('arenden') eller
// GET ./data/_collections för antal per collection). Diagrammet är ren inline-SVG
// (inget externt chart-bibliotek → bygger offline utan dep-risk).
const TESTDATA = [
  { kategori: 'Trafik', antal: 24 },
  { kategori: 'Miljö', antal: 13 },
  { kategori: 'Bygglov', antal: 31 },
  { kategori: 'Service', antal: 18 },
];

function BarChart({ data }) {
  const max = Math.max(1, ...data.map((d) => d.antal));
  return (
    <div>
      {data.map((d) => (
        <div key={d.kategori} style={{ margin: '8px 0' }}>
          <div className="row"><span>{d.kategori}</span><strong>{d.antal}</strong></div>
          <div className="bar" style={{ width: (d.antal / max) * 100 + '%' }} />
        </div>
      ))}
    </div>
  );
}

export default function App() {
  const [filter, setFilter] = useState('Alla');
  const kategorier = ['Alla', ...TESTDATA.map((d) => d.kategori)];
  const data = useMemo(
    () => (filter === 'Alla' ? TESTDATA : TESTDATA.filter((d) => d.kategori === filter)),
    [filter]
  );
  const total = data.reduce((s, d) => s + d.antal, 0);

  return (
    <div className="wrap">
      <h1>Dashboard</h1>
      <p className="sub">Nyckeltal från intern testdata.</p>

      <div className="grid">
        <div className="card"><div className="kpi">{total}</div><div className="kpi-label">Totalt antal ärenden</div></div>
        <div className="card"><div className="kpi">{data.length}</div><div className="kpi-label">Kategorier i urval</div></div>
      </div>

      <section className="card">
        <div className="row">
          <h2>Per kategori</h2>
          <select value={filter} onChange={(e) => setFilter(e.target.value)} style={{ width: 'auto' }}>
            {kategorier.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </div>
        <BarChart data={data} />
      </section>
    </div>
  );
}
