"""Integritetsvakten — admin-sida (/integritet) + godkännande av ny baslinje."""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from .. import integrity
from ..admins import is_admin
from .._common import _FORBIDDEN_HTML, _current_user

router = APIRouter()

INTEGRITET_HTML = """<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) &mdash; Integritetsvakt</title><style>
  body{margin:0;font-family:'Segoe UI',Roboto,Arial,sans-serif;color:var(--ink);background:var(--bris)}
  header{background:var(--accent);color:#fff;padding:20px 22px}
  header h1{margin:0;font-size:21px}
  header .sub{opacity:.85;font-size:14px;margin-top:4px}
  main{max-width:1000px;margin:0 auto;padding:22px}
  .card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:18px;margin-bottom:16px}
  .ok{color:var(--gran);font-weight:600}
  .warn{color:var(--tegel);font-weight:600}
  table{width:100%;border-collapse:collapse;font-size:14px}
  th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
  th{background:var(--bris);font-size:13px;text-transform:uppercase;letter-spacing:.4px;color:var(--ink-2)}
  code{background:var(--bris);padding:1px 5px;border-radius:4px;font-size:13px;word-break:break-all}
  button{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:10px 16px;font-size:15px;cursor:pointer}
  input[type=text]{padding:9px 11px;border:1px solid var(--line);border-radius:8px;font:inherit;min-width:280px}
  .muted{color:var(--ink-2);font-size:14px}
</style></head>
<body>
<header>
  <h1>Integritetsvakt</h1>
  <div class="sub">K&ouml;rs 06:00 och 18:00 och j&auml;mf&ouml;r plattformens kod och konfiguration mot en godk&auml;nd baslinje.</div>
</header>
<main>
  <div class="card" id="lage">Laddar&hellip;</div>
  <div class="card" id="avvikelser"></div>
  <div class="card"><h3 style="margin-top:0">Historik</h3><div id="historik"></div></div>
</main>
<script>
function esc(s){ return (s||'').toString().replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }

async function load(){
  const r = await fetch('/integritet/data');
  if(!r.ok){ document.getElementById('lage').innerHTML = '<span class="warn">Kunde inte l&auml;sa status ('+r.status+').</span>'; return; }
  const d = await r.json();
  const s = d.senaste;
  const bas = d.baslinje;
  document.getElementById('lage').innerHTML =
    (s ? (d.oppna_avvikelser.length
            ? '<h3 style="margin-top:0" class="warn">' + d.oppna_avvikelser.length + ' avvikelse(r) mot baslinjen</h3>'
            : '<h3 style="margin-top:0" class="ok">Ingen avvikelse</h3>')
       : '<h3 style="margin-top:0">Vakten har inte k&ouml;rt &auml;n</h3>') +
    '<div class="muted">' +
      (s ? 'Senaste k&ouml;rning: <b>' + esc(s.tid) + '</b> (' + esc(s.status) + ', ' + s.antal_poster + ' poster)<br>' : '') +
      (bas ? 'Baslinje satt: <b>' + esc(bas.satt) + '</b> av ' + esc(bas.satt_av) +
             (bas.kommentar ? ' &mdash; ' + esc(bas.kommentar) : '') + ' &middot; ' + d.antal_poster + ' poster'
           : 'Ingen baslinje &auml;n') +
      '<br>E-postlarm: ' + (d.epost_konfigurerad ? 'p&aring;slaget' :
        '<span class="warn">ej konfigurerat</span> (SMTP saknas i .env &mdash; sidan g&auml;ller tills det finns)') +
    '</div>';

  const box = document.getElementById('avvikelser');
  if(!d.oppna_avvikelser.length){ box.innerHTML = '<span class="muted">Inget att godk&auml;nna.</span>'; }
  else {
    box.innerHTML = '<h3 style="margin-top:0">Vad har &auml;ndrats?</h3>' +
      '<table><thead><tr><th>Post</th><th>Typ</th><th>Fr&aring;n</th><th>Till</th></tr></thead><tbody>' +
      d.oppna_avvikelser.map(a => '<tr><td><code>' + esc(a.post) + '</code></td><td>' + esc(a.typ) +
        '</td><td><code>' + esc(a.fran) + '</code></td><td><code>' + esc(a.till) + '</code></td></tr>').join('') +
      '</tbody></table>' +
      '<p class="muted">K&auml;nner du igen &auml;ndringen (t.ex. en drifts&auml;ttning du just gjort)? Godk&auml;nn den som ny baslinje. ' +
      'Annars b&ouml;r den utredas &mdash; ingen ska kunna &auml;ndra plattformen utan att det syns h&auml;r.</p>' +
      '<p><input type="text" id="kommentar" placeholder="Kommentar, t.ex. driftsattning #82"> ' +
      '<button onclick="godkann()">Godk&auml;nn som ny baslinje</button> <span id="gstatus" class="muted"></span></p>';
  }

  document.getElementById('historik').innerHTML = d.historik.length
    ? '<table><thead><tr><th>Tid</th><th>Status</th><th>Avvikelser</th><th>Godk&auml;nd</th></tr></thead><tbody>' +
      d.historik.map(h => '<tr><td>' + esc(h.tid) + '</td><td>' +
        (h.status==='avvikelse' ? '<span class="warn">avvikelse</span>' : esc(h.status)) + '</td><td>' +
        (h.avvikelser||[]).length + '</td><td>' + (h.godkand ? esc(h.godkand_av||'ja') : '') + '</td></tr>').join('') +
      '</tbody></table>'
    : '<span class="muted">Inga k&ouml;rningar &auml;n.</span>';
}

async function godkann(){
  const kommentar = document.getElementById('kommentar').value;
  document.getElementById('gstatus').textContent = 'Sparar…';
  const r = await fetch('/integritet/baslinje', {method:'POST',
    headers:{'Content-Type':'application/json'}, body: JSON.stringify({kommentar: kommentar})});
  const d = await r.json().catch(()=>({}));
  document.getElementById('gstatus').textContent = r.ok ? 'Godkänd.' : ('Fel: ' + (d.detail||r.status));
  if(r.ok){ load(); }
}
load();
</script>
</body></html>"""


@router.get("/integritet", response_class=HTMLResponse)
async def integritet_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Admin-vy: har något ändrats i plattformen sedan den godkända baslinjen?"""
    if not is_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(INTEGRITET_HTML, "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.get("/integritet/data")
async def integritet_data(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Endast administratörer.")
    return integrity.status()


class BaslinjeReq(BaseModel):
    kommentar: str = ""


@router.post("/integritet/baslinje")
async def integritet_godkann(
    body: BaslinjeReq,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Godkänn senaste tillståndet som ny baslinje (efter en känd driftsättning).

    Detta är MED FLIT en manuell åtgärd med namn i loggen: skulle vakten godkänna
    automatiskt vore larmet meningslöst — en angripares ändring blev då normalläget."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Endast administratörer.")
    try:
        bas = integrity.godkann_baslinje(user, body.kommentar)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return {"ok": True, "baslinje": {k: bas.get(k) for k in ("satt", "satt_av", "kommentar")}}
