// Hjälpare för CSV-importen (components/DataImport.tsx), utan React så att de går att testa.

/** "rapporter_rows.csv" (Supabase), "Felanmalan_export.csv" (Base44) → samlingens namn. */
export function samlingFranFilnamn(namn: string): string {
  let s = namn.trim().replace(/\.(csv|tsv|txt)$/i, '').replace(/(_rows|_export|-export|_data)(\s*\(\d+\))?$/i, '');
  s = s.replace(/[åä]/g, 'a').replace(/ö/g, 'o').replace(/[ÅÄ]/g, 'A').replace(/Ö/g, 'O')
    .replace(/[\s\-./]+/g, '_').replace(/[^A-Za-z0-9_]/g, '').replace(/^_+|_+$/g, '');
  return s.slice(0, 80);
}

/** UTF-8 först; Excel sparar ofta CSV i Windows-1252, och då blir å, ä och ö fel annars. */
export function avkoda(buf: ArrayBuffer): string {
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(buf);
  } catch {
    return new TextDecoder('windows-1252').decode(buf);
  }
}
