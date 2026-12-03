// Kommunprofilen (paketeringen fas 1b, 2026-12-03): svaret från /profil tolkas strikt.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { NEUTRAL, tolka, titel } from '../src/lib/profil.ts';

test('en riktig profil går igenom', () => {
  const p = tolka({ namn: 'Exempelby kommun', genitiv: 'Exempelby kommuns', ort: 'Exempelby',
    mejldoman: 'exempelby.se', logotyp: '/profil/logotyp.svg' });
  assert.deepEqual(p, { namn: 'Exempelby kommun', genitiv: 'Exempelby kommuns', ort: 'Exempelby',
    mejldoman: 'exempelby.se', logotyp: '/profil/logotyp.svg', oppenModell: null });
});

test('öppna spårets modell följer med bara i rätt form', () => {
  assert.equal(tolka({ namn: 'X', oppen_modell: 'formai-coder' })?.oppenModell, 'formai-coder');
  assert.equal(tolka({ namn: 'X', oppen_modell: 'qwen3:4b' })?.oppenModell, 'qwen3:4b');
  for (const fel of ['', ' x', '<script>', 'a'.repeat(65), 42]) {
    assert.equal(tolka({ namn: 'X', oppen_modell: fel })?.oppenModell, null, String(fel));
  }
});

test('utan namn eller med fel form blir det ingen profil', () => {
  assert.equal(tolka(null), null);
  assert.equal(tolka('Exempelby'), null);
  assert.equal(tolka({ namn: 42 }), null);
});

test('logotypen måste ligga under /profil/', () => {
  for (const logotyp of ['https://annan.example/x.svg', '//annan.example/x.svg',
    'javascript:alert(1)', '/profil/../apps', '/app/x/logo.svg']) {
    assert.equal(tolka({ namn: 'X', logotyp })?.logotyp, null, logotyp);
  }
  assert.equal(tolka({ namn: 'X' })?.mejldoman, NEUTRAL.mejldoman);
});

test('titeln har namnet bara när profilen har ett', () => {
  assert.equal(titel('FormA(I)', { ...NEUTRAL, namn: 'Exempelby kommun' }), 'FormA(I) – Exempelby kommun');
  assert.equal(titel('FormA(I)', NEUTRAL), 'FormA(I)');
});
