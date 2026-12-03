// Enhetstester för etikettläsaren (src/lib/etiketter.ts). Första testet i forma-ui.
//
// Körs med Nodes inbyggda testkörare — inget testberoende behövs (vitest 2 bar en
// kritisk sårbarhet i npm audit). Kräver Node ≥ 22.18, som kör TypeScript direkt:
//   npm test
//
// Provfilerna byggs här i testet med påhittade GUID. Etikettformatet är Microsofts och
// ser likadant ut i alla organisationer; organisationens riktiga filer läggs till i fas 2.

import { test } from 'node:test';
import assert from 'node:assert/strict';
import JSZip from 'jszip';
import { franCustomXml, franLabelInfo, lasEtikett } from '../src/lib/etiketter.ts';

const ID = '11111111-2222-3333-4444-555555555555';
const SITE = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee';

const labelInfo = (attr: string) =>
  `<?xml version="1.0" encoding="utf-8" standalone="yes"?>` +
  `<clbl:labelList xmlns:clbl="http://schemas.microsoft.com/office/2020/mipLabelMetadata">` +
  `<clbl:label ${attr} /></clbl:labelList>`;

const prop = (pid: number, namn: string, varde: string) =>
  `<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="${pid}" name="${namn}">` +
  `<vt:lpwstr>${varde}</vt:lpwstr></property>`;

const customXml = (props: string) =>
  `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
  `<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" ` +
  `xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">${props}</Properties>`;

const msipProps = (id: string, namn: string, enabled = 'true') =>
  prop(2, `MSIP_Label_${id}_Enabled`, enabled) +
  prop(3, `MSIP_Label_${id}_SetDate`, '2026-09-28T08:00:00Z') +
  prop(4, `MSIP_Label_${id}_Method`, 'Standard') +
  prop(5, `MSIP_Label_${id}_Name`, namn) +
  prop(6, `MSIP_Label_${id}_SiteId`, SITE);

async function docx(filer: Record<string, string>, namn = 'budget.docx'): Promise<File> {
  const zip = new JSZip();
  zip.file('[Content_Types].xml', '<Types/>');
  zip.file('word/document.xml', '<w:document/>');
  for (const [sokvag, innehall] of Object.entries(filer)) zip.file(sokvag, innehall);
  return new File([await zip.generateAsync({ type: 'uint8array' })], namn);
}

const pdf = (kropp: string, namn = 'rapport.pdf') =>
  new File([`%PDF-1.7\n${kropp}\n%%EOF`], namn);

// --- Word/Excel/PowerPoint ------------------------------------------------------

test('nyare formatet (LabelInfo.xml) + namn ur custom.xml', async () => {
  const f = await docx({
    'docMetadata/LabelInfo.xml': labelInfo(`id="{${ID.toUpperCase()}}" enabled="1" method="Standard" siteId="{${SITE}}" removed="0"`),
    'docProps/custom.xml': customXml(msipProps(ID, 'Intern')),
  });
  assert.deepEqual(await lasEtikett(f), {
    typ: 'etikett', etikett: { id: ID, namn: 'Intern', siteId: SITE, metod: 'Standard' },
  });
});

test('nyare formatet utan custom.xml ger etikett utan namn', async () => {
  const f = await docx({ 'docMetadata/LabelInfo.xml': labelInfo(`id="{${ID}}" enabled="1" siteId="{${SITE}}"`) });
  const svar = await lasEtikett(f);
  assert.equal(svar.typ, 'etikett');
  assert.equal(svar.typ === 'etikett' && svar.etikett.namn, undefined);
});

test('äldre formatet (bara custom.xml), även i Excel', async () => {
  const f = await docx({ 'docProps/custom.xml': customXml(msipProps(ID, 'Personuppgifter')) }, 'lista.xlsx');
  const svar = await lasEtikett(f);
  assert.equal(svar.typ, 'etikett');
  assert.equal(svar.typ === 'etikett' && svar.etikett.namn, 'Personuppgifter');
  assert.equal(svar.typ === 'etikett' && svar.etikett.id, ID);
});

test('borttagen eller avstängd etikett räknas inte', () => {
  assert.equal(franLabelInfo(labelInfo(`id="{${ID}}" enabled="1" removed="1"`)), null);
  assert.equal(franLabelInfo(labelInfo(`id="{${ID}}" enabled="0"`)), null);
  assert.equal(franCustomXml(customXml(msipProps(ID, 'Intern', 'false'))), null);
});

test('flera etiketter i custom.xml: den aktiva väljs', () => {
  const annan = '99999999-8888-7777-6666-555555555555';
  const e = franCustomXml(customXml(msipProps(annan, 'Gammal', 'false') + msipProps(ID, 'Aktuell')));
  assert.equal(e?.id, ID);
  assert.equal(e?.namn, 'Aktuell');
});

test('XML-entiteter i namnet avkodas', () => {
  assert.equal(franCustomXml(customXml(msipProps(ID, 'Intern &amp; känslig')))?.namn, 'Intern & känslig');
});

test('fil utan etikett', async () => {
  assert.deepEqual(await lasEtikett(await docx({})), { typ: 'ingen' });
});

test('krypterad Office-fil känns igen på containerns signatur', async () => {
  const cfb = new Uint8Array([0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1, 0, 0, 0, 0]);
  assert.deepEqual(await lasEtikett(new File([cfb], 'skyddad.docx')), { typ: 'krypterad' });
  assert.deepEqual(await lasEtikett(new File([cfb], 'skyddad.xlsx')), { typ: 'krypterad' });
});

test('trasig zip kastar aldrig', async () => {
  assert.deepEqual(await lasEtikett(new File(['inte en zip'], 'trasig.docx')), { typ: 'ingen' });
});

test('filtyper utan etiketter läses inte ens', async () => {
  assert.deepEqual(await lasEtikett(new File([`MSIP_Label_${ID}_Enabled`], 'anteckning.txt')), { typ: 'ingen' });
});

// --- PDF --------------------------------------------------------------------------

test('PDF: etikett i dokumentinformationen', async () => {
  const f = pdf(
    `1 0 obj << /Producer (Microsoft Word) /MSIP_Label_${ID}_Enabled (true) ` +
      `/MSIP_Label_${ID}_Name (Intern) /MSIP_Label_${ID}_SiteId (${SITE}) >> endobj`,
  );
  assert.deepEqual(await lasEtikett(f), { typ: 'etikett', etikett: { id: ID, namn: 'Intern', siteId: SITE, metod: undefined } });
});

test('PDF: namn som UTF-16 i hex (å/ä/ö)', async () => {
  // FEFF + "Öppen" i UTF-16BE
  const hex = 'FEFF00D6007000700065006E';
  const f = pdf(`<< /MSIP_Label_${ID}_Enabled (true) /MSIP_Label_${ID}_Name <${hex}> >>`);
  const svar = await lasEtikett(f);
  assert.equal(svar.typ === 'etikett' && svar.etikett.namn, 'Öppen');
});

test('PDF: etikett i XMP-metadata', async () => {
  const xmp =
    `<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description xmlns:pdfx="http://ns.adobe.com/pdfx/1.3/">` +
    `<pdfx:MSIP_Label_${ID}_Enabled>true</pdfx:MSIP_Label_${ID}_Enabled>` +
    `<pdfx:MSIP_Label_${ID}_Name>Känslig</pdfx:MSIP_Label_${ID}_Name>` +
    `</rdf:Description></rdf:RDF></x:xmpmeta>`;
  const svar = await lasEtikett(pdf(`2 0 obj << /Type /Metadata >> stream\n${xmp}\nendstream endobj`));
  assert.equal(svar.typ === 'etikett' && svar.etikett.namn, 'Känslig');
});

test('PDF: Microsofts skydd ger krypterad', async () => {
  const f = pdf('trailer << /Encrypt 5 0 R >> 5 0 obj << /Filter /MicrosoftIRMServices /V 2 >> endobj');
  assert.deepEqual(await lasEtikett(f), { typ: 'krypterad' });
});

test('PDF utan etikett', async () => {
  assert.deepEqual(await lasEtikett(pdf('1 0 obj << /Producer (LibreOffice) >> endobj')), { typ: 'ingen' });
});
