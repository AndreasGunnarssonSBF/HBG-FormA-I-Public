// Lång inklistrad text blir en bilaga (src/lib/inklistrat.ts). Servern bedömer bilagor i
// löptext på faktiska uppgifter, och tabeller (.tsv) ord för ord.

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { KLISTRA_SOM_BILAGA, inklistradBilaga } from '../src/lib/inklistrat.ts';

const sida = 'Omsorg och stöd. Kontakta oss på telefon eller via adressen nedan.\n'.repeat(40);

test('kort text stannar i rutan', () => {
  assert.equal(inklistradBilaga('Bygg en app för lekplatser', [], 100_000), null);
  assert.equal(inklistradBilaga('x'.repeat(KLISTRA_SOM_BILAGA - 1), [], 100_000), null);
});

test('lång text blir en textbilaga, som bedöms som löptext', () => {
  const b = inklistradBilaga(sida, [], 100_000);
  assert.equal(b?.name, 'Inklistrad text.txt');
  assert.equal(b?.chars, sida.trim().length);
  assert.equal(b?.truncated, false);
});

test('en tabell ur Excel blir .tsv och läses fortfarande ord för ord', () => {
  const tabell = 'Namn\tAdress\tTelefon\n' + 'Anna Svensson\tStorgatan 1\t070-1234567\n'.repeat(60);
  assert.equal(inklistradBilaga(tabell, [], 100_000)?.name, 'Inklistrad tabell.tsv');
});

test('flera inklistringar får egna namn', () => {
  assert.equal(inklistradBilaga(sida, ['Inklistrad text.txt'], 100_000)?.name, 'Inklistrad text 2.txt');
});

test('för lång text kapas till budgeten', () => {
  const b = inklistradBilaga(sida, [], 2000);
  assert.equal(b?.chars, 2000);
  assert.equal(b?.truncated, true);
});

test('skrivfältet använder bilagan vid inklistring', () => {
  const src = readFileSync(new URL('../src/components/Landing.tsx', import.meta.url), 'utf8');
  assert.match(src, /onPaste=\{/);
  assert.match(src, /inklistradBilaga\(/);
});
