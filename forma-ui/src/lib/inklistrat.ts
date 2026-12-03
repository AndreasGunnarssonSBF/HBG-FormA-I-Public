// Lång inklistrad text blir en bilaga (beslut 2026-11-11).
//
// En webbsida eller ett styrdokument som klistrades in i skrivfältet lästes ord för ord som
// appens beskrivning: 99 öppna sidor från kommun.example fastnade på "adress", "telefon" och
// "hälsa". Samma sidor som bifogad fil var öppna, eftersom underlag i löptext bedöms på faktiska
// uppgifter (policy/app/classification.py). Bara webbläsaren vet vad som klistrades in och vad
// som skrevs. Därför sker uppdelningen här och inte på servern.
//
// Inga importer, så att modulen kan provas med node --test.

/** Från så här många tecken läggs inklistrad text som bilaga i stället för i rutan. */
export const KLISTRA_SOM_BILAGA = 1500;

export interface InklistradBilaga {
  name: string;
  text: string;
  chars: number;
  truncated: boolean;
}

/** Ser texten ut som en tabell (inklistrat ur Excel)? Då ska den läsas som en tabell, ord för ord. */
export function arTabell(text: string): boolean {
  const rader = text.split(/\r?\n/).filter((r) => r.trim());
  return rader.length >= 3 && rader.filter((r) => r.includes('\t')).length >= rader.length * 0.6;
}

/**
 * Bilagan för en inklistring, eller null om texten är så kort att den hör hemma i rutan.
 * `upptagna` är namnen på bilagorna som redan finns, så att två inklistringar inte krockar.
 */
export function inklistradBilaga(text: string, upptagna: string[], maxTecken: number): InklistradBilaga | null {
  const ren = text.replace(/\r\n/g, '\n').trim();
  if (ren.length < KLISTRA_SOM_BILAGA) return null;
  const tabell = arTabell(ren);
  const bas = tabell ? 'Inklistrad tabell' : 'Inklistrad text';
  const andelse = tabell ? '.tsv' : '.txt';
  let namn = `${bas}${andelse}`;
  for (let i = 2; upptagna.includes(namn); i++) namn = `${bas} ${i}${andelse}`;
  const kapad = ren.length > maxTecken;
  const innehall = kapad ? ren.slice(0, maxTecken) : ren;
  return { name: namn, text: innehall, chars: innehall.length, truncated: kapad };
}
