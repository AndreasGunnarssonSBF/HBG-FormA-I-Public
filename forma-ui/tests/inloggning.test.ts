// Utgången inloggning (2026-12-07): "Gör privat" visade "Kunde inte nå servern." fast
// det var SSO-sessionen som gått ut. Fetch-vakten ska skilja de två fallen åt.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import {
  _aterstall, arUtloggad, lindaFetch, lyssnaPaUtloggning, natfel, sessionenArBorta,
  NATFEL_TEXT, UTLOGGAD_TEXT,
} from '../src/lib/inloggning.ts';

const ORIGIN = 'https://forma.exempel.se';

// Ett riktigt anrop som kastar (som när fetch följer omdirigeringen till Microsoft),
// och en sond (/profil med redirect: 'manual') som svarar som servern gör.
function falskFetch(sond: 'omdirigering' | 'ok' | 'nere') {
  const anrop: { url: string; init?: RequestInit }[] = [];
  const f = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    anrop.push({ url, init });
    if (init?.redirect === 'manual') {
      if (sond === 'nere') throw new TypeError('Failed to fetch');
      if (sond === 'omdirigering') return { type: 'opaqueredirect', status: 0 } as Response;
      return { type: 'basic', status: 200 } as Response;
    }
    throw new TypeError('Failed to fetch');
  }) as typeof fetch;
  return { f, anrop };
}

beforeEach(() => _aterstall());

test('omdirigering vid sonden = utloggad, och felet kastas vidare oförändrat', async () => {
  const { f } = falskFetch('omdirigering');
  let hord = false;
  lyssnaPaUtloggning(() => { hord = true; });
  await assert.rejects(lindaFetch(f, ORIGIN)('/appar/app-1/atkomst/sank', { method: 'POST' }), TypeError);
  assert.equal(arUtloggad(), true);
  assert.equal(hord, true);
  assert.equal(natfel(), UTLOGGAD_TEXT);
});

test('servern svarar 200 på sonden = riktigt nätfel, inget påstås om inloggningen', async () => {
  const { f } = falskFetch('ok');
  await assert.rejects(lindaFetch(f, ORIGIN)('/appar', {}), TypeError);
  assert.equal(arUtloggad(), false);
  assert.equal(natfel(), NATFEL_TEXT);
});

test('nätet helt nere: sonden kastar också → inte utloggad', async () => {
  const { f } = falskFetch('nere');
  await assert.rejects(lindaFetch(f, ORIGIN)('/appar', {}), TypeError);
  assert.equal(arUtloggad(), false);
});

test('anrop till annan origin och avbrutna anrop sonderas inte', async () => {
  const { f, anrop } = falskFetch('omdirigering');
  const lindad = lindaFetch(f, ORIGIN);
  await assert.rejects(lindad('https://annan.example.com/x'), TypeError);
  const avbrott = (async () => { throw Object.assign(new Error('aborted'), { name: 'AbortError' }); }) as typeof fetch;
  await assert.rejects(lindaFetch(avbrott, ORIGIN)('/appar'));
  assert.equal(anrop.filter((a) => a.init?.redirect === 'manual').length, 0);
  assert.equal(arUtloggad(), false);
});

test('lyckade anrop passerar orörda', async () => {
  const svar = { ok: true, status: 200 } as Response;
  const f = (async () => svar) as typeof fetch;
  assert.equal(await lindaFetch(f, ORIGIN)('/appar'), svar);
  assert.equal(arUtloggad(), false);
});

test('sonden: 302 och 401 räknas som borta, 200 inte', async () => {
  const med = (status: number) => (async () => ({ type: 'basic', status }) as Response) as typeof fetch;
  assert.equal(await sessionenArBorta(med(302)), true);
  assert.equal(await sessionenArBorta(med(401)), true);
  assert.equal(await sessionenArBorta(med(200)), false);
  assert.equal(await sessionenArBorta(med(500)), false);
});
