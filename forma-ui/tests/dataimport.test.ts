// CSV-importen (2026-11-23): samlingens namn ur filnamnet och teckenkodningen från Excel.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { avkoda, samlingFranFilnamn } from '../src/lib/dataimport.ts';

test('samlingens namn ur filnamnet (Supabase, Base44, Excel)', () => {
  assert.equal(samlingFranFilnamn('rapporter_rows.csv'), 'rapporter');
  assert.equal(samlingFranFilnamn('Felanmalan_export (1).csv'), 'Felanmalan');
  assert.equal(samlingFranFilnamn('Bokningar höst.csv'), 'Bokningar_host');
});

test('CSV från Excel i Windows-1252 avkodas med å, ä och ö', () => {
  const latin1 = new Uint8Array([0x70, 0x6c, 0x61, 0x74, 0x73, 0x0a, 0x52, 0x61, 0x6d, 0x6c, 0xf6, 0x73, 0x61]);
  assert.equal(avkoda(latin1.buffer), 'plats\nRamlösa');
  assert.equal(avkoda(new TextEncoder().encode('plats\nRamlösa').buffer as ArrayBuffer), 'plats\nRamlösa');
});
