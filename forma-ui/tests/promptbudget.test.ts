// Hur arbetsytan räknar promptbudgeten (src/components/Workspace.tsx).
//
// Anmält 2026-10-02: startsidan godtog en lång text, och efter första bygget sa arbetsytan
// "Ditt underlag är för långt — 217,3k tecken av max 200k" på en ENDA mening. Arbetsytan
// räknade hela samtalshistoriken (första texten + appens kod i varje svar) som "ditt
// underlag". Servern räknar bara den nya frågan och kortar historiken själv (app-sandbox
// generate.py, 2026-09-25) — webbläsaren måste räkna likadant.
//
// Statiskt test: attachments.ts importerar utan filändelse (Vite löser det, Node inte),
// så komponentens anrop läses som text i stället för att köras.

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = readFileSync(new URL('../src/components/Workspace.tsx', import.meta.url), 'utf8');
const anrop = src.match(/checkPromptBudget\(([^)]*)\)/g) ?? [];

test('arbetsytan kontrollerar promptbudgeten innan en ändring skickas', () => {
  assert.ok(anrop.length > 0);
});

test('budgeten räknar den nya frågan och dess bilagor — aldrig samtalshistoriken', () => {
  for (const a of anrop) {
    assert.ok(!/history|messages/.test(a), `budgeten får inte räkna samtalshistoriken: ${a}`);
  }
  assert.ok(anrop.some((a) => /\(text,\s*itAttachments,\s*openLane\)/.test(a)), anrop.join(' | '));
});
