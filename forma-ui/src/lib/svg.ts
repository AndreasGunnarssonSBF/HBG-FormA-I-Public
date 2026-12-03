// SVG som bilaga (2026-10-13, en pilotanvändare: "Den kan skapa men inte läsa").
//
// En SVG är TEXT — XML som beskriver formerna — men webbläsaren märker den image/svg+xml,
// så filläsaren avvisade den som "filtypen stöds inte". Vi läser den nu som text: då ser
// AI:n exakt samma kod som den själv skulle ha skrivit, och kan ändra, förklara eller
// bygga vidare på den.
//
// En sak städas bort: inbäddade bilder (data:…;base64,…). En SVG exporterad ur ett
// ritprogram kan bära ett foto på flera hundra kB i base64 — det äter teckenbudgeten
// och säger AI:n ingenting.

export const SVG_EXT = /\.svg$/i;

const INBADDAD = /data:[a-z0-9.+-]+\/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+/gi;

export function arSvg(namn: string, typ = ''): boolean {
  return SVG_EXT.test(namn) || typ === 'image/svg+xml';
}

/** SVG-text redo för prompten: inbäddade binärbilder ersatta med en markör. */
export function rensaSvg(text: string): string {
  let antal = 0;
  const ut = text.replace(INBADDAD, () => {
    antal += 1;
    return 'data:,[inbäddad bild borttagen]';
  });
  return antal
    ? `<!-- FormA(I): ${antal} inbäddad(e) bild(er) togs bort ur filen innan den skickades. -->\n${ut}`
    : ut;
}
