// Rundturernas berättartext bor i ETT ställe: src/tours.json.
//
// Varför: rösten är förinspelad (OpenAI-TTS via gatewayen) och ligger som mp3-filer per steg.
// Om texten i komponenten och texten som spelades in glider isär säger rösten fel sak. Därför
// läser BÅDE React-komponenterna och inspelningsscriptet (scripts/tour-tts/gen_tts.py) samma
// JSON-fil. Komponenten bidrar bara med det som inte går att uttrycka i JSON: vilket element
// som ska spotlightas (`target`) och vilken sidoeffekt steget har (`onEnter`).
import data from '../tours.json';
import type { TourStep } from '../components/GuidedTour';

interface Narration { titel: string; text: string }
interface TourDef { namn: string; knapp: string; steg: Narration[] }

const TOURS = data as unknown as Record<string, TourDef>;

export type TourId = 'kom-igang' | 'skapa' | 'publicera' | 'ds-admin';

/** Det komponenten fyller i per steg — allt utom texten. */
export type StepExtras = Omit<TourStep, 'title' | 'text'>;

export function tourMeta(id: TourId): TourDef {
  return TOURS[id];
}

/** Förinspelad röst för rundturen: `${audioBase}/tour-<steg>.mp3` (se scripts/tour-tts/). */
export function audioBaseFor(id: TourId): string {
  return `/tour-audio/${id}`;
}

/**
 * Slår ihop berättartexten med stegens targets/sidoeffekter.
 * `extras[i]` hör till steg `i` i tours.json — samma ordning, samma antal.
 * Blir de olika långa är ljudet ur synk, så vi klipper till JSON:ens längd och
 * varnar i konsolen i stället för att tyst spela fel klipp.
 */
export function buildTour(id: TourId, extras: StepExtras[]): TourStep[] {
  const def = TOURS[id];
  if (!def) return [];
  if (extras.length !== def.steg.length) {
    console.warn(
      `[rundtur:${id}] ${extras.length} steg i koden men ${def.steg.length} i tours.json — ` +
        'texten och rösten kan hamna ur synk.',
    );
  }
  return def.steg.map((s, i) => ({ ...(extras[i] ?? {}), title: s.titel, text: s.text, ljud: i }));
}
