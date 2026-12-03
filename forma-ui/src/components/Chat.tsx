// Chatt — inbyggd i FormA(I), inte en egen sida.
//
// Chatten fanns tidigare bara som fristående policy-sida (/chatt). Den flyttades hit
// därför att chatt och bygge är samma rörelse för användaren: man skriver vad man vill
// ha i samma ruta, och väljer bara om svaret ska bli en app eller ett svar. Lägesväljaren
// sitter därför i skickraden på startsidan ("Bygg" / "Chatta"), inte i huvudmenyn.
//
// RUTTNING (oförändrad, se policy/app/chatt.py): användaren väljer AVSIKT via lanen —
// Öppen → molnmodell (skalar), Säker → lokal modell. Klassningen sätter GOLVET: hittar
// den personuppgifter eller känsligt tvingas svaret lokalt OCH användaren får veta det.
// Modell-händelsen kommer först i strömmen, så chippen står där innan texten börjar
// komma. Ett tyst modellbyte vore sämre än inget byte alls.
//
// Ingenting sparas på servern. Samtalet lever i den här komponentens state och försvinner
// när fliken stängs — det håller chatten utanför gallrings- och registerfrågorna.
import { useEffect, useRef, useState } from 'react';
import { ArrowUp, Cloud, Loader2, Paperclip, Server, ShieldAlert, Sparkles, Square, Trash2 } from 'lucide-react';
import { chattBekrafta, chattStream, type ChatMsg } from '../lib/api';
import { buildAttachmentBlock, type Attachment } from '../lib/attachments';

interface Props {
  initialQuestion?: string;
  /** Filer användaren bifogade på startsidan. Följer med hit sedan 2026-09-09 — förut
   *  kastades de när man bytte läge till "Chatta", och AI:n svarade om ett dokument den
   *  aldrig sett. Innehållet läggs i FÖRSTA frågan, så det finns kvar i historiken när
   *  man ställer följdfrågor. */
  attachments?: Attachment[];
  openLane: boolean;
  onOpenLaneChange: (open: boolean) => void;
  onBack: () => void;
}

// Ett meddelande i vyn. `val` sätts på AI-svar när modell-händelsen kommit.
interface Bubbla extends ChatMsg {
  val?: { klass?: string; tvingad_lokal?: boolean; orsak?: string };
  fel?: string;
  /** Det användaren själv skrev. `content` kan dessutom innehålla bifogat filinnehåll —
   *  det ska modellen se, inte läsaren. */
  visa?: string;
  /** Filnamn att visa som chip under bubblan. */
  bilagor?: string[];
  /** Bevakningsverktyg som chatten använde för svaret (öppet läge). */
  verktyg?: string[];
  /** Förslag som väntar på användarens knapp. Modellen kan inte genomföra dem själv. */
  forslag?: Forslag[];
}

interface Forslag {
  id: string;
  text: string;
  status: 'vantar' | 'arbetar' | 'klar' | 'avbruten' | 'fel';
  svar?: string;
}

const VERKTYGSNAMN: Record<string, string> = {
  lista_bevakningar: 'Läste dina bevakningar',
  visa_traffar: 'Hämtade träffar',
  visa_kallkatalog: 'Läste källkatalogen',
  snabbrapport: 'Skrev en snabbrapport',
  skapa_bevakning: 'Tog fram ett förslag',
};

// Chippen under ett AI-svar: vilken AI som svarade, och varför.
function ModellChip({ val }: { val: NonNullable<Bubbla['val']> }) {
  const lokal = val.klass !== 'öppen';
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-ink-2">
      <span
        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-medium ${
          lokal
            ? 'border-gran/30 bg-gran-bg text-gran'
            : 'border-line bg-bris/50 text-ink-2'
        }`}
      >
        {lokal ? <Server size={12} aria-hidden="true" /> : <Cloud size={12} aria-hidden="true" />}
        {lokal ? 'Organisationens egen server' : 'Molnmodell'}
      </span>
      {val.orsak && <span>{val.orsak}</span>}
    </div>
  );
}

export default function Chat({ initialQuestion, attachments = [], openLane, onOpenLaneChange, onBack }: Props) {
  const [messages, setMessages] = useState<Bubbla[]>([]);
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  // Startfrågan från startsidan ska skickas EN gång, även om React kör effekten två
  // gånger i StrictMode.
  const startadRef = useRef(false);

  // Rulla till botten när nya tokens kommer.
  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight });
  }, [messages]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const skicka = (fraga: string, bilagor: Attachment[] = []) => {
    const text = fraga.trim();
    if ((!text && !bilagor.length) || busy) return;
    // Bilagornas innehåll skickas MED i meddelandet (inte vid sidan om), så att det
    // ligger kvar i historiken vid följdfrågor. `visa` är det användaren själv skrev —
    // bubblan ska inte visa hela kalkylbladet. Samma greppet som i byggverkstaden.
    const block = buildAttachmentBlock(bilagor, openLane);
    const utgaende = block ? `${text}${block}` : text;

    // Historiken som skickas är bara det som redan står i vyn — servern beskär den
    // och släpper bara igenom user/assistant, så inget kan smyga in en systemprompt.
    const historik: ChatMsg[] = messages
      .filter((m) => !m.fel && m.content)
      .map((m) => ({ role: m.role, content: m.content }));

    setMessages((prev) => [
      ...prev,
      { role: 'user', content: utgaende, visa: text, bilagor: bilagor.map((b) => b.name) },
      { role: 'assistant', content: '' },
    ]);
    setValue('');
    setBusy(true);

    const ctrl = new AbortController();
    abortRef.current = ctrl;

    // Uppdaterar den sista bubblan (AI-svaret som just skapades).
    const uppdateraSvar = (patch: (b: Bubbla) => Bubbla) =>
      setMessages((prev) => {
        if (!prev.length) return prev;
        const kopia = prev.slice();
        kopia[kopia.length - 1] = patch(kopia[kopia.length - 1]);
        return kopia;
      });

    chattStream({ fraga: utgaende, historik, oppetLage: openLane, signal: ctrl.signal }, (e) => {
      if (e.type === 'modell') {
        uppdateraSvar((b) => ({ ...b, val: { klass: e.klass, tvingad_lokal: e.tvingad_lokal, orsak: e.orsak } }));
      } else if (e.type === 'token') {
        uppdateraSvar((b) => ({ ...b, content: b.content + (e.text ?? '') }));
      } else if (e.type === 'error') {
        uppdateraSvar((b) => ({ ...b, fel: e.reason || 'Något gick fel.' }));
      } else if (e.type === 'verktyg' && e.namn) {
        const namn = VERKTYGSNAMN[e.namn] ?? 'Förberedde en ändring';
        uppdateraSvar((b) => ({ ...b, verktyg: (b.verktyg ?? []).includes(namn) ? b.verktyg : [...(b.verktyg ?? []), namn] }));
      } else if (e.type === 'bekrafta' && e.id) {
        const nytt: Forslag = { id: e.id, text: e.text ?? '', status: 'vantar' };
        uppdateraSvar((b) => ({ ...b, forslag: [...(b.forslag ?? []), nytt] }));
      }
    })
      .finally(() => {
        setBusy(false);
        abortRef.current = null;
        textareaRef.current?.focus();
      });
  };

  // Frågan användaren skrev på startsidan innan hen tryckte skicka.
  useEffect(() => {
    if (startadRef.current || (!initialQuestion?.trim() && !attachments.length)) return;
    startadRef.current = true;
    skicka(initialQuestion ?? '', attachments);   // bilagorna följer med i första frågan
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQuestion]);

  const avbryt = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setBusy(false);
  };

  // Knapptryck på ett förslag: servern genomför det med DIN identitet, eller släpper det.
  const svaraForslag = async (mi: number, id: string, bekrafta: boolean) => {
    const satt = (patch: Partial<Forslag>) =>
      setMessages((prev) => prev.map((m, i) => (i !== mi ? m : {
        ...m, forslag: m.forslag?.map((f) => (f.id === id ? { ...f, ...patch } : f)),
      })));
    satt({ status: 'arbetar' });
    const r = await chattBekrafta(id, bekrafta);
    satt({ status: !r.ok ? 'fel' : bekrafta ? 'klar' : 'avbruten', svar: r.text });
  };

  const tomt = messages.length === 0;

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col px-4 py-6 sm:px-6">
      {/* Rubrikrad: läge + rensa. Lanen är samma val som på startsidan — Öppen = moln
          (snabbt, inget känsligt), Säker = allt stannar på organisationens server. */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-ink">Fråga AI:n</h1>
          <p className="mt-0.5 text-sm text-ink-2">
            Vanlig chatt. Vill du bygga något i stället?{' '}
            <button type="button" onClick={onBack} className="font-medium text-accent underline-offset-2 hover:underline">
              Gå till bygget
            </button>
            .
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex items-center gap-1 rounded-full border border-line bg-white p-1" role="group" aria-label="Välj läge">
            <button
              type="button"
              onClick={() => onOpenLaneChange(false)}
              aria-pressed={!openLane}
              title="Allt stannar på organisationens egen server i Sverige. Långsammare, men inget lämnar huset."
              className={`flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm font-medium transition-colors ${!openLane ? 'bg-accent text-on-accent' : 'text-ink-2 hover:bg-bris'}`}
            >
              <Server size={14} aria-hidden="true" /> Internt
            </button>
            <button
              type="button"
              onClick={() => onOpenLaneChange(true)}
              aria-pressed={openLane}
              title="Snabbast. Molnmodell. För allmänna frågor, texter och idéer — inget känsligt."
              className={`flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm font-medium transition-colors ${openLane ? 'bg-accent text-on-accent' : 'text-ink-2 hover:bg-bris'}`}
            >
              <Cloud size={14} aria-hidden="true" /> Öppet
            </button>
          </div>
          {!tomt && (
            <button
              type="button"
              onClick={() => { avbryt(); setMessages([]); }}
              className="flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-sm text-ink-2 transition-colors hover:bg-bris"
            >
              <Trash2 size={14} aria-hidden="true" /> Rensa
            </button>
          )}
        </div>
      </div>

      {/* Samtalet */}
      <div ref={listRef} className="min-h-0 flex-1 space-y-4 overflow-y-auto rounded-2xl border border-line bg-white p-4" aria-live="polite">
        {tomt ? (
          <p className="py-10 text-center text-sm text-ink-2">
            Skriv en fråga så sätter vi igång. Chatten känner inte till organisationens egna dokument —
            kontrollera svaret innan du använder det.
          </p>
        ) : (
          messages.map((m, i) => (
            <div key={i} className={m.role === 'user' ? 'flex justify-end' : ''}>
              <div className={m.role === 'user' ? 'max-w-[85%]' : 'w-full'}>
                <div
                  className={`whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed ${
                    m.role === 'user' ? 'bg-accent text-on-accent' : 'bg-bris/40 text-ink'
                  }`}
                >
                  {m.role === 'user' && m.visa !== undefined ? (
                    m.visa || <span className="opacity-80">(bara bifogad fil)</span>
                  ) : m.role === 'assistant' && m.fel ? (
                    <span className="text-accent">{m.fel}</span>
                  ) : (
                    m.content || (busy && i === messages.length - 1 ? '…' : '')
                  )}
                </div>
                {/* Bifogade filer syns som chip — annars vet man inte om underlaget
                    följde med när man bytte från bygge till chatt. */}
                {m.role === 'user' && !!m.bilagor?.length && (
                  <div className="mt-1.5 flex flex-wrap justify-end gap-1.5">
                    {m.bilagor.map((namn) => (
                      <span key={namn} className="inline-flex items-center gap-1 rounded-lg border border-line bg-white px-2 py-1 text-xs text-ink-2">
                        <Paperclip size={12} aria-hidden="true" /> {namn}
                      </span>
                    ))}
                  </div>
                )}
                {m.role === 'assistant' && !!m.verktyg?.length && (
                  <div className="mt-1.5 flex flex-wrap gap-1.5 text-xs text-ink-2">
                    {m.verktyg.map((v) => (
                      <span key={v} className="rounded-full border border-line bg-white px-2.5 py-1">🛰️ {v}</span>
                    ))}
                  </div>
                )}
                {/* Förslag från bevakningsverktygen. Inget ändras förrän användaren klickar. */}
                {m.role === 'assistant' && m.forslag?.map((f) => (
                  <div key={f.id} className="mt-2 rounded-xl border border-accent/30 bg-white px-3 py-2.5 text-sm text-ink">
                    <div className="text-xs font-semibold uppercase tracking-wide text-accent">Förslag — inget är ändrat än</div>
                    <div className="mt-1">{f.text}</div>
                    {f.status === 'vantar' || f.status === 'arbetar' ? (
                      <div className="mt-2 flex gap-2">
                        <button
                          type="button"
                          disabled={f.status === 'arbetar'}
                          onClick={() => svaraForslag(i, f.id, true)}
                          className="rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent disabled:opacity-60"
                        >
                          {f.status === 'arbetar' ? 'Sparar…' : 'Bekräfta'}
                        </button>
                        <button
                          type="button"
                          disabled={f.status === 'arbetar'}
                          onClick={() => svaraForslag(i, f.id, false)}
                          className="rounded-lg border border-line px-3 py-1.5 text-xs font-medium text-ink-2 hover:bg-bris disabled:opacity-60"
                        >
                          Avbryt
                        </button>
                      </div>
                    ) : (
                      <div className={`mt-1.5 text-xs ${f.status === 'fel' ? 'text-accent' : 'text-ink-2'}`}>{f.svar}</div>
                    )}
                  </div>
                ))}
                {m.role === 'assistant' && m.val && !m.fel && <ModellChip val={m.val} />}
                {/* Tvingat modellbyte: säg det rakt ut, med orsaken. */}
                {m.role === 'assistant' && m.val?.tvingad_lokal && (
                  <div className="mt-2 flex items-start gap-2 rounded-xl border border-sommar-dot/40 bg-sommar-bg px-3 py-2 text-xs text-ink">
                    <ShieldAlert size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
                    <span>
                      Du valde Öppen miljö, men meddelandet såg ut att innehålla personuppgifter eller
                      känsliga uppgifter. Svaret togs därför fram <b>lokalt på organisationens server</b> — inget
                      skickades till någon molntjänst.
                    </span>
                  </div>
                )}
              </div>
            </div>
          ))
        )}
      </div>

      {/* Skickrad */}
      <div className="mt-3 rounded-2xl border border-line bg-white p-2 shadow-sm">
        <textarea
          ref={textareaRef}
          rows={2}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              skicka(value);
            }
          }}
          placeholder="Skriv ditt meddelande…"
          aria-label="Ditt meddelande"
          className="w-full resize-none bg-transparent px-2 py-1.5 text-sm text-ink outline-none placeholder:text-ink-2/70"
        />
        <div className="flex items-center justify-between gap-2 px-1">
          <span className="flex items-center gap-1.5 text-xs text-ink-2">
            <Sparkles size={13} aria-hidden="true" />
            {openLane ? 'Öppet läge — molnmodell, inget känsligt' : 'Internt läge — stannar på organisationens server'}
          </span>
          {busy ? (
            <button
              type="button"
              onClick={avbryt}
              aria-label="Avbryt svaret"
              className="flex h-9 w-9 items-center justify-center rounded-full border border-line text-ink-2 transition-colors hover:bg-bris"
            >
              <Square size={15} aria-hidden="true" />
            </button>
          ) : (
            <button
              type="button"
              onClick={() => skicka(value)}
              disabled={!value.trim()}
              aria-label="Skicka"
              className="flex h-9 w-9 items-center justify-center rounded-full bg-gradient-to-br from-accent to-accent-dk text-on-accent shadow-sm transition-all hover:shadow-md disabled:bg-none disabled:bg-surface-2 disabled:text-ink-3 disabled:shadow-none"
            >
              {busy ? <Loader2 size={17} className="animate-spin" aria-hidden="true" /> : <ArrowUp size={17} aria-hidden="true" />}
            </button>
          )}
        </div>
      </div>
      <p className="mt-2 px-1 text-xs text-ink-2">
        Samtalet sparas inte på servern — det ligger i din webbläsare och försvinner när du stänger fliken.
      </p>
    </div>
  );
}
