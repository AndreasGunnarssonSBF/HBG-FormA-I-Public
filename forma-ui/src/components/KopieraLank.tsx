import { useEffect, useRef, useState } from 'react';
import { Check, Copy } from 'lucide-react';

interface Props {
  url: string;
  /** Ledtext ovanför fältet. Utelämnas där sammanhanget redan säger vad länken är. */
  etikett?: string;
  className?: string;
}

/**
 * Publik adress + kopiera-knapp.
 *
 * Adressen visas i ett läsbart fält och inte bara bakom en knapp: ägaren ska kunna
 * SE länken innan hen skickar den vidare. En ensam kopiera-knapp kräver att man
 * litar på att rätt sak hamnade i urklippet — och det är just den här länken som
 * går ut till lärare och elever.
 *
 * ⚠️ `navigator.clipboard` finns bara i säker kontext (https eller localhost). I
 * drift är allt https, men lokal dev över http:// saknar den helt. Därför
 * fallbacken med markering + execCommand — och därför är fältet markeringsbart
 * även om båda vägarna fallerar: då kan användaren kopiera själv med Ctrl+C.
 */
export default function KopieraLank({ url, etikett, className = '' }: Props) {
  const [kopierad, setKopierad] = useState(false);
  const faltet = useRef<HTMLInputElement>(null);

  // Bekräftelsen ska försvinna av sig själv. Timern rensas vid unmount — annars
  // sätter den state på en komponent som redan tagits bort när listan laddas om.
  useEffect(() => {
    if (!kopierad) return;
    const t = window.setTimeout(() => setKopierad(false), 2000);
    return () => window.clearTimeout(t);
  }, [kopierad]);

  const kopiera = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setKopierad(true);
      return;
    } catch {
      /* ingen clipboard-API (osäker kontext eller nekad) — faller igenom */
    }
    const el = faltet.current;
    if (!el) return;
    el.focus();
    el.select();
    try {
      if (document.execCommand('copy')) setKopierad(true);
    } catch {
      /* texten är nu markerad; användaren kan kopiera manuellt */
    }
  };

  return (
    <div className={className}>
      {etikett && <p className="text-xs font-medium text-ink-2">{etikett}</p>}
      <div className={`flex flex-wrap items-center gap-2 ${etikett ? 'mt-1.5' : ''}`}>
        <input
          ref={faltet}
          readOnly
          value={url}
          aria-label="Publik adress till appen"
          onFocus={(e) => e.currentTarget.select()}
          className="min-w-0 flex-1 rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 font-mono text-xs text-ink"
        />
        <a
          href={url}
          target="_blank"
          rel="noreferrer"
          className="shrink-0 rounded-lg border border-line bg-white px-3 py-1.5 text-sm text-ink no-underline transition-colors hover:bg-bris"
        >
          Öppna ↗
        </a>
        <button
          type="button"
          onClick={kopiera}
          className="flex shrink-0 items-center gap-1.5 rounded-lg border border-line bg-white px-3 py-1.5 text-sm text-ink transition-colors hover:bg-bris"
        >
          {kopierad ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
          {kopierad ? 'Kopierad' : 'Kopiera'}
        </button>
      </div>
      {/* Skärmläsaren måste få veta att kopieringen lyckades — ikonbytet syns inte. */}
      <span aria-live="polite" className="sr-only">
        {kopierad ? 'Adressen är kopierad till urklipp.' : ''}
      </span>
    </div>
  );
}
