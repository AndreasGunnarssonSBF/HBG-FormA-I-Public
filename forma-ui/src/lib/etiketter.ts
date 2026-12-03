// Purview-känslighetsetiketter på bilagor (PLAN_Purview_etiketter.md).
//
// FAS 1 = BEREDSKAP. Organisationen har inte infört etiketter ännu. Vi läser av etiketten, visar
// den på bilagan och skickar den till servern — men det är servern (policy) som avgör om
// den påverkar klassen, och det gör den inte förrän dataskydd slagit på det.
//
// Formatet är Microsofts och ser likadant ut i alla organisationer; bara GUID:erna är
// organisationens. Därför kan läsaren byggas och testas innan organisationen har några etiketter.
//
//  - Word/Excel/PowerPoint (zip): nyare formatet `docMetadata/LabelInfo.xml`, äldre
//    formatet `MSIP_Label_<GUID>_<Egenskap>` i `docProps/custom.xml`. Vi läser båda.
//  - PDF: samma `MSIP_Label_…`-nycklar i dokumentinformationen och i XMP-metadata. Vi
//    letar i filens bytes i stället för att gå via pdfjs: det räcker för hur Office skriver
//    PDF, och läsaren blir testbar utan webbläsare. Ligger nycklarna i en komprimerad
//    objektström hittar vi dem inte — då blir svaret 'ingen', samma läge som i dag.
//  - Krypterad fil: vi dekrypterar aldrig. Office-filer som skyddats (etikett med
//    kryptering eller lösenord) är inga zip-filer utan en äldre container (D0 CF 11 E0).
//    Skyddade PDF:er har Microsofts säkerhetsfilter.
//
// Etiketten är INFORMATION i webbläsaren. Den kan utelämnas av den som manipulerar
// anropet, så den är ett extra golv på servern — aldrig det enda skyddet.

export interface Etikett {
  id: string;       // etikettens GUID, gemener utan klamrar
  namn?: string;    // visningsnamn om filen har det
  siteId?: string;  // organisationens id — servern jämför mot organisationens tenant
  metod?: string;   // Standard / Privileged / Auto
}

export type Etikettsvar =
  | { typ: 'etikett'; etikett: Etikett }
  | { typ: 'ingen' }
  | { typ: 'krypterad' };

const OFFICE_EXT = /\.(docx|docm|xlsx|xlsm|pptx|pptm)$/i;
const PDF_EXT = /\.pdf$/i;
// Signaturen för den äldre sammansatta containern (OLE/CFB). En .docx som börjar så är
// krypterad — antingen av en känslighetsetikett eller med lösenord.
const CFB_SIGNATUR = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1];

const GUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

function guid(v: string | undefined): string {
  const s = (v ?? '').trim().replace(/^\{|\}$/g, '').toLowerCase();
  return GUID.test(s) ? s : '';
}

function borjarMed(bytes: Uint8Array, sig: number[]): boolean {
  return bytes.length >= sig.length && sig.every((b, i) => bytes[i] === b);
}

function xmlText(s: string): string {
  return s
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'").replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
    .replace(/&amp;/g, '&');
}

/**
 * `MSIP_Label_<GUID>_<Egenskap>` = värde → etikett. Enabled måste vara true; finns flera
 * etiketter (sällsynt) väljs den första aktiva. Nycklarna är desamma i custom.xml och PDF.
 */
export function franMsipEgenskaper(par: Array<[string, string]>): Etikett | null {
  const perId = new Map<string, Record<string, string>>();
  for (const [nyckel, varde] of par) {
    const m = /^MSIP_Label_(\{?[0-9a-fA-F-]{36}\}?)_(\w+)$/.exec(nyckel.trim());
    if (!m) continue;
    const id = guid(m[1]);
    if (!id) continue;
    const e = perId.get(id) ?? {};
    e[m[2].toLowerCase()] = varde.trim();
    perId.set(id, e);
  }
  for (const [id, e] of perId) {
    if ((e.enabled ?? '').toLowerCase() !== 'true') continue;
    return {
      id,
      namn: e.name || undefined,
      siteId: guid(e.siteid) || undefined,
      metod: e.method || undefined,
    };
  }
  return null;
}

/** Nyare formatet: <clbl:label id="{…}" enabled="1" method="Standard" siteId="{…}" removed="0"/> */
export function franLabelInfo(xml: string): Etikett | null {
  const taggar = xml.match(/<(?:\w+:)?label\b[^>]*>/gi) ?? [];
  for (const tagg of taggar) {
    const attr: Record<string, string> = {};
    for (const m of tagg.matchAll(/(\w+)\s*=\s*"([^"]*)"/g)) attr[m[1].toLowerCase()] = xmlText(m[2]);
    const id = guid(attr.id);
    if (!id || attr.enabled !== '1' || attr.removed === '1') continue;
    return { id, siteId: guid(attr.siteid) || undefined, metod: attr.method || undefined };
  }
  return null;
}

/** Äldre formatet: <property … name="MSIP_Label_…_Name"><vt:lpwstr>Intern</vt:lpwstr></property> */
export function franCustomXml(xml: string): Etikett | null {
  const par: Array<[string, string]> = [];
  const re = /<property\b[^>]*\bname="(MSIP_Label_[^"]+)"[^>]*>\s*<vt:\w+>([^<]*)<\/vt:\w+>/gi;
  for (const m of xml.matchAll(re)) par.push([m[1], xmlText(m[2])]);
  return franMsipEgenskaper(par);
}

async function lasOffice(bytes: Uint8Array): Promise<Etikettsvar> {
  if (borjarMed(bytes, CFB_SIGNATUR)) return { typ: 'krypterad' };
  // Lat import, som parsrarna i attachments.ts: JSZip laddas först när någon bifogar en
  // Office-fil, så startsidan blir inte tyngre av etikettläsningen.
  const JSZip = (await import('jszip')).default;
  const zip = await JSZip.loadAsync(bytes);
  const labelInfo = zip.file('docMetadata/LabelInfo.xml');
  const custom = zip.file('docProps/custom.xml');
  const customXml = custom ? await custom.async('string') : '';
  const ny = labelInfo ? franLabelInfo(await labelInfo.async('string')) : null;
  const gammal = customXml ? franCustomXml(customXml) : null;
  // LabelInfo.xml saknar etikettens namn — det står bara i custom.xml, när den finns.
  const etikett = ny ? { ...ny, namn: gammal?.id === ny.id ? gammal.namn : undefined } : gammal;
  return etikett ? { typ: 'etikett', etikett } : { typ: 'ingen' };
}

// PDF-strängar: (literal) med \-escapes, eller <hex>. UTF-16BE med BOM förekommer för å/ä/ö.
function pdfStrang(raw: string): string {
  let s = raw;
  if (s.startsWith('<')) {
    const hex = s.slice(1, -1).replace(/\s+/g, '');
    s = '';
    for (let i = 0; i + 1 < hex.length; i += 2) s += String.fromCharCode(parseInt(hex.slice(i, i + 2), 16));
  } else {
    s = s.slice(1, -1).replace(/\\([0-7]{1,3}|.)/g, (_, c: string) => {
      if (/^[0-7]+$/.test(c)) return String.fromCharCode(parseInt(c, 8));
      return ({ n: '\n', r: '\r', t: '\t', b: '\b', f: '\f' } as Record<string, string>)[c] ?? c;
    });
  }
  if (s.charCodeAt(0) === 0xfe && s.charCodeAt(1) === 0xff) {
    let ut = '';
    for (let i = 2; i + 1 < s.length; i += 2) ut += String.fromCharCode((s.charCodeAt(i) << 8) | s.charCodeAt(i + 1));
    return ut;
  }
  return s;
}

// En byte = ett tecken. TextDecoder('latin1') duger inte: webbläsare tolkar det som
// windows-1252 och byter ut 0x80–0x9F, vilket förstör UTF-16-strängar i PDF:en.
function byteText(bytes: Uint8Array): string {
  let s = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return s;
}

function lasPdf(bytes: Uint8Array): Etikettsvar {
  const latin1 = byteText(bytes);
  // Microsofts skydd av PDF (etikett med kryptering) använder ett eget säkerhetsfilter.
  if (/\/Filter\s*\/MicrosoftIRMServices/.test(latin1)) return { typ: 'krypterad' };
  const par: Array<[string, string]> = [];
  // Dokumentinformationen: /MSIP_Label_<guid>_Name (Intern)
  const info = /\/(MSIP_Label_[0-9A-Fa-f{}-]+_\w+)\s*(\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>)/g;
  for (const m of latin1.matchAll(info)) par.push([m[1], pdfStrang(m[2])]);
  // XMP (UTF-8): <pdfx:MSIP_Label_<guid>_Name>Intern</pdfx:…>
  const utf8 = new TextDecoder('utf-8').decode(bytes);
  for (const m of utf8.matchAll(/<(?:\w+:)?(MSIP_Label_[0-9A-Fa-f{}-]+_\w+)>([^<]*)</g)) par.push([m[1], xmlText(m[2])]);
  const etikett = franMsipEgenskaper(par);
  return etikett ? { typ: 'etikett', etikett } : { typ: 'ingen' };
}

/**
 * Läs känslighetsetiketten på en fil. Kastar aldrig: kan etiketten inte läsas blir svaret
 * 'ingen', och textuppackningen får avgöra om filen går att använda. En trasig etikett
 * får inte stoppa en fil som i övrigt fungerar — det är samma läge som före etiketterna.
 */
export async function lasEtikett(file: File): Promise<Etikettsvar> {
  try {
    if (!OFFICE_EXT.test(file.name) && !PDF_EXT.test(file.name)) return { typ: 'ingen' };
    const bytes = new Uint8Array(await file.arrayBuffer());
    return PDF_EXT.test(file.name) ? lasPdf(bytes) : await lasOffice(bytes);
  } catch {
    return { typ: 'ingen' };
  }
}

/** Kort text för brickan på bilagan. */
export function etikettText(e: Etikett): string {
  return `Etikett: ${e.namn || 'okänd'}`;
}
