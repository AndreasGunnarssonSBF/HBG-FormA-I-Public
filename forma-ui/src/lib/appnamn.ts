// Byt namn på en app (2026-12-07). Namnet i Mina appar ligger i registret i app-sandbox
// och byts med PUT /apps/{id}/title. Att be AI:n i Bygg om ett nytt namn ändrar bara
// appens kod (<title>, rubriker) – inte kortet i Mina appar. En användare försökte flera
// gånger och fick be admin om hjälp.
//
// Samma regler som servern (manage.py, _rensa_titel och TITEL_MAX), så att felet syns
// direkt utan ett anrop. Servern kontrollerar ändå – den här filen är bara en hjälp.

export const APPNAMN_MAX = 80;

/** Blanksteg i början och slutet bort; radbrytningar, tabbar och dubbla mellanslag blir ett mellanslag. */
export function rensaAppnamn(namn: string): string {
  return (namn ?? '').split(/\s+/).filter(Boolean).join(' ');
}

/** Felet att visa för ett namn, eller null om namnet går att spara. */
export function appnamnFel(namn: string): string | null {
  const rent = rensaAppnamn(namn);
  if (!rent) return 'Skriv ett namn på appen.';
  if (rent.length > APPNAMN_MAX) return `Namnet får vara högst ${APPNAMN_MAX} tecken.`;
  return null;
}

/** Ska ett anrop göras? Nej om fältet avbröts eller namnet är oförändrat. */
export function arNyttNamn(svar: string | null, nuvarande: string): boolean {
  if (svar === null) return false;
  return rensaAppnamn(svar) !== rensaAppnamn(nuvarande);
}

/** safe_name i app-sandbox (registry.py): allt utom a–z, 0–9, _ och - blir _. */
function safeName(id: string): string {
  return (id || '').replace(/[^a-zA-Z0-9_-]/g, '_').slice(0, 80) || 'default';
}

/**
 * Namnet ett bygge ska visa och skicka. Samma regel som servern (`_titel_vid_bygge`):
 * har registret ett riktigt namn vinner det – en Bygg-flik som öppnades före ett namnbyte
 * ska inte visa eller skicka det gamla. Saknas namnet, eller är det bara appens id
 * (rått eller genom safe_name), gäller flikens eget namn.
 */
export function namnForBygge(registret: string | null | undefined, projectId: string, lokalt: string): string {
  const nu = (registret ?? '').trim();
  if (nu && nu !== projectId && nu !== safeName(projectId)) return nu;
  return lokalt;
}
