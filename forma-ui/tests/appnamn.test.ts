import { test } from 'node:test';
import assert from 'node:assert/strict';
import { APPNAMN_MAX, rensaAppnamn, appnamnFel, arNyttNamn, namnForBygge } from '../src/lib/appnamn.ts';

// Samma regler som servern (app-sandbox manage.py: _rensa_titel, TITEL_MAX = 80).

test('blanksteg i början och slutet och dubbla mellanslag tas bort', () => {
  assert.equal(rensaAppnamn('  Min   app\n'), 'Min app');
  assert.equal(rensaAppnamn('\tBokning\trum '), 'Bokning rum');
  assert.equal(rensaAppnamn(''), '');
});

test('tomt och för långt namn ger ett fel, ett vanligt namn inget', () => {
  assert.match(appnamnFel('   ') ?? '', /Skriv ett namn/);
  assert.match(appnamnFel('x'.repeat(APPNAMN_MAX + 1)) ?? '', /högst 80 tecken/);
  assert.equal(appnamnFel('x'.repeat(APPNAMN_MAX)), null);
  assert.equal(appnamnFel('  Nytt namn  '), null);
});

test('inget anrop när fältet avbryts eller namnet är detsamma', () => {
  assert.equal(arNyttNamn(null, 'Min app'), false);
  assert.equal(arNyttNamn('Min app', 'Min app'), false);
  assert.equal(arNyttNamn('  Min   app ', 'Min app'), false);
  assert.equal(arNyttNamn('Min nya app', 'Min app'), true);
  assert.equal(arNyttNamn('', 'Min app'), true);   // tomt → felet visas, inget tyst avbrott
});

test('Bygg-fliken tar registrets namn när det finns ett riktigt namn', () => {
  // Namnet byttes i Mina appar efter att fliken öppnades.
  assert.equal(namnForBygge('Nytt namn', 'app-1', 'Gammalt namn'), 'Nytt namn');
  // Ingen app i registret än (första bygget), eller inget svar.
  assert.equal(namnForBygge(null, 'app-1', 'Flikens namn'), 'Flikens namn');
  assert.equal(namnForBygge('  ', 'app-1', 'Flikens namn'), 'Flikens namn');
  // Bara id:t som namn – rått eller genom safe_name – räknas inte som ett namn.
  assert.equal(namnForBygge('app-1', 'app-1', 'Flikens namn'), 'Flikens namn');
  assert.equal(namnForBygge('min.app', 'min.app', 'Flikens namn'), 'Flikens namn');
  assert.equal(namnForBygge('min_app', 'min.app', 'Flikens namn'), 'Flikens namn');
});
