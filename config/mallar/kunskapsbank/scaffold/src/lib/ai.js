// FormA(I) AI-proxy: appen anropar ./ai relativt — gateway-nyckeln injiceras serverside
// (lämnar ALDRIG webbläsaren). Embeddings är lokala (formai-embed); inget lämnar servern.
const BASE = './ai';

export async function embed(input) {
  const r = await fetch(`${BASE}/embed`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ input }),
  });
  if (!r.ok) throw new Error('Embed-fel: ' + r.status);
  const d = await r.json();
  return (d.data || []).map((x) => x.embedding);
}

export async function chat(messages, max_tokens = 600) {
  const r = await fetch(`${BASE}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages, max_tokens }),
  });
  if (!r.ok) throw new Error('Chat-fel: ' + r.status);
  const d = await r.json();
  return (d.choices && d.choices[0] && d.choices[0].message && d.choices[0].message.content) || '';
}

// Cosinus-likhet mellan två vektorer (för att hitta de mest relevanta styckena).
export function cosine(a, b) {
  let dot = 0, na = 0, nb = 0;
  for (let i = 0; i < a.length && i < b.length; i++) {
    dot += a[i] * b[i];
    na += a[i] * a[i];
    nb += b[i] * b[i];
  }
  return na && nb ? dot / (Math.sqrt(na) * Math.sqrt(nb)) : 0;
}
