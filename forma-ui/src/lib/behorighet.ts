// Behörighet per post (steg 2, 2026-11-20): texterna och reglerna som fliken Behörighet
// i Mina appar visar. Låsen sitter i servern (app-sandbox/app/behorighet.py); det här är
// bara hur reglerna förklaras för ägaren och när en ändring kräver en bekräftelse.

export type Regel = 'delad' | 'alla_laser_egna_andrar' | 'alla_laser_roller_andrar' | 'egna' | 'inlamning' | 'bara_roller';

export const REGLER: { id: Regel; namn: string; kort: string; lang: string }[] = [
  {
    id: 'delad',
    namn: 'Alla ser och ändrar allt',
    kort: 'Som förut',
    lang: 'Alla som kommer in i appen ser, lägger till, ändrar och tar bort alla poster.',
  },
  {
    id: 'alla_laser_egna_andrar',
    namn: 'Alla ser allt, var och en ändrar sitt',
    kort: 'Ändra bara egna',
    lang: 'Alla ser alla poster, men bara den som skapade en post (och roller som får hantera) kan ändra eller ta bort den.',
  },
  {
    id: 'alla_laser_roller_andrar',
    namn: 'Alla ser allt, bara roller ändrar',
    kort: 'Bara roller skriver',
    lang: 'Alla som kommer in i appen läser allt, men bara roller som får hantera lägger till, ändrar och tar bort. Passar texter som några få redaktörer sköter.',
  },
  {
    id: 'egna',
    namn: 'Var och en ser bara sitt',
    kort: 'Bara egna',
    lang: 'Var och en ser och ändrar bara sina egna poster. Roller som får se alla ser allt, till exempel en handläggare.',
  },
  {
    id: 'inlamning',
    namn: 'Inlämning (som ett formulär)',
    kort: 'Inlämning',
    lang: 'Alla kan lämna in, men bara roller som får se alla kan läsa det som lämnats in. Den som lämnat in ser inte ens sitt eget efteråt.',
  },
  {
    id: 'bara_roller',
    namn: 'Bara personer med en roll',
    kort: 'Bara roller',
    lang: 'Bara personer med en roll kommer åt samlingen. Roller som får se alla läser, roller som får hantera lägger till och ändrar.',
  },
];

export const regelNamn = (r: string): string => REGLER.find((x) => x.id === r)?.namn ?? `Okänd regel (${r})`;

/** Regler där en vanlig användare inte ser andras poster. Samma lista som DOLJER_ANDRAS i servern. */
const DOLJER_ANDRAS: string[] = ['egna', 'inlamning', 'bara_roller'];

/** Blir fler personer i stånd att se andras poster? Då ska ägaren bekräfta först (planen A3.6). */
export function visarFlerAnForut(fran: string, till: string): boolean {
  return DOLJER_ANDRAS.includes(fran) && !DOLJER_ANDRAS.includes(till);
}

/** Samlingens namn som det skrivs i appens kod: bokstäver, siffror, - och _ (inte inledande _). */
export function giltigtSamlingsnamn(namn: string): boolean {
  return /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(namn);
}

export function giltigEpost(e: string): boolean {
  return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(e.trim());
}
