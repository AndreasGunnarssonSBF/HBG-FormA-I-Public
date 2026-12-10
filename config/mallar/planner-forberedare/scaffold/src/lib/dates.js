// Datumhjälp: tolkar de vanligaste svenska och Excel-formaten till ÅÅÅÅ-MM-DD.

const MANADER = {
  jan: 1, januari: 1, feb: 2, februari: 2, mar: 3, mars: 3, apr: 4, april: 4, maj: 5,
  jun: 6, juni: 6, jul: 7, juli: 7, aug: 8, augusti: 8, sep: 9, sept: 9, september: 9,
  okt: 10, oktober: 10, nov: 11, november: 11, dec: 12, december: 12
};

const pad = (n) => String(n).padStart(2, '0');

function valid(y, m, d) {
  if (y < 1900 || y > 2100 || m < 1 || m > 12 || d < 1) return null;
  const dt = new Date(Date.UTC(y, m - 1, d));
  if (dt.getUTCMonth() !== m - 1) return null;
  return `${y}-${pad(m)}-${pad(d)}`;
}

// Excel lagrar datum som antal dagar sedan 1899-12-30.
export function serialToIso(serial) {
  const ms = Math.round(Number(serial)) * 86400000 + Date.UTC(1899, 11, 30);
  const dt = new Date(ms);
  return `${dt.getUTCFullYear()}-${pad(dt.getUTCMonth() + 1)}-${pad(dt.getUTCDate())}`;
}

export function isoToSerial(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  return Math.round((Date.UTC(y, m - 1, d) - Date.UTC(1899, 11, 30)) / 86400000);
}

// Returnerar 'ÅÅÅÅ-MM-DD', '' för tomt värde eller null om värdet inte gick att tolka.
export function toIsoDate(value) {
  const s = String(value ?? '').trim();
  if (!s) return '';
  let m;

  if ((m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ].*)?$/))) return valid(+m[1], +m[2], +m[3]);
  if ((m = s.match(/^(\d{4})[/.](\d{1,2})[/.](\d{1,2})$/))) return valid(+m[1], +m[2], +m[3]);
  if ((m = s.match(/^(\d{4})(\d{2})(\d{2})$/))) return valid(+m[1], +m[2], +m[3]);
  // Dag först (svensk/europeisk ordning): 15/2/2027, 15.2.2027, 15-02-2027, 15/2/27
  if ((m = s.match(/^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})$/))) {
    const y = m[3].length === 2 ? 2000 + +m[3] : +m[3];
    return valid(y, +m[2], +m[1]);
  }
  // 15 feb 2027, 15 februari 2027
  if ((m = s.toLowerCase().match(/^(\d{1,2})\s+([a-zåäö]+)\.?\s+(\d{4})$/)) && MANADER[m[2]]) {
    return valid(+m[3], MANADER[m[2]], +m[1]);
  }
  // Excel-serienummer som inte var formaterat som datum
  if (/^\d{5}(\.\d+)?$/.test(s) && +s > 30000 && +s < 75000) return serialToIso(+s);
  return null;
}
