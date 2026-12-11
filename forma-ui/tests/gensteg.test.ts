import { test } from 'node:test';
import assert from 'node:assert/strict';
import { stegEfter, stegRubrik, type GenSteg } from '../src/lib/gensteg.ts';

// Samma händelser som app-sandbox generate.py skickar runt lokal_lyft.py:
// start → steg(planerar) → token … → steg(granskar) → [token] → file … → done.

const PLAN = { type: 'steg', steg: 'planerar', text: 'AI:n planerar appen.' } as const;
const KONTROLL = { type: 'steg', steg: 'granskar', text: 'AI:n kontrollerar appen.' } as const;

test('stegtexten visas från steg-händelsen tills token-strömmen börjar', () => {
  let s: GenSteg = stegEfter(null, { type: 'start', model: 'x', klass: 'intern' });
  assert.equal(s, null);
  s = stegEfter(s, PLAN);
  assert.deepEqual(s, { steg: 'planerar', text: 'AI:n planerar appen.' });
  assert.equal(stegRubrik(s), 'Planerar appen');
  s = stegEfter(s, { type: 'queue', message: 'Du står i kö.' });
  assert.equal(s?.steg, 'planerar');
  s = stegEfter(s, { type: 'token', text: 'Här' });
  assert.equal(s, null);
});

test('kontrollen efter koden försvinner när filerna kommer, eller vid slut och fel', () => {
  const s = stegEfter(null, KONTROLL);
  assert.equal(stegRubrik(s), 'Kontrollerar appen');
  assert.equal(stegEfter(s, { type: 'file', path: 'src/App.jsx', content: '' }), null);
  assert.equal(stegEfter(s, { type: 'done' }), null);
  assert.equal(stegEfter(s, { type: 'error', message: 'fel' }), null);
});

test('steg utan text och okända händelser ändrar ingenting', () => {
  const s = stegEfter(null, PLAN);
  assert.equal(stegEfter(s, { type: 'steg', steg: 'granskar', text: '  ' }), s);
  assert.equal(stegEfter(s, { type: 'framtida' } as never), s);
  assert.equal(stegRubrik(null), null);
  assert.equal(stegRubrik({ steg: 'nytt-steg', text: 't' }), 'Arbetar med appen');
});
