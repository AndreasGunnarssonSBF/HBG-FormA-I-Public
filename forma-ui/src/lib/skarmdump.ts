/**
 * Skärmdumpar som AI:n får titta på (2026-10-21: "hade varit bra att kunna klistra in
 * skärmdumpar direkt").
 *
 * Beslut: bara i öppna läget, och en påminnelse vid varje bild om att den inte får
 * visa personuppgifter. Bilden krymps här i webbläsaren och följer bara med den fråga den
 * klistrades in i — den sparas aldrig i chatthistoriken. Servern (app-sandbox generate.py)
 * släpper bara fram den till molnmodellen i öppna läget och säger till om den tas bort.
 */

export const MAX_SKARMDUMPAR = 3;
const MAX_SIDA = 1600;               // px — räcker för att läsa ett gränssnitt
const MAX_TECKEN = 1_800_000;        // 3 bilder + historik ska rymmas i nginx-taket (8 MB)

/** Bildfiler ur ett inklistrat urklipp (tomt om det bara var text). */
export function bilderIUrklipp(data: DataTransfer | null): File[] {
  if (!data) return [];
  return Array.from(data.items || [])
    .filter((i) => i.kind === 'file' && i.type.startsWith('image/'))
    .map((i) => i.getAsFile())
    .filter((f): f is File => !!f);
}

/** Krymp till högst 1600 px och koda som JPEG — en data-URL servern godtar. */
export async function tillSkarmdump(fil: File): Promise<string> {
  const url = URL.createObjectURL(fil);
  try {
    const bild = await new Promise<HTMLImageElement>((ok, fel) => {
      const img = new Image();
      img.onload = () => ok(img);
      img.onerror = () => fel(new Error('Bilden kunde inte läsas.'));
      img.src = url;
    });
    const skala = Math.min(1, MAX_SIDA / Math.max(bild.naturalWidth, bild.naturalHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bild.naturalWidth * skala));
    canvas.height = Math.max(1, Math.round(bild.naturalHeight * skala));
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Bilden kunde inte förberedas.');
    ctx.fillStyle = '#fff';                       // genomskinlig PNG → vit bakgrund i JPEG
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(bild, 0, 0, canvas.width, canvas.height);
    for (const kvalitet of [0.85, 0.7, 0.5]) {
      const data = canvas.toDataURL('image/jpeg', kvalitet);
      if (data.length <= MAX_TECKEN) return data;
    }
    throw new Error('Skärmdumpen är för stor. Beskär den och försök igen.');
  } finally {
    URL.revokeObjectURL(url);
  }
}
