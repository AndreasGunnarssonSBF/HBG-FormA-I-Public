import { useEffect, useState } from 'react';
import { Loader2, CheckCircle2, AlertCircle, Circle } from 'lucide-react';
import { stegRubrik, type GenSteg } from '../lib/gensteg';

// Synlig statusbar så användaren ALLTID ser vad som händer — under genereringen (AI:n
// skriver filer) OCH under bygget ("Kör på server" pollar i upp till 7,5 min och kändes
// tidigare helt tyst). Drivs av samma signaler som Workspace redan har: status (SSE
// generering), publishing/buildMsg (server-bygget) och antal genererade filer.
type Props = {
  status: 'generating' | 'done' | 'error';
  publishing: boolean;
  fileCount: number;
  model?: string;
  buildMsg?: string;
  // Planen före koden / kontrollen efter (organisationens egen modell). Se lib/gensteg.ts.
  steg?: GenSteg;
  published: boolean;
  // Utkastläget: finns det byggda ändringar som kollegorna inte ser än?
  opublicerat?: boolean;
};

type Tone = 'active' | 'ok' | 'error' | 'idle';
type Phase = { key: 'gen' | 'build' | 'ready' | 'error'; label: string; detail: string; tone: Tone };

function derivePhase(p: Props, secs: number): Phase {
  const buildFailed = !!p.buildMsg && p.buildMsg.startsWith('Bygget misslyckades');
  if (p.status === 'error' || buildFailed) {
    return { key: 'error', label: 'Något gick fel', detail: p.buildMsg || 'Försök igen, eller be om en ändring i chatten.', tone: 'error' };
  }
  if (p.publishing) {
    const repairing = !!p.buildMsg && p.buildMsg.includes('laga');
    const base = repairing ? 'Lagar appen automatiskt' : 'Bygger på servern';
    const detail = (p.buildMsg && p.buildMsg.trim()) || 'Installerar paket och bygger appen…';
    return { key: 'build', label: base, detail: `${detail}${secs ? ` · ${secs}s` : ''}`, tone: 'active' };
  }
  if (p.status === 'generating') {
    const stegLabel = stegRubrik(p.steg ?? null);
    if (stegLabel && p.steg) {
      return { key: 'gen', label: stegLabel, detail: p.steg.text, tone: 'active' };
    }
    const writing = p.fileCount > 0;
    return {
      key: 'gen',
      label: writing ? 'Skriver appen' : 'Förstår din idé',
      detail: writing
        ? `${p.fileCount} ${p.fileCount === 1 ? 'fil' : 'filer'} skapade${p.model ? ` · ${p.model}` : ''}`
        : 'AI:n planerar och börjar skriva kod…',
      tone: 'active',
    };
  }
  if (p.published) {
    return p.opublicerat
      ? { key: 'ready', label: 'Klar – utkastet är byggt', detail: 'Du ser utkastet. Tryck "Publicera ändringar" när du är nöjd — först då ser kollegorna det.', tone: 'ok' }
      : { key: 'ready', label: 'Klar – allt är publicerat', detail: 'Kollegorna ser samma version som du.', tone: 'ok' };
  }
  return {
    key: 'ready',
    label: 'Koden är klar',
    detail: `${p.fileCount} ${p.fileCount === 1 ? 'fil' : 'filer'} · klicka "Bygg om" för att bygga utkastet.`,
    tone: 'idle',
  };
}

const STEPS: { key: Phase['key']; label: string }[] = [
  { key: 'gen', label: 'Skriver' },
  { key: 'build', label: 'Bygger' },
  { key: 'ready', label: 'Klar' },
];

export default function StatusBar(props: Props) {
  const [secs, setSecs] = useState(0);
  // Förfluten tid räknas under bygget (där väntan är som längst och kändes tyst).
  useEffect(() => {
    if (!props.publishing) { setSecs(0); return; }
    setSecs(0);
    const t = setInterval(() => setSecs((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [props.publishing]);

  const phase = derivePhase(props, secs);
  const active = phase.tone === 'active';
  const activeIdx = phase.key === 'build' ? 1 : phase.key === 'ready' ? 2 : props.publishing ? 1 : 0;

  const Icon = active ? Loader2 : phase.tone === 'error' ? AlertCircle : phase.tone === 'idle' ? Circle : CheckCircle2;

  return (
    <div className="border-b border-line bg-white px-5 py-2" aria-live="polite">
      <style>{'@keyframes formaIndet{0%{left:-40%}100%{left:100%}}'}</style>
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <Icon
            size={16}
            aria-hidden="true"
            className={
              'shrink-0 ' +
              (active ? 'animate-spin text-accent' : phase.tone === 'idle' ? 'text-ink-2' : 'text-accent')
            }
          />
          <span className="shrink-0 text-sm font-medium text-ink">{phase.label}</span>
          <span className="truncate text-xs text-ink-2">{phase.detail}</span>
        </div>
        {/* Passiv status, inte en kontroll. Pillerna såg ut som en segmenterad väljare
            man kunde klicka i (åtgärdslistan, mindre fixar) — nu en stegkedja med prick
            och streck, som prototypens "Beskriv — Skriver — Bygger — Klar". */}
        {phase.key !== 'error' && (
          <ol className="hidden shrink-0 items-center gap-2 sm:flex" aria-label="Förlopp">
            {STEPS.map((s, i) => (
              <li key={s.key} className="flex items-center gap-2">
                {i > 0 && <span className="h-px w-5 bg-line" aria-hidden="true" />}
                <span
                  className={
                    'flex items-center gap-1.5 text-xs ' +
                    (i === activeIdx ? 'font-medium text-ink' : i < activeIdx ? 'text-ink-2' : 'text-ink-2/60')
                  }
                  aria-current={i === activeIdx ? 'step' : undefined}
                >
                  <span
                    aria-hidden="true"
                    className={
                      'h-1.5 w-1.5 rounded-full ' +
                      (i < activeIdx ? 'bg-accent/40' : i === activeIdx ? 'bg-accent' : 'bg-line')
                    }
                  />
                  {s.label}
                </span>
              </li>
            ))}
          </ol>
        )}
      </div>
      {active && (
        <div className="relative mt-2 h-1 overflow-hidden rounded-full bg-bris">
          <div
            className="absolute top-0 h-full w-2/5 rounded-full bg-accent"
            style={{ animation: 'formaIndet 1.2s ease-in-out infinite' }}
          />
        </div>
      )}
    </div>
  );
}
