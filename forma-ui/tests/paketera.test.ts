// Import av ett kodprojekt från ett annat verktyg (2026-10-15, en pilotanvändare): zip från GitHub,
// projekt utan HTML-sida, och entrypunkt bredvid index.html i stället för i src/.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import JSZip from 'jszip';
import { paketera, packaUppZip, arKallkodsprojekt, utanStartsida, valjUndermapp } from '../src/lib/paketera.ts';

const PKG = JSON.stringify({ name: 'x', scripts: { build: 'vite build' }, devDependencies: { vite: '^7.1.5' } });

test('zip från GitHub packas upp, yttre mappen skalas bort och bygget får en startsida', async () => {
  const zip = new JSZip();
  zip.file('karta-main/index.html', '<!doctype html><title>Karta</title><script src="app.js"></script>');
  zip.file('karta-main/app.js', 'console.log(1)');
  zip.file('karta-main/bilder/logo.png', new Uint8Array([137, 80, 78, 71]));
  zip.file('karta-main/node_modules/leaflet/index.js', 'x');
  zip.file('__MACOSX/karta-main/._index.html', 'x');
  const filer = await packaUppZip(await zip.generateAsync({ type: 'uint8array' }));
  assert.deepEqual(filer.map((f) => f.path).sort(),
    ['karta-main/app.js', 'karta-main/bilder/logo.png', 'karta-main/index.html']);
  assert.equal(filer.find((f) => f.path.endsWith('.png'))!.encoding, 'base64');
  const p = paketera('Karta', filer);
  assert.deepEqual(p.filer.map((f) => f.path).sort(),
    ['index.html', 'package.json', 'public/app.js', 'public/bilder/logo.png']);
});

test('zip som inte går att packa upp ger ett besked om vad man ska göra', () => {
  const p = paketera('x', [{ path: 'projekt.zip', content: '' }]);
  assert.equal(p.filer.length, 0);
  assert.match(p.varningar[0], /zip-fil/);
});

test('utan HTML säger importen VILKEN sorts projekt det är', () => {
  assert.match(utanStartsida([{ path: 'package.json', content: '{"dependencies":{"next":"14"}}' }]), /Next\.js/);
  assert.match(utanStartsida([{ path: 'analys.py', content: '' }, { path: 'data.csv', content: '' }]), /Python/);
  assert.match(utanStartsida([{ path: 'README.md', content: '' }]), /index\.html/);
});

test('entrypunkt bredvid index.html räknas som källkodsprojekt', () => {
  const filer = [
    { path: 'package.json', content: PKG },
    { path: 'index.html', content: '<div id="root"></div><script type="module" src="/index.tsx"></script>' },
    { path: 'index.tsx', content: 'import App from "./App"' },
    { path: 'App.tsx', content: 'export default () => null' },
  ];
  assert.equal(arKallkodsprojekt(filer), true);
  // Trädet skickas oförändrat — index.tsx får INTE hamna i public/.
  assert.deepEqual(paketera('x', filer).filer.map((f) => f.path).sort(),
    ['App.tsx', 'index.html', 'index.tsx', 'package.json']);
});

test('Next.js- och Create React App-exporter skickas som källkod (byggs om till vite i bygget)', () => {
  const next = [
    { path: 'package.json', content: '{"scripts":{"build":"next build"},"dependencies":{"next":"15.2.4"}}' },
    { path: 'app/page.tsx', content: 'export default function Page() { return null }' },
    { path: 'app/layout.tsx', content: 'export default function L({ children }) { return children }' },
  ];
  assert.equal(arKallkodsprojekt(next), true);
  assert.deepEqual(paketera('x', next).filer.map((f) => f.path).sort(), ['app/layout.tsx', 'app/page.tsx', 'package.json']);
  const cra = [
    { path: 'package.json', content: '{"scripts":{"build":"react-scripts build"},"dependencies":{"react-scripts":"5.0.1"}}' },
    { path: 'public/index.html', content: '<div id="root"></div>' },
    { path: 'src/index.js', content: 'import App from "./App"' },
  ];
  assert.equal(arKallkodsprojekt(cra), true);
  // Next utan sidor är fortfarande inget källkodsprojekt.
  assert.equal(arKallkodsprojekt([next[0]]), false);
});

test('Replit-exporter (client/ och server/) skickas som källkod', () => {
  const replit = [
    { path: 'package.json', content: '{"scripts":{"build":"vite build && esbuild server/index.ts"}}' },
    { path: 'client/index.html', content: '<div id="root"></div><script type="module" src="/src/main.tsx"></script>' },
    { path: 'client/src/main.tsx', content: 'export {}' },
    { path: 'server/index.ts', content: 'import express from "express"' },
  ];
  assert.equal(arKallkodsprojekt(replit), true);
  // client/index.html utan server/ eller .replit räcker inte.
  assert.equal(arKallkodsprojekt(replit.slice(0, 3)), false);
});

test('vanlig sida med eget skript är fortfarande ingen källkodsbygge utan package.json', () => {
  const filer = [
    { path: 'index.html', content: '<script type="module" src="app.js"></script>' },
    { path: 'app.js', content: '' },
  ];
  assert.equal(arKallkodsprojekt(filer), false);
});

test('GitHub-repo: yttre mappen skalas bort och bara den utpekade undermappen blir rot', () => {
  const filer = [
    { path: 'repo-main/README.md', content: '#' },
    { path: 'repo-main/frontend/index.html', content: '<div id=root>' },
    { path: 'repo-main/frontend/src/main.tsx', content: '' },
    { path: 'repo-main/frontendx/annat.ts', content: '' },
  ];
  assert.deepEqual(valjUndermapp(filer, 'frontend').map((f) => f.path), ['index.html', 'src/main.tsx']);
  assert.deepEqual(valjUndermapp(filer, '').map((f) => f.path),
    ['README.md', 'frontend/index.html', 'frontend/src/main.tsx', 'frontendx/annat.ts']);
  assert.deepEqual(valjUndermapp(filer, 'finns-inte'), []);
});
