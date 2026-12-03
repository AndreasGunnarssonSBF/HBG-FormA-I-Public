import { useState } from 'react';
import { ChevronDown, Gauge, Hammer, Info, ShieldAlert, Target, UserCheck } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import * as ADR from '../lib/adresser';

// "Innan du bygger" — del 2 av en pilotanvändares förslag (2026-10). På startsidan ska det
// tydligt framgå vad tjänsten omfattar, vad man får bygga, de tekniska gränserna,
// informations- och säkerhetskraven och användarens ansvar. Tokentaket nämndes särskilt:
// FormA(I) är till för små verktyg, och det måste sägas innan någon försöker bygga stort.
//
// Siffrorna MÅSTE stämma med koden: teckentaken är MAX_TOTAL_CHARS / OPEN_LANE_MAX_CHARS
// i lib/attachments.ts (= serverns tak i app-sandbox/app/generate.py), bildtaket är
// app-sandbox/app/bilder.py, svarstaket i appar är ai_max_tokens_cap i app-sandbox.
// Ändras en gräns där ska den ändras här.

type Ruta = { icon: LucideIcon; rubrik: string; far: string[]; inte?: string[]; inteRubrik?: string };

const RUTOR: Ruta[] = [
  {
    icon: Target,
    rubrik: 'Vad tjänsten omfattar',
    far: [
      'Små appar och verktyg för det egna arbetet: visualisering, analys och verksamhetsstöd.',
      'Chatt, transkribering, bildskapare och frågor mot dokument.',
    ],
    inteRubrik: 'Omfattar inte',
    inte: [
      'Kopplingar till verksamhetssystem (HR, ekonomi, ärende-, skol- eller vårdsystem).',
      'Att ersätta upphandlade system — bygg komplement, inte substitut.',
      'Drift dygnet runt. Det finns ingen SLA.',
    ],
  },
  {
    icon: Hammer,
    rubrik: 'Vad du får bygga',
    far: [
      'Verktyg för ditt eget eller ditt teams arbete, med öppna eller interna uppgifter.',
      'Verktyg med personuppgifter när de verkligen behövs — de byggs då med en lokal AI-modell.',
    ],
    inteRubrik: 'Du får inte bygga',
    inte: [
      'Något där AI:n fattar myndighetsbeslut. En människa beslutar, alltid.',
      'Något med skyddade personuppgifter eller sekretessbelagd information.',
      'Förbjudna användningar enligt EU:s AI-förordning och organisationens röda linjer, t.ex. övervakning av medarbetare.',
    ],
  },
  {
    icon: Gauge,
    rubrik: 'Tekniska begränsningar',
    far: [
      'Beskrivning och bifogade underlag får vara högst cirka 96 000 tecken i Säker miljö och 200 000 i Öppen miljö. Det räcker till ett litet verktyg — inte till en större applikation.',
      'En app kan inte hämta något från internet själv; extern data hämtas av servern.',
      'Bilder i appar: högst 5 MB styck och 20 per app, bara i Öppen miljö.',
      'AI-svar inne i en app är korta (cirka 2 000 tokens per svar).',
    ],
  },
  {
    icon: ShieldAlert,
    rubrik: 'Informations- och säkerhetskrav',
    far: [
      'Appen ska ha rätt dataklass. Stämmer den inte med vad appen hanterar — rätta den.',
      'AI-genererat innehåll ska märkas och granskas innan det används.',
      'Delning och publicering godkänns av en administratör.',
      'Varje app ska ha en systemägare som ansvarar för den.',
    ],
  },
  {
    icon: UserCheck,
    rubrik: 'Ditt ansvar',
    far: [
      'Du ansvarar för det du bygger: att klassningen stämmer och att innehållet är rätt.',
      'Testa appen innan den används på riktigt. AI:n kan ha fel.',
      'Avveckla appen när den inte behövs längre.',
      'Ska en verksamhet bli beroende av verktyget — prata med plattformsteamet först.',
    ],
  },
];

const NYCKEL = 'forma.vadGaller.sett';

function forstaBesoket(): boolean {
  try {
    return localStorage.getItem(NYCKEL) !== '1';
  } catch {
    return false;
  }
}

export default function VadGaller({ behovPa }: { behovPa?: boolean }) {
  // Utfällt vid första besöket — det är då det ska läsas — och hopfällt därefter, så att
  // den som redan läst inte får det mellan sig och mallarna varje gång.
  const [oppen, setOppen] = useState(forstaBesoket);

  function vaxla(o: boolean) {
    setOppen(o);
    try {
      localStorage.setItem(NYCKEL, '1');
    } catch {
      /* privat läge — då fälls den bara ut varje gång */
    }
  }

  return (
    <details
      data-tour="vad-galler"
      open={oppen}
      onToggle={(e) => vaxla((e.currentTarget as HTMLDetailsElement).open)}
      className="mt-4 w-full max-w-prompt"
      aria-labelledby="vad-galler-rubrik"
    >
      <summary className="flex cursor-pointer list-none items-center gap-2 rounded-2xl border border-line bg-white px-4 py-3 text-sm text-ink-2 shadow-sm transition-colors hover:bg-bris/50">
        <Info size={16} className="shrink-0 text-accent" aria-hidden="true" />
        <span id="vad-galler-rubrik" className="font-medium text-ink">Innan du bygger</span>
        <span className="hidden sm:inline">— vad FormA(I) är till för, gränserna och ditt ansvar</span>
        <ChevronDown size={15} className={`ml-auto shrink-0 transition-transform ${oppen ? 'rotate-180' : ''}`} aria-hidden="true" />
      </summary>
      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
        {RUTOR.map(({ icon: Icon, rubrik, far, inte, inteRubrik }) => (
          <section key={rubrik} className="rounded-2xl border border-line bg-white p-4 shadow-sm">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-ink">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-bris text-accent">
                <Icon size={16} aria-hidden="true" />
              </span>
              {rubrik}
            </h3>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-2">
              {far.map((t) => <li key={t}>{t}</li>)}
            </ul>
            {inte && (
              <>
                <p className="mt-3 text-xs font-semibold uppercase tracking-wide text-ink-2">{inteRubrik}</p>
                <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-ink-2">
                  {inte.map((t) => <li key={t}>{t}</li>)}
                </ul>
              </>
            )}
          </section>
        ))}
        <section className="rounded-2xl border border-accent/30 bg-bris/40 p-4 text-sm text-ink-2 sm:col-span-2">
          <span className="font-semibold text-ink">Större behov?</span>{' '}
          {behovPa ? (
            <>
              Börja med att{' '}
              <a href={`${ADR.FORMA}/behov`} className="font-medium text-accent underline">beskriva behovet och förankra det hos din chef</a>
              {' '}innan du bygger.
            </>
          ) : (
            <>Prata med din chef och med plattformsteamet innan du bygger något som en verksamhet ska bli beroende av.</>
          )}
        </section>
      </div>
    </details>
  );
}
