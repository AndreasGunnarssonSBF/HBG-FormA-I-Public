// Inläsning av inklistrad text, kolumnkoppling och byggande/kontroll av kort.
import { toIsoDate } from './dates.js';

// ---- inklistrad text (från Excel = tabbar) eller CSV ----

export function parseDelimited(text) {
  const clean = text.replace(/\r\n?/g, '\n').replace(/\n+$/, '');
  if (!clean.trim()) return [];
  const firstLine = clean.split('\n')[0];
  const delim = firstLine.includes('\t') ? '\t'
    : (firstLine.split(';').length >= firstLine.split(',').length ? ';' : ',');

  const rows = [];
  let row = [];
  let cell = '';
  let quoted = false;
  for (let i = 0; i < clean.length; i++) {
    const ch = clean[i];
    if (quoted) {
      if (ch === '"' && clean[i + 1] === '"') { cell += '"'; i++; }
      else if (ch === '"') quoted = false;
      else cell += ch;
    } else if (ch === '"' && cell === '') quoted = true;
    else if (ch === delim) { row.push(cell); cell = ''; }
    else if (ch === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; }
    else cell += ch;
  }
  row.push(cell);
  rows.push(row);
  return rows;
}

// Första raden med minst två ifyllda celler antas vara rubrikraden.
export function guessHeaderRow(rows) {
  for (let i = 0; i < Math.min(rows.length, 20); i++) {
    if ((rows[i] || []).filter((c) => String(c).trim()).length >= 2) return i;
  }
  return 0;
}

// Gör om rader till { headers, records } utifrån vald rubrikrad.
export function toRecords(rows, headerRow) {
  const head = rows[headerRow] || [];
  const width = Math.max(head.length, ...rows.slice(headerRow + 1).map((r) => (r || []).length));
  const seen = {};
  const headers = Array.from({ length: width }, (_, i) => {
    let h = String(head[i] ?? '').trim() || `Kolumn ${String.fromCharCode(65 + (i % 26))}${i >= 26 ? Math.floor(i / 26) : ''}`;
    if (seen[h]) h = `${h} (${++seen[h]})`; else seen[h] = 1;
    return h;
  });
  const records = rows.slice(headerRow + 1)
    .filter((r) => (r || []).some((c) => String(c ?? '').trim()))
    .map((r) => Object.fromEntries(headers.map((h, i) => [h, String(r[i] ?? '').trim()])));
  // Ta bort helt tomma kolumner
  const used = headers.filter((h) => records.some((rec) => rec[h]));
  return { headers: used, records: records.map((rec) => Object.fromEntries(used.map((h) => [h, rec[h]]))) };
}

// ---- kolumnkoppling ----

export const TOMT_MAPPNING = {
  titel: [], beskrivning: [],
  startdatum: '', forfallodatum: '', ansvarig: '', bucket: '',
  fastStart: '', fastForfallo: '', fastAnsvarig: '', fastBucket: ''
};

const MONSTER = {
  titel: /^(titel|rubrik|uppgift|aktivitet|ärende|arende|åtgärd|atgard|namn|benämning|benamning|beställning|bestallning|ämne|amne)/i,
  beskrivning: /(beskrivning|kommentar|anteckning|detaljer|info|behov|önskemål|onskemal|notering|text)/i,
  startdatum: /(start|från|fran|påbörja|paborja)/i,
  forfallodatum: /(förfall|forfall|deadline|slutdatum|klart|senast|leverans|^datum|till\s*datum|due)/i,
  ansvarig: /(ansvarig|handläggare|handlaggare|utförare|utforare|tilldela|e-?post|mail|kontakt|gis-?are)/i,
  bucket: /(bucket|verksamhet|förvaltning|forvaltning|avdelning|enhet|kategori|grupp|område|omrade)/i
};

export function guessMapping(headers) {
  const m = structuredClone(TOMT_MAPPNING);
  const taken = new Set();
  const pick = (key) => headers.find((h) => !taken.has(h) && MONSTER[key].test(h));
  for (const key of ['forfallodatum', 'startdatum', 'ansvarig', 'bucket']) {
    const h = pick(key);
    if (h) { m[key] = h; taken.add(h); }
  }
  const t = pick('titel');
  if (t) { m.titel = [t]; taken.add(t); }
  else if (headers.length) { const h = headers.find((x) => !taken.has(x)); if (h) { m.titel = [h]; taken.add(h); } }
  m.beskrivning = headers.filter((h) => !taken.has(h) && MONSTER.beskrivning.test(h));
  return m;
}

// ---- kort ----

export const EPOST = /^[^\s@;,]+@[^\s@;,]+\.[a-z]{2,}$/i;

function joinParts(record, cols, withLabels) {
  return cols
    .map((c) => [c, record[c]])
    .filter(([, v]) => v)
    .map(([c, v]) => (withLabels ? `${c}: ${v}` : v));
}

// namnTillEpost: { 'Anna Svensson': 'anna.svensson@kommun.example' }
export function buildCards(records, mapping, namnTillEpost = {}) {
  return records.map((rec, i) => {
    const titel = joinParts(rec, mapping.titel, false).join(' – ');
    const beskrivning = joinParts(rec, mapping.beskrivning, mapping.beskrivning.length > 1).join('\n');
    const start = mapping.startdatum ? rec[mapping.startdatum] : mapping.fastStart;
    const forfallo = mapping.forfallodatum ? rec[mapping.forfallodatum] : mapping.fastForfallo;
    const ansvarRaw = mapping.ansvarig ? rec[mapping.ansvarig] : mapping.fastAnsvarig;
    // Personer utan e-post kan inte tilldelas i Planner. De tas bort från Ansvarig
    // men nämns i beskrivningen, så att informationen inte försvinner.
    const epost = [];
    const okopplade = [];
    for (const p of splitPersons(ansvarRaw)) {
      const e = EPOST.test(p) ? p : namnTillEpost[p];
      if (e && EPOST.test(e)) epost.push(e); else okopplade.push(p);
    }
    const ansvarig = [...new Set(epost)].join(';');
    return {
      id: i + 1,
      med: true,
      Titel: titel,
      Beskrivning: withOkopplade(beskrivning, okopplade),
      okopplade,
      Startdatum: toIsoDate(start) ?? String(start ?? ''),
      Forfallodatum: toIsoDate(forfallo) ?? String(forfallo ?? ''),
      Ansvarig: ansvarig,
      Bucket: mapping.bucket ? rec[mapping.bucket] : mapping.fastBucket,
      kalla: beskrivning
    };
  });
}

export function withOkopplade(text, okopplade = []) {
  if (!okopplade.length) return text;
  return `${text ? `${text}\n\n` : ''}Ansvarig enligt underlaget: ${okopplade.join(', ')}`;
}

export function splitPersons(value) {
  return String(value ?? '').split(/[;,\n]|\soch\s|\s&\s|\//).map((s) => s.trim()).filter(Boolean);
}

// Namn i ansvarig-kolumnen som inte är e-postadresser (behöver översättas).
export function namesWithoutEmail(records, mapping) {
  const src = mapping.ansvarig ? records.map((r) => r[mapping.ansvarig]) : [mapping.fastAnsvarig];
  const set = new Set();
  for (const v of src) for (const p of splitPersons(v)) if (!EPOST.test(p)) set.add(p);
  return [...set].sort((a, b) => a.localeCompare(b, 'sv'));
}

// Returnerar en lista med problem för ett kort (tom = ok).
export function checkCard(k) {
  const fel = [];
  if (!k.Titel.trim()) fel.push('Titel saknas');
  if (k.Titel.length > 255) fel.push('Titeln är längre än 255 tecken');
  for (const f of ['Startdatum', 'Forfallodatum']) {
    if (k[f] && !/^\d{4}-\d{2}-\d{2}$/.test(k[f])) fel.push(`${f === 'Startdatum' ? 'Startdatum' : 'Förfallodatum'} går inte att tolka`);
  }
  if (k.Startdatum && k.Forfallodatum && /^\d/.test(k.Startdatum) && k.Startdatum > k.Forfallodatum) fel.push('Startdatum ligger efter förfallodatum');
  const ogiltiga = splitPersons(k.Ansvarig).filter((p) => !EPOST.test(p));
  if (ogiltiga.length) fel.push(`Inte en e-postadress: ${ogiltiga.join(', ')}`);
  return fel;
}
