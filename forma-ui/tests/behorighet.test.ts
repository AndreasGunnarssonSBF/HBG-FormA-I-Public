import { test } from 'node:test';
import assert from 'node:assert/strict';
import { REGLER, visarFlerAnForut, giltigtSamlingsnamn, giltigEpost, regelNamn } from '../src/lib/behorighet.ts';

test('alla sex regler från servern har en text', () => {
  assert.deepEqual(REGLER.map((r) => r.id), ['delad', 'alla_laser_egna_andrar', 'alla_laser_roller_andrar', 'egna', 'inlamning', 'bara_roller']);
  assert.match(regelNamn('hittepa'), /Okänd/);
});

test('bekräftelse krävs när fler får se andras poster', () => {
  assert.equal(visarFlerAnForut('egna', 'delad'), true);
  assert.equal(visarFlerAnForut('inlamning', 'alla_laser_egna_andrar'), true);
  assert.equal(visarFlerAnForut('delad', 'egna'), false);       // strängare: direkt
  assert.equal(visarFlerAnForut('egna', 'inlamning'), false);   // fortfarande dolt
  assert.equal(visarFlerAnForut('delad', 'alla_laser_egna_andrar'), false);
  assert.equal(visarFlerAnForut('bara_roller', 'alla_laser_roller_andrar'), true); // alla får läsa
  assert.equal(visarFlerAnForut('delad', 'alla_laser_roller_andrar'), false);
});

test('samlingsnamn och e-post kontrolleras innan något skickas', () => {
  assert.equal(giltigtSamlingsnamn('bokningar'), true);
  assert.equal(giltigtSamlingsnamn('_files'), false);
  assert.equal(giltigtSamlingsnamn('a/b'), false);
  assert.equal(giltigEpost('anna.svensson@exempelby.se'), true);
  assert.equal(giltigEpost('anna'), false);
});
