// AI-stöd via plattformens ./ai/chat. Appen är klassad "personuppgift", så FormA(I)
// kör alltid organisationens lokala modell. Ansvarig-kolumnen skickas aldrig till AI:n, och
// e-postadresser och telefonnummer i fritext maskas innan något skickas.

const TIMEOUT_MS = 150000;

export class AiError extends Error {}

async function askAi(system, user, maxTokens = 2048) {
  const body = JSON.stringify({
    temperature: 0.1,
    max_tokens: maxTokens,
    reasoning_effort: 'none',
    messages: [{ role: 'system', content: system }, { role: 'user', content: user }]
  });
  for (let forsok = 1; ; forsok++) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    let res;
    try {
      res = await fetch('./ai/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, signal: controller.signal });
    } catch (e) {
      if (forsok < 2) continue;
      throw new AiError(e?.name === 'AbortError' ? 'AI-tjänsten svarade inte i tid. Försök igen.' : 'Kunde inte nå AI-tjänsten.');
    } finally {
      clearTimeout(timer);
    }
    if ([502, 503, 504].includes(res.status) && forsok < 2) continue;
    const data = await res.json().catch(() => ({}));
    if (res.status === 404) throw new AiError('AI finns bara när appen körs i FormA(I).');
    if (res.status === 429) throw new AiError('AI-tjänsten är belastad. Vänta en minut och försök igen.');
    if (!res.ok) throw new AiError(`AI-tjänsten svarade med fel (${res.status}).`);
    const text = String(data?.choices?.[0]?.message?.content || '').replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
    if (!text || data?.choices?.[0]?.finish_reason === 'length') throw new AiError('För långt svar');
    return text;
  }
}

export function parseJson(text) {
  const cleaned = text.replace(/^```(?:json)?\s*/i, '').replace(/```\s*$/, '');
  const start = cleaned.search(/[[{]/);
  if (start < 0) throw new AiError('AI:n svarade inte med data.');
  const open = cleaned[start];
  const end = cleaned.lastIndexOf(open === '[' ? ']' : '}');
  try {
    return JSON.parse(cleaned.slice(start, end + 1));
  } catch {
    throw new AiError('AI:ns svar gick inte att läsa.');
  }
}

export function mask(text) {
  return String(text ?? '')
    .replace(/[^\s@;,<>]+@[^\s@;,<>]+\.[a-z]{2,}/gi, '[e-post]')
    .replace(/(\+46|\b0)[\d\s-]{7,}\d/g, '[telefon]');
}

// Föreslå kolumnkoppling utifrån rubrikerna (inga cellvärden skickas).
export async function suggestMapping(headers) {
  const system = 'Du hjälper till att koppla kolumner i ett Excel-ark till fält på kort i Microsoft Planner. ' +
    'Svara ENDAST med JSON: {"titel":[...],"beskrivning":[...],"startdatum":"","forfallodatum":"","ansvarig":"","bucket":""}. ' +
    'Använd bara exakta kolumnnamn från listan. titel = en eller två kolumner som tillsammans blir en kort rubrik. ' +
    'beskrivning = kolumner med övrig nyttig information. Lämna "" när ingen kolumn passar. En kolumn får bara användas en gång.';
  const result = parseJson(await askAi(system, `Kolumner: ${JSON.stringify(headers)}`, 600));
  const ok = (h) => headers.includes(h);
  const one = (v) => (ok(v) ? v : '');
  const many = (v) => (Array.isArray(v) ? v.filter(ok) : ok(v) ? [v] : []);
  return {
    titel: many(result.titel),
    beskrivning: many(result.beskrivning),
    startdatum: one(result.startdatum),
    forfallodatum: one(result.forfallodatum),
    ansvarig: one(result.ansvarig),
    bucket: one(result.bucket)
  };
}

// Förbättra en grupp kort: tydlig titel, kort beskrivning och checklista.
// cards: [{ id, Titel, kalla }] → [{ id, titel, beskrivning, checklista }]
export async function improveCards(cards, { egenInstruktion = '' } = {}) {
  const system = 'Du skriver uppgiftskort för Microsoft Planner åt GIS-enheten på Stadsbyggnadsförvaltningen i Exempelby kommun. ' +
    'För varje kort: skriv en tydlig titel (högst 80 tecken, börja med det viktigaste, behåll namn på verksamheter och system), ' +
    'en beskrivning på 1–3 meningar i klarspråk som bara bygger på underlaget, och en checklista med 2–5 konkreta steg. ' +
    'Hitta aldrig på datum, personer eller fakta som inte står i underlaget. ' +
    (egenInstruktion ? `Extra instruktion från användaren: ${egenInstruktion} ` : '') +
    'Svara ENDAST med en JSON-lista: [{"id":1,"titel":"...","beskrivning":"...","checklista":["..."]}].';
  const user = JSON.stringify(cards.map((c) => ({ id: c.id, titel: mask(c.Titel).slice(0, 300), underlag: mask(c.kalla).slice(0, 1500) })));
  const result = parseJson(await askAi(system, user));
  const list = Array.isArray(result) ? result : result.kort || result.cards || [];
  return list
    .filter((r) => r && cards.some((c) => c.id === Number(r.id)))
    .map((r) => ({
      id: Number(r.id),
      titel: String(r.titel || '').trim().slice(0, 255),
      beskrivning: String(r.beskrivning || '').trim(),
      checklista: Array.isArray(r.checklista) ? r.checklista.map((x) => String(x).trim()).filter(Boolean).slice(0, 8) : []
    }));
}
