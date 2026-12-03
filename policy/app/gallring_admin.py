"""DS-Admin-sida för gallringen (/gallring).

Här sätts fristerna som dataskyddssamordnaren beslutat, och huvudströmbrytaren
slås på. Sidan kan INTE radera något: den sparar beslut och torrkör. Själva
raderingen sker i den nattliga körningen på värden (scripts/gallring.sh), så att
en radering aldrig kan utlösas av en webbförfrågan.

Beskrivningar, källor och arkivlagsbedömningar redigeras inte här — de ligger i
config/gallring.yaml och ska granskas i en pull request. Endast DS-Admins."""

GALLRING_HTML = r"""<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Gallring — FormA(I)</title>
<style>
  :root { --bl:var(--ink); --mut:var(--ink-2); --bd:var(--bris); --bg:var(--bris); }
  body { font-family: 'Segoe UI', system-ui, Arial, sans-serif; color:var(--bl);
         max-width: 980px; margin: 32px auto; padding: 0 20px; background:#fff; }
  h1 { font-size: 24px; margin: 0 0 4px; } h2 { font-size: 17px; margin: 24px 0 8px; }
  .sub { color: var(--mut); margin: 0 0 16px; } a { color:var(--ink-2); }
  .card { border:1px solid var(--bd); border-radius:12px; padding:16px; margin:12px 0; background:var(--bg); }
  .slag { border:1px solid var(--bd); border-radius:12px; padding:14px 16px; margin:10px 0; background:#fff; }
  .slag h3 { font-size:15px; margin:0 0 4px; }
  .muted { color:var(--mut); font-size:13px; } .muted p { margin:6px 0; }
  code { background:var(--bris); padding:1px 5px; border-radius:4px; }
  input[type=number] { width:110px; } input[type=text] { width:220px; }
  input { padding:6px 8px; border:1px solid var(--bd); border-radius:8px; font-size:14px; }
  button { padding:8px 14px; border-radius:8px; border:1px solid var(--bd); background:#fff; cursor:pointer; font-size:14px; }
  button.primary { background:var(--accent); color:#fff; border-color:var(--accent); }
  button.warn { color:var(--tegel); border-color:var(--tegel-line); }
  .msg { display:none; margin:12px 0; padding:10px 12px; border-radius:8px; font-size:14px; white-space:pre-wrap; }
  .msg.err { display:block; background:var(--tegel-bg); color:var(--tegel); border:1px solid var(--tegel-line); }
  .msg.ok  { display:block; background:var(--gran-bg); color:var(--gran); border:1px solid var(--gran-line); }
  .pill { display:inline-block; padding:2px 8px; border:1px solid var(--bd); border-radius:999px;
          font-size:12px; background:#fff; margin-left:6px; }
  .pill.gron { background:var(--gran-bg); border-color:var(--gran-line); color:var(--gran); }
  .pill.gul  { background:var(--sommar-bg); border-color:var(--sommar-line); color:var(--ink); }
  .pill.rod  { background:var(--tegel-bg); border-color:var(--tegel-line); color:var(--tegel); }
  .rad { display:flex; gap:16px; align-items:flex-end; flex-wrap:wrap; margin-top:10px; }
  .falt label { display:block; font-size:12px; color:var(--mut); margin-bottom:3px; }
  .arkiv { border-left:3px solid var(--sommar-line); padding-left:10px; margin-top:8px; }
</style></head>
<body>
<header>
  <h1>Gallring</h1>
  <p class="sub">Hur länge FormA(I) sparar olika uppgifter, och vad som raderas när tiden gått ut.
  <a href="/admin">← Granskning</a></p>
  <!-- Guidad rundtur (rundtur.js visar knappen när texterna hämtats). -->
  <button id="rundtur-start" hidden>Visa mig hur</button>
</header>
<div id="msg" class="msg"></div>

<div class="card" id="kort-strombrytare">
  <h2>Huvudströmbrytare</h2>
  <p class="muted">Avstängd betyder att den nattliga körningen bara <b>rapporterar</b> vad som
  skulle gallras — ingenting raderas. Slå på först när fristerna är beslutade av
  dataskyddssamordnaren och införda i dokumenthanteringsplanen.</p>
  <label><input type="checkbox" id="aktiverad"> Verkställ gallring enligt fristerna nedan</label>
  <p class="muted" id="meta"></p>
</div>

<div class="card" id="kort-korning">
  <h2>Senaste körning</h2>
  <div id="korning" class="muted">Läser…</div>
  <p class="muted">Radering sker i den nattliga körningen på servern
  (<code>scripts/gallring.sh</code>). Den här sidan kan bara spara beslut och torrköra —
  en radering ska inte kunna utlösas från en webbsida.</p>
  <button id="torrkor">Torrkör nu — visa vad som skulle gallras</button>
</div>

<h2>Uppgiftsslag</h2>
<p class="muted">Tom frist = inget beslut ännu → ingenting gallras. Fristen anges i dagar
(1 år = 365, 2 år = 730, 5 år = 1825, 10 år = 3650).</p>
<div id="slag"></div>

<div class="rad" id="kort-spara" style="margin:20px 0 40px">
  <button class="primary" id="spara">Spara beslut</button>
  <button class="warn" id="aterstall">Återställ till baseline</button>
</div>

<script>
const msg = document.getElementById('msg');
function visa(text, ok) { msg.textContent = text; msg.className = 'msg ' + (ok ? 'ok' : 'err'); }
function esc(s) { const d = document.createElement('div'); d.textContent = s == null ? '' : s; return d.innerHTML; }

const PILL = { gallrad:'gron', inget_att_gallra:'gron', extern:'gron', ingen_lagring:'gron',
               torrkorning:'gul', frist_saknas:'gul', atgard_saknas:'rod', fel:'rod' };

let STATUS = null;

async function ladda() {
  const r = await fetch('/gallring/status');
  if (!r.ok) { visa('Kunde inte läsa gallringsläget (' + r.status + ')', false); return; }
  STATUS = await r.json();
  document.getElementById('aktiverad').checked = !!STATUS.aktiverad;
  const o = STATUS.override;
  document.getElementById('meta').textContent = o && o.av
    ? 'Senast ändrat av ' + o.av + ' (' + (o.tid || '') + ').'
    : 'Inga beslut sparade ännu — baseline gäller (ingenting gallras).';
  ritaKorning(STATUS.senaste_korning);
  ritaSlag(STATUS.uppgiftsslag || [], STATUS.senaste_korning);
}

function ritaKorning(k) {
  const el = document.getElementById('korning');
  if (!k) { el.textContent = 'Ingen körning registrerad ännu.'; return; }
  el.innerHTML = '<b>' + esc(k.tid) + '</b> — ' + (k.torrkorning ? 'torrkörning' : 'verkställd')
    + ' · ' + k.antal_raderade + ' post(er) raderade · '
    + k.antal_utan_frist + ' uppgiftsslag utan beslutad frist'
    + (k.avvikelser && k.avvikelser.length
        ? ' · <span class="pill rod">avvikelse: ' + esc(k.avvikelser.join(', ')) + '</span>' : '');
}

function ritaSlag(slag, korning) {
  const senast = {};
  (korning && korning.uppgiftsslag || []).forEach(r => senast[r.id] = r);
  document.getElementById('slag').innerHTML = slag.map(s => {
    const r = senast[s.id] || {};
    const pill = r.status ? '<span class="pill ' + (PILL[r.status] || '') + '">' + esc(r.status) + '</span>' : '';
    const antal = (r.antal != null)
      ? '<p class="muted">' + r.antal + ' post(er), varav ' + (r.antal_over_frist || 0) + ' över fristen.</p>' : '';
    const lagras = s.kalla === 'ingen_lagring';
    const extern = s.kalla === 'extern';
    return '<div class="slag">'
      + '<h3>' + esc(s.namn) + pill + '</h3>'
      + '<p class="muted">' + esc(s.beskrivning) + '</p>'
      + '<div class="muted arkiv"><b>Arkivlagen:</b> ' + esc(s.arkivlag) + '</div>'
      + (s.notis ? '<p class="muted"><b>Drift:</b> ' + esc(s.notis) + '</p>' : '')
      + antal
      + (lagras
          ? '<p class="muted"><i>Sparas inte alls — ingen frist behövs.</i></p>'
          : '<div class="rad">'
            + '<div class="falt"><label>Frist (dagar)</label>'
            + '<input type="number" min="1" max="36500" data-frist="' + esc(s.id) + '" value="'
            + (s.frist_dagar == null ? '' : s.frist_dagar) + '" placeholder="inget beslut"></div>'
            + (s.kraver_arkivbeslut
                ? '<div class="falt"><label>Diarienummer på gallringsbeslutet</label>'
                  + '<input type="text" data-beslut="' + esc(s.id) + '" value="'
                  + esc(s.arkivbeslut || '') + '" placeholder="krävs för att sätta frist"></div>'
                : '')
            + (extern ? '<div class="muted" style="max-width:420px">Gallras av en annan tjänst — '
                        + 'fristen här är beslutet, verkställigheten sätts i driften enligt Drift ovan.</div>' : '')
            + '</div>')
      + '</div>';
  }).join('');
}

function samlaIn() {
  const frister = {}, arkivbeslut = {};
  document.querySelectorAll('[data-frist]').forEach(i => {
    const v = i.value.trim();
    frister[i.dataset.frist] = v === '' ? null : parseInt(v, 10);
  });
  document.querySelectorAll('[data-beslut]').forEach(i => {
    if (i.value.trim()) arkivbeslut[i.dataset.beslut] = i.value.trim();
  });
  return { aktiverad: document.getElementById('aktiverad').checked, frister, arkivbeslut };
}

document.getElementById('spara').onclick = async () => {
  const body = samlaIn();
  const satta = Object.values(body.frister).filter(v => v != null).length;
  if (body.aktiverad && !confirm(
        'Slå på gallringen? Nattkörningen kommer då att RADERA poster äldre än fristen '
        + 'för de ' + satta + ' uppgiftsslag som har en frist. Radering går inte att ångra.')) return;
  const r = await fetch('/gallring/config', {
    method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { visa('Kunde inte spara (' + r.status + ')', false); return; }
  if (data.ok === false) { visa('Beslutet sparades inte:\n• ' + (data.errors || []).join('\n• '), false); return; }
  visa('Sparat.', true);
  await ladda();
};

document.getElementById('aterstall').onclick = async () => {
  if (!confirm('Ta bort alla sparade frister och stäng av gallringen?')) return;
  const r = await fetch('/gallring/config', { method: 'DELETE' });
  if (!r.ok) { visa('Kunde inte återställa (' + r.status + ')', false); return; }
  visa('Återställt till baseline — ingenting gallras.', true);
  await ladda();
};

document.getElementById('torrkor').onclick = async () => {
  const r = await fetch('/gallring/torrkor', { method: 'POST' });
  if (!r.ok) { visa('Kunde inte torrköra (' + r.status + ')', false); return; }
  const k = await r.json();
  ritaKorning(k);
  ritaSlag((STATUS && STATUS.uppgiftsslag) || [], k);
  visa('Torrkörning klar — inget raderades. Siffrorna ovan visar vad som skulle gallras '
       + 'med nuvarande frister.', true);
};

ladda();
</script>
<!-- Guidad rundtur: motorn ligger hos forma-ui (samma domän), texten i /tours.json. -->
<script>window.RUNDTUR = { id: 'gallring',
  mal: ['', '#kort-strombrytare', '#kort-korning', '#torrkor', '#slag', '#kort-spara', ''] };</script>
<script defer src="/rundtur.js"></script>
</body></html>
"""
