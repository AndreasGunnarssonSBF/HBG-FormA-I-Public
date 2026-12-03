"""Admin-sidan för API-nycklar + ansökningsformuläret för utvecklare (S2).

Serveras av policy-tjänsten på `GET /admin/api-nycklar` (endast admins) respektive
`GET /api/ansok` (alla inloggade). Samma mönster som `admin.py`/`admins.py`: en HTML-sträng
per sida, vanlig JS mot tjänstens egna REST-endpoints, ingen byggkedja.

## Varför sidan är så textrik

Den som godkänner en nyckel avgör vad ett externt program får göra med organisationens AI och
organisationens register — ofta utan att själv ha byggt integrationen. Sidan är därför skriven för
att **bära beslutet**: för varje behörighet visas vad den ger, vad den *inte* ger (den
vanligaste missuppfattningen), vad den kostar, vad som gäller för personuppgifter, och en
kort lista på vad admin bör kontrollera först. Ansökan visar samma texter inline, vid de
scopes som just den ansökan begär — man ska inte behöva minnas dem.

All text kommer från `api_docs.py`, samma källa som utvecklarens ansökningsformulär läser.
Ändra en beskrivning där och båda sidorna följer med.

## Dokumentationen renderas SERVER-SIDE — den får inte kunna bli tom

Första versionen hämtade texterna med `fetch('/api/dokumentation')` och byggde dem i JS.
I drift fanns `/api/*` inte i policy-routerns Traefik-allowlist, så anropet fick forma-ui:s
`index.html` — JSON-parsningen dog och sidan visade rubriker utan innehåll. Beslutsunderlaget
försvann alltså av en routing-miss, tyst.

Därför byggs hela dokumentationsblocket nu av `doc_html()` i Python och bakas in i sidan när
den serveras. Den kan inte bero på ett extra anrop, en JS-krasch eller en routing-regel. JS
används bara för det som verkligen är dynamiskt: ansökningar och nycklar.
"""
from __future__ import annotations

import html
from . import adresser

def _e(text) -> str:
    """HTML-escape. Texterna är våra egna, men de ska ändå aldrig kunna bryta ut."""
    return html.escape("" if text is None else str(text), quote=True)


def _ul(items, css: str = "") -> str:
    if not items:
        return ""
    klass = f' class="{css}"' if css else ""
    return "<ul>" + "".join(f"<li{klass}>{_e(t)}</li>" for t in items) + "</ul>"


def _klass_badge(klass: str) -> str:
    kod = (klass or "").replace("ä", "a").replace("ö", "o")
    return f'<span class="badge b-{_e(kod)}">{_e(klass)}</span>'


def scope_doc_html(scope: dict, *, open_: bool = False) -> str:
    """Dokumentationen för EN behörighet — det som bär godkännandebeslutet.

    Fyra delar i fast ordning: vad den är, vad den kan bygga, vad den INTE ger, och vad
    admin ska kontrollera. Plus endpoints, kostnad och personuppgifter. Samma struktur
    som `api_docs.SCOPES` — lägg aldrig till ett fält där utan att visa det här.
    """
    kommer = scope.get("status") != "aktiv"
    delar = [
        "<details class=\"doc\"" + (" open" if open_ else "") + ">",
        f'<summary><code>{_e(scope["key"])}</code> — {_e(scope["titel"])} '
        f'<span class="pill">risk: <span class="risk-{_e(scope.get("risk"))}">'
        f'{_e(scope.get("risk"))}</span></span>'
        + ('<span class="pill">EJ AKTIVERAD</span>' if kommer else "")
        + "</summary>",
        f'<p>{_e(scope.get("vad_det_ar"))}</p>',
    ]
    if kommer:
        delar.append('<div class="warn">Kan inte beviljas ännu. '
                     f'{_e(scope.get("kommer_kommentar", ""))}</div>')
    delar += [
        "<h3>Det här kan byggas</h3>", _ul(scope.get("kan_byggas")),
        "<h3>Det här ger den INTE</h3>", _ul(scope.get("kan_inte"), "cant"),
        "<h3>Kontrollera innan du godkänner</h3>", _ul(scope.get("att_kontrollera"), "check"),
        '<p class="meta">'
        f'<b>Endpoints:</b> {_e(", ".join(scope.get("endpoints") or []))}<br>'
        f'<b>Kostnad:</b> {_e(scope.get("kostnad"))}<br>'
        f'<b>Personuppgifter:</b> {_e(scope.get("personuppgifter"))}</p>',
        "</details>",
    ]
    return "".join(delar)


def doc_html(dok: dict, *, for_admin: bool = True) -> str:
    """Hela dokumentationsblocket, färdigt att baka in i sidan.

    `for_admin=False` ger utvecklarens variant: samma beskrivningar av behörigheterna,
    utan admins beslutsrutor (tak, livscykel för godkännaren, gateway-varning).
    """
    scopes = "".join(scope_doc_html(s) for s in dok["scopes"])

    klass_rader = "".join(
        f"<tr><td>{_klass_badge(k['klass'])}</td>"
        f"<td>{_e(k.get('vad_det_ar'))}</td><td>{_e(k.get('exempel'))}</td>"
        f"<td>{_e(k.get('konsekvens'))}</td>"
        f"<td class=\"mono\">{_e(', '.join(k.get('tillatna_modeller') or []))}</td></tr>"
        for k in dok["klasser"]
    )

    block = [
        "<h2>Vad en API-nyckel ger — och inte ger</h2>",
        '<p class="meta">Öppna varje rad. Där står vad behörigheten ger, vad den '
        "<b>inte</b> ger, vad den kostar och vad du bör kontrollera innan du godkänner.</p>",
        scopes,
        "<h2>Dataklassen på nyckeln styr modellvalet</h2>",
        '<p class="meta">Klassen sätts av dig vid godkännandet, aldrig av den som ansöker. '
        "Den avgör vilka modeller nyckeln får använda — och därmed om data kan lämna "
        "servern.</p>",
        '<table><tr><th>Klass</th><th>Vad det är</th><th>Exempel</th>'
        "<th>Följd för nyckeln</th><th>Tillåtna modeller</th></tr>" + klass_rader + "</table>",
    ]

    if not for_admin:
        return "".join(block)

    st = dok["standard"]
    rutor = [
        ("Anrop/minut", st["rate_limit_per_min"], "Stoppar en skenande loop på sekunder."),
        ("Månadsbudget", f"{st['manadsbudget_usd']} USD", "Rullande 30 dagar i gatewayen."),
        ("Giltighet", f"{st['giltighet_dagar']} dagar", "Obligatorisk — ingen evig nyckel."),
        ("Rotationsfönster", f"{st['rotation_timmar']} h",
         "Gammal + ny nyckel fungerar samtidigt."),
        ("Auto-spärr", f"{st['auto_sparr_oanvand_dagar']} dagar",
         "Nyckel som aldrig används spärras."),
    ]
    block += [
        "<h2>Standardtak och livscykel</h2>",
        '<div class="grid">' + "".join(
            f'<div class="card" style="margin:0"><h3>{_e(t)}</h3>'
            f'<div style="font-size:20px;font-weight:700">{_e(v)}</div>'
            f'<div class="meta">{_e(h)}</div></div>' for t, v, h in rutor
        ) + "</div>",
        '<div class="card"><h3>Så här går det till</h3>'
        '<ol class="meta" style="line-height:1.6">'
        + "".join(f"<li>{_e(t)}</li>" for t in dok["livscykel"]) + "</ol>"
        '<h3 style="margin-top:12px">Det här gäller alltid</h3>'
        '<ul class="meta" style="line-height:1.6">'
        + "".join(f"<li>{_e(t)}</li>" for t in dok["sakerhet"]) + "</ul></div>",
    ]
    if not dok.get("gateway_klar"):
        block.append(
            '<div class="danger"><b>Gatewayen är inte kopplad.</b> '
            f'{_e(dok.get("gateway_kommentar"))} Behörigheter som börjar med '
            "<code>ai:</code> kan därför inte beviljas just nu — övriga (register, "
            "klassning) fungerar.</div>")
    return "".join(block)


def render_admin_page(dok: dict) -> str:
    """Admin-sidan med dokumentationen inbakad. Anropas av routern vid varje visning."""
    return API_KEYS_ADMIN_HTML.replace("<!--DOKUMENTATION-->", doc_html(dok, for_admin=True))


def render_ansok_page(dok: dict) -> str:
    """Ansökningsformuläret med samma beskrivningar av behörigheterna."""
    return API_ANSOK_HTML.replace("<!--DOKUMENTATION-->", doc_html(dok, for_admin=False))


API_KEYS_ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>API-nycklar — godkännande</title>
<style>
  :root { --navy:var(--ink); --teal:var(--accent); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris);
          --green:var(--gran); --red:var(--tegel); --amber:var(--ink); }
  * { box-sizing: border-box; }
  body { margin:0; font-family:'Segoe UI', Roboto, Arial, sans-serif; color:var(--navy); background:#fff; }
  header { padding:20px 28px; border-bottom:1px solid var(--line); display:flex; align-items:center; gap:16px; flex-wrap:wrap; }
  h1 { font-size:20px; margin:0; }
  h2 { font-size:17px; margin:28px 0 10px; }
  h3 { font-size:15px; margin:0 0 6px; }
  header a { color:var(--teal); font-size:14px; }
  header .right { margin-left:auto; display:flex; gap:14px; align-items:center; }
  .counts { color:var(--muted); font-size:14px; }
  .counts b { color:var(--navy); }
  main { padding:20px 28px 60px; max-width:1040px; }
  p { line-height:1.55; }
  .lead { color:var(--muted); max-width:75ch; }
  button { font:inherit; border:none; border-radius:8px; padding:8px 14px; cursor:pointer; }
  .approve { background:var(--green); color:#fff; }
  .reject { background:var(--red); color:#fff; }
  .info { background:var(--amber); color:#fff; }
  .ghost { background:var(--bg); color:var(--navy); }
  .link { background:none; color:var(--teal); padding:4px 0; text-decoration:underline; }
  .card { border:1px solid var(--line); border-radius:12px; padding:16px; margin-bottom:14px; }
  .row1 { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
  .when { color:var(--muted); font-size:13px; margin-left:auto; }
  .badge { font-size:12px; font-weight:700; padding:3px 9px; border-radius:999px; color:#fff; background:var(--teal); }
  .b-personuppgift, .b-kanslig { background:var(--red); }
  .b-active { background:var(--green); } .b-revoked { background:var(--red); }
  .b-expired { background:var(--muted); } .b-rotating { background:var(--amber); }
  .pill { font-size:12px; color:var(--muted); border:1px solid var(--line); padding:2px 8px; border-radius:999px; }
  .risk-hög { color:var(--red); font-weight:700; } .risk-medel { color:var(--amber); font-weight:700; }
  .risk-låg { color:var(--green); font-weight:700; }
  table { border-collapse:collapse; width:100%; font-size:14px; }
  th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
  th { color:var(--muted); font-weight:600; font-size:13px; }
  code, .mono { font-family:Consolas, 'Courier New', monospace; font-size:13px; }
  details.doc { border:1px solid var(--line); border-radius:10px; padding:10px 12px; margin-bottom:8px; }
  details.doc summary { cursor:pointer; font-weight:600; }
  details.doc ul { margin:6px 0 6px 18px; padding:0; }
  details.doc li { margin:3px 0; line-height:1.5; }
  .doc .cant { color:var(--red); }
  .doc .check { color:var(--navy); }
  .meta { color:var(--muted); font-size:13px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(210px,1fr)); gap:10px; margin:10px 0; }
  .field label { display:block; font-size:12px; color:var(--muted); margin-bottom:3px; }
  .field input, .field select, textarea { width:100%; padding:7px 9px; border:1px solid var(--line);
      border-radius:8px; font:inherit; }
  textarea { min-height:52px; resize:vertical; }
  .scopebox { border:1px solid var(--line); border-radius:8px; padding:8px 10px; max-height:210px; overflow:auto; }
  .scopebox label { display:block; font-size:14px; margin:3px 0; }
  .warn { background:var(--sommar-bg); border-left:4px solid var(--amber); padding:10px 12px; border-radius:8px; margin:10px 0; }
  .danger { background:var(--tegel-bg); border-left:4px solid var(--red); padding:10px 12px; border-radius:8px; margin:10px 0; }
  .ok { background:var(--gran-bg); border-left:4px solid var(--green); padding:10px 12px; border-radius:8px; margin:10px 0; }
  .empty { color:var(--muted); padding:22px 0; }
  .modal { position:fixed; inset:0; background:rgba(27,42,56,.55); display:none; align-items:center;
      justify-content:center; padding:20px; }
  .modal.open { display:flex; }
  .modal .box { background:#fff; border-radius:14px; padding:22px; max-width:640px; width:100%; }
  .keybox { background:var(--bg); border:1px dashed var(--teal); border-radius:8px; padding:12px;
      word-break:break-all; margin:12px 0; }
  .actions { margin-top:12px; display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
</style>
</head>
<body>
<header>
  <h1>API-nycklar — ansökningar och godkännande</h1>
  <span class="counts" id="counts"></span>
  <span class="right">
    <a href="/api/portal">Utvecklarportal</a>
    <a href="/admin">← Granskning</a>
    <a href="/admin/users">Hantera admins</a>
  </span>
</header>
<main>

  <p class="lead">
    Här beviljas de nycklar som låter externa program (egna appar, n8n-flöden, AI-agenter)
    använda FormA(I). En nyckel kan bara skapas härifrån, av en admin, som ett svar på en
    ansökan. Läs rutan nedan innan första godkännandet — den beskriver exakt vad varje
    behörighet ger och inte ger.
  </p>

  <!--DOKUMENTATION-->

  <h2>Ansökningar</h2>
  <div class="actions" style="margin-bottom:10px">
    <button class="ghost" onclick="setAppFilter('pending')" id="af-pending">Väntar</button>
    <button class="ghost" onclick="setAppFilter('needs_info')" id="af-info">Väntar på komplettering</button>
    <button class="ghost" onclick="setAppFilter('')" id="af-all">Alla</button>
    <button class="ghost" onclick="loadAll()">Uppdatera</button>
  </div>
  <div id="ansokningar"></div>

  <h2>Utfärdade nycklar</h2>
  <div class="actions" style="margin-bottom:10px">
    <button class="ghost" onclick="sweep()">Kör städning (utgångna + oanvända)</button>
  </div>
  <div id="nycklar"></div>

</main>

<div class="modal" id="keymodal">
  <div class="box">
    <h2 style="margin-top:0">Nyckeln visas bara en gång</h2>
    <p>Kopiera den nu och lämna över den säkert till <b id="km-owner"></b> — inte via chatt
       eller mejl. Vi kan aldrig visa den igen; tappas den får du rotera nyckeln.</p>
    <div class="keybox mono" id="km-key"></div>
    <div id="km-extra" class="meta"></div>
    <div class="actions">
      <button class="approve" onclick="copyKey()">Kopiera</button>
      <button class="ghost" onclick="closeModal()">Klar</button>
    </div>
  </div>
</div>

<script>
  var DOK = null, appFilter = 'pending';

  function esc(s){ return (s==null?'':String(s)).replace(/[&<>"]/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function kls(k){ return 'b-' + (k||'').replace(/ä/g,'a').replace(/ö/g,'o'); }
  function list(items, cssClass){
    if(!items || !items.length) return '';
    return '<ul>' + items.map(function(t){
      return '<li class="' + (cssClass||'') + '">' + esc(t) + '</li>'; }).join('') + '</ul>';
  }

  /* ---------- Dokumentationen om behörigheterna ----------
     Blocket högst upp på sidan är SERVER-RENDERAT (api_keys_page.doc_html) och kan
     inte bli tomt. Funktionen nedan används bara för att visa samma text INNE i en
     ansökan, vid precis de behörigheter den begär. */
  function scopeDoc(s, open){
    var kommer = s.status !== 'aktiv';
    return '<details class="doc"' + (open ? ' open' : '') + '>' +
      '<summary><code>' + esc(s.key) + '</code> — ' + esc(s.titel) +
        ' <span class="pill">risk: <span class="risk-' + esc(s.risk) + '">' + esc(s.risk) + '</span></span>' +
        (kommer ? ' <span class="pill">EJ AKTIVERAD</span>' : '') + '</summary>' +
      '<p>' + esc(s.vad_det_ar) + '</p>' +
      (kommer ? '<div class="warn">Kan inte beviljas ännu. ' + esc(s.kommer_kommentar || '') + '</div>' : '') +
      '<h3>Det här kan byggas</h3>' + list(s.kan_byggas) +
      '<h3>Det här ger den INTE</h3>' + list(s.kan_inte, 'cant') +
      '<h3>Kontrollera innan du godkänner</h3>' + list(s.att_kontrollera, 'check') +
      '<p class="meta"><b>Endpoints:</b> ' + esc((s.endpoints||[]).join(', ')) + '<br>' +
      '<b>Kostnad:</b> ' + esc(s.kostnad) + '<br>' +
      '<b>Personuppgifter:</b> ' + esc(s.personuppgifter) + '</p>' +
      '</details>';
  }

  /* ---------- Ansökningar ---------- */
  function setAppFilter(f){ appFilter = f; loadAll(); }

  function scopePicker(a){
    return '<div class="scopebox">' + DOK.scopes.map(function(s){
      var onskad = (a.scopes_onskade||[]).indexOf(s.key) >= 0;
      var kan = s.status === 'aktiv' && (s.key.indexOf('ai:') !== 0 || DOK.gateway_klar);
      return '<label><input type="checkbox" name="sc-' + a.id + '" value="' + esc(s.key) + '"' +
        (onskad && kan ? ' checked' : '') + (kan ? '' : ' disabled') + '> <code>' + esc(s.key) +
        '</code> — ' + esc(s.titel) + (onskad ? ' <span class="pill">önskad</span>' : '') +
        (kan ? '' : ' <span class="pill">ej möjlig</span>') + '</label>';
    }).join('') + '</div>';
  }

  function ansokanCard(a){
    var vantar = a.status === 'pending' || a.status === 'needs_info';
    var head = '<div class="row1">' +
      '<b>' + esc(a.consumer) + '</b>' +
      '<span class="badge ' + kls(a.klass_uppgiven) + '">önskad klass: ' + esc(a.klass_uppgiven) + '</span>' +
      '<span class="pill">' + esc(a.status) + '</span>' +
      '<span class="when">' + esc(a.created_at) + '</span></div>';

    var fakta = '<table style="margin-top:10px">' +
      '<tr><th>Sökande</th><td>' + esc(a.applicant_email) + '</td></tr>' +
      '<tr><th>Förvaltare</th><td>' + esc(a.owner_email) + '</td></tr>' +
      '<tr><th>Syfte</th><td>' + esc(a.syfte) + '</td></tr>' +
      (a.app_beskrivning ? '<tr><th>Beskrivning</th><td>' + esc(a.app_beskrivning) + '</td></tr>' : '') +
      (a.project_id ? '<tr><th>Projekt-id</th><td class="mono">' + esc(a.project_id) + '</td></tr>' : '') +
      (a.volym ? '<tr><th>Volym</th><td>' + esc(a.volym) + '</td></tr>' : '') +
      '<tr><th>Önskade behörigheter</th><td class="mono">' + esc((a.scopes_onskade||[]).join(', ')) + '</td></tr>' +
      '</table>';

    /* Dokumentationen för PRECIS de scopes ansökan begär — öppen, så den läses. */
    var docs = vantar ? '<h3 style="margin-top:14px">Vad du är på väg att bevilja</h3>' +
      (a.scopes_onskade||[]).map(function(k){
        var s = DOK.scopes.filter(function(x){ return x.key === k; })[0];
        return s ? scopeDoc(s, true) : '';
      }).join('') : '';

    if(!vantar){
      var beslut = '<div class="' + (a.status === 'approved' ? 'ok' : 'danger') + '">' +
        (a.status === 'approved' ? 'Godkänd' : 'Ratad') + ' av ' + esc(a.decided_by) +
        ' (' + esc(a.decided_at) + ')' + (a.comment ? ' — ”' + esc(a.comment) + '”' : '') +
        (a.key_id ? '<br>Nyckel: <code>' + esc(a.key_id) + '</code>, behörigheter: <code>' +
          esc((a.beviljade_scopes||[]).join(', ')) + '</code>, klass: ' + esc(a.beviljad_klass) : '') +
        '</div>';
      return '<div class="card">' + head + fakta + beslut + '</div>';
    }

    var form = '<h3 style="margin-top:14px">Ditt beslut</h3>' +
      '<div class="grid">' +
      '<div class="field"><label>Dataklass (styr modellvalet)</label><select id="kl-' + a.id + '">' +
        DOK.klasser.map(function(k){
          return '<option value="' + esc(k.klass) + '"' +
            (k.klass === a.klass_uppgiven ? ' selected' : '') + '>' + esc(k.klass) + '</option>';
        }).join('') + '</select></div>' +
      '<div class="field"><label>Anrop per minut</label>' +
        '<input id="rl-' + a.id + '" type="number" min="1" value="' + DOK.standard.rate_limit_per_min + '"></div>' +
      '<div class="field"><label>Månadsbudget (USD)</label>' +
        '<input id="bu-' + a.id + '" type="number" min="1" step="1" value="' + DOK.standard.manadsbudget_usd + '"></div>' +
      '<div class="field"><label>Giltighet (dagar, max 366)</label>' +
        '<input id="gd-' + a.id + '" type="number" min="1" max="366" value="' +
        (a.giltighet_dagar_onskad || DOK.standard.giltighet_dagar) + '"></div>' +
      '</div>' +
      '<div class="field"><label>Behörigheter som beviljas</label>' + scopePicker(a) + '</div>' +
      '<div class="field" style="margin-top:10px"><label>Kommentar (krävs vid Rata och Komplettera)</label>' +
        '<textarea id="cm-' + a.id + '"></textarea></div>' +
      '<div class="actions">' +
        '<button class="approve" onclick="besluta(\'' + a.id + '\',\'godkann\')">Godkänn och skapa nyckel</button>' +
        '<button class="info" onclick="besluta(\'' + a.id + '\',\'komplettera\')">Begär komplettering</button>' +
        '<button class="reject" onclick="besluta(\'' + a.id + '\',\'rata\')">Rata</button>' +
      '</div>';

    return '<div class="card">' + head + fakta + docs + form + '</div>';
  }

  async function besluta(id, beslut){
    var comment = (document.getElementById('cm-' + id) || {}).value || '';
    var body = { beslut: beslut, comment: comment };
    if(beslut === 'godkann'){
      var valda = [].slice.call(document.querySelectorAll('input[name="sc-' + id + '"]:checked'))
                    .map(function(i){ return i.value; });
      if(!valda.length){ alert('Välj minst en behörighet.'); return; }
      body.scopes = valda;
      body.klass = document.getElementById('kl-' + id).value;
      body.rate_limit_per_min = parseInt(document.getElementById('rl-' + id).value, 10);
      body.monthly_budget_usd = parseFloat(document.getElementById('bu-' + id).value);
      body.valid_days = parseInt(document.getElementById('gd-' + id).value, 10);
      if(!confirm('Godkänn och skapa nyckel?\n\nBehörigheter: ' + valda.join(', ') +
                  '\nKlass: ' + body.klass + '\nTak: ' + body.rate_limit_per_min + '/min, ' +
                  body.monthly_budget_usd + ' USD/mån\nGiltig: ' + body.valid_days + ' dagar')) return;
    } else if(!comment.trim()){
      alert('Skriv en kommentar — den som får nej eller ska komplettera behöver veta varför.');
      return;
    }
    var r = await fetch('/api/ansokningar/' + id + '/beslut', {
      method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
    var data = await r.json();
    if(!r.ok){ alert('Gick inte: ' + (data.detail || r.status)); return; }
    if(data.key){ visaNyckel(data); }
    loadAll();
  }

  function visaNyckel(data){
    document.getElementById('km-owner').textContent = data.owner_email || '';
    document.getElementById('km-key').textContent = data.key;
    document.getElementById('km-extra').innerHTML =
      'Behörigheter: <code>' + esc((data.scopes||[]).join(', ')) + '</code><br>' +
      'Klass: ' + esc(data.klass) + ' · modeller: <code>' + esc((data.allowed_models||[]).join(', ')) + '</code><br>' +
      'Går ut: ' + esc(data.expires_at) +
      (data.gateway_alias ? '<br>Gateway-nyckel: <code>' + esc(data.gateway_alias) + '</code>' : '') +
      (data.gateway_varning ? '<div class="warn">' + esc(data.gateway_varning) + '</div>' : '');
    document.getElementById('keymodal').classList.add('open');
  }
  function closeModal(){ document.getElementById('keymodal').classList.remove('open'); }
  function copyKey(){
    navigator.clipboard.writeText(document.getElementById('km-key').textContent);
  }

  /* ---------- Utfärdade nycklar ---------- */
  function nyckelCard(k){
    var u = k.anvandning || {};
    var aktiv = k.status === 'active' || k.status === 'rotating';
    return '<div class="card">' +
      '<div class="row1"><b>' + esc(k.consumer) + '</b>' +
      '<span class="badge ' + kls(k.status) + '">' + esc(k.status) + '</span>' +
      '<span class="badge ' + kls(k.klass) + '">' + esc(k.klass) + '</span>' +
      '<span class="mono pill">' + esc(k.prefix) + '…</span>' +
      '<span class="when">går ut ' + esc(k.expires_at) + '</span></div>' +
      '<table style="margin-top:8px">' +
      '<tr><th>Förvaltare</th><td>' + esc(k.owner_email) + '</td>' +
          '<th>Behörigheter</th><td class="mono">' + esc((k.scopes||[]).join(', ')) + '</td></tr>' +
      '<tr><th>Tak</th><td>' + esc(k.rate_limit_per_min) + '/min · ' +
          esc(k.monthly_budget_usd) + ' USD/mån</td>' +
          '<th>Senast använd</th><td>' + esc(k.last_used_at || 'aldrig') + '</td></tr>' +
      '<tr><th>30 dagar</th><td>' + esc(u.anrop || 0) + ' anrop, ' + esc(u.fel || 0) + ' fel, ' +
          esc(u.kostnad_usd || 0) + ' USD</td>' +
          '<th>Godkänd av</th><td>' + esc(k.created_by) + ' (' + esc(k.created_at) + ')</td></tr>' +
      (k.revoke_reason ? '<tr><th>Spärrad</th><td colspan="3">' + esc(k.revoked_at) + ' av ' +
          esc(k.revoked_by) + ' — ' + esc(k.revoke_reason) + '</td></tr>' : '') +
      '</table>' +
      '<div class="actions">' +
        (aktiv ? '<button class="reject" onclick="sparra(\'' + k.id + '\')">Spärra</button>' +
                 '<button class="ghost" onclick="rotera(\'' + k.id + '\')">Rotera</button>' : '') +
        '<button class="link" onclick="handelser(\'' + k.id + '\')">Visa senaste anrop</button>' +
      '</div><div id="ev-' + k.id + '"></div></div>';
  }

  async function sparra(id){
    var reason = prompt('Varför spärras nyckeln? (syns i loggen)');
    if(reason === null) return;
    if(!reason.trim()){ alert('Ange en orsak.'); return; }
    await fetch('/api/nycklar/' + id + '/sparra', { method:'POST',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify({reason:reason}) });
    loadAll();
  }

  async function rotera(id){
    if(!confirm('Rotera nyckeln? Den gamla fungerar ' + DOK.standard.rotation_timmar +
                ' timmar till, sedan bara den nya.')) return;
    var r = await fetch('/api/nycklar/' + id + '/rotera', { method:'POST' });
    var data = await r.json();
    if(!r.ok){ alert('Gick inte: ' + (data.detail || r.status)); return; }
    visaNyckel(data);
    loadAll();
  }

  async function handelser(id){
    var el = document.getElementById('ev-' + id);
    if(el.innerHTML){ el.innerHTML = ''; return; }
    var d = await (await fetch('/api/nycklar/' + id + '/handelser?limit=25')).json();
    var rows = (d.handelser || []).map(function(h){
      return '<tr><td class="mono">' + esc(h.ts) + '</td><td>' + esc(h.method) + ' ' +
        esc(h.path) + '</td><td>' + esc(h.status) + '</td><td>' + esc(h.outcome) + '</td>' +
        '<td>' + esc(h.duration_ms) + ' ms</td></tr>';
    }).join('');
    el.innerHTML = rows
      ? '<table style="margin-top:8px"><tr><th>Tid (UTC)</th><th>Anrop</th><th>Status</th>' +
        '<th>Utfall</th><th>Tid</th></tr>' + rows + '</table>'
      : '<div class="meta" style="margin-top:8px">Inga anrop loggade ännu.</div>';
  }

  async function sweep(){
    var r = await fetch('/api/nycklar/svep', { method:'POST' });
    var d = await r.json();
    alert('Städning klar: ' + (d.expired_antal||0) + ' utgångna, ' +
          (d['spärrade_antal']||0) + ' auto-spärrade (oanvända).');
    loadAll();
  }

  /* ---------- Laddning ---------- */
  async function loadAll(){
    if(!DOK){
      /* Behovs for de DYNAMISKA delarna (scope-valjaren, klass-listan, taken i
         beslutsformuläret). Misslyckas den star dokumentationen ovan kvar — men
         besluten gar inte att fatta, sa sag det rakt ut i stallet for att visa en
         halv sida. */
      try {
        var svar = await fetch('/api/dokumentation');
        var typ = svar.headers.get('content-type') || '';
        if(!svar.ok || typ.indexOf('json') < 0) throw new Error('fick ' + svar.status + ' ' + typ);
        DOK = await svar.json();
      } catch(e) {
        document.getElementById('ansokningar').innerHTML =
          '<div class="danger"><b>Kunde inte hamta /api/dokumentation</b> (' + esc(e.message) +
          ').<br>Beslutsformuläret kan inte visas. Nastan alltid en routing-miss: ' +
          'lagg <code>PathPrefix(`/api/dokumentation`)</code> m.fl. i policy-routerns regel ' +
          'i docker-compose.yml och kor <code>docker compose up -d policy</code>. ' +
          'Dokumentationen ovan ar server-renderad och paverkas inte.</div>';
        document.getElementById('nycklar').innerHTML = '';
        return;
      }
    }

    ['pending','info','all'].forEach(function(k){
      var id = 'af-' + k, on = (k === 'pending' && appFilter === 'pending') ||
        (k === 'info' && appFilter === 'needs_info') || (k === 'all' && appFilter === '');
      document.getElementById(id).style.background = on ? 'var(--teal)' : 'var(--bg)';
      document.getElementById(id).style.color = on ? '#fff' : 'var(--navy)';
    });

    var c = await (await fetch('/api/ansokningar/_counts')).json();
    document.getElementById('counts').innerHTML =
      'Ansökningar: väntar <b>' + c.ansokningar.pending + '</b> · komplettering <b>' +
      c.ansokningar.needs_info + '</b> · godkända <b>' + c.ansokningar.approved + '</b> · ratade <b>' +
      c.ansokningar.rejected + '</b> &nbsp;|&nbsp; Nycklar: aktiva <b>' + c.nycklar.active +
      '</b> · spärrade <b>' + c.nycklar.revoked + '</b> · utgångna <b>' + c.nycklar.expired + '</b>';

    var a = await (await fetch('/api/ansokningar' + (appFilter ? '?status=' + appFilter : ''))).json();
    document.getElementById('ansokningar').innerHTML = (a.ansokningar || []).length
      ? a.ansokningar.map(ansokanCard).join('')
      : '<div class="empty">Inga ansökningar i den här vyn.</div>';

    var n = await (await fetch('/api/nycklar')).json();
    document.getElementById('nycklar').innerHTML = (n.nycklar || []).length
      ? n.nycklar.map(nyckelCard).join('')
      : '<div class="empty">Inga nycklar utfärdade ännu.</div>';
  }

  loadAll();
</script>
</body>
</html>"""


API_ANSOK_HTML = adresser.fyll(r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ansök om API-nyckel — FormA(I)</title>
<style>
  :root { --navy:var(--ink); --teal:var(--accent); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris); --red:var(--tegel); }
  * { box-sizing:border-box; }
  body { margin:0; font-family:'Segoe UI', Roboto, Arial, sans-serif; color:var(--navy); }
  header { padding:20px 28px; border-bottom:1px solid var(--line); }
  h1 { font-size:20px; margin:0; }
  h2 { font-size:16px; margin:24px 0 8px; }
  main { padding:20px 28px 60px; max-width:820px; }
  p, li { line-height:1.55; }
  .meta { color:var(--muted); font-size:14px; }
  .field { margin-bottom:14px; }
  .field label { display:block; font-weight:600; margin-bottom:4px; }
  .field .hint { font-weight:400; color:var(--muted); font-size:13px; }
  input, select, textarea { width:100%; padding:8px 10px; border:1px solid var(--line);
      border-radius:8px; font:inherit; }
  textarea { min-height:90px; resize:vertical; }
  button { font:inherit; border:none; border-radius:8px; padding:10px 16px; cursor:pointer;
      background:var(--teal); color:#fff; }
  details { border:1px solid var(--line); border-radius:10px; padding:10px 12px; margin-bottom:8px; }
  summary { cursor:pointer; font-weight:600; }
  details ul { margin:6px 0 6px 18px; }
  code { font-family:Consolas, monospace; font-size:13px; }
  .ok { background:var(--gran-bg); border-left:4px solid var(--gran); padding:12px; border-radius:8px; }
  .err { background:var(--tegel-bg); border-left:4px solid var(--red); padding:12px; border-radius:8px; }
  .scopebox label { display:block; font-weight:400; margin:5px 0; }
  .pill { font-size:12px; color:var(--muted); border:1px solid var(--line); padding:2px 8px; border-radius:999px; }
</style>
</head>
<body>
<header><h1>Ansök om API-nyckel</h1>
  <div class="meta">Osäker på vad du behöver? Läs
    <a href="/api/portal">utvecklarportalen</a> först — kom igång på fem minuter,
    kodexempel och gränser.</div>
</header>
<main>
  <p class="meta">
    Med en API-nyckel kan ditt eget program använda FormA(I): organisationens AI-modeller,
    klassningen och registren. En admin läser ansökan och beslutar — nycklar skapas
    aldrig automatiskt. Läs vad varje behörighet ger innan du väljer; du får bara det du
    kan motivera.
  </p>

  <!--DOKUMENTATION-->

  <h2>Ansökan</h2>
  <div id="form">
    <div class="field"><label>Namn på appen eller systemet</label>
      <input id="consumer" placeholder="t.ex. Intranätets synpunktsanalys"></div>

    <div class="field"><label>Syfte
      <span class="hint">Vad ska appen göra, och för vem? Minst ett par meningar.</span></label>
      <textarea id="syfte"></textarea></div>

    <div class="field"><label>Vilken sorts data kommer appen skicka in?
      <span class="hint">Avgör vilka modeller nyckeln får använda. Admin kan ändra ditt val.</span></label>
      <select id="klass"></select>
      <div class="meta" id="klassinfo" style="margin-top:6px"></div></div>

    <div class="field"><label>Behörigheter du behöver</label>
      <div class="scopebox" id="scopes"></div></div>

    <div class="field"><label>Förväntad volym
      <span class="hint">t.ex. "ca 200 anrop/dag, toppar på morgonen"</span></label>
      <input id="volym"></div>

    <div class="field"><label>Förvaltare (namngiven ansvarig)
      <span class="hint">Lämna tomt om det är du själv. Slutar personen spärras nyckeln.</span></label>
      <input id="owner" placeholder="fornamn.efternamn@[[MEJLDOMAN]]"></div>

    <div class="field"><label>Projekt-id i FormA(I) <span class="hint">om appen finns här</span></label>
      <input id="pid"></div>

    <div class="field"><label>Övrigt <span class="hint">valfritt</span></label>
      <textarea id="beskrivning"></textarea></div>

    <button onclick="skicka()">Skicka ansökan</button>
    <div id="svar" style="margin-top:14px"></div>
  </div>

  <h2>Mina ansökningar och nycklar</h2>
  <div id="mina" class="meta">Laddar…</div>
</main>
<script>
  var DOK = null;
  function esc(s){ return (s==null?'':String(s)).replace(/[&<>"]/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function list(items){ return (items&&items.length)
    ? '<ul>' + items.map(function(t){ return '<li>' + esc(t) + '</li>'; }).join('') + '</ul>' : ''; }

  async function init(){
    DOK = await (await fetch('/api/dokumentation')).json();

    /* Beskrivningarna av behorigheterna ar SERVER-RENDERADE ovanfor (doc_html) —
       formularets kontroller nedan behover daremot listan. */
    document.getElementById('klass').innerHTML = DOK.klasser.map(function(k){
      return '<option value="' + esc(k.klass) + '">' + esc(k.klass) + ' — ' + esc(k.vad_det_ar) + '</option>';
    }).join('');
    document.getElementById('klass').onchange = visaKlass;
    visaKlass();

    document.getElementById('scopes').innerHTML = DOK.scopes.map(function(s){
      var kan = s.status === 'aktiv';
      return '<label><input type="checkbox" class="sc" value="' + esc(s.key) + '"' +
        (kan ? '' : ' disabled') + '> <code>' + esc(s.key) + '</code> — ' + esc(s.titel) +
        (kan ? '' : ' <span class="pill">ej tillgänglig ännu</span>') + '</label>';
    }).join('');

    minaPoster();
  }

  function visaKlass(){
    var v = document.getElementById('klass').value;
    var k = DOK.klasser.filter(function(x){ return x.klass === v; })[0] || {};
    document.getElementById('klassinfo').innerHTML =
      esc(k.konsekvens || '') + ' Modeller: <code>' + esc((k.tillatna_modeller||[]).join(', ')) + '</code>';
  }

  async function skicka(){
    var body = {
      consumer: document.getElementById('consumer').value,
      syfte: document.getElementById('syfte').value,
      klass_uppgiven: document.getElementById('klass').value,
      scopes_onskade: [].slice.call(document.querySelectorAll('.sc:checked')).map(function(i){ return i.value; }),
      volym: document.getElementById('volym').value,
      owner_email: document.getElementById('owner').value,
      project_id: document.getElementById('pid').value,
      app_beskrivning: document.getElementById('beskrivning').value
    };
    if(!body.scopes_onskade.length){ alert('Välj minst en behörighet.'); return; }
    var r = await fetch('/api/ansok', { method:'POST',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
    var d = await r.json();
    document.getElementById('svar').innerHTML = r.ok
      ? '<div class="ok">Tack! Ansökan är inskickad och ligger hos admin. ' +
        'Du får nyckeln av admin när den godkänts — den skickas aldrig automatiskt.</div>'
      : '<div class="err">' + esc(d.detail || 'Något gick fel.') + '</div>';
    if(r.ok) minaPoster();
  }

  async function minaPoster(){
    var d = await (await fetch('/api/mina')).json();
    var a = (d.ansokningar||[]).map(function(x){
      return '<li>' + esc(x.created_at) + ' — <b>' + esc(x.consumer) + '</b>: ' + esc(x.status) +
        (x.comment ? ' — ”' + esc(x.comment) + '”' : '') + '</li>'; }).join('');
    var n = (d.nycklar||[]).map(function(k){
      return '<li><b>' + esc(k.consumer) + '</b> <code>' + esc(k.prefix) + '…</code> — ' +
        esc(k.status) + ', går ut ' + esc(k.expires_at) + '</li>'; }).join('');
    document.getElementById('mina').innerHTML =
      (a ? '<b>Ansökningar</b><ul>' + a + '</ul>' : '<p>Du har inga ansökningar.</p>') +
      (n ? '<b>Nycklar du förvaltar</b><ul>' + n + '</ul>' : '');
  }

  init();
</script>
</body>
</html>""")
