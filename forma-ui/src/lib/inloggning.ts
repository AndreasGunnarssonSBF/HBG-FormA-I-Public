// Utgången inloggning (2026-12-07). SSO-cookien lever 8 h (deploy/sso/oauth2-proxy.cfg).
// En flik som stått öppen längre än så har ingen giltig session kvar, och då svarar
// Traefik på VARJE anrop med en omdirigering till inloggningen. fetch följer den till
// Microsofts inloggningssida, som CSP (connect-src 'self') och CORS stoppar — anropet
// kastar ett TypeError. api.ts tolkade det som "Kunde inte nå servern.", och användaren
// trodde att knappen (t.ex. "Gör privat") var trasig. Servern var uppe hela tiden.
//
// Här känner vi igen fallet: när ett anrop till vår egen server kastar, frågar vi
// /profil med redirect: 'manual'. Svarar den med en omdirigering är det inloggningen
// som gått ut, inte nätet. Då sätts en flagga som bannern i App.tsx lyssnar på, och
// felmeddelandena i api.ts säger det som faktiskt hänt.

export const UTLOGGAD_TEXT = 'Din inloggning har gått ut. Logga in igen och försök på nytt.';
export const NATFEL_TEXT = 'Kunde inte nå servern.';

type Fetch = typeof fetch;

let utloggad = false;
const lyssnare = new Set<(u: boolean) => void>();

export function arUtloggad(): boolean {
  return utloggad;
}

export function lyssnaPaUtloggning(fn: (u: boolean) => void): () => void {
  lyssnare.add(fn);
  return () => { lyssnare.delete(fn); };
}

export function markeraUtloggad(): void {
  if (utloggad) return;
  utloggad = true;
  for (const fn of lyssnare) fn(true);
}

/** Endast för tester. */
export function _aterstall(): void {
  utloggad = false;
  lyssnare.clear();
}

/** Felmeddelandet när ett anrop inte gick fram: säger "logga in igen" om det var det. */
export function natfel(): string {
  return utloggad ? UTLOGGAD_TEXT : NATFEL_TEXT;
}

/** true när servern svarar med en omdirigering (= SSO-sessionen är borta). Ett nätfel
 *  eller ett vanligt svar ger false: då vet vi inget, och då ska inget påstås. */
export async function sessionenArBorta(f: Fetch, sond = '/profil'): Promise<boolean> {
  try {
    const r = await f(sond, { redirect: 'manual', cache: 'no-store', credentials: 'same-origin' });
    return r.type === 'opaqueredirect' || r.status === 401 || (r.status >= 300 && r.status < 400);
  } catch {
    return false;
  }
}

function arAvbrutet(e: unknown): boolean {
  return typeof e === 'object' && e !== null && (e as { name?: string }).name === 'AbortError';
}

function samOrigin(input: RequestInfo | URL, origin: string): boolean {
  try {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    return new URL(url, origin).origin === origin;
  } catch {
    return false;
  }
}

/** Lindar in fetch: ett anrop till egen origin som kastar följs av en kontroll av
 *  inloggningen innan felet går vidare. Felet kastas alltid vidare oförändrat — det
 *  här ändrar bara vad flaggan säger, aldrig vad anroparen får. */
export function lindaFetch(orig: Fetch, origin: string): Fetch {
  const lindad = async (input: RequestInfo | URL, init?: RequestInit) => {
    try {
      return await orig(input, init);
    } catch (e) {
      if (!utloggad && !arAvbrutet(e) && samOrigin(input, origin) && (await sessionenArBorta(orig))) {
        markeraUtloggad();
      }
      throw e;
    }
  };
  return lindad as Fetch;
}

let installerad = false;

/** Körs en gång vid start (App.tsx). Kollar också när fliken blir synlig igen — det är
 *  då en gammal flik plockas fram, och då ska bannern synas innan man klickar något. */
export function installeraInloggningsvakt(): void {
  if (installerad || typeof window === 'undefined') return;
  installerad = true;
  const orig = window.fetch.bind(window);
  window.fetch = lindaFetch(orig, window.location.origin);
  let senast = 0;
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'visible' || utloggad) return;
    if (Date.now() - senast < 60_000) return;
    senast = Date.now();
    void sessionenArBorta(orig).then((borta) => { if (borta) markeraUtloggad(); });
  });
}
