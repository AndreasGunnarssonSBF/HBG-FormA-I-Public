// Kommunprofilen (paketeringen fas 1b, 2026-12-03): organisationens namn, ort, mejldomän och
// logotyp läses från /profil när sidan körs – inte vid bygget – så att samma image fungerar
// för alla kommuner. Källan är policy (FORMAI_ORG_* i .env och config/profil/).
//
// Senaste svaret sparas i localStorage så att namnet står där direkt vid nästa laddning i
// stället för att blinka fram. Paletten kommer separat som /profil/palett.css (index.html).
import { useSyncExternalStore } from 'react';

export type Profil = {
  namn: string;
  genitiv: string;
  ort: string;
  mejldoman: string;
  logotyp: string | null;
  /** Öppna spårets modell (FORMAI_OPEN_MODEL); null = gränssnittets standard. */
  oppenModell: string | null;
};

const NYCKEL = 'formai-profil';
export const NEUTRAL: Profil = { namn: '', genitiv: '', ort: '', mejldoman: 'exempel.se', logotyp: null, oppenModell: null };

/** Godtar bara rätt form; logotypen måste vara en egen sökväg under /profil/. */
export function tolka(data: unknown): Profil | null {
  if (!data || typeof data !== 'object') return null;
  const d = data as Record<string, unknown>;
  const str = (k: string) => (typeof d[k] === 'string' ? (d[k] as string) : '');
  if (!str('namn')) return null;
  const logo = str('logotyp');
  return {
    namn: str('namn'),
    genitiv: str('genitiv') || str('namn'),
    ort: str('ort'),
    mejldoman: str('mejldoman') || NEUTRAL.mejldoman,
    logotyp: /^\/profil\/[a-z0-9._-]+$/i.test(logo) ? logo : null,
    oppenModell: /^[a-z0-9][a-z0-9._:/-]{0,63}$/i.test(str('oppen_modell')) ? str('oppen_modell') : null,
  };
}

function lasCache(): Profil | null {
  try {
    return tolka(JSON.parse(localStorage.getItem(NYCKEL) || 'null'));
  } catch {
    return null;
  }
}

let aktuell: Profil = (typeof localStorage !== 'undefined' && lasCache()) || NEUTRAL;
const lyssnare = new Set<() => void>();
let hamtad = false;

export function hamtaProfil(): void {
  if (hamtad || typeof fetch === 'undefined') return;
  hamtad = true;
  fetch('/profil', { credentials: 'same-origin' })
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      const p = tolka(data);
      if (!p) return;
      aktuell = p;
      try {
        localStorage.setItem(NYCKEL, JSON.stringify(p));
      } catch {
        /* privat läge: då blinkar namnet bara fram */
      }
      lyssnare.forEach((f) => f());
    })
    .catch(() => {});
}

function prenumerera(f: () => void) {
  lyssnare.add(f);
  hamtaProfil();
  return () => lyssnare.delete(f);
}

export function useProfil(): Profil {
  return useSyncExternalStore(prenumerera, () => aktuell, () => aktuell);
}

/** "FormA(I) – Exempelby kommun", eller bara "FormA(I)" utan profil. */
export function titel(forst: string, p: Profil): string {
  return p.namn ? `${forst} – ${p.namn}` : forst;
}
