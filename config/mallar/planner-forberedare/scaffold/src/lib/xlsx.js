// Läser .xlsx till rader och skriver Planner-filen som en riktig Excel-tabell ("Kort").
import { readZip, writeZip } from './zip.js';
import { serialToIso, isoToSerial } from './dates.js';

const td = new TextDecoder();
const xml = (bytes) => new DOMParser().parseFromString(td.decode(bytes), 'application/xml');
const all = (node, tag) => Array.from(node.getElementsByTagNameNS('*', tag));
const first = (node, tag) => all(node, tag)[0] || null;
const relAttr = (el, name) =>
  el.getAttribute(`r:${name}`) ||
  el.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships', name);

// Inbyggda Excel-format som är datum.
const DATE_IDS = new Set([14, 15, 16, 17, 18, 19, 20, 21, 22, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 45, 46, 47, 50, 51, 52, 53, 54, 55, 56, 57, 58]);

function isDateCode(code) {
  const c = code.replace(/"[^"]*"/g, '').replace(/\[[^\]]*\]/g, '').toLowerCase();
  return /[dy]/.test(c) || /m{3,}/.test(c) || (/m/.test(c) && !/[hs]/.test(c));
}

function colIndex(ref) {
  const letters = ref.match(/^[A-Z]+/i)?.[0].toUpperCase() || 'A';
  let n = 0;
  for (const ch of letters) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n - 1;
}

function resolvePath(target) {
  if (target.startsWith('/')) return target.slice(1);
  return target.startsWith('xl/') ? target : `xl/${target}`;
}

// → [{ name, rows: string[][] }]
export async function readWorkbook(buffer) {
  const files = await readZip(buffer);
  if (!files['xl/workbook.xml']) throw new Error('Hittar inget kalkylblad i filen. Är det en .xlsx-fil?');

  const strings = files['xl/sharedStrings.xml']
    ? all(xml(files['xl/sharedStrings.xml']), 'si').map((si) =>
        all(si, 't').filter((t) => t.parentNode.localName !== 'rPh').map((t) => t.textContent).join(''))
    : [];

  const dateStyles = new Set();
  if (files['xl/styles.xml']) {
    const st = xml(files['xl/styles.xml']);
    const custom = {};
    for (const f of all(st, 'numFmt')) custom[f.getAttribute('numFmtId')] = f.getAttribute('formatCode') || '';
    const cellXfs = first(st, 'cellXfs');
    if (cellXfs) {
      Array.from(cellXfs.children).forEach((xf, i) => {
        const id = Number(xf.getAttribute('numFmtId') || 0);
        if (DATE_IDS.has(id) || (custom[id] && isDateCode(custom[id]))) dateStyles.add(i);
      });
    }
  }

  const rels = {};
  if (files['xl/_rels/workbook.xml.rels']) {
    for (const r of all(xml(files['xl/_rels/workbook.xml.rels']), 'Relationship')) {
      rels[r.getAttribute('Id')] = resolvePath(r.getAttribute('Target'));
    }
  }

  const sheets = [];
  for (const s of all(xml(files['xl/workbook.xml']), 'sheet')) {
    const path = rels[relAttr(s, 'id')];
    if (!path || !files[path]) continue;
    const doc = xml(files[path]);
    const rows = [];
    let nextRow = 0;
    for (const rowEl of all(doc, 'row')) {
      const rIndex = rowEl.getAttribute('r') ? Number(rowEl.getAttribute('r')) - 1 : nextRow;
      nextRow = rIndex + 1;
      const row = [];
      let nextCol = 0;
      for (const c of all(rowEl, 'c')) {
        const ci = c.getAttribute('r') ? colIndex(c.getAttribute('r')) : nextCol;
        nextCol = ci + 1;
        const type = c.getAttribute('t');
        const v = first(c, 'v')?.textContent ?? '';
        let value;
        if (type === 's') value = strings[Number(v)] ?? '';
        else if (type === 'inlineStr') value = all(c, 't').map((t) => t.textContent).join('');
        else if (type === 'b') value = v === '1' ? 'SANT' : 'FALSKT';
        else if (type === 'str' || type === 'e') value = v;
        else if (v !== '' && dateStyles.has(Number(c.getAttribute('s') || 0))) value = serialToIso(Number(v));
        else value = v;
        row[ci] = value;
      }
      rows[rIndex] = Array.from(row, (x) => x ?? '');
    }
    sheets.push({ name: s.getAttribute('name'), rows: Array.from(rows, (r) => r ?? []) });
  }
  if (!sheets.length) throw new Error('Hittar inga kalkylblad i filen.');
  return sheets;
}

// ---- skrivning ----

export const KOLUMNER = ['Titel', 'Beskrivning', 'Startdatum', 'Forfallodatum', 'Ansvarig', 'Bucket'];
const DATUMKOLUMNER = new Set(['Startdatum', 'Forfallodatum']);

const esc = (s) =>
  String(s)
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

const colLetter = (i) => String.fromCharCode(65 + i);

const NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main';
const RNS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships';
const PR = 'http://schemas.openxmlformats.org/package/2006/relationships';
const HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n';

// kort: [{ Titel, Beskrivning, Startdatum, Forfallodatum, Ansvarig, Bucket }] → Blob (.xlsx)
export function writeKortTable(kort, tableName = 'Kort') {
  const sst = [];
  const sstIndex = new Map();
  const str = (s) => {
    if (!sstIndex.has(s)) { sstIndex.set(s, sst.length); sst.push(s); }
    return sstIndex.get(s);
  };

  const lastRow = kort.length + 1;
  const ref = `A1:${colLetter(KOLUMNER.length - 1)}${lastRow}`;
  const rowsXml = [];

  rowsXml.push(`<row r="1">${KOLUMNER.map((k, i) => `<c r="${colLetter(i)}1" t="s"><v>${str(k)}</v></c>`).join('')}</row>`);
  kort.forEach((k, idx) => {
    const r = idx + 2;
    const cells = KOLUMNER.map((col, i) => {
      const value = String(k[col] ?? '').trim();
      if (!value) return '';
      const cr = `${colLetter(i)}${r}`;
      if (DATUMKOLUMNER.has(col) && /^\d{4}-\d{2}-\d{2}$/.test(value)) return `<c r="${cr}" s="1"><v>${isoToSerial(value)}</v></c>`;
      const style = col === 'Beskrivning' ? ' s="2"' : '';
      return `<c r="${cr}"${style} t="s"><v>${str(value)}</v></c>`;
    }).join('');
    rowsXml.push(`<row r="${r}">${cells}</row>`);
  });

  const widths = [45, 70, 13, 14, 34, 20];
  const sheet = `${HEAD}<worksheet xmlns="${NS}" xmlns:r="${RNS}"><dimension ref="${ref}"/>` +
    '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>' +
    '<sheetFormatPr defaultRowHeight="15"/>' +
    `<cols>${widths.map((w, i) => `<col min="${i + 1}" max="${i + 1}" width="${w}" customWidth="1"/>`).join('')}</cols>` +
    `<sheetData>${rowsXml.join('')}</sheetData>` +
    '<tableParts count="1"><tablePart r:id="rId1"/></tableParts></worksheet>';

  const table = `${HEAD}<table xmlns="${NS}" id="1" name="${tableName}" displayName="${tableName}" ref="${ref}" totalsRowShown="0">` +
    `<autoFilter ref="${ref}"/><tableColumns count="${KOLUMNER.length}">` +
    KOLUMNER.map((k, i) => `<tableColumn id="${i + 1}" name="${k}"/>`).join('') +
    '</tableColumns><tableStyleInfo name="TableStyleMedium2" showFirstColumn="0" showLastColumn="0" showRowStripes="1" showColumnStripes="0"/></table>';

  const sharedStrings = `${HEAD}<sst xmlns="${NS}" count="${sst.length}" uniqueCount="${sst.length}">` +
    sst.map((s) => `<si><t xml:space="preserve">${esc(s)}</t></si>`).join('') + '</sst>';

  const styles = `${HEAD}<styleSheet xmlns="${NS}">` +
    '<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd"/></numFmts>' +
    '<fonts count="1"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>' +
    '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>' +
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>' +
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>' +
    '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>' +
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>' +
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs>' +
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>';

  const files = [
    { name: '[Content_Types].xml', content: `${HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">` +
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
      '<Default Extension="xml" ContentType="application/xml"/>' +
      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
      '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' +
      '<Override PartName="/xl/tables/table1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.table+xml"/>' +
      '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' +
      '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>' +
      '</Types>' },
    { name: '_rels/.rels', content: `${HEAD}<Relationships xmlns="${PR}"><Relationship Id="rId1" Type="${RNS}/officeDocument" Target="xl/workbook.xml"/></Relationships>` },
    { name: 'xl/workbook.xml', content: `${HEAD}<workbook xmlns="${NS}" xmlns:r="${RNS}"><sheets><sheet name="${tableName}" sheetId="1" r:id="rId1"/></sheets></workbook>` },
    { name: 'xl/_rels/workbook.xml.rels', content: `${HEAD}<Relationships xmlns="${PR}">` +
      `<Relationship Id="rId1" Type="${RNS}/worksheet" Target="worksheets/sheet1.xml"/>` +
      `<Relationship Id="rId2" Type="${RNS}/styles" Target="styles.xml"/>` +
      `<Relationship Id="rId3" Type="${RNS}/sharedStrings" Target="sharedStrings.xml"/></Relationships>` },
    { name: 'xl/worksheets/sheet1.xml', content: sheet },
    { name: 'xl/worksheets/_rels/sheet1.xml.rels', content: `${HEAD}<Relationships xmlns="${PR}"><Relationship Id="rId1" Type="${RNS}/table" Target="../tables/table1.xml"/></Relationships>` },
    { name: 'xl/tables/table1.xml', content: table },
    { name: 'xl/styles.xml', content: styles },
    { name: 'xl/sharedStrings.xml', content: sharedStrings }
  ];

  return new Blob([writeZip(files)], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
}
