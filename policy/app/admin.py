"""Admin-gränssnitt för granskning av auto-klassningsflaggor (F-11).

Serveras av policy-tjänsten på GET /admin. Anropar samma tjänsts REST-API
(/reviews, /reviews/{id}/decision). Internt verktyg — lägg bakom SSO + Traefik
(samma inloggning som byggmiljön) innan det exponeras."""

ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Granskning — auto-klassning</title>
<style>
  :root { --navy:var(--ink); --teal:var(--accent); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris); }
  * { box-sizing: border-box; }
  body { margin:0; font-family: 'Segoe UI', Roboto, Arial, sans-serif; color:var(--navy); background:#fff; }
  header { padding:20px 28px; border-bottom:1px solid var(--line); display:flex; align-items:center; gap:16px; flex-wrap:wrap; }
  h1 { font-size:20px; margin:0; }
  header a { color:var(--teal); font-size:14px; margin-left:auto; }
  .counts { color:var(--muted); font-size:14px; }
  .counts b { color:var(--navy); }
  main { padding:20px 28px; max-width:980px; }
  .controls { display:flex; gap:10px; align-items:center; margin-bottom:16px; flex-wrap:wrap; }
  .controls input { padding:7px 10px; border:1px solid var(--line); border-radius:8px; font-size:14px; }
  button { font:inherit; border:none; border-radius:8px; padding:8px 14px; cursor:pointer; }
  .seg { display:inline-flex; border:1px solid var(--line); border-radius:8px; overflow:hidden; }
  .seg button { background:#fff; color:var(--muted); border-radius:0; }
  .seg button.active { background:var(--teal); color:#fff; }
  .reload { background:var(--bg); color:var(--navy); }
  .granskare { font-size:13px; color:var(--muted); margin-left:auto; }
  .card { border:1px solid var(--line); border-radius:12px; padding:16px; margin-bottom:14px; }
  .row1 { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
  .badge { font-size:12px; font-weight:700; padding:3px 9px; border-radius:999px; color:#fff; }
  .b-oppen, .b-intern { background:var(--teal); }
  .b-personuppgift, .b-kanslig { background:var(--tegel); }
  .kind { font-size:12px; color:var(--muted); border:1px solid var(--line); padding:2px 8px; border-radius:999px; }
  .pid { font-weight:700; }
  .when { color:var(--muted); font-size:13px; margin-left:auto; }
  /* Granskaren måste se VEMS app hen tar ställning till — ett app-id går inte att
     ställa frågor till. */
  .agare { color:var(--muted); font-size:13px; margin-top:2px; }
  .inaktuell { margin-top:6px; padding:6px 10px; border-radius:8px; font-size:13px;
    background:var(--sommar-bg, #FFF7E0); border:1px solid var(--sommar-line, #E8D9A8); }
  .agare b { color:var(--ink, #1a1a1a); font-weight:600; }
  .rationale { margin:10px 0 4px; }
  .signals { color:var(--muted); font-size:13px; }
  .actions { margin-top:12px; display:flex; gap:8px; align-items:flex-start; flex-wrap:wrap; }
  textarea { width:100%; min-height:46px; padding:8px 10px; border:1px solid var(--line); border-radius:8px; font:inherit; resize:vertical; }
  .approve { background:var(--gran); color:#fff; }
  .reject { background:var(--tegel); color:#fff; }
  .decided { font-size:14px; padding:8px 12px; border-radius:8px; background:var(--bg); }
  .decided.approved { border-left:4px solid var(--gran); }
  .decided.rejected { border-left:4px solid var(--tegel); }
  .empty { color:var(--muted); padding:30px 0; }
</style>
</head>
<body>
<header>
  <h1>Granskning — auto-klassning</h1>
  <span class="counts" id="counts"></span>
  <a href="/admin/api-nycklar" style="margin-left:auto">API-nycklar →</a>
  <a href="/admin/users" style="margin-left:12px">Hantera admins →</a>
  <a href="/admin/grupper" style="margin-left:12px">Funktionsgrupper →</a>
</header>
<main>
  <div class="controls">
    <div class="seg">
      <button id="f-pending" class="active" onclick="setFilter('pending')">Väntar</button>
      <button id="f-all" onclick="setFilter('')">Alla</button>
    </div>
    <span id="granskare-info" class="granskare"></span>
    <button class="reload" onclick="load()">Uppdatera</button>
  </div>
  <div id="list"></div>
</main>
<script>
  var filter = 'pending';
  // Granskaren skrevs tidigare in för hand här och skickades med i beslutet. Servern
  // tar numera beslutsfattaren ur inloggningen (fynd #2 i genomlysningen 2026-09-08) —
  // fältet är därför borta, och vi visar bara vem beslutet kommer att loggas som.
  localStorage.removeItem('granskare');   // städa bort gammalt värde
  fetch('/classification/status').then(function(r){ return r.json(); }).then(function(d){
    var el = document.getElementById('granskare-info');
    if (el) el.textContent = d && d.user ? ('Beslut loggas som ' + d.user) : '';
  }).catch(function(){});
  function setFilter(f){
    filter = f;
    document.getElementById('f-pending').classList.toggle('active', f==='pending');
    document.getElementById('f-all').classList.toggle('active', f==='');
    load();
  }
  function esc(s){ return (s==null?'':String(s)).replace(/[&<>]/g, function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c];}); }
  function badgeClass(k){ return 'b-' + (k||'').replace('ä','a').replace('ö','o'); }
  function fmtSignals(sig){
    if(!sig) return '';
    var parts = [];
    ['personal','sensitive','collection'].forEach(function(key){
      if(sig[key] && sig[key].length){
        var label = {personal:'personuppgift', sensitive:'känsligt', collection:'insamling'}[key];
        parts.push(label + ': ' + sig[key].join(', '));
      }
    });
    return parts.length ? 'Signaler — ' + parts.join(' · ') : 'Inga signaler.';
  }
  async function load(){
    var url = '/reviews' + (filter ? ('?status=' + filter) : '');
    var r = await fetch(url); var data = await r.json();
    var c = await (await fetch('/reviews/_counts')).json();
    document.getElementById('counts').innerHTML =
      'Väntar <b>' + c.pending + '</b> · godkända <b>' + c.approved + '</b> · ratade <b>' + c.rejected + '</b>';
    render(data.reviews || []);
  }
  function render(items){
    var el = document.getElementById('list');
    if(!items.length){ el.innerHTML = '<div class="empty">Inget att granska just nu.</div>'; return; }
    el.innerHTML = items.map(function(r){
      var head = '<div class="row1">' +
        '<span class="pid">' + esc(r.project_id) + '</span>' +
        '<span class="badge ' + badgeClass(r.klass) + '">' + esc(r.klass) + '</span>' +
        '<span class="kind">' + esc(r.kind) + '</span>' +
        '<span class="when">' + esc(r.created_at) + '</span></div>';
      var agare = r.owner_email
        ? '<div class="agare">Ägare: <b>' + esc(r.owner_email) + '</b></div>'
        : '<div class="agare">Ägare: okänd</div>';
      // En granskningspost beskriver vad automatiken föreslog VID ETT TILLFÄLLE. Har
      // appen byggts om och klassats om sedan dess är posten historik — utan den här
      // raden ser den ut som om appen fortfarande vore rödklassad.
      if (r.inaktuell) {
        agare += '<div class="inaktuell">Appen är omklassad sedan dess och är nu <b>' +
          esc(r.klass_nu) + '</b>. Den här posten gäller en tidigare version — ' +
          'godkänn om bedömningen var rimlig då, rata om automatiken hade fel.</div>';
      }
      var body = agare + '<div class="rationale">' + esc(r.rationale) + '</div>' +
        '<div class="signals">' + esc(fmtSignals(r.signals)) + '</div>';
      var foot;
      if(r.status === 'pending'){
        foot = '<div class="actions">' +
          '<textarea id="cm-' + r.id + '" placeholder="Kommentar (valfri vid godkänn, rekommenderas vid rata)"></textarea>' +
          '<button class="approve" onclick="decide(\'' + r.id + '\',\'approved\')">Godkänn</button>' +
          '<button class="reject" onclick="decide(\'' + r.id + '\',\'rejected\')">Rata</button></div>';
      } else {
        foot = '<div class="decided ' + r.status + '">' +
          (r.status === 'approved' ? 'Godkänd' : 'Ratad') +
          ' av ' + esc(r.decision_by) + ' (' + esc(r.decided_at) + ')' +
          (r.comment ? ' — “' + esc(r.comment) + '”' : '') + '</div>';
      }
      return '<div class="card">' + head + body + foot + '</div>';
    }).join('');
  }
  async function decide(id, decision){
    var comment = (document.getElementById('cm-' + id) || {}).value || '';
    if(decision === 'rejected' && !comment){
      if(!confirm('Rata utan kommentar? En kort motivering rekommenderas.')) return;
    }
    // Ingen `reviewer` skickas — servern sätter den ur inloggningen.
    var r = await fetch('/reviews/' + id + '/decision', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({decision:decision, comment:comment})
    });
    if(r.status === 403){ alert('Du saknar admin-behörighet för att besluta.'); return; }
    load();
  }
  load();
</script>
</body>
</html>"""
