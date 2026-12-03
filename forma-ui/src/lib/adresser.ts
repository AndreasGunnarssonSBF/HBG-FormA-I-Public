/**
 * FormA(I):s adresser, härledda ur EN källa.
 *
 * Tjänsterna bor på underdomäner till samma bas: forma, skapa, utbildning, fix,
 * formaapi och n8n. I webbläsaren vet sidan redan vilken domän den serveras
 * från — `skapa.formai.example` ger basen `formai.example` — så vi behöver ingen
 * inställning alls i drift. Det är också det mest robusta: adresserna kan inte
 * hamna i otakt med var appen faktiskt ligger.
 *
 * Ordningen är:
 *   1. VITE_FORMAI_DOMAIN, om den satts vid bygget (för specialfall),
 *   2. värdnamnet sidan serveras från, minus första etiketten,
 *   3. formai.example.
 *
 * Steg 3 slår in i utvecklingsläge (localhost) och i testerna, där det inte
 * finns någon riktig domän att läsa.
 *
 * Skriv aldrig in en adress rakt i en komponent igen — importera härifrån.
 */

function harledDoman(): string {
  const fran = (import.meta as unknown as { env?: Record<string, string> }).env
    ?.VITE_FORMAI_DOMAIN;
  if (fran && fran.trim()) return fran.trim().replace(/^\.+|\.+$/g, '');

  try {
    const vard = window.location.hostname;
    // En riktig värd har minst tre etiketter (skapa.formai.example). "localhost",
    // en IP-adress eller "example.com" rakt av faller igenom till reservvärdet
    // — där finns ingen FormA(I)-underdomän att skala bort.
    const delar = vard.split('.');
    if (delar.length >= 3 && !/^\d+$/.test(delar[delar.length - 1])) {
      return delar.slice(1).join('.');
    }
  } catch {
    /* ingen window (test, serverrendering) — reservvärdet gäller */
  }
  return 'formai.example';
}

export const DOMAN = harledDoman();

/** https://<värd>.<domän> — utan avslutande snedstreck. */
export const url = (vard: string) => `https://${vard}.${DOMAN}`;

export const FORMA = url('forma');            // huvudingången, säkra miljön
export const SKAPA = url('skapa');            // öppna miljön (eget GUI)
export const UTBILDNING = url('utbildning');  // utbildningstjänsten
export const FIX = url('fix');                // AI-felfixaren
export const FORMAAPI = url('formaapi');      // publika API:et
export const N8N = url('n8n');                // automationen
