// B8-observability (frontend). Skickar fel till servern (/clientlog) så att de inte
// försvinner spårlöst — beslut 2026-06-26: flippa forma→forma-ui direkt men bygg in
// tydliga loggar. Fire-and-forget och kastar ALDRIG (får aldrig störa UI:t).
//
// Användaren får ett vänligt svenskt meddelande på annat håll; detta är bara
// teknisk rapportering till driften (server-side logg + admin /obs-överblick).

const API_BASE: string = (import.meta as any).env?.VITE_API_BASE ?? '';

export interface ClientErrorExtra {
  app_id?: string;
  level?: 'error' | 'warn' | 'info';
}

export function reportError(context: string, err: unknown, extra: ClientErrorExtra = {}): void {
  try {
    const message = err instanceof Error ? err.message : String(err);
    const stack = err instanceof Error ? err.stack : undefined;
    // "Skicka till Fixa" (fixa-knapp.js, laddas i index.html): ett fel här är ett problem
    // användaren har märkt — då visas knappen, med felet ifyllt. Info-nivå visar ingen knapp.
    if ((extra.level || 'error') !== 'info' && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('fixa:fel', {
        detail: { context, message: (message || '').slice(0, 500), stack: (stack || '').slice(0, 600) },
      }));
    }
    const body = JSON.stringify({
      context,
      message: (message || '').slice(0, 600),
      stack: (stack || '').slice(0, 1500),
      url: typeof location !== 'undefined' ? location.href : '',
      level: extra.level || 'error',
      app_id: extra.app_id,
    });
    const url = `${API_BASE}/clientlog`;
    // sendBeacon överlever sid-navigering/stängning; fallback fetch med keepalive.
    if (typeof navigator !== 'undefined' && navigator.sendBeacon) {
      navigator.sendBeacon(url, new Blob([body], { type: 'application/json' }));
    } else {
      fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body,
        keepalive: true,
      }).catch(() => {});
    }
  } catch {
    /* aldrig kasta — observability får inte störa appen */
  }
}

// Gammal flik + ny driftsättning = död sida. index.html serveras med `no-store`, men en
// flik som redan ligger öppen behåller sin kod-karta: när vi driftsätter får chunkarna nya
// hashar och de gamla filerna försvinner. Nästa klick som lazy-laddar en vy ("Mina appar",
// arbetsytan) får då 404 och INGENTING händer — sidan ser bara ut att hänga. Det drabbade
// en testbyggarsession 2026-09-09: knappar slutade svara mitt i ett bygge.
//
// Vi laddar om sidan EN gång när det händer (flaggat i sessionStorage så en trasig
// driftsättning inte kan skapa en omladdningsloop). Reload hämtar färsk index.html tack
// vare no-store → rätt chunk-hashar → fliken lever igen.
const STALE_RE = /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module/i;
const RELOAD_FLAG = 'formai:stale-chunk-reload';

export function laddaOmVidGammalChunk(err: unknown): void {
  const message = err instanceof Error ? err.message : String(err ?? '');
  if (!STALE_RE.test(message)) return;
  try {
    if (sessionStorage.getItem(RELOAD_FLAG)) return; // redan försökt → låt felet synas
    sessionStorage.setItem(RELOAD_FLAG, String(Date.now()));
  } catch {
    return; // utan sessionStorage kan vi inte garantera engångs → avstå hellre än loopa
  }
  location.reload();
}

// Kvittera att den nya koden laddade: nästa gamla chunk får ladda om igen.
export function rensaStaleChunkFlagga(): void {
  try {
    sessionStorage.removeItem(RELOAD_FLAG);
  } catch {
    /* strunt samma */
  }
}

// Fånga oväntade globala fel + obehandlade promise-rejektioner en gång per laddning.
let _installed = false;
export function installGlobalErrorReporting(): void {
  if (_installed || typeof window === 'undefined') return;
  _installed = true;
  window.addEventListener('error', (e) => {
    reportError('window.onerror', e.error ?? e.message);
    laddaOmVidGammalChunk(e.error ?? e.message);
  });
  window.addEventListener('unhandledrejection', (e) => {
    const reason = (e as PromiseRejectionEvent).reason;
    reportError('unhandledrejection', reason);
    laddaOmVidGammalChunk(reason);
  });
}
