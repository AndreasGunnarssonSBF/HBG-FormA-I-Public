// SVG som bilaga (2026-10-13): läses som text, inbäddade binärbilder rensas bort.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { arSvg, rensaSvg } from '../src/lib/svg.ts';

const LOGGA = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="#0b6"/></svg>';

test('svg känns igen på ändelse och på typ', () => {
  assert.equal(arSvg('logga.SVG'), true);
  assert.equal(arSvg('ritning', 'image/svg+xml'), true);
  assert.equal(arSvg('foto.png', 'image/png'), false);
});

test('ren svg passerar orörd', () => {
  assert.equal(rensaSvg(LOGGA), LOGGA);
});

test('inbäddad base64-bild tas bort och det sägs ut', () => {
  const tung = `<svg><image href="data:image/png;base64,${'iVBORw0KGgo'.repeat(5000)}"/>${LOGGA}</svg>`;
  const ut = rensaSvg(tung);
  assert.ok(ut.length < 1000, `för lång: ${ut.length}`);
  assert.match(ut, /1 inbäddad\(e\) bild\(er\) togs bort/);
  assert.ok(ut.includes('<circle cx="5"'), 'vektorformerna ska vara kvar');
});
