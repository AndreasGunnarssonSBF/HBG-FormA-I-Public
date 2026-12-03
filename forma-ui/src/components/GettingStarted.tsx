import {
  Sparkles,
  MessageSquare,
  Wand2,
  Rocket,
  ArrowRight,
  FormInput,
  CheckSquare,
  PieChart,
  BookOpen,
  ClipboardList,
  LayoutGrid,
  Lightbulb,
  ShieldCheck,
  Info,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

interface Props {
  // Klick på "Börja bygga" tar användaren till startsidan (tom prompt).
  onStart: () => void;
  // Klick på ett exempel hoppar direkt in i bygget med en färdig beskrivning.
  onPickPrompt: (prompt: string) => void;
  // Importvägen — för den som redan HAR en sida och inte ska beskriva något.
  onImport?: () => void;
}

type Hue = 'violet' | 'sky' | 'emerald' | 'amber' | 'orange' | 'teal' | 'pink' | 'indigo';

// Samma nyans-system som Landing: färgen bär betydelse, klassnamnen står ordagrant
// (annars missar Tailwinds JIT dem). Bara de fält vi använder här.
const ICON_TILE: Record<Hue, string> = {
  violet: 'bg-bris text-accent',
  sky: 'bg-bris text-accent',
  emerald: 'bg-bris text-accent',
  amber: 'bg-bris text-accent',
  orange: 'bg-bris text-accent',
  teal: 'bg-bris text-accent',
  pink: 'bg-bris text-accent',
  indigo: 'bg-bris text-accent',
};

// Tre steg från idé till färdig app — i klarspråk, utan teknik-ord.
const STEPS: { icon: LucideIcon; hue: Hue; title: string; text: string }[] = [
  {
    icon: MessageSquare,
    hue: 'violet',
    title: '1. Beskriv vad du vill ha',
    text: 'Skriv på vanlig svenska, som om du förklarade för en kollega. T.ex. "ett formulär där medarbetare kan anmäla en idé". Ingen kod behövs.',
  },
  {
    icon: Wand2,
    hue: 'sky',
    title: '2. AI:n bygger åt dig',
    text: 'FormA(I) skapar appen framför ögonen på dig. Du ser resultatet direkt och kan be om ändringar med fler meningar – "lägg till ett fält för avdelning".',
  },
  {
    icon: Rocket,
    hue: 'emerald',
    title: '3. Testa och dela',
    text: 'När du är nöjd sparas appen under "Mina appar". Du väljer själv vilka kollegor som ska få använda den.',
  },
];

// "Vad kan jag bygga?" — konkreta exempel som går att klicka och starta direkt.
// Prompten är medvetet enkel och beskrivande så nybörjaren ser HUR man formulerar sig.
const EXAMPLES: { icon: LucideIcon; hue: Hue; label: string; desc: string; prompt: string }[] = [
  {
    icon: FormInput,
    hue: 'indigo',
    label: 'Formulär & anmälningar',
    desc: 'Samla in svar på ett strukturerat sätt.',
    prompt:
      'Bygg ett internt formulär där medarbetare kan anmäla en förbättringsidé. Fält för namn, avdelning, rubrik på idén och en längre beskrivning. Visa en tacksida när man skickat in.',
  },
  {
    icon: CheckSquare,
    hue: 'emerald',
    label: 'Checklistor & rutiner',
    desc: 'Steg-för-steg som går att bocka av.',
    prompt:
      'Bygg en digital checklista för introduktion av nyanställda. Punkter som går att bocka av, grupperade under rubrikerna Före första dagen, Första dagen och Första veckan.',
  },
  {
    icon: PieChart,
    hue: 'amber',
    label: 'Kalkylatorer & uträkningar',
    desc: 'Räkna ut något automatiskt.',
    prompt:
      'Bygg en enkel kalkylator som räknar ut reseersättning. Användaren fyller i antal kilometer och ersättning per kilometer, och får summan automatiskt.',
  },
  {
    icon: BookOpen,
    hue: 'sky',
    label: 'Guider & lathundar',
    desc: 'Samla information lätt att söka i.',
    prompt:
      'Bygg en intern lathund med vanliga frågor och svar om semesterregler. Sökbar lista där man kan klicka upp varje fråga för att se svaret.',
  },
  {
    icon: ClipboardList,
    hue: 'teal',
    label: 'Enkäter & återkoppling',
    desc: 'Fråga kollegor och se svaren.',
    prompt:
      'Bygg en kort enkät för att samla in synpunkter inför ett möte. Tre frågor med betygsskala 1–5 och ett fritextfält för övriga kommentarer.',
  },
  {
    icon: LayoutGrid,
    hue: 'pink',
    label: 'Översikter & tavlor',
    desc: 'Visa läget på ett ställe.',
    prompt:
      'Bygg en enkel uppgiftstavla med tre kolumner: Att göra, Pågår och Klart. Man ska kunna lägga till uppgifter och flytta dem mellan kolumnerna.',
  },
];

// Bra att veta — sätter förväntningar utan teknik-ångest. Positivt formulerat.
const GOOD_TO_KNOW: string[] = [
  'FormA(I) passar interna verktyg, prototyper och hjälpmedel i vardagen – inte stora driftsatta produktionssystem.',
  'Apparna körs i organisationens egen pilotmiljö och kan inte koppla mot externa system eller hämta data från andra tjänster.',
  'Beskriver du personuppgifter (namn, personnummer, hälsa) hanteras det automatiskt extra varsamt – appen byggs då med en lokal AI-modell.',
  'Du behöver inte kunna programmera. Kan du beskriva vad du vill ha kan du bygga det.',
];

// Tips för en bra beskrivning — det vanligaste hindret är att man skriver för kort/vagt.
const PROMPT_TIPS: string[] = [
  'Var konkret: säg vad appen ska göra och vilka fält eller knappar du vill ha.',
  'Ett syfte i taget – en app som gör en sak bra är bättre än en som gör allt.',
  'Berätta vem som ska använda den, så blir språk och upplägg rätt.',
  'Inte nöjd? Skriv bara en ny mening om vad du vill ändra – appen byggs om.',
];

// Onboarding-sida (Kom igång). Mål: ta bort tröskeln för nya användare – förklara
// idén (bygg appar genom att chatta), visa de tre stegen, ge klickbara exempel och
// sätt förväntningar på vad som passar. Matchar Landings visuella språk.
export default function GettingStarted({ onStart, onPickPrompt, onImport }: Props) {
  return (
    <main className="relative flex flex-1 flex-col items-center px-6 pb-24">
      {/* Mörkt hero-band (matchar Landing + "Bakom kulisserna") */}
      <section className="relative -mx-6 w-[calc(100%+3rem)] overflow-hidden bg-gradient-to-b from-band-dk via-band to-band-dk px-6 pb-24 pt-16 text-center">
        {/* mjuk fade i botten → bandet smälter in i den ljusa arbetsytan (canvas), funkar i båda lägena */}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-24 bg-gradient-to-b from-transparent to-paper" aria-hidden="true" />
        <div className="relative z-10 mx-auto flex max-w-3xl flex-col items-center">
          <div className="inline-flex items-center gap-2 rounded-full border border-white/20 bg-white/10 px-3.5 py-1.5 text-sm font-medium text-white">
            <Sparkles size={15} aria-hidden="true" />
            Kom igång på några minuter
          </div>

          <h1 className="mt-6 max-w-3xl text-4xl font-bold tracking-tight text-white sm:text-5xl">
            Bygg dina egna verktyg – genom att chatta
          </h1>
          <p className="mt-5 max-w-2xl text-lg text-white/85">
            FormA(I) är organisationens interna byggverkstad. Du beskriver vad du behöver i vanlig svenska, så
            bygger AI:n appen åt dig. Ingen kod, ingen installation – bara din idé.
          </p>

          {/* EN knapp. "Se exempel" stod bredvid och delade uppmärksamheten i två — men
              exemplen ligger ändå längre ner på samma sida, så länken var en genväg till
              något man ser genom att scrolla (UX-anmärkning "för många knappar"). */}
          <div className="mt-8 flex justify-center">
            <button
              type="button"
              onClick={onStart}
              className="inline-flex items-center gap-2 rounded-full bg-white px-5 py-2.5 text-sm font-medium text-accent shadow-sm transition-all hover:bg-white/90 hover:shadow-md"
            >
              Börja bygga <ArrowRight size={16} aria-hidden="true" />
            </button>
          </div>
        </div>
      </section>

      {/* Tre steg */}
      <section className="mt-16 w-full max-w-5xl" aria-labelledby="steg-rubrik">
        <h2 id="steg-rubrik" className="mb-5 text-center text-sm font-semibold uppercase tracking-wide text-ink-2">
          Så funkar det
        </h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {STEPS.map(({ icon: Icon, hue, title, text }) => (
            <div key={title} className="rounded-2xl border border-line bg-white p-5 shadow-sm">
              <span className={`flex h-11 w-11 items-center justify-center rounded-xl ${ICON_TILE[hue]}`}>
                <Icon size={20} aria-hidden="true" />
              </span>
              <h3 className="mt-3 font-semibold text-ink">{title}</h3>
              <p className="mt-1.5 text-sm text-ink-2">{text}</p>
            </div>
          ))}
        </div>

        {/* Importvägen förklarad i samma språk som stegen ovan. Den som redan HAR en
            sida behöver inte förstå vad "importera HTML" betyder — hen behöver veta
            att de två första stegen inte gäller henne. Därför "hoppar du över steg 1
            och 2" i stället för en teknisk beskrivning av vad som händer. */}
        {onImport && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-line bg-white p-5 shadow-sm">
            <div className="min-w-0">
              <h3 className="font-semibold text-ink">Har du redan en färdig sida?</h3>
              <p className="mt-1.5 text-sm text-ink-2">
                Då hoppar du över steg 1 och 2. Har du HTML-kod sedan tidigare — till exempel
                en övning du klistrat in i Google Sites — lägger du in den som den är, utan att
                någon AI skriver om den. Du landar direkt i steg 3.
              </p>
            </div>
            <button
              type="button"
              onClick={onImport}
              className="shrink-0 rounded-lg border border-line px-4 py-2 text-sm font-medium text-accent transition-colors hover:bg-bris"
            >
              Lägg in en sida du redan har
            </button>
          </div>
        )}
      </section>

      {/* Vad kan jag bygga? — klickbara exempel */}
      <section id="exempel" className="mt-16 w-full max-w-5xl scroll-mt-20" aria-labelledby="exempel-rubrik">
        <div className="mb-2 flex items-center gap-2">
          <LayoutGrid size={18} className="text-accent" aria-hidden="true" />
          <h2 id="exempel-rubrik" className="text-sm font-semibold uppercase tracking-wide text-ink-2">
            Vad kan jag bygga?
          </h2>
        </div>
        <p className="mb-5 max-w-2xl text-sm text-ink-2">
          Klicka på ett exempel så fylls beskrivningen i åt dig, och du ser hur man formulerar sig.
          Du kan ändra allt innan du bygger.
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {EXAMPLES.map(({ icon: Icon, hue, label, desc, prompt }) => (
            <button
              key={label}
              type="button"
              onClick={() => onPickPrompt(prompt)}
              className="group flex items-start gap-3 rounded-2xl border border-line bg-white p-4 text-left shadow-sm transition-all hover:-translate-y-0.5 hover:border-accent hover:shadow-md"
            >
              <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${ICON_TILE[hue]}`}>
                <Icon size={19} aria-hidden="true" />
              </span>
              <span className="min-w-0">
                <span className="flex items-center gap-1.5 font-semibold text-ink">
                  {label}
                  <ArrowRight
                    size={14}
                    className="shrink-0 text-accent opacity-0 transition-opacity group-hover:opacity-100"
                    aria-hidden="true"
                  />
                </span>
                <span className="mt-1 block text-sm text-ink-2">{desc}</span>
              </span>
            </button>
          ))}
        </div>
      </section>

      {/* Bra att veta + Tips, sida vid sida på stora skärmar */}
      <section className="mt-16 grid w-full max-w-5xl grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-line bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center gap-2">
            <Info size={18} className="text-accent" aria-hidden="true" />
            <h2 className="text-sm font-semibold uppercase tracking-wide text-ink-2">Bra att veta</h2>
          </div>
          <ul className="space-y-2.5">
            {GOOD_TO_KNOW.map((t) => (
              <li key={t} className="flex items-start gap-2 text-sm text-ink-2">
                <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" aria-hidden="true" />
                <span>{t}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="rounded-2xl border border-line bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center gap-2">
            <Lightbulb size={18} className="text-accent" aria-hidden="true" />
            <h2 className="text-sm font-semibold uppercase tracking-wide text-ink-2">
              Tips för en bra beskrivning
            </h2>
          </div>
          <ul className="space-y-2.5">
            {PROMPT_TIPS.map((t) => (
              <li key={t} className="flex items-start gap-2 text-sm text-ink-2">
                <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" aria-hidden="true" />
                <span>{t}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* Trygghets-påminnelse + slut-CTA */}
      <section className="mt-12 w-full max-w-5xl">
        <div className="flex flex-col items-center gap-4 rounded-3xl border border-line bg-bris/60 px-6 py-8 text-center">
          <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-white text-accent shadow-sm">
            <ShieldCheck size={22} aria-hidden="true" />
          </span>
          <h2 className="text-xl font-semibold text-ink">Du kan inte göra fel</h2>
          <p className="max-w-2xl text-sm text-ink-2">
            Allt byggs i organisationens egen miljö. Koden granskas automatiskt och personuppgifter upptäcks
            innan något publiceras. Vågar du beskriva idén är du redan igång – testa fritt.
          </p>
          <button
            type="button"
            onClick={onStart}
            className="mt-1 inline-flex items-center gap-2 rounded-full bg-gradient-to-br from-accent to-accent-dk px-5 py-2.5 text-sm font-medium text-on-accent shadow-sm transition-all hover:shadow-md"
          >
            Börja bygga nu <ArrowRight size={16} aria-hidden="true" />
          </button>
        </div>
      </section>
    </main>
  );
}
