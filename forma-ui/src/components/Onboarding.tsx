import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, Lock } from 'lucide-react';
import {
  godkannForbindelse, hamtaForbindelse, hamtaKunskapstest, lamnaInTest,
  type Kunskapstest, type OnboardingStatus, type Testresultat,
} from '../lib/api';
import { EnkelMarkdown } from '../lib/enkelMarkdown';

// Onboarding enligt utvecklarpaketet (formai-utvecklarpaket/, 2026-11-09): Välkommen →
// Utbildning (32 avsnitt, kunskapstest, förbindelse) → Bygg. Prototypen är förebilden för
// utseende och text; beteendet står i beteende/beteende-och-krav.md. Texterna används som
// de är. Rätta svar finns bara på servern.

interface Avsnitt { id: string; title: string; markdown: string }
interface Kapitel { number: number; title: string; intro: string; sections: Avsnitt[] }
interface Utbildning { title: string; estimatedMinutes: number; chapters: Kapitel[] }

export type OnboardingVy = 'valkommen' | 'utbildning' | 'test' | 'forbindelse';

interface Props {
  status: OnboardingStatus;
  startVy?: OnboardingVy;
  onUtbildad: () => void;   // förbindelsen godkänd → till byggvyn
  onTillBygg: () => void;   // utbildad användare som väljer Bygg
}

const LAST_NYCKEL = 'forma.utbildning.lasta';
const PLATS_NYCKEL = 'forma.utbildning.plats';

function lasLasta(): Record<string, true> {
  try { return JSON.parse(localStorage.getItem(LAST_NYCKEL) || '{}'); } catch { return {}; }
}

const knapp = 'inline-flex items-center justify-center gap-2 rounded-md px-4 py-2.5 text-sm font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent';
const primar = `${knapp} bg-accent text-on-accent hover:bg-accent-dk aria-disabled:cursor-not-allowed aria-disabled:opacity-45 disabled:cursor-not-allowed disabled:opacity-45`;
const sekundar = `${knapp} border border-line-2 bg-surface text-ink hover:bg-bris`;

function Viktig() {
  return <span className="ml-2 inline-block rounded-sm bg-tegel-bg px-1.5 py-0.5 align-middle text-[11px] font-semibold uppercase tracking-wide text-tegel">Viktig</span>;
}

export default function Onboarding({ status, startVy, onUtbildad, onTillBygg }: Props) {
  const utbildad = status.utbildad;
  const [vy, setVy] = useState<OnboardingVy>(startVy ?? (status.test_godkant ? 'forbindelse' : 'valkommen'));
  const [utb, setUtb] = useState<Utbildning | null>(null);
  const [lasta, setLasta] = useState<Record<string, true>>(lasLasta);
  const [idx, setIdx] = useState<number>(() => Number(localStorage.getItem(PLATS_NYCKEL) || 0) || 0);
  const rubrik = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    fetch('/utbildning/utbildning.json').then((r) => r.json()).then(setUtb).catch(() => setUtb(null));
  }, []);

  const platt = useMemo(
    () => (utb ? utb.chapters.flatMap((c, ci) => c.sections.map((s, si) => ({ ...s, ci, si }))) : []),
    [utb],
  );
  const antalLasta = platt.filter((a) => lasta[a.id]).length;
  const allaLasta = platt.length > 0 && antalLasta === platt.length;

  // Ett avsnitt räknas som läst när det öppnas (paketet avsnitt 3).
  useEffect(() => {
    if (vy !== 'utbildning' || !platt[idx]) return;
    const id = platt[idx].id;
    setLasta((l) => {
      if (l[id]) return l;
      const ny = { ...l, [id]: true as const };
      try { localStorage.setItem(LAST_NYCKEL, JSON.stringify(ny)); } catch { /* privat läge */ }
      return ny;
    });
    try { localStorage.setItem(PLATS_NYCKEL, String(idx)); } catch { /* privat läge */ }
  }, [vy, idx, platt]);

  // Fokus till rubriken vid varje byte, så att skärmläsaren börjar på rätt ställe.
  useEffect(() => { rubrik.current?.focus({ preventScroll: true }); window.scrollTo(0, 0); }, [vy, idx]);

  const steg = [
    { namn: 'Välkommen', klar: vy !== 'valkommen' || utbildad, aktiv: vy === 'valkommen', mal: 'valkommen' as const },
    { namn: 'Utbildning', klar: utbildad, aktiv: vy !== 'valkommen', mal: 'utbildning' as const },
    { namn: 'Bygg', klar: false, aktiv: false, mal: null },
  ];

  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-4 pb-20 pt-6 sm:px-6">
      <ol className="mb-8 flex items-center gap-2 text-sm" aria-label="Steg innan du bygger">
        {steg.map((s, i) => {
          const last = s.mal === null && !utbildad;
          return (
            <li key={s.namn} className="flex flex-1 items-center gap-2 last:flex-none">
              <button
                type="button"
                aria-current={s.aktiv ? 'step' : undefined}
                aria-disabled={last || undefined}
                onClick={() => {
                  if (s.mal) setVy(s.mal);
                  else if (utbildad) onTillBygg();
                }}
                className={`flex items-center gap-2 rounded-md px-1 py-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent ${last ? 'cursor-not-allowed' : ''}`}
              >
                <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold ${
                  s.aktiv ? 'border-accent bg-accent text-on-accent' : s.klar ? 'border-gran bg-gran-bg text-gran' : 'border-line-2 text-ink-2'}`}>
                  {s.klar && !s.aktiv ? <Check size={14} aria-hidden="true" /> : last ? <Lock size={12} aria-hidden="true" /> : i + 1}
                </span>
                <span className={s.aktiv ? 'font-semibold text-ink underline underline-offset-4' : 'text-ink-2'}>
                  {s.namn}
                  {last && <span className="sr-only"> (låst tills du klarat utbildningen)</span>}
                </span>
              </button>
              {i < steg.length - 1 && <span aria-hidden="true" className="h-px flex-1 bg-line-2" />}
            </li>
          );
        })}
      </ol>

      {vy === 'valkommen' && (
        <Valkommen rubrik={rubrik} utbildad={utbildad} onLas={() => setVy('utbildning')} onTillBygg={onTillBygg} />
      )}
      {vy === 'utbildning' && (
        utb && platt.length ? (
          <Lektion
            rubrik={rubrik} utb={utb} platt={platt} idx={idx} lasta={lasta} antalLasta={antalLasta}
            allaLasta={allaLasta} setIdx={setIdx} onTest={() => allaLasta && setVy('test')}
          />
        ) : <p role="status" className="text-ink-2">Laddar utbildningen…</p>
      )}
      {vy === 'test' && (
        <Test rubrik={rubrik} onTillbaka={() => setVy('utbildning')} onGodkand={() => setVy('forbindelse')} />
      )}
      {vy === 'forbindelse' && <Forbindelse rubrik={rubrik} onKlar={onUtbildad} />}
    </main>
  );
}

// ---- Välkommen ----------------------------------------------------------------------

function Valkommen({ rubrik, utbildad, onLas, onTillBygg }: {
  rubrik: React.RefObject<HTMLHeadingElement>; utbildad: boolean; onLas: () => void; onTillBygg: () => void;
}) {
  return (
    <div className="max-w-2xl">
      <h1 ref={rubrik} tabIndex={-1} className="font-display text-3xl font-semibold text-ink outline-none">Välkommen till FormA(I)</h1>
      <p className="mt-3 text-lg leading-relaxed text-ink-2">
        FormA(I) är organisationens sätt att testa AI-genererade appar, så kallad vibekodning, på ett kontrollerat sätt. Du beskriver vad du behöver med egna ord, så bygger AI:n en app åt dig. Ingen programmering krävs.
      </p>

      <h2 className="mt-8 font-display text-xl font-semibold text-ink">Varför finns FormA(I)?</h2>
      <p className="mt-2 leading-relaxed text-ink">Med AI kan vem som helst bygga en app. Det är en möjlighet, men organisationen behöver veta vad som byggs. FormA(I) är ett test av hur man kan möjliggöra det på ett kontrollerat sätt. Här får organisationen:</p>
      <div className="mt-3 divide-y divide-line border-y border-line">
        {[
          ['Överblick', 'Organisationen ser vilka appar som byggs och vem som äger dem.'],
          ['Kontroll över data', 'Organisationen ser vilken data som används, och appen byggs och körs där uppgifterna hör hemma.'],
          ['Kontroll över livscykeln', 'Varje app följs från idé till att den avvecklas och raderas, så att ingen app glöms bort.'],
        ].map(([t, p]) => (
          <div key={t} className="py-3">
            <h3 className="font-semibold text-ink">{t}</h3>
            <p className="mt-0.5 text-ink-2">{p}</p>
          </div>
        ))}
      </div>
      <ol className="mt-5 flex flex-wrap gap-2 text-xs" aria-label="En apps livscykel">
        {['Idé', 'Bygge', 'Granskning', 'Publicering', 'Förvaltning', 'Avveckling och radering'].map((s) => (
          <li key={s} className="rounded-full border border-line-2 bg-surface px-2.5 py-1 text-ink">{s}</li>
        ))}
      </ol>
      <p className="mt-2 text-sm text-ink-2">Allt som byggs i FormA(I) syns i organisationens AI-register under hela vägen.</p>

      <h2 className="mt-8 font-display text-xl font-semibold text-ink">Det här kan du göra</h2>
      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        {[
          ['Beskriv i text', 'Skriv vad appen ska göra, till exempel ett anmälningsformulär eller en enkel dashboard.'],
          ['Se den live', 'Appen visas direkt bredvid texten och uppdateras medan du bygger.'],
          ['Publicera internt', 'När den är klar får den en egen adress bakom inloggning.'],
        ].map(([t, p]) => (
          <div key={t} className="rounded-lg border border-line bg-surface p-3">
            <b className="block text-ink">{t}</b>
            <span className="mt-1 block text-sm text-ink-2">{p}</span>
          </div>
        ))}
      </div>

      <h2 className="mt-8 font-display text-xl font-semibold text-ink">Så går det till</h2>
      <ol className="mt-3 space-y-3">
        {[
          ['Välkommen', utbildad ? 'Du har gått igenom det här.' : 'Du är här.'],
          ['Utbildning', 'Cirka 20 minuter om hur FormA(I) fungerar och vad du behöver tänka på. Den avslutas med ett kunskapstest. När du klarat det får du tillgång.'],
          ['Bygg', 'Varje gång du börjar på en ny app bekräftar du att du och din chef har pratat om vad du ska bygga och varför.'],
        ].map(([t, p], i) => (
          <li key={t} className="flex gap-3">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-line-2 text-xs font-semibold text-ink-2">{i + 1}</span>
            <div><b className="block text-ink">{t}</b><span className="text-sm text-ink-2">{p}</span></div>
          </li>
        ))}
      </ol>

      <div className="mt-7 rounded-lg border border-sommar-line bg-sommar-bg p-4">
        <h3 className="font-semibold text-ink">Under piloten</h3>
        <p className="mt-1 text-ink">Du använder bara testdata. Inga riktiga personuppgifter matas in.</p>
      </div>

      <div className="mt-7 flex flex-wrap items-center gap-3">
        {utbildad ? (
          <>
            <button type="button" className={primar} onClick={onTillBygg}>Till Bygg</button>
            <button type="button" className={sekundar} onClick={onLas}>Läs utbildningen igen</button>
          </>
        ) : (
          <>
            <button type="button" className={primar} onClick={onLas}>Börja utbildningen</button>
            <span className="text-sm text-ink-2">Tar cirka 20 minuter</span>
          </>
        )}
      </div>
      <p className="mt-5 text-xs leading-relaxed text-ink-2">
        Frågor om dataskydd? Kontakta förvaltningens dataskyddssamordnare eller dataskyddsombudet. Ditt godkännande av förbindelsen efter kunskapstestet loggas, med vem och när.
      </p>
    </div>
  );
}

// ---- Utbildningen --------------------------------------------------------------------

type PlattAvsnitt = Avsnitt & { ci: number; si: number };

function Lektion({ rubrik, utb, platt, idx, lasta, antalLasta, allaLasta, setIdx, onTest }: {
  rubrik: React.RefObject<HTMLHeadingElement>; utb: Utbildning; platt: PlattAvsnitt[]; idx: number;
  lasta: Record<string, true>; antalLasta: number; allaLasta: boolean;
  setIdx: (i: number) => void; onTest: () => void;
}) {
  const i = Math.min(Math.max(idx, 0), platt.length - 1);
  const cur = platt[i];
  const kap = utb.chapters[cur.ci];
  const sista = i === platt.length - 1;
  const [oppetKapitel, setOppetKapitel] = useState(cur.ci);
  useEffect(() => setOppetKapitel(cur.ci), [cur.ci]);
  const bred = typeof window !== 'undefined' && window.matchMedia('(min-width: 761px)').matches;
  const ledtext = `Gå igenom resterande avsnitt först. Du har läst ${antalLasta} av ${platt.length}.`;

  return (
    <div>
      <h1 className="font-display text-3xl font-semibold text-ink">Utbildning</h1>
      <p className="mt-2 max-w-2xl text-ink-2">
        För dig som bygger appar i FormA(I). {utb.chapters.length} kapitel, {platt.length} avsnitt och cirka {utb.estimatedMinutes} minuter. Den avslutas med ett kunskapstest, och först när du klarat det får du tillgång att bygga.
      </p>
      <div className="mt-6 grid gap-6 md:grid-cols-[16rem_1fr]">
        <details className="self-start rounded-lg border border-line bg-surface md:sticky md:top-4" open={bred}>
          <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-ink">Innehåll ({antalLasta} av {platt.length} lästa)</summary>
          <ul className="space-y-0.5 px-2 pb-2" aria-label="Innehåll">
            {utb.chapters.map((c, ci) => {
              const lastaHar = c.sections.filter((s) => lasta[s.id]).length;
              const klart = lastaHar === c.sections.length;
              const oppet = ci === oppetKapitel;
              return (
                <li key={c.number}>
                  <button
                    type="button" aria-expanded={oppet} onClick={() => setOppetKapitel(oppet ? -1 : ci)}
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm text-ink hover:bg-bris"
                  >
                    <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] ${klart ? 'bg-gran-bg text-gran' : 'bg-surface-2 text-ink-2'}`}>
                      {klart ? <Check size={12} aria-hidden="true" /> : c.number}
                    </span>
                    <span className="flex-1">{c.title}</span>
                    <span className="text-xs text-ink-2">{lastaHar}/{c.sections.length}</span>
                  </button>
                  {oppet && (
                    <ol className="mb-1 ml-7 space-y-0.5">
                      {c.sections.map((s) => {
                        const pi = platt.findIndex((p) => p.id === s.id);
                        return (
                          <li key={s.id}>
                            <button
                              type="button" onClick={() => setIdx(pi)} aria-current={pi === i ? 'true' : undefined}
                              className={`flex w-full gap-1.5 rounded-md px-2 py-1 text-left text-xs hover:bg-bris ${pi === i ? 'bg-bris font-medium text-ink' : 'text-ink-2'}`}
                            >
                              <span aria-hidden="true" className="w-3 shrink-0 text-gran">{lasta[s.id] ? '✓' : ''}</span>
                              <span>{s.id} {s.title}{lasta[s.id] && <span className="sr-only"> (läst)</span>}</span>
                            </button>
                          </li>
                        );
                      })}
                    </ol>
                  )}
                </li>
              );
            })}
            <li>
              <button
                type="button" onClick={onTest} aria-disabled={!allaLasta || undefined}
                className={`mt-1 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm ${allaLasta ? 'text-ink hover:bg-bris' : 'cursor-not-allowed text-ink-2'}`}
              >
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-surface-2 text-[11px] text-ink-2">
                  {allaLasta ? '?' : <Lock size={11} aria-hidden="true" />}
                </span>
                <span>Kunskapstest<small className="block text-xs text-ink-2">{allaLasta ? 'Redo att göras' : 'Öppnas när du läst alla avsnitt'}</small></span>
              </button>
            </li>
          </ul>
        </details>

        <section className="min-w-0 rounded-lg border border-line bg-surface p-5 sm:p-7" aria-labelledby="avsnitt-rubrik">
          <div className="h-1 overflow-hidden rounded-full bg-surface-2" aria-hidden="true">
            <i className="block h-full bg-accent" style={{ width: `${Math.round(((i + 1) / platt.length) * 100)}%` }} />
          </div>
          <p className="mt-4 text-xs font-medium uppercase tracking-wide text-ink-2">
            Kapitel {kap.number} av {utb.chapters.length} · avsnitt {i + 1} av {platt.length}
          </p>
          {cur.si === 0 && <p className="mt-2 text-ink-2"><strong className="font-medium text-ink">{kap.title}.</strong> {kap.intro}</p>}
          <h2 id="avsnitt-rubrik" ref={rubrik} tabIndex={-1} className="mt-3 font-display text-2xl font-semibold text-ink outline-none">
            {cur.id} {cur.title}
          </h2>
          <div className="leading-relaxed text-ink">
            <EnkelMarkdown text={cur.markdown} bildBas="/utbildning/" />
          </div>
          <div className="mt-8 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5">
            <button type="button" className={sekundar} onClick={() => setIdx(i - 1)} style={{ visibility: i === 0 ? 'hidden' : undefined }}>Föregående</button>
            {sista ? (
              <div className="flex flex-col items-end gap-1">
                <button type="button" className={primar} aria-disabled={!allaLasta || undefined} aria-describedby={allaLasta ? undefined : 'test-ledtext'} onClick={onTest}>
                  Gå till kunskapstestet
                </button>
                {!allaLasta && <p id="test-ledtext" className="text-sm text-ink-2">{ledtext}</p>}
              </div>
            ) : (
              <button type="button" className={primar} onClick={() => setIdx(i + 1)}>Nästa avsnitt</button>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

// ---- Kunskapstestet -------------------------------------------------------------------

function Test({ rubrik, onTillbaka, onGodkand }: {
  rubrik: React.RefObject<HTMLHeadingElement>; onTillbaka: () => void; onGodkand: () => void;
}) {
  const [test, setTest] = useState<Kunskapstest | null>(null);
  const [fel, setFel] = useState('');
  const [nr, setNr] = useState(-1);                       // -1 = startsidan
  const [svar, setSvar] = useState<Record<string, string>>({});
  const [res, setRes] = useState<Testresultat | null>(null);
  const [skickar, setSkickar] = useState(false);
  const fragaRubrik = useRef<HTMLHeadingElement>(null);

  useEffect(() => { hamtaKunskapstest().then((t) => (t ? setTest(t) : setFel('Kunskapstestet gick inte att hämta. Försök igen om en stund.'))); }, []);
  useEffect(() => { if (nr >= 0) fragaRubrik.current?.focus({ preventScroll: true }); }, [nr]);
  useEffect(() => { if (res) rubrik.current?.focus({ preventScroll: true }); window.scrollTo(0, 0); }, [res, rubrik]);

  if (fel) return <p role="alert" className="text-tegel">{fel}</p>;
  if (!test) return <p role="status" className="text-ink-2">Laddar kunskapstestet…</p>;

  const gorOm = () => { setSvar({}); setRes(null); setNr(0); };

  if (res) {
    const viktigtText = res.missade_viktiga
      ? ` Du missade ${res.missade_viktiga === 1 ? 'en fråga märkt' : `${res.missade_viktiga} frågor märkta`} Viktig, och alla sådana måste vara rätt.`
      : '';
    if (res.godkand) {
      return (
        <div className="max-w-2xl">
          <h1 ref={rubrik} tabIndex={-1} className="font-display text-3xl font-semibold text-ink outline-none">Du klarade kunskapstestet</h1>
          <p className="mt-3 text-lg text-ink-2">{res.ratt} av {res.antal} rätt, och alla viktiga frågor var rätt. En sista sak återstår innan du kan bygga.</p>
          {res.fel.length > 0 && (
            <details className="mt-5">
              <summary className="cursor-pointer text-sm font-medium text-accent underline">Se de {res.fel.length} frågor som blev fel</summary>
              <div className="mt-3"><Felkort fel={res.fel} /></div>
            </details>
          )}
          <div className="mt-7"><button type="button" className={primar} onClick={onGodkand}>Fortsätt</button></div>
        </div>
      );
    }
    return (
      <div className="max-w-2xl">
        <h1 ref={rubrik} tabIndex={-1} className="font-display text-3xl font-semibold text-ink outline-none">Inte godkänt än</h1>
        <p className="mt-3 text-lg text-ink-2">
          {res.ratt} av {res.antal} rätt.{res.ratt < res.minsta_antal_ratt ? ` Du behöver minst ${res.minsta_antal_ratt}.` : ''}{viktigtText}
        </p>
        <p className="mt-2 text-ink">Här ser du vad som blev fel. Läs igenom, och gör sedan om testet. Du kan göra det hur många gånger du vill.</p>
        <div className="mt-4"><Felkort fel={res.fel} /></div>
        <div className="mt-7 flex flex-wrap gap-3">
          <button type="button" className={primar} onClick={gorOm}>Gör om testet</button>
          <button type="button" className={sekundar} onClick={onTillbaka}>Läs utbildningen igen</button>
        </div>
      </div>
    );
  }

  if (nr < 0) {
    return (
      <div className="max-w-2xl">
        <h1 ref={rubrik} tabIndex={-1} className="font-display text-3xl font-semibold text-ink outline-none">Kunskapstest</h1>
        <p className="mt-3 text-lg text-ink-2">{test.antal} frågor om det du just läst.</p>
        <p className="mt-2 leading-relaxed text-ink">{test.intro}</p>
        <div className="mt-4 rounded-lg border border-line bg-surface p-4">
          <h2 className="font-semibold text-ink">Så blir du godkänd</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-ink">
            <li>Minst {test.minsta_antal_ratt} av {test.antal} rätt.</li>
            <li>Alla frågor märkta <Viktig /> måste vara rätt.</li>
            <li>Du kan göra om testet hur många gånger du vill.</li>
          </ul>
        </div>
        <div className="mt-7 flex flex-wrap gap-3">
          <button type="button" className={primar} onClick={() => setNr(0)}>Starta testet</button>
          <button type="button" className={sekundar} onClick={onTillbaka}>Tillbaka till utbildningen</button>
        </div>
      </div>
    );
  }

  const q = test.fragor[nr];
  const besvarade = test.fragor.filter((f) => svar[String(f.id)]).length;
  const saknas = test.fragor.filter((f) => !svar[String(f.id)]).map((f) => f.id);
  const sista = nr === test.fragor.length - 1;

  const lamnaIn = async () => {
    if (saknas.length || skickar) return;
    setSkickar(true);
    const r = await lamnaInTest(svar);
    setSkickar(false);
    if (r.ok) setRes(r.res);
    else setFel(r.error);
  };

  return (
    <div className="max-w-2xl">
      <h1 className="font-display text-3xl font-semibold text-ink">Kunskapstest</h1>
      <section className="mt-4 rounded-lg border border-line bg-surface p-5 sm:p-7" aria-labelledby="fraga-rubrik">
        <div className="h-1 overflow-hidden rounded-full bg-surface-2" aria-hidden="true">
          <i className="block h-full bg-accent" style={{ width: `${Math.round((besvarade / test.antal) * 100)}%` }} />
        </div>
        <p className="mt-4 text-xs font-medium uppercase tracking-wide text-ink-2">
          Fråga {nr + 1} av {test.antal}{q.viktig && <Viktig />}
        </p>
        <h2 id="fraga-rubrik" ref={fragaRubrik} tabIndex={-1} className="mt-2 text-lg font-semibold text-ink outline-none">{q.text}</h2>
        <fieldset className="mt-4">
          <legend className="sr-only">Välj ett svar</legend>
          <div className="space-y-2">
            {q.alternativ.map((a) => {
              const vald = svar[String(q.id)] === a.id;
              return (
                <label key={a.id} className={`flex cursor-pointer items-start gap-3 rounded-md border p-3 text-ink transition-colors ${vald ? 'border-accent bg-bris' : 'border-line hover:bg-bris/50'}`}>
                  <input
                    type="radio" name={`fraga-${q.id}`} value={a.id} checked={vald}
                    onChange={() => setSvar((s) => ({ ...s, [String(q.id)]: a.id }))}
                    className="mt-1 accent-[rgb(var(--accent))]"
                  />
                  <span>{a.text}</span>
                </label>
              );
            })}
          </div>
        </fieldset>
        <div className="mt-7 flex flex-wrap items-start justify-between gap-3 border-t border-line pt-5">
          <button type="button" className={sekundar} onClick={() => setNr(nr - 1)} style={{ visibility: nr === 0 ? 'hidden' : undefined }}>Föregående</button>
          {sista ? (
            <div className="flex flex-col items-end gap-1">
              <button type="button" className={primar} aria-disabled={saknas.length > 0 || skickar || undefined} onClick={lamnaIn}
                aria-describedby={saknas.length ? 'saknas-svar' : undefined}>
                {skickar ? 'Rättar…' : 'Lämna in svar'}
              </button>
              {saknas.length > 0 && (
                <p id="saknas-svar" className="text-right text-sm text-ink-2" aria-live="polite">
                  Du har inte svarat på fråga {saknas.join(', ')}. Gå tillbaka med Föregående.
                </p>
              )}
            </div>
          ) : (
            <button type="button" className={primar} onClick={() => setNr(nr + 1)}>Nästa fråga</button>
          )}
        </div>
      </section>
    </div>
  );
}

function Felkort({ fel }: { fel: Testresultat['fel'] }) {
  return (
    <div className="space-y-3">
      {fel.map((f) => (
        <article key={f.id} className="rounded-lg border border-line bg-surface p-4">
          <h3 className="font-semibold text-ink">{f.id}. {f.text}{f.viktig && <Viktig />}</h3>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
            <dt className="text-ink-2">Ditt svar</dt>
            <dd className="text-tegel"><span aria-hidden="true">✕ </span>{f.ditt_svar ?? 'Inget svar'}</dd>
            <dt className="text-ink-2">Rätt svar</dt>
            <dd className="text-gran"><span aria-hidden="true">✓ </span>{f.ratt_svar}</dd>
          </dl>
          {f.forklaring && (
            <p className="mt-2 rounded-md bg-bris p-2.5 text-sm text-ink"><strong className="font-medium">Förklaring.</strong> {f.forklaring}</p>
          )}
        </article>
      ))}
    </div>
  );
}

// ---- Förbindelsen -------------------------------------------------------------------

function Forbindelse({ rubrik, onKlar }: { rubrik: React.RefObject<HTMLHeadingElement>; onKlar: () => void }) {
  const [f, setF] = useState<{ text: string; version: string } | null>(null);
  const [ok, setOk] = useState(false);
  const [fel, setFel] = useState('');
  const [skickar, setSkickar] = useState(false);

  useEffect(() => { hamtaForbindelse().then((x) => (x ? setF(x) : setFel('Förbindelsen gick inte att hämta. Försök igen om en stund.'))); }, []);

  const godkann = async () => {
    if (!f || !ok || skickar) return;
    setSkickar(true);
    const r = await godkannForbindelse(f.version);
    setSkickar(false);
    if (r.ok) onKlar();
    else setFel(r.error || 'Det gick inte att spara godkännandet.');
  };

  return (
    <div className="max-w-2xl">
      <h1 ref={rubrik} tabIndex={-1} className="font-display text-3xl font-semibold text-ink outline-none">En sista sak: din förbindelse</h1>
      <p className="mt-3 text-lg text-ink-2">Du har klarat testet. Läs igenom och godkänn, så låses FormA(I) upp.</p>
      {f ? (
        <>
          <blockquote className="mt-5 border-l-4 border-accent bg-surface p-4 leading-relaxed text-ink">{f.text}</blockquote>
          <label className={`mt-5 flex cursor-pointer items-start gap-3 rounded-md border p-3 text-ink ${ok ? 'border-accent bg-bris' : 'border-line'}`}>
            <input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} className="mt-1 h-4 w-4 accent-[rgb(var(--accent))]" />
            <span>Jag godkänner förbindelsen.</span>
          </label>
          <div className="mt-6">
            <button type="button" className={primar} disabled={!ok || skickar} onClick={godkann}>Godkänn och börja bygga</button>
          </div>
          <p className="mt-3 text-sm text-ink-2">Ditt godkännande loggas, med vem och när, för spårbarhet.</p>
        </>
      ) : !fel && <p role="status" className="mt-4 text-ink-2">Laddar…</p>}
      {fel && <p role="alert" className="mt-4 text-tegel">{fel}</p>}
    </div>
  );
}
