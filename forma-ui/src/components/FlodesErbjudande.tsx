import { useEffect, useState } from 'react';
import { Loader2, Sparkles } from 'lucide-react';
import { begarFlode, byggFlode, kollaFlode, type ByggtFlode, type FlodeSvar } from '../lib/api';
import * as ADR from '../lib/adresser';

/**
 * Erbjudandet "det här låter som ett flöde, inte en app — vi bygger det i n8n".
 *
 * Låg tidigare bara på startsidan. Rapporterat 2026-09-18: en användare som frågade om
 * schemakörning och e-post INNE i en påbörjad app fick bara bygg-modellens nej-lista
 * ("appen har ingen internetåtkomst, ingen e-postserver är kopplad") — sann om appar,
 * men utan väg vidare. Slutsatsen blev "n8n-kopplingen är trasig". Samma erbjudande
 * måste finnas där frågan faktiskt ställs, alltså även i byggchatten.
 *
 * ⚠️ Rutan BLOCKERAR ingenting. Den är ett erbjudande, inte en grind: bygget och
 * chatten fungerar precis som förut bredvid den.
 */

/** Spara flödes-JSON till fil — reservvägen när n8n-nyckeln saknas, och ett sätt att
 *  läsa igenom flödet innan man slår på det. Blob i stället för en data:-länk: en
 *  data-URI med ett stort flöde blir en oläslig adressrad och klipps i vissa klienter. */
function laddaNerFlode(flode: unknown, namn?: string): void {
  const fil = (namn || 'flode').replace(/[^\wåäöÅÄÖ-]+/g, '_').slice(0, 60);
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(flode, null, 2)], { type: 'application/json' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `${fil}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

interface Props {
  /** Texten som ska läsas. Tom sträng = rutan är avstängd (fel läge, tomt fält). */
  text: string;
  /** Texten som skickas till bygget/beställningen. Default: `text`. Startsidan läser
   *  prompt + bilagor men bygger på enbart prompten. */
  byggText?: string;
  isAdmin?: boolean;
  /** Kopplar beställningen till appen man står i — kön blir obrukbar utan den. */
  appId?: string;
  /** Var rutan står. Styr bara den avslutande raden: på startsidan har man inte tryckt
   *  Bygg än, i chatten finns appen redan. */
  kontext?: 'start' | 'chatt';
}

export default function FlodesErbjudande({ text, byggText, isAdmin, appId, kontext = 'start' }: Props) {
  const [flode, setFlode] = useState<FlodeSvar | null>(null);
  const [begard, setBegard] = useState(false);
  const [bygger, setBygger] = useState(false);
  const [fel, setFel] = useState('');
  const [byggt, setByggt] = useState<ByggtFlode | null>(null);
  // "Inte nu" (2026-10-14): detektorn läser ord, inte avsikt — en inklistrad NIS 2-text
  // med "regelbundet" och "bevakas" fick rutan att ligga kvar över hela inmatningen,
  // utan väg att få bort den. Stängd gäller tills fältet töms (meddelandet skickat).
  const [dold, setDold] = useState(false);

  useEffect(() => {
    const underlag = (text || '').trim();
    if (!underlag) { setFlode(null); setDold(false); return; }
    const ctrl = new AbortController();
    const t = setTimeout(async () => {
      const f = await kollaFlode(underlag, ctrl.signal);
      if (!ctrl.signal.aborted) setFlode(f);
    }, 500); // hinner skriva färdigt en mening innan vi frågar
    return () => { clearTimeout(t); ctrl.abort(); };
  }, [text]);

  if (!flode?.flode || dold) return null;
  const skickas = (byggText ?? text).trim();

  return (
    <div className="mt-2 rounded-xl border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900">
      <b>Det här låter som ett flöde, inte en app.</b>{' '}
      {begard ? (
        <>Tack — beställningen är noterad. Någon hör av sig.</>
      ) : (
        <>
          Vi kan bygga det åt dig i <b>n8n</b>, som kör på schema, hämtar från
          internet och skickar e-post.
          {Array.isArray(flode.varfor) && flode.varfor.length > 0 && (
            <ul className="mt-1 list-disc pl-4 opacity-90">
              {flode.varfor.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          )}
          {/* Admin bygger flödet direkt; övriga beställer det. Flödet landar
              AVAKTIVERAT i n8n oavsett — se policy/app/flodesbygge.py. */}
          {isAdmin ? (
            <button
              type="button"
              disabled={bygger}
              className="mt-1.5 inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-2.5 py-1 font-medium text-white hover:bg-sky-700 disabled:opacity-50"
              onClick={async () => {
                setBygger(true);
                setFel('');
                const r = await byggFlode(skickas);
                setBygger(false);
                if (r.ok) setByggt(r);
                else setFel(r.fel || 'Kunde inte bygga flödet.');
              }}
            >
              {bygger
                ? <Loader2 size={13} className="animate-spin" aria-hidden="true" />
                : <Sparkles size={13} aria-hidden="true" />}
              {bygger ? 'Bygger flödet…' : 'Bygg flödet i n8n'}
            </button>
          ) : (
            <button
              type="button"
              className="mt-1.5 rounded-lg bg-sky-600 px-2.5 py-1 font-medium text-white hover:bg-sky-700"
              onClick={async () => {
                setBegard(true); // svara direkt; en beställning får inte kännas trög
                await begarFlode(skickas, appId);
              }}
            >
              Be oss bygga det i n8n
            </button>
          )}
          {/* Väntetiden är uppmätt, inte gissad: 27 s på molnmodellen, 183 s på
              den lokala. Utan den här raden ser en tyst knapp trasig ut efter en
              halv minut — och då trycker man igen. */}
          {bygger ? (
            <span className="ml-2 opacity-80">
              Tar upp till ett par minuter — längre när bygget sker på organisationens egen server.
            </span>
          ) : (
            <span className="ml-2 opacity-80">
              {kontext === 'chatt'
                ? 'Appen påverkas inte — du kan fortsätta ändra den som vanligt.'
                : 'Du kan bygga appen ändå — knappen kvar.'}
              {!byggt && (
                <button
                  type="button"
                  onClick={() => setDold(true)}
                  className="ml-2 underline hover:text-sky-700"
                >
                  Inte nu
                </button>
              )}
            </span>
          )}
          {fel && <p className="mt-1.5 font-medium text-accent" role="alert">{fel}</p>}
          {byggt && (
            <div className="mt-2 rounded-lg border border-sky-300 bg-white px-2.5 py-2">
              <b>Flödet är byggt — och avstängt.</b>{' '}
              {byggt.importerat
                ? <>Det ligger i n8n som <i>{byggt.n8n_namn}</i>. Läs igenom
                    noderna och slå på det där.{' '}
                    {byggt.egen_nyckel === false && (
                      <b>Obs: det hamnade i plattformsnyckelns vy, inte i din. Lägg
                        in din egen n8n-nyckel under Admin → Flödesbeställningar.</b>
                    )}</>
                : <>Det kunde inte importeras automatiskt (nyckel saknas), men
                    JSON:en nedan går att importera för hand i n8n.</>}
              <div className="mt-1.5 flex flex-wrap gap-2">
                <a
                  href={`${ADR.N8N}/home/workflows`}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-lg bg-sky-600 px-2.5 py-1 font-medium text-white hover:bg-sky-700"
                >
                  Öppna i n8n
                </a>
                <button
                  type="button"
                  onClick={() => laddaNerFlode(byggt.flode, byggt.n8n_namn)}
                  className="rounded-lg border border-sky-300 px-2.5 py-1 font-medium text-sky-900 hover:bg-sky-50"
                >
                  Ladda ner JSON
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
