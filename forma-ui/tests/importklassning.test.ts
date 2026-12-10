// Importera kod och klassningen (LOGG #227, 2026-12-08): "Lägg in den som den är" skickade
// bara appens namn, och Planner-förberedaren blev öppen fast den tar e-post till handläggare.
// Importen ska säga att den är en import, så att servern läser källkodens personfält.
// api.ts drar in Vite-moduler som node:test inte laddar, så kontraktet prövas i källan.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const las = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8');

test('ImportKod skickar importerad: true till startBuild', () => {
  const src = las('../src/components/ImportKod.tsx');
  const anrop = src.slice(src.indexOf('startBuild(id'), src.indexOf('});', src.indexOf('startBuild(id')));
  assert.match(anrop, /importerad:\s*true/);
  // Beskrivningen är fortfarande användarens egna ord, inget påhittat.
  assert.match(anrop, /description:\s*titel/);
});

test('startBuild skickar importerad bara när den är satt', () => {
  const src = las('../src/lib/api.ts');
  assert.match(src, /importerad\?:\s*boolean/);
  assert.match(src, /\.\.\.\(meta\.importerad \? \{ importerad: true \} : \{\}\)/);
});

test('arbetsytans bygge säger inte att det är en import', () => {
  const src = las('../src/components/Workspace.tsx');
  const i = src.indexOf('startBuild(projectId.current');
  assert.ok(i > 0);
  assert.doesNotMatch(src.slice(i, i + 400), /importerad/);
});
