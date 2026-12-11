import type { GenEvent } from './api';

// Extra steg som organisationens egen AI-modell gör utan att strömma någon text (app-sandbox
// lokal_lyft.py): en byggplan före koden och en kontroll efter. Servern skickar då
// {type:'steg', steg, text}. Utan det här såg användaren köbeskedet eller ingenting i
// en halv minut och trodde att det hängt sig.

export type GenSteg = { steg: string; text: string } | null;

// Stegtexten står kvar tills något nytt syns: token-strömmen, en fil, ett slut eller ett
// fel. 'start' nollar också (nytt bygge). Okända händelser ändrar ingenting.
export function stegEfter(nu: GenSteg, e: GenEvent): GenSteg {
  if (e.type === 'steg') {
    const text = (e.text || '').trim();
    return text ? { steg: e.steg || '', text } : nu;
  }
  if (e.type === 'token' || e.type === 'file' || e.type === 'start'
      || e.type === 'done' || e.type === 'error') {
    return null;
  }
  return nu;
}

// Rubriken där det annars står "Skriver appen".
export function stegRubrik(s: GenSteg): string | null {
  if (!s) return null;
  if (s.steg === 'planerar') return 'Planerar appen';
  if (s.steg === 'granskar') return 'Kontrollerar appen';
  return 'Arbetar med appen';
}
