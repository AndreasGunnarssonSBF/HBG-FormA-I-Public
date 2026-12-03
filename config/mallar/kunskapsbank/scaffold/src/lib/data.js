// FormA(I) datalager: pratar med appens ISOLERADE lager via plattformens proxy.
// Nyckeln injiceras serverside — webbläsaren ser den aldrig. Sökväg är relativ ('./data').
const BASE = './data';

function items(res) {
  return Array.isArray(res) ? res : (res.records || res.items || res.data || []);
}

export async function list(collection, params = {}) {
  const qs = new URLSearchParams(params).toString();
  const r = await fetch(`${BASE}/${collection}${qs ? '?' + qs : ''}`);
  if (!r.ok) throw new Error('Kunde inte hämta ' + collection + ': ' + r.status);
  return items(await r.json());
}

export async function create(collection, record) {
  const r = await fetch(`${BASE}/${collection}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(record),
  });
  if (!r.ok) throw new Error('Kunde inte spara: ' + r.status);
  return r.json();
}
