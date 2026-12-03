// Rundtur / guidad produkttur ovanpå den RIKTIGA forma-ui-gui:n.
//
// Syfte: lära nya användare hur FormA(I) faktiskt används — genom att spotlighta de
// verkliga skärmelementen (prompt-rutan, Säker/Öppen-väljaren, mallgalleriet, bygg-knappen)
// och driva dem steg för steg, med säkerheten invävd i sitt naturliga sammanhang.
//
// - Läser upp texten med webbläsarens taluppläsning (Web Speech API) på svenska (t.ex. rösten
//   "Bengt" på Windows) OM en sv-röst finns; annars tyst med bildtext. Ingen egress — OS-lokal TTS.
// - Självspelande (auto-nästa när uppläsningen är klar) med paus/kliv → kan skärminspelas till film.
// - Rensar efter sig: återställer det den ändrat (prompt-text, lane, mallval) när den stängs.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Volume2, VolumeX, Pause, Play, ChevronRight, ChevronLeft, X } from 'lucide-react';

export interface TourStep {
  target?: string; // CSS-selektor för elementet som ska spotlightas; utelämnas → centrerad bubbla
  title: string;
  text: string; // berättartext (läses upp + visas)
  onEnter?: () => void; // sidoeffekt vid stegets start (skriv exempel, växla lane, öppna mallar…)
  placement?: 'top' | 'bottom' | 'left' | 'right' | 'center';
  // Vilken inspelning (tour-<ljud>.mp3) steget hör till. Sätts av buildTour, så att ett
  // steg som filtreras bort (t.ex. mallarna för den som inte är admin) inte flyttar rösten.
  ljud?: number;
}

interface Props {
  steps: TourStep[];
  open: boolean;
  onClose: () => void;
  autoplay?: boolean;
  // Bas-URL för förinspelad berättarröst. Steg i spelar `${audioBase}/tour-${i}.mp3`
  // (genererad via gatewayens OpenAI-TTS). Faller tillbaka på webbläsarens taluppläsning
  // om filen saknas/inte kan spelas. Ordningen på ljudfilerna MÅSTE matcha steps[].
  audioBase?: string;
}

interface Box { top: number; left: number; width: number; height: number; }

function pickSwedishVoice(): SpeechSynthesisVoice | null {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return null;
  const voices = window.speechSynthesis.getVoices();
  return (
    voices.find((v) => /sv[-_]SE/i.test(v.lang) && /bengt/i.test(v.name)) ||
    voices.find((v) => /sv[-_]SE/i.test(v.lang)) ||
    voices.find((v) => /^sv/i.test(v.lang)) ||
    null
  );
}

export default function GuidedTour({ steps, open, onClose, autoplay = true, audioBase }: Props) {
  const [i, setI] = useState(0);
  const [box, setBox] = useState<Box | null>(null);
  // Spegel av `box` för omförsöks-intervallet nedan: det körs utanför renderingen och
  // skulle annars läsa en inaktuell `box` ur sin closure och fortsätta mäta i onödan.
  const boxRef = useRef<Box | null>(null);
  useEffect(() => { boxRef.current = box; }, [box]);
  const [playing, setPlaying] = useState(autoplay);
  const [muted, setMuted] = useState(false);
  const mutedRef = useRef(muted);
  const playingRef = useRef(playing);
  const advanceTimer = useRef<number | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  mutedRef.current = muted;
  playingRef.current = playing;

  const stopAudio = () => {
    if (audioRef.current) { audioRef.current.onended = null; audioRef.current.onerror = null; audioRef.current.pause(); audioRef.current = null; }
  };

  const step = steps[i];
  const total = steps.length;

  // Mät målelementet (efter ev. onEnter hunnit rendera). Håll bubblan i synk vid scroll/resize.
  const measure = useCallback(() => {
    if (!step?.target) { setBox(null); return; }
    const el = document.querySelector(step.target) as HTMLElement | null;
    if (!el) { setBox(null); return; }
    const r = el.getBoundingClientRect();
    setBox({ top: r.top, left: r.left, width: r.width, height: r.height });
  }, [step]);

  const speak = useCallback((text: string, onDone: () => void) => {
    if (typeof window === 'undefined' || !('speechSynthesis' in window) || mutedRef.current) {
      // Ingen röst → auto-nästa efter en läsbar tid (≈ ord/2.7 per sekund).
      const ms = Math.min(9000, Math.max(2800, (text.split(/\s+/).length / 2.7) * 1000));
      advanceTimer.current = window.setTimeout(onDone, ms);
      return;
    }
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    const v = pickSwedishVoice();
    if (v) u.voice = v;
    u.lang = 'sv-SE';
    u.rate = 1.0;
    u.onend = onDone;
    u.onerror = onDone;
    window.speechSynthesis.speak(u);
  }, []);

  // Berätta steg `idx`: spela förinspelad röst om audioBase satt, annars taluppläsning.
  const narrate = useCallback((idx: number, text: string, onDone: () => void) => {
    stopAudio();
    if (mutedRef.current) { speak(text, onDone); return; }
    if (audioBase) {
      const a = new Audio(`${audioBase}/tour-${idx}.mp3`);
      audioRef.current = a;
      a.onended = () => { if (audioRef.current === a) { audioRef.current = null; onDone(); } };
      a.onerror = () => { if (audioRef.current === a) { audioRef.current = null; speak(text, onDone); } };
      a.play().catch(() => { if (audioRef.current === a) { audioRef.current = null; speak(text, onDone); } });
      return;
    }
    speak(text, onDone);
  }, [audioBase, speak]);

  const clearTimers = () => {
    if (advanceTimer.current) { window.clearTimeout(advanceTimer.current); advanceTimer.current = null; }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) window.speechSynthesis.cancel();
    stopAudio();
  };

  const go = useCallback((next: number) => {
    clearTimers();
    if (next >= total) { onClose(); return; }
    setI(Math.max(0, next));
  }, [total, onClose]);

  // Kör stegets sidoeffekt + mät + läs upp när steget (eller open) ändras.
  useEffect(() => {
    if (!open || !step) return;
    step.onEnter?.();
    // Vänta en frame så React hinner rendera (t.ex. öppnad mallpanel) innan vi mäter.
    const t = window.setTimeout(() => {
      measure();
      if (playingRef.current) {
        narrate(step.ljud ?? i, step.text, () => { if (playingRef.current) go(i + 1); });
      }
    }, 380);
    // Vissa mål finns inte förrän SERVERN har svarat — klassningsrutan dyker upp först
    // när klassningen av den itypade texten kommit tillbaka (ca 0,5 s + nätverk). Utan
    // omförsök hann tur-steget mäta för tidigt, hittade inget element och visade en
    // centrerad bubbla bredvid det den pratade om. Vi fortsätter leta en kort stund och
    // slutar så fort vi hittat målet.
    const retry = window.setInterval(() => { if (boxRef.current) return; measure(); }, 400);
    const stopRetry = window.setTimeout(() => window.clearInterval(retry), 4000);
    return () => {
      window.clearTimeout(t);
      window.clearInterval(retry);
      window.clearTimeout(stopRetry);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [i, open]);

  // Håll spotlighten på plats vid scroll/resize.
  useEffect(() => {
    if (!open) return;
    const h = () => measure();
    window.addEventListener('resize', h);
    window.addEventListener('scroll', h, true);
    const iv = window.setInterval(measure, 500); // fånga layoutskiften efter animationer
    return () => { window.removeEventListener('resize', h); window.removeEventListener('scroll', h, true); window.clearInterval(iv); };
  }, [open, measure]);

  // Städa vid stängning.
  useEffect(() => {
    if (!open) { clearTimers(); setI(0); setPlaying(autoplay); }
  }, [open, autoplay]);

  useEffect(() => () => clearTimers(), []);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
      else if (e.key === 'ArrowRight') { setPlaying(false); go(i + 1); }
      else if (e.key === 'ArrowLeft') { setPlaying(false); go(i - 1); }
      else if (e.key === ' ') { e.preventDefault(); togglePlay(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, i]);

  const togglePlay = () => {
    setPlaying((p) => {
      const np = !p;
      if (!np) clearTimers();
      else if (step) narrate(step.ljud ?? i, step.text, () => { if (playingRef.current) go(i + 1); });
      return np;
    });
  };

  if (!open || !step) return null;

  // Bubbelposition: under målet om plats finns, annars ovanför; centrerad om inget mål.
  const pad = 8;
  const vh = typeof window !== 'undefined' ? window.innerHeight : 800;
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1200;
  const bubbleW = Math.min(360, vw - 32);
  let bubbleStyle: React.CSSProperties;
  if (box) {
    const below = box.top + box.height + pad;
    const wantTop = below + 180 < vh ? below : Math.max(12, box.top - 180);
    let left = box.left + box.width / 2 - bubbleW / 2;
    left = Math.max(12, Math.min(left, vw - bubbleW - 12));
    bubbleStyle = { top: wantTop, left, width: bubbleW };
  } else {
    bubbleStyle = { top: vh / 2 - 110, left: vw / 2 - bubbleW / 2, width: bubbleW };
  }

  return (
    <div className="fixed inset-0 z-[100]" role="dialog" aria-modal="true" aria-label="Rundtur">
      {/* Spotlight: en ram runt målet med enorm skugga som dimmar allt annat. */}
      {box ? (
        <div
          className="pointer-events-none absolute rounded-xl transition-all duration-300"
          style={{
            top: box.top - 6, left: box.left - 6, width: box.width + 12, height: box.height + 12,
            boxShadow: '0 0 0 9999px rgba(23,16,18,0.66)', outline: '3px solid #f4a9b8', borderRadius: 14,
          }}
        />
      ) : (
        <div className="absolute inset-0" style={{ background: 'rgba(23,16,18,0.66)' }} />
      )}

      {/* Bubbla */}
      <div
        className="absolute rounded-2xl border border-line bg-white p-4 shadow-xl"
        style={bubbleStyle}
      >
        <div className="mb-1 flex items-center justify-between">
          <span className="text-xs font-semibold uppercase tracking-wide text-accent">
            Rundtur · {i + 1}/{total}
          </span>
          <button type="button" onClick={onClose} aria-label="Avsluta rundtur"
            className="flex h-6 w-6 items-center justify-center rounded text-ink-2 hover:bg-bris hover:text-accent">
            <X size={15} aria-hidden="true" />
          </button>
        </div>
        <h3 className="text-base font-semibold text-ink">{step.title}</h3>
        <p className="mt-1 text-sm leading-relaxed text-ink-2">{step.text}</p>

        <div className="mt-3 flex items-center gap-1.5">
          <button type="button" onClick={() => { setPlaying(false); go(i - 1); }} disabled={i === 0}
            aria-label="Föregående"
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-line text-ink-2 transition-colors hover:bg-bris disabled:opacity-40">
            <ChevronLeft size={16} aria-hidden="true" />
          </button>
          <button type="button" onClick={togglePlay} aria-label={playing ? 'Pausa' : 'Spela'}
            className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-on-accent transition-colors hover:opacity-90">
            {playing ? <Pause size={15} aria-hidden="true" /> : <Play size={15} aria-hidden="true" />}
          </button>
          <button type="button" onClick={() => { setPlaying(false); go(i + 1); }} aria-label="Nästa"
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-line text-ink-2 transition-colors hover:bg-bris">
            <ChevronRight size={16} aria-hidden="true" />
          </button>
          <button type="button" onClick={() => setMuted((m) => { const nm = !m; if (nm) { if ('speechSynthesis' in window) window.speechSynthesis.cancel(); stopAudio(); } return nm; })}
            aria-label={muted ? 'Slå på röst' : 'Stäng av röst'}
            className="ml-auto flex h-8 w-8 items-center justify-center rounded-lg border border-line text-ink-2 transition-colors hover:bg-bris">
            {muted ? <VolumeX size={15} aria-hidden="true" /> : <Volume2 size={15} aria-hidden="true" />}
          </button>
          <button type="button" onClick={onClose}
            className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-ink-2 transition-colors hover:bg-bris hover:text-accent">
            Avsluta
          </button>
        </div>
      </div>
    </div>
  );
}
