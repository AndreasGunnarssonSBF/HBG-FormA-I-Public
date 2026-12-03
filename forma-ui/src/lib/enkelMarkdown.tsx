import { Fragment, type ReactNode } from 'react';

// Utbildningens text är markdown (utvecklarpaketet). Den använder bara stycken, fetstil,
// punktlistor, numrerade listor, tabeller och bilder — så vi tolkar just det, som React-
// element. Ingen HTML från filen hamnar i sidan, och inget nytt bibliotek behövs.

function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((del, i) =>
    del.startsWith('**') && del.endsWith('**')
      ? <strong key={i} className="font-semibold">{del.slice(2, -2)}</strong>
      : <Fragment key={i}>{del}</Fragment>,
  );
}

const BILD = /^!\[([^\]]*)\]\(([^)]+)\)\s*$/;

function cells(rad: string): string[] {
  return rad.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
}

type Radtyp = 'bild' | 'tabell' | 'punkt' | 'nummer' | 'text';

function radtyp(r: string): Radtyp {
  if (BILD.test(r)) return 'bild';
  if (r.trim().startsWith('|')) return 'tabell';
  if (/^\s*[-*] /.test(r)) return 'punkt';
  if (/^\s*\d+\. /.test(r)) return 'nummer';
  return 'text';
}

/** Ett stycke kan börja med en rad text och fortsätta med en lista ("Det här kan du:\n- …").
 *  Dela därför upp i följder av rader av samma slag. */
function block(text: string): string[] {
  const ut: string[] = [];
  for (const stycke of text.replace(/\r/g, '').split(/\n\s*\n/)) {
    let aktuell: string[] = [];
    let typ: Radtyp | null = null;
    for (const r of stycke.split('\n')) {
      if (!r.trim()) continue;
      const t = radtyp(r);
      if (typ !== null && (t !== typ || t === 'bild')) { ut.push(aktuell.join('\n')); aktuell = []; }
      aktuell.push(r);
      typ = t;
    }
    if (aktuell.length) ut.push(aktuell.join('\n'));
  }
  return ut;
}

/** `bildBas` = katalogen bildernas relativa sökvägar utgår från, t.ex. "/utbildning/". */
export function EnkelMarkdown({ text, bildBas }: { text: string; bildBas: string }) {
  return (
    <>
      {block(text).map((b, i) => {
        const rader = b.split('\n');
        const bild = rader.length === 1 ? BILD.exec(b) : null;
        if (bild) {
          return (
            <figure key={i} className="my-5">
              <img src={bildBas + bild[2]} alt={bild[1]} className="h-auto w-full max-w-full" />
            </figure>
          );
        }
        if (rader.every((r) => r.trim().startsWith('|'))) {
          const [huvud, , ...kropp] = rader;
          return (
            <div key={i} className="my-4 overflow-x-auto">
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr>{cells(huvud).map((c, j) => <th key={j} scope="col" className="border-b border-line-2 px-2 py-1.5 text-left font-semibold text-ink">{inline(c)}</th>)}</tr>
                </thead>
                <tbody>
                  {kropp.map((r, k) => (
                    <tr key={k}>
                      {cells(r).map((c, j) =>
                        j === 0
                          ? <th key={j} scope="row" className="border-b border-line px-2 py-1.5 text-left align-top font-medium text-ink">{inline(c)}</th>
                          : <td key={j} className="border-b border-line px-2 py-1.5 align-top text-ink">{inline(c)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        if (rader.every((r) => /^\s*[-*] /.test(r))) {
          return (
            <ul key={i} className="my-3 list-disc space-y-1 pl-5">
              {rader.map((r, j) => <li key={j}>{inline(r.replace(/^\s*[-*] /, ''))}</li>)}
            </ul>
          );
        }
        if (rader.every((r) => /^\s*\d+\. /.test(r))) {
          return (
            <ol key={i} className="my-3 list-decimal space-y-1 pl-5">
              {rader.map((r, j) => <li key={j}>{inline(r.replace(/^\s*\d+\. /, ''))}</li>)}
            </ol>
          );
        }
        return <p key={i} className="my-3">{inline(rader.join(' '))}</p>;
      })}
    </>
  );
}
