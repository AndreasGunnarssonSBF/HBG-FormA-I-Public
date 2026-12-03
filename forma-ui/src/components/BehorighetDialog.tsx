// Fliken Behörighet i Mina appar (behörighet per post, steg 2, 2026-11-20).
// Ägaren väljer en regel per samling och kopplar personer till roller. Servern verkställer
// reglerna (app-sandbox: data-proxyn och peer-proxyn) — dialogen ändrar bara inställningen.
// En strängare regel gäller direkt; en regel som låter fler se andras poster kräver en
// bekräftelse först (planen A3.6).
import { useEffect, useState } from 'react';
import { AnimatePresence, m, useReducedMotion } from 'framer-motion';
import { Plus, Trash2, X } from 'lucide-react';
import {
  hamtaBehorighet, sattSamlingsregel, sattAppRoll, taBortAppRoll,
  type AppItem, type Behorighet,
} from '../lib/api';
import { REGLER, regelNamn, visarFlerAnForut, giltigtSamlingsnamn, giltigEpost } from '../lib/behorighet';
import DataImport from './DataImport';
import { useProfil } from '../lib/profil';

interface Props {
  app: AppItem | null;
  onClose: () => void;
}

export default function BehorighetDialog({ app, onClose }: Props) {
  const profil = useProfil();
  const reduce = useReducedMotion();
  const [b, setB] = useState<Behorighet | null>(null);
  const [fel, setFel] = useState<string | null>(null);
  const [meddelande, setMeddelande] = useState<string | null>(null);
  const [upptagen, setUpptagen] = useState(false);
  const [nySamling, setNySamling] = useState('');
  const [nyEpost, setNyEpost] = useState('');
  const [nyRoll, setNyRoll] = useState('');
  const [nySeAlla, setNySeAlla] = useState(true);
  const [nyHantera, setNyHantera] = useState(false);

  const pid = app?.project_id ?? '';

  const ladda = async () => {
    if (!pid) return;
    const r = await hamtaBehorighet(pid);
    if (r.ok) { setB(r.data); setFel(null); } else { setFel(r.error); }
  };

  useEffect(() => {
    setB(null); setFel(null); setMeddelande(null); setNySamling(''); setNyEpost(''); setNyRoll('');
    void ladda();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid]);

  const valjRegel = async (samling: string, fran: string, till: string) => {
    if (fran === till) return;
    if (visarFlerAnForut(fran, till) && !window.confirm(
      `Med "${regelNamn(till)}" kan fler se andras poster i "${samling}" än i dag. ` +
      'Det gäller även allt som redan sparats. Vill du ändra?',
    )) return;
    setUpptagen(true); setMeddelande(null);
    const r = await sattSamlingsregel(pid, samling, till);
    setUpptagen(false);
    if (!r.ok) { setFel(r.error); return; }
    setMeddelande(`"${samling}": ${regelNamn(till)}. Gäller direkt.`);
    await ladda();
  };

  const laggTillSamling = async () => {
    const namn = nySamling.trim();
    if (!giltigtSamlingsnamn(namn)) {
      setFel('Skriv samlingens namn som i appen, till exempel "bokningar" (bokstäver, siffror, - och _).');
      return;
    }
    setNySamling('');
    await valjRegel(namn, 'delad', 'egna');
  };

  const sparaRoll = async (email: string, roll: string, se_alla: boolean, hantera: boolean) => {
    setUpptagen(true); setMeddelande(null);
    const r = await sattAppRoll(pid, email, roll, se_alla, hantera);
    setUpptagen(false);
    if (!r.ok) { setFel(r.error); return false; }
    setFel(null);
    await ladda();
    return true;
  };

  const laggTillRoll = async () => {
    if (!giltigEpost(nyEpost)) { setFel('Ange en giltig e-postadress.'); return; }
    if (!nyRoll.trim()) { setFel('Ge rollen ett namn, till exempel "handläggare".'); return; }
    if (await sparaRoll(nyEpost, nyRoll.trim(), nySeAlla, nyHantera)) {
      setMeddelande(`${nyEpost.trim()} har nu rollen ${nyRoll.trim()}.`);
      setNyEpost(''); setNyRoll('');
    }
  };

  const taBort = async (email: string) => {
    if (!window.confirm(`Ta bort rollen för ${email}?`)) return;
    setUpptagen(true);
    const r = await taBortAppRoll(pid, email);
    setUpptagen(false);
    if (!r.ok) { setFel(r.error); return; }
    setMeddelande(`${email} har ingen roll längre.`);
    await ladda();
  };

  return (
    <AnimatePresence>
      {app && (
        <m.div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4"
          onClick={onClose}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: reduce ? 0 : 0.15 }}
        >
          <m.div
            role="dialog"
            aria-modal="true"
            aria-labelledby="behorighet-titel"
            className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-line bg-white p-6 shadow-xl"
            onClick={(e) => e.stopPropagation()}
            initial={{ opacity: 0, scale: reduce ? 1 : 0.96, y: reduce ? 0 : 8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: reduce ? 1 : 0.96, y: reduce ? 0 : 8 }}
            transition={{ duration: reduce ? 0 : 0.18, ease: 'easeOut' }}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="behorighet-titel" className="text-lg font-semibold text-accent">Vem ser vad i appen?</h2>
                <p className="mt-0.5 truncate text-sm text-ink-2">{app.title || app.project_id}</p>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label="Stäng"
                className="shrink-0 rounded-lg p-1 text-ink-2 transition-colors hover:bg-bris hover:text-accent"
              >
                <X size={18} aria-hidden="true" />
              </button>
            </div>

            <p className="mt-4 rounded-lg bg-bris/60 px-3 py-2 text-sm text-ink">
              Här bestämmer du vem som ser och ändrar det appen sparar. <b>Åtkomst</b> styr vem som kommer
              in i appen; <b>Behörighet</b> styr vad de ser när de är inne. Du som ägare och admins ser alltid allt.
              Reglerna gäller appens poster, inte bifogade filer och bilder.
            </p>

            {fel && (
              <div role="alert" className="mt-3 rounded-lg border border-line bg-bris px-3 py-2 text-sm text-accent">{fel}</div>
            )}
            {meddelande && (
              <div role="status" className="mt-3 rounded-lg border border-line px-3 py-2 text-sm text-ink">{meddelande}</div>
            )}

            {!b && !fel && <p className="mt-4 text-sm text-ink-2">Hämtar…</p>}

            {b && (
              <>
                {((b.forslag?.forslag.length ?? 0) > 0 || (b.forslag?.roller.length ?? 0) > 0) && (
                  <section className="mt-5 rounded-lg border border-line bg-bris/40 p-3" aria-labelledby="forslag-titel">
                    <h3 id="forslag-titel" className="text-sm font-semibold text-ink">Förslag från bygget</h3>
                    <p className="mt-0.5 text-xs text-ink-2">
                      AI:n föreslog det här utifrån din beskrivning. Inget gäller förrän du väljer det.
                    </p>
                    <ul className="mt-2 space-y-1.5">
                      {b.forslag?.forslag.map((f) => {
                        const nu = b.samlingar.find((s) => s.samling === f.samling)?.regel ?? 'delad';
                        return (
                          <li key={f.samling} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                            <span>
                              <b>{f.samling}</b>: {regelNamn(f.regel)}
                              {f.varfor && <span className="text-ink-2"> — {f.varfor}</span>}
                            </span>
                            <button
                              type="button"
                              onClick={() => void valjRegel(f.samling, nu, f.regel)}
                              disabled={upptagen}
                              className="rounded-lg bg-accent px-3 py-1 text-sm font-medium text-on-accent hover:bg-accent-dk disabled:opacity-50"
                            >
                              Använd
                            </button>
                          </li>
                        );
                      })}
                      {b.forslag?.roller.map((r) => (
                        <li key={r.roll} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                          <span>
                            Roll <b>{r.roll}</b>
                            <span className="text-ink-2">
                              {' — '}{[r.se_alla && 'ser alla poster', r.hantera && 'hanterar alla poster'].filter(Boolean).join(', ') || 'inga extra rättigheter'}
                            </span>
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              setNyRoll(r.roll); setNySeAlla(r.se_alla); setNyHantera(r.hantera);
                              document.getElementById('behorighet-ny-epost')?.focus();
                            }}
                            className="rounded-lg border border-line px-3 py-1 text-sm text-ink hover:bg-bris"
                          >
                            Fyll i nedan
                          </button>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                <section className="mt-5" aria-labelledby="samlingar-titel">
                  <h3 id="samlingar-titel" className="text-sm font-semibold text-ink">Det appen sparar</h3>
                  <p className="mt-0.5 text-xs text-ink-2">
                    Poster som sparades före 20 november 2026 har ingen känd skapare. Med en strängare regel
                    syns och ändras de bara av dig och av roller som ser respektive hanterar alla poster.
                  </p>
                  {b.samlingar.length === 0 ? (
                    <p className="mt-1 text-sm text-ink-2">
                      Appen har inte sparat något än. När den har det syns varje samling här, till exempel
                      "bokningar" eller "ärenden". Du kan också lägga till en samling i förväg nedan.
                    </p>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {b.samlingar.map((s) => {
                        const info = REGLER.find((r) => r.id === s.regel);
                        return (
                          <li key={s.samling} className="rounded-lg border border-line p-3">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="text-sm">
                                <span className="font-medium text-ink">{s.samling}</span>
                                <span className="ml-2 text-xs text-ink-2">
                                  {s.antal === 1 ? '1 post' : `${s.antal} poster`}
                                </span>
                              </div>
                              <label className="text-sm">
                                <span className="sr-only">Regel för {s.samling}</span>
                                <select
                                  value={s.regel}
                                  disabled={upptagen}
                                  onChange={(e) => void valjRegel(s.samling, s.regel, e.target.value)}
                                  className="rounded-lg border border-line px-2 py-1 text-sm"
                                >
                                  {REGLER.map((r) => <option key={r.id} value={r.id}>{r.namn}</option>)}
                                  {!info && <option value={s.regel}>{regelNamn(s.regel)}</option>}
                                </select>
                              </label>
                            </div>
                            <p className="mt-1 text-xs text-ink-2">{info?.lang ?? 'Okänd regel: ingen kommer åt samlingen förrän du väljer en regel.'}</p>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <label className="text-sm text-ink">
                      <span className="sr-only">Namn på samling</span>
                      <input
                        value={nySamling}
                        onChange={(e) => setNySamling(e.target.value)}
                        onKeyDown={(e) => { if (e.key === 'Enter') void laggTillSamling(); }}
                        placeholder="samlingens namn, t.ex. ansokningar"
                        className="w-64 rounded-lg border border-line px-2 py-1 text-sm"
                      />
                    </label>
                    <button
                      type="button"
                      onClick={() => void laggTillSamling()}
                      disabled={upptagen || !nySamling.trim()}
                      className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-ink hover:bg-bris disabled:opacity-40"
                    >
                      <Plus size={14} aria-hidden="true" /> Skydda samling
                    </button>
                  </div>
                  <p className="mt-1 text-xs text-ink-2">"Skydda samling" sätter regeln "Var och en ser bara sitt". Du kan ändra den efteråt.</p>
                </section>

                <DataImport
                  pid={pid}
                  samlingar={[...new Set([...b.samlingar.map((s) => s.samling), ...Object.keys(b.datamodell ?? {})])]}
                  onKlar={() => void ladda()}
                />

                {Object.keys(b.datamodell ?? {}).length > 0 && (
                  <section className="mt-6 border-t border-line pt-4" aria-labelledby="datamodell-titel">
                    <h3 id="datamodell-titel" className="text-sm font-semibold text-ink">Datamodell</h3>
                    <p className="mt-0.5 text-xs text-ink-2">
                      Servern kontrollerar varje post mot det här när den sparas. Modellen kommer från bygget och
                      ändras genom att du beskriver ändringen och bygger igen.
                    </p>
                    <ul className="mt-2 space-y-2">
                      {Object.entries(b.datamodell ?? {}).map(([samling, s]) => (
                        <li key={samling} className="rounded-lg border border-line p-3 text-xs text-ink-2">
                          <span className="text-sm font-medium text-ink">{samling}</span>
                          <ul className="mt-1 space-y-0.5">
                            {Object.entries(s.falt).map(([f, r]) => (
                              <li key={f}>
                                <span className="text-ink">{f}</span> — {r.typ}
                                {r.krav ? ', måste fyllas i' : ''}
                                {r.val ? `, en av: ${r.val.join(', ')}` : ''}
                                {r.min !== undefined ? `, minst ${r.min}` : ''}
                                {r.max !== undefined ? `, högst ${r.max}` : ''}
                                {s.unik?.includes(f) ? ', unikt' : ''}
                              </li>
                            ))}
                          </ul>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                <section className="mt-6 border-t border-line pt-4" aria-labelledby="roller-titel">
                  <h3 id="roller-titel" className="text-sm font-semibold text-ink">Roller</h3>
                  <p className="mt-0.5 text-xs text-ink-2">
                    En roll ger mer inne i appen, till exempel en handläggare som ser alla ansökningar. Den ger
                    ingen åtkomst till själva appen — personen behöver också komma in via Dela eller Åtkomst.
                  </p>
                  {b.roller.length > 0 && (
                    <table className="mt-2 w-full text-sm">
                      <thead>
                        <tr className="text-left text-xs text-ink-2">
                          <th className="py-1 font-normal">Person</th>
                          <th className="py-1 font-normal">Roll</th>
                          <th className="py-1 font-normal">Ser alla</th>
                          <th className="py-1 font-normal">Hanterar</th>
                          <th className="py-1"><span className="sr-only">Ta bort</span></th>
                        </tr>
                      </thead>
                      <tbody>
                        {b.roller.map((r) => (
                          <tr key={r.email} className="border-t border-line">
                            <td className="py-1.5 pr-2 break-all">{r.email}</td>
                            <td className="py-1.5 pr-2">{r.roll}</td>
                            <td className="py-1.5">
                              <input
                                type="checkbox"
                                aria-label={`${r.email} ser alla poster`}
                                checked={r.se_alla}
                                disabled={upptagen}
                                onChange={(e) => void sparaRoll(r.email, r.roll, e.target.checked, r.hantera)}
                              />
                            </td>
                            <td className="py-1.5">
                              <input
                                type="checkbox"
                                aria-label={`${r.email} hanterar poster`}
                                checked={r.hantera}
                                disabled={upptagen}
                                onChange={(e) => void sparaRoll(r.email, r.roll, r.se_alla, e.target.checked)}
                              />
                            </td>
                            <td className="py-1.5 text-right">
                              <button
                                type="button"
                                onClick={() => void taBort(r.email)}
                                disabled={upptagen}
                                aria-label={`Ta bort rollen för ${r.email}`}
                                className="rounded-lg p-1 text-ink-2 hover:bg-bris hover:text-accent disabled:opacity-40"
                              >
                                <Trash2 size={14} aria-hidden="true" />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                  <div className="mt-3 grid gap-2 rounded-lg border border-line p-3 sm:grid-cols-2">
                    <label className="text-sm text-ink">
                      E-post
                      <input
                        id="behorighet-ny-epost"
                        type="email"
                        value={nyEpost}
                        onChange={(e) => setNyEpost(e.target.value)}
                        placeholder={`fornamn.efternamn@${profil.mejldoman}`}
                        className="mt-0.5 w-full rounded-lg border border-line px-2 py-1 text-sm"
                      />
                    </label>
                    <label className="text-sm text-ink">
                      Roll
                      <input
                        value={nyRoll}
                        onChange={(e) => setNyRoll(e.target.value)}
                        placeholder="till exempel handläggare"
                        maxLength={60}
                        className="mt-0.5 w-full rounded-lg border border-line px-2 py-1 text-sm"
                      />
                    </label>
                    <label className="flex items-center gap-2 text-sm text-ink">
                      <input type="checkbox" checked={nySeAlla} onChange={(e) => setNySeAlla(e.target.checked)} />
                      Ser alla poster
                    </label>
                    <label className="flex items-center gap-2 text-sm text-ink">
                      <input type="checkbox" checked={nyHantera} onChange={(e) => setNyHantera(e.target.checked)} />
                      Hanterar (ändrar och tar bort) alla poster
                    </label>
                    <div className="sm:col-span-2">
                      <button
                        type="button"
                        onClick={() => void laggTillRoll()}
                        disabled={upptagen}
                        className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent transition-colors hover:bg-accent-dk disabled:opacity-50"
                      >
                        <Plus size={14} aria-hidden="true" /> Lägg till roll
                      </button>
                    </div>
                  </div>
                </section>
              </>
            )}
          </m.div>
        </m.div>
      )}
    </AnimatePresence>
  );
}
