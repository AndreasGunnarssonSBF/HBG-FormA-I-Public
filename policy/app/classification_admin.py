"""DS-Admin-sida för att redigera klassningsreglerna (/classification).

Signalord (lägg till/ta bort ord), default-klass och tillåtna modeller per klass.
Sparar ett override (_klassning.yaml); baseline i config/ är read-only. Endast DS-Admins."""

CLASSIFICATION_HTML = r"""<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Klassningsregler — FormA(I)</title>
<style>
  :root { --bl:var(--ink); --mut:var(--ink-2); --bd:var(--bris); --bg:var(--bris); }
  body { font-family: 'Segoe UI', system-ui, Arial, sans-serif; color:var(--bl);
         max-width: 860px; margin: 32px auto; padding: 0 20px; background:#fff; }
  h1 { font-size: 24px; margin: 0 0 4px; } h2 { font-size: 17px; margin: 28px 0 8px; }
  .sub { color: var(--mut); margin: 0 0 16px; }
  a { color:var(--ink-2); } .row { margin: 10px 0; }
  textarea { width:100%; min-height:96px; font-family:ui-monospace,monospace; font-size:13px;
             padding:8px; border:1px solid var(--bd); border-radius:8px; box-sizing:border-box; }
  select, input[type=text] { padding:6px 8px; border:1px solid var(--bd); border-radius:8px; }
  table { border-collapse: collapse; width:100%; margin-top:8px; }
  th, td { text-align:left; padding:6px 10px; border-bottom:1px solid var(--bd); font-size:14px; }
  .card { border:1px solid var(--bd); border-radius:12px; padding:16px; margin:12px 0; background:var(--bg); }
  button { padding:8px 14px; border-radius:8px; border:1px solid var(--bd); background:#fff; cursor:pointer; font-size:14px; }
  button.primary { background:var(--accent); color:#fff; border-color:var(--accent); }
  button.warn { color:var(--tegel); border-color:var(--tegel-line); }
  .msg { display:none; margin:12px 0; padding:10px 12px; border-radius:8px; font-size:14px; }
  .msg.err { display:block; background:var(--tegel-bg); color:var(--tegel); border:1px solid var(--tegel-line); }
  .msg.ok  { display:block; background:var(--gran-bg); color:var(--gran); border:1px solid var(--gran-line); }
  .muted { color:var(--mut); font-size:13px; } code { background:var(--bris); padding:1px 5px; border-radius:4px; }
  .pill { display:inline-block; padding:2px 8px; border:1px solid var(--bd); border-radius:999px; font-size:12px; }
</style></head>
<body>
<header>
  <h1>Klassningsregler</h1>
  <p class="sub">Redigera auto-klassningen (F-11): signalord, default-klass och tillåtna modeller
  per dataklass. Sparas som override; baseline kan alltid återställas. <a href="/admin">← Granskning</a></p>
  <!-- Guidad rundtur (rundtur.js visar knappen när texterna hämtats). -->
  <button id="rundtur-start" hidden>Visa mig hur</button>
</header>
<div id="msg" class="msg"></div>
<p class="muted" id="ovr"></p>

<div class="card" id="kort-standard">
  <h2>Default-klass</h2>
  <p class="muted">Används när beskrivningen saknar tydliga signaler (mest återhållsam rimliga nivå).</p>
  <div class="row"><select id="standard_klass"></select></div>
</div>

<div class="card" id="kort-signalord">
  <h2>Signalord</h2>
  <p class="muted">Ett ord per rad. Matchning är gemen-okänslig och söker delsträngar
  (t.ex. <code>personuppgift</code> träffar "personuppgifter").</p>
  <div class="row"><b>Personuppgift</b> — ord som höjer klassen till minst <i>personuppgift</i>:<br>
    <textarea id="sig_personal"></textarea></div>
  <div class="row"><b>Känsligt</b> — ord som höjer klassen till <i>känslig</i> (GDPR art. 9):<br>
    <textarea id="sig_sensitive"></textarea></div>
  <div class="row"><b>Insamling</b> — ord som visar att appen samlar in data:<br>
    <textarea id="sig_collection"></textarea></div>
</div>

<div class="card" id="kort-modeller">
  <h2>Tillåtna modeller per klass</h2>
  <p class="muted">Bocka i vilka modeller som får användas för respektive dataklass.
  "Lätta upp" = fler modeller; "strypa till" = färre.</p>
  <table><thead><tr><th>Klass</th><th id="modhead"></th></tr></thead><tbody id="klasser"></tbody></table>
</div>

<div class="card" id="kort-etiketter">
  <h2>Purview-känslighetsetiketter</h2>
  <p class="muted" id="etikettstatus"></p>
  <p class="muted">En etikett kan bara <b>höja</b> klassen, aldrig sänka den. Kopplingen går på
  etikettens id (GUID), inte på namnet.</p>
  <div class="row"><label><input type="checkbox" id="ett_aktiv"> Etiketter påverkar klassen</label></div>
  <div class="row">En etikett som <b>saknas i kopplingen</b> eller kommer från en annan organisation ger klassen
    <select id="ett_okand"></select> och går till granskning.</div>
  <div class="row">Organisationens organisations-id (tenant, GUID):
    <input type="text" id="ett_tenant" size="40" placeholder="lämna tomt tills det är känt"></div>
  <table><thead><tr><th>Etikettens id (GUID)</th><th>Namn</th><th>Klass</th><th></th></tr></thead>
    <tbody id="ett_koppling"></tbody></table>
  <div class="row"><button type="button" onclick="nyEtikett('', '')">Lägg till etikett</button></div>
  <h2 style="font-size:15px">Etiketter som dykt upp på bilagor</h2>
  <p class="muted">Räknas även när etiketterna är avstängda — underlag för kopplingen. Bara id, namn och antal sparas, inga filnamn.</p>
  <table><thead><tr><th>Id</th><th>Namn</th><th>Antal</th><th>Senast</th><th></th></tr></thead>
    <tbody id="ett_sedda"></tbody></table>
</div>

<div class="row" id="kort-spara">
  <button class="primary" onclick="save()">Spara ändringar</button>
  <button class="warn" onclick="reset_()">Återställ till baseline</button>
</div>

<div class="card" id="kort-testa">
  <h2>Testa en beskrivning</h2>
  <p class="muted">Klistra in en app-beskrivning och se vilken klass + signaler den ger (sparar inget).</p>
  <div class="row"><textarea id="pv" placeholder="t.ex. en app med formulär för namn och personnummer"></textarea></div>
  <div class="row"><button onclick="preview()">Testa</button></div>
  <div id="pvout" class="muted"></div>
</div>

<script>
var CFG = null;
function esc(s){ return (s==null?'':String(s)).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];}); }
function show(t,k){ var m=document.getElementById('msg'); m.textContent=t; m.className='msg '+k; }
function lines(id){ return document.getElementById(id).value.split('\n').map(function(s){return s.trim();}).filter(Boolean); }

async function load(){
  var r = await fetch('/classification/config');
  if(r.status===403){ document.body.innerHTML='<h1>Åtkomst nekad</h1><p>Endast DS-Admins.</p>'; return; }
  CFG = await r.json();
  var pol = CFG.policy||{}, sig = pol.signaler||{}, models = CFG.allowed_models||[], classes = CFG.valid_classes||[];
  // default-klass
  var sk = document.getElementById('standard_klass');
  sk.innerHTML = classes.map(function(c){ return '<option'+(pol.standard_klass===c?' selected':'')+'>'+esc(c)+'</option>'; }).join('');
  // signalord
  document.getElementById('sig_personal').value = (sig.personal||[]).join('\n');
  document.getElementById('sig_sensitive').value = (sig.sensitive||[]).join('\n');
  document.getElementById('sig_collection').value = (sig.collection||[]).join('\n');
  // Purview-etiketter
  var ett = pol.etiketter||{};
  ETT_AKTIV_FORE = !!(ett.aktiv && ett.okand_etikett_klass);
  document.getElementById('etikettstatus').textContent = ETT_AKTIV_FORE
    ? 'Aktiverade: '+(ett.koppling||[]).length+' etiketter kopplade. Okänd etikett ger klassen '+ett.okand_etikett_klass+' och granskas.'
    : 'Avstängda. Etiketten på en bilaga läses av, visas och skrivs i appens project.md, men påverkar inte klassen. Slås på när organisationen infört etiketter och kopplingen är beslutad.';
  document.getElementById('ett_aktiv').checked = !!ett.aktiv;
  // 'öppen' erbjuds inte: en okänd etikett är inte öppen (servern vägrar också).
  document.getElementById('ett_okand').innerHTML = '<option value="">— inte beslutat —</option>' +
    classes.filter(function(c){ return c!=='öppen'; }).map(function(c){
      return '<option'+(ett.okand_etikett_klass===c?' selected':'')+'>'+esc(c)+'</option>'; }).join('');
  document.getElementById('ett_tenant').value = ett.tenant||'';
  document.getElementById('ett_koppling').innerHTML = '';
  (ett.koppling||[]).forEach(function(k){ nyEtikett(k.id, k.namn, k.klass); });
  laddaSedda();
  document.getElementById('modhead').textContent = models.join('  ·  ');
  var kl = pol.klasser||{};
  document.getElementById('klasser').innerHTML = classes.map(function(c){
    var allowed = ((kl[c]||{})['tillåtna_modeller'])||[];
    var boxes = models.map(function(m){
      var on = allowed.indexOf(m)>=0 ? ' checked':'';
      return '<label style="margin-right:14px;white-space:nowrap"><input type="checkbox" data-k="'+esc(c)+'" value="'+esc(m)+'"'+on+'> '+esc(m)+'</label>';
    }).join(' ');
    return '<tr><td><span class="pill">'+esc(c)+'</span></td><td>'+boxes+'</td></tr>';
  }).join('');
  // override-status
  var o = document.getElementById('ovr');
  o.textContent = CFG.has_override ? ('Aktivt override — senast ändrat av '+esc(CFG.override_updated_by||'okänd')+' '+esc(CFG.override_updated_at||'')) : 'Inget override aktivt (baseline gäller).';
}

function build(){
  var classes = CFG.valid_classes||[], models = CFG.allowed_models||[];
  var klasser = {};
  classes.forEach(function(c){
    var chosen = [];
    models.forEach(function(m){
      var el = document.querySelector('input[type=checkbox][data-k="'+c+'"][value="'+m+'"]');
      if(el && el.checked) chosen.push(m);
    });
    klasser[c] = { 'tillåtna_modeller': chosen };
  });
  return {
    standard_klass: document.getElementById('standard_klass').value,
    signaler: { personal: lines('sig_personal'), sensitive: lines('sig_sensitive'), collection: lines('sig_collection') },
    klasser: klasser,
    etiketter: byggEtiketter()
  };
}

// --- Purview-etiketter ---
var ETT_AKTIV_FORE = false;
function nyEtikett(id, namn, klass){
  var classes = (CFG && CFG.valid_classes)||[];
  var tr = document.createElement('tr');
  tr.innerHTML = '<td><input type="text" class="ett-id" size="38" value="'+esc(id)+'"></td>'
    + '<td><input type="text" class="ett-namn" size="16" value="'+esc(namn)+'"></td>'
    + '<td><select class="ett-klass"><option value="">— välj —</option>'
    + classes.map(function(c){ return '<option'+(klass===c?' selected':'')+'>'+esc(c)+'</option>'; }).join('')
    + '</select></td><td><button type="button" onclick="this.closest(\'tr\').remove()">Ta bort</button></td>';
  document.getElementById('ett_koppling').appendChild(tr);
}
function byggEtiketter(){
  var rader = [];
  document.querySelectorAll('#ett_koppling tr').forEach(function(tr){
    var id = tr.querySelector('.ett-id').value.trim();
    if(!id) return;
    rader.push({ id: id, namn: tr.querySelector('.ett-namn').value.trim(), klass: tr.querySelector('.ett-klass').value });
  });
  var tenant = document.getElementById('ett_tenant').value.trim();
  return {
    aktiv: document.getElementById('ett_aktiv').checked,
    tenant: tenant || null,
    okand_etikett_klass: document.getElementById('ett_okand').value || null,
    koppling: rader
  };
}
async function laddaSedda(){
  var tb = document.getElementById('ett_sedda');
  var r = await fetch('/classification/etiketter/observerade');
  var d = r.ok ? await r.json() : {etiketter: []};
  var rader = d.etiketter||[];
  tb.innerHTML = rader.length ? rader.map(function(e){
    return '<tr><td><code>'+esc(e.id)+'</code></td><td>'+esc(e.namn||'–')+'</td><td>'+esc(e.antal)+'</td><td>'+esc(e.senast_sedd)+'</td>'
      + '<td><button type="button" data-id="'+esc(e.id)+'" data-namn="'+esc(e.namn||'')+'" onclick="nyEtikett(this.dataset.id, this.dataset.namn)">Koppla</button></td></tr>';
  }).join('') : '<tr><td colspan="5" class="muted">Inga etiketter har dykt upp ännu.</td></tr>';
}

async function save(){
  var ett = byggEtiketter();
  if(ett.aktiv && !ETT_AKTIV_FORE && !confirm('Slå på etiketterna? Från och med nu kan en etikett på en bilaga höja appens klass och tvinga bygget till den lokala modellen.')) return;
  var r = await fetch('/classification/config', {method:'PUT', headers:{'Content-Type':'application/json'}, body: JSON.stringify(build())});
  var d = await r.json();
  if(!r.ok || d.ok===false){ show((d.errors&&d.errors.join(' ')) || d.detail || ('Fel '+r.status), 'err'); return; }
  show('Sparat. Ändringarna gäller direkt.', 'ok'); load();
}
async function reset_(){
  if(!confirm('Återställa till baseline (ta bort alla DS-Admin-ändringar)?')) return;
  var r = await fetch('/classification/config', {method:'DELETE'});
  if(!r.ok){ show('Kunde inte återställa ('+r.status+').','err'); return; }
  show('Återställt till baseline.', 'ok'); load();
}
async function preview(){
  var r = await fetch('/classification/preview', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({description: document.getElementById('pv').value})});
  var d = await r.json();
  var sig = d.signals||{};
  document.getElementById('pvout').innerHTML = r.ok
    ? 'Klass: <b>'+esc(d.klass)+'</b> · tillåtna modeller: '+esc((d.allowed_models||[]).join(', '))
      +'<br>Signaler — personuppgift: '+esc((sig.personal||[]).join(', ')||'–')
      +' · känsligt: '+esc((sig.sensitive||[]).join(', ')||'–')
      +' · insamling: '+esc((sig.collection||[]).join(', ')||'–')
      + (d.needs_review ? '<br><b>Flaggas för granskning.</b>' : '')
    : 'Fel: '+esc(d.detail||r.status);
}
load();
</script>
<!-- Guidad rundtur: motorn ligger hos forma-ui (samma domän), texten i /tours.json. -->
<script>window.RUNDTUR = { id: 'klassning',
  mal: ['', '#kort-standard', '#kort-signalord', '#kort-modeller', '#kort-testa', '#kort-spara', '', ''] };</script>
<script defer src="/rundtur.js"></script>
</body></html>"""
