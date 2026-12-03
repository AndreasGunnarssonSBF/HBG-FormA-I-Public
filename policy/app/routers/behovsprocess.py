"""/behov — behovsprocessen (se behovsprocess.py för processen och varför).

Grinden: funktionsflaggan `behovsprocess` är AV som standard. Medan den är av når bara
admins sidan och API:t, så att flödet går att prova utan att det är släppt. Alla andra
får samma 404 som för en avstängd funktion — för dem finns den inte än.
"""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .. import adresser
from .. import admins, behovsprocess as bp, funktioner
from .._common import _user_email
from ..welcome import with_nav

router = APIRouter()


def _epost(cf: str | None, x: str | None) -> str:
    return (_user_email(cf, x) or "").strip().lower()


def _grind(epost: str) -> None:
    if not funktioner.ar_pa(bp.FID) and not admins.is_admin(epost):
        raise HTTPException(status_code=404, detail="Behov och förankring är avstängd.")
    if not epost:
        raise HTTPException(status_code=403, detail="Du måste vara inloggad.")


def _kor(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except bp.ProcessFel as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


def _ut(a: dict, epost: str) -> dict:
    """Ärendet + vilka roller läsaren har i det (styr vilka knappar sidan visar)."""
    return {**a, "status_namn": bp.STATUS_NAMN.get(a.get("status"), a.get("status")),
            "mina_roller": sorted(bp.roller(a, epost))}


@router.get("/behov", response_class=HTMLResponse)
async def behov_sida(cf_access_authenticated_user_email: str | None = Header(default=None),
                     x_auth_request_email: str | None = Header(default=None)) -> HTMLResponse:
    epost = _epost(cf_access_authenticated_user_email, x_auth_request_email)
    if not funktioner.ar_pa(bp.FID) and not admins.is_admin(epost):
        return HTMLResponse(funktioner.avstangd_html(bp.FID), status_code=404)
    html = BEHOV_HTML.replace("__AVSTANGD__", "" if funktioner.ar_pa(bp.FID) else "1")
    return HTMLResponse(with_nav(html, "/behov", epost))


@router.get("/behov/api/arenden")
async def lista(cf_access_authenticated_user_email: str | None = Header(default=None),
                x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _epost(cf_access_authenticated_user_email, x_auth_request_email)
    _grind(epost)
    return {"arenden": [_ut(a, epost) for a in bp.mina(epost)],
            "pa": funktioner.ar_pa(bp.FID),
            "typer": bp.TYPER, "dataklasser": bp.DATAKLASSER, "validering": bp.VALIDERING}


@router.get("/behov/api/arenden/{arende_id}")
async def ett(arende_id: str, cf_access_authenticated_user_email: str | None = Header(default=None),
              x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _epost(cf_access_authenticated_user_email, x_auth_request_email)
    _grind(epost)
    return _ut(_kor(bp.hamta, arende_id, epost), epost)


class SkapaReq(BaseModel):
    verksamhet: str = ""
    titel: str = ""
    behov: str = ""
    typ: str = ""
    malgrupp: str = ""
    dataklass: str = ""
    tid_uppskattning: str = ""
    chef: str = ""
    systemagare: str = ""
    systemforvaltare: str = ""


@router.post("/behov/api/arenden")
async def skapa(body: SkapaReq, cf_access_authenticated_user_email: str | None = Header(default=None),
                x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _epost(cf_access_authenticated_user_email, x_auth_request_email)
    _grind(epost)
    return _ut(_kor(bp.skapa, epost, body.model_dump()), epost)


class ForankraReq(BaseModel):
    ja: bool
    kommentar: str = ""
    tid_avsatt: str = ""


@router.post("/behov/api/arenden/{arende_id}/forankra")
async def forankra(arende_id: str, body: ForankraReq,
                   cf_access_authenticated_user_email: str | None = Header(default=None),
                   x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _epost(cf_access_authenticated_user_email, x_auth_request_email)
    _grind(epost)
    return _ut(_kor(bp.forankra, arende_id, epost, body.ja, body.kommentar, body.tid_avsatt), epost)


class AppReq(BaseModel):
    app_id: str = ""


@router.post("/behov/api/arenden/{arende_id}/app")
async def koppla_app(arende_id: str, body: AppReq,
                     cf_access_authenticated_user_email: str | None = Header(default=None),
                     x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _epost(cf_access_authenticated_user_email, x_auth_request_email)
    _grind(epost)
    return _ut(_kor(bp.koppla_app, arende_id, epost, body.app_id), epost)


class ValideraReq(BaseModel):
    checklista: dict[str, bool] = {}
    kommentar: str = ""


@router.post("/behov/api/arenden/{arende_id}/validera")
async def validera(arende_id: str, body: ValideraReq,
                   cf_access_authenticated_user_email: str | None = Header(default=None),
                   x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _epost(cf_access_authenticated_user_email, x_auth_request_email)
    _grind(epost)
    return _ut(_kor(bp.validera, arende_id, epost, body.checklista, body.kommentar), epost)


class AterrapportReq(BaseModel):
    resultat: str = ""


@router.post("/behov/api/arenden/{arende_id}/aterrapport")
async def aterrapport(arende_id: str, body: AterrapportReq,
                      cf_access_authenticated_user_email: str | None = Header(default=None),
                      x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _epost(cf_access_authenticated_user_email, x_auth_request_email)
    _grind(epost)
    return _ut(_kor(bp.aterrapportera, arende_id, epost, body.resultat), epost)


BEHOV_HTML = adresser.fyll(r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Behov och förankring — FormA(I)</title>
<style>
  * { box-sizing: border-box; }
  body { margin:0; font-family:'Segoe UI', Roboto, Arial, sans-serif; color:var(--ink); background:var(--paper); }
  main { padding:24px 28px 60px; max-width:900px; margin:0 auto; }
  h1 { font-size:24px; margin:0 0 6px; }
  h2 { font-size:18px; margin:28px 0 10px; }
  .ingress { color:var(--ink-2); margin:0 0 18px; line-height:1.5; }
  .steg { display:flex; gap:6px; flex-wrap:wrap; margin:0 0 22px; padding:0; list-style:none; }
  .steg li { background:var(--bris); border-radius:999px; padding:6px 12px; font-size:13px; }
  .varning { background:var(--sommar-bg); border:1px solid var(--sommar-line);
    border-radius:10px; padding:12px 16px; margin:0 0 20px; font-size:14px; line-height:1.5; }
  form, .kort { border:1px solid var(--line); border-radius:14px; padding:18px 20px; margin-bottom:16px; }
  label { display:block; font-weight:600; font-size:14px; margin:12px 0 4px; }
  .hj { font-weight:400; color:var(--ink-2); font-size:13px; }
  input, select, textarea { width:100%; font:inherit; padding:9px 11px; border:1px solid var(--line);
    border-radius:8px; background:var(--surface); color:var(--ink); }
  textarea { min-height:90px; resize:vertical; }
  .rad { display:grid; grid-template-columns:1fr 1fr; gap:0 16px; }
  @media (max-width:640px){ .rad { grid-template-columns:1fr; } main { padding:18px 16px 50px; } }
  button { font:inherit; border:none; border-radius:8px; padding:9px 16px; cursor:pointer;
    background:var(--accent); color:#fff; font-weight:600; margin-top:14px; }
  button.nej { background:var(--tegel); }
  .msg { padding:10px 14px; border-radius:8px; font-size:14px; margin:10px 0; display:none; }
  .msg.err { display:block; background:var(--tegel-bg); color:var(--tegel); border:1px solid var(--tegel-line); }
  .msg.ok { display:block; background:var(--gran-bg); color:var(--gran); border:1px solid var(--gran-line); }
  .status { font-size:12px; font-weight:700; padding:3px 10px; border-radius:999px; background:var(--bris); }
  .meta { color:var(--ink-2); font-size:13px; margin:4px 0 10px; }
  dl { display:grid; grid-template-columns:170px 1fr; gap:4px 12px; font-size:14px; margin:8px 0; }
  dt { color:var(--ink-2); } dd { margin:0; white-space:pre-wrap; }
  @media (max-width:640px){ dl { grid-template-columns:1fr; } }
  details { margin-top:10px; font-size:13px; } summary { cursor:pointer; color:var(--ink-2); }
  .hist { list-style:none; padding:0; margin:6px 0 0; } .hist li { padding:3px 0; color:var(--ink-2); }
  .check label { font-weight:400; display:flex; gap:8px; align-items:flex-start; }
  .check input { width:auto; margin-top:4px; }
  .tom { color:var(--ink-2); }
</style>
</head>
<body>
<main>
  <h1>Behov och förankring</h1>
  <p class="ingress">Innan du börjar prompta fram en lösning: beskriv behovet, förankra det hos
  ansvarig chef och bestäm vem som äger lösningen. När den är byggd testas och valideras den, och
  resultatet återrapporteras till chefen.</p>
  <ol class="steg"><li>1. Behovsformulär</li><li>2. Chefen förankrar</li><li>3. Bygg</li>
  <li>4. Testa och validera</li><li>5. Återrapportera</li></ol>
  <div id="avstangd" class="varning" hidden><b>Förhandsvisning för administratörer.</b> Funktionen är
  avstängd: bara admins ser sidan, och <b>inga mejl skickas</b> — de loggas i ärendets historik som
  ”ej skickat”. Slå på den under <a href="/admin/funktioner">Funktioner</a>.</div>

  <h2>Mina ärenden</h2>
  <div id="lista"><p class="tom">Hämtar …</p></div>

  <h2>Nytt behov</h2>
  <form id="ny" onsubmit="return skapa(event)">
    <div class="rad">
      <div><label for="verksamhet">Verksamhet</label><input id="verksamhet" required placeholder="t.ex. Stadsbyggnad, Bygglov"></div>
      <div><label for="titel">Rubrik</label><input id="titel" required placeholder="Kort namn på behovet"></div>
    </div>
    <label for="behov">Varför behövs verktyget? <span class="hj">Vilket problem löser det, och vad händer om det inte byggs?</span></label>
    <textarea id="behov" required></textarea>
    <div class="rad">
      <div><label for="typ">Typ av verktyg</label><select id="typ"></select></div>
      <div><label for="dataklass">Förväntad dataklass <span class="hj">vilka uppgifter hanteras?</span></label><select id="dataklass"></select></div>
    </div>
    <label for="malgrupp">Vem ska använda det?</label><input id="malgrupp" required>
    <label for="tid_uppskattning">Uppskattad arbetstid <span class="hj">(valfritt)</span></label><input id="tid_uppskattning" placeholder="t.ex. 2 dagar">
    <div class="rad">
      <div><label for="chef">Ansvarig chef <span class="hj">förankrar behovet</span></label><input id="chef" type="email" required placeholder="fornamn.efternamn@[[MEJLDOMAN]]"></div>
      <div><label for="systemagare">Systemägare <span class="hj">äger lösningen</span></label><input id="systemagare" type="email" required placeholder="fornamn.efternamn@[[MEJLDOMAN]]"></div>
    </div>
    <label for="systemforvaltare">Systemförvaltare <span class="hj">(valfritt)</span></label><input id="systemforvaltare" type="email" placeholder="fornamn.efternamn@[[MEJLDOMAN]]">
    <div id="nymsg" class="msg"></div>
    <button type="submit">Skicka till chefen för förankring</button>
  </form>
</main>
<script>
  var AVSTANGD = "__AVSTANGD__" === "1";
  var TYPNAMN = {visualisering:'Visualisering', analys:'Analys', verksamhetsstod:'Verksamhetsstöd', annat:'Annat'};
  var VALIDERING = {};
  if (AVSTANGD) document.getElementById('avstangd').hidden = false;
  function esc(s){ return (s==null?'':String(s)).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];}); }
  function v(id){ return document.getElementById(id).value; }
  async function api(url, body){
    var r = await fetch(url, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {});
    var d = {}; try { d = await r.json(); } catch(e) {}
    if (!r.ok) throw new Error(d.detail || ('Fel ' + r.status));
    return d;
  }
  async function ladda(){
    try {
      var d = await api('/behov/api/arenden');
      VALIDERING = d.validering || {};
      if (!document.getElementById('typ').options.length) {
        document.getElementById('typ').innerHTML = d.typer.map(function(t){return '<option value="'+t+'">'+(TYPNAMN[t]||t)+'</option>';}).join('');
        document.getElementById('dataklass').innerHTML = d.dataklasser.map(function(t){return '<option>'+esc(t)+'</option>';}).join('');
      }
      visa(d.arenden || []);
    } catch(e) { document.getElementById('lista').innerHTML = '<div class="msg err">'+esc(e.message)+'</div>'; }
  }
  function visa(arenden){
    var el = document.getElementById('lista');
    if (!arenden.length) { el.innerHTML = '<p class="tom">Inga ärenden där du har en roll ännu.</p>'; return; }
    el.innerHTML = arenden.map(kort).join('');
    if (location.hash) { var k = document.getElementById(location.hash.slice(1)); if (k) k.scrollIntoView(); }
  }
  function kort(a){
    var r = a.mina_roller || [];
    var cb = a.chef_beslut, val = a.validering, ater = a.aterrapport;
    var h = '<div class="kort" id="'+esc(a.id)+'"><div><span class="status">'+esc(a.status_namn)+'</span></div>'
      + '<h3 style="margin:8px 0 2px">'+esc(a.titel)+'</h3>'
      + '<div class="meta">'+esc(a.verksamhet)+' · '+esc(TYPNAMN[a.typ]||a.typ)+' · din roll: '+esc(r.join(', ')||'—')+'</div>'
      + '<dl><dt>Varför</dt><dd>'+esc(a.behov)+'</dd><dt>Användare</dt><dd>'+esc(a.malgrupp)+'</dd>'
      + '<dt>Förväntad dataklass</dt><dd>'+esc(a.dataklass)+'</dd>'
      + '<dt>Beställare</dt><dd>'+esc(a.bestallare)+'</dd><dt>Ansvarig chef</dt><dd>'+esc(a.chef)+'</dd>'
      + '<dt>Systemägare</dt><dd>'+esc(a.systemagare)+'</dd>'
      + (a.systemforvaltare ? '<dt>Systemförvaltare</dt><dd>'+esc(a.systemforvaltare)+'</dd>' : '')
      + (cb ? '<dt>Chefens beslut</dt><dd>'+(cb.ja?'Förankrat. Avsatt tid: '+esc(cb.tid_avsatt):'Avslaget')+(cb.kommentar?'\n'+esc(cb.kommentar):'')+'</dd>' : '')
      + (a.app_id ? '<dt>App</dt><dd>'+esc(a.app_id)+'</dd>' : '')
      + (val ? '<dt>Validering</dt><dd>Godkänd av '+esc(val.av)+(val.kommentar?'\n'+esc(val.kommentar):'')+'</dd>' : '')
      + (ater ? '<dt>Återrapport</dt><dd>'+esc(ater.resultat)+'</dd>' : '')
      + '</dl>' + atgard(a, r)
      + '<div id="m-'+esc(a.id)+'" class="msg"></div>'
      + '<details><summary>Historik</summary><ul class="hist">'
      + (a.historik||[]).map(function(x){return '<li>'+esc((x.tid||'').slice(0,16).replace('T',' '))+' · '+esc(x.av)+' · '+esc(x.handelse)+(x.kommentar?' — '+esc(x.kommentar):'')+'</li>';}).join('')
      + '</ul></details></div>';
    return h;
  }
  function har(r, roller){ return roller.some(function(x){ return r.indexOf(x) >= 0; }); }
  function atgard(a, r){
    var id = esc(a.id);
    if (a.status === 'vantar_chef' && r.indexOf('chef') >= 0) {
      return '<label for="tid-'+id+'">Hur mycket tid avsätts för arbetet?</label><input id="tid-'+id+'" placeholder="t.ex. 4 timmar i veckan under oktober">'
        + '<label for="kom-'+id+'">Kommentar <span class="hj">(krävs vid avslag)</span></label><textarea id="kom-'+id+'"></textarea>'
        + '<button onclick="forankra(\''+id+'\', true)">Förankra behovet</button> <button class="nej" onclick="forankra(\''+id+'\', false)">Avslå</button>';
    }
    if (a.status === 'vantar_chef') return '<p class="meta">Väntar på att '+esc(a.chef)+' förankrar behovet.</p>';
    if ((a.status === 'forankrat' || a.status === 'byggs') && har(r, ['bestallare','systemagare','systemforvaltare','admin'])) {
      var ut = '<label for="app-'+id+'">Koppla appen <span class="hj">app-id, t.ex. app-1234abcd</span></label><input id="app-'+id+'" value="'+esc(a.app_id||'')+'">'
        + '<button onclick="kopplaApp(\''+id+'\')">Spara app</button>';
      if (a.status === 'byggs' && har(r, ['bestallare','systemagare','systemforvaltare'])) {
        ut += '<h4 style="margin:18px 0 4px">Test och validering</h4><div class="check">'
          + Object.keys(VALIDERING).map(function(k){ return '<label><input type="checkbox" id="v-'+id+'-'+k+'"> '+esc(VALIDERING[k])+'</label>'; }).join('')
          + '</div><label for="vk-'+id+'">Kommentar <span class="hj">(valfritt)</span></label><textarea id="vk-'+id+'"></textarea>'
          + '<button onclick="validera(\''+id+'\')">Markera som testad och validerad</button>';
      }
      return ut;
    }
    if (a.status === 'validerat' && har(r, ['bestallare','systemagare','systemforvaltare'])) {
      return '<label for="res-'+id+'">Resultat och leverans <span class="hj">skickas till '+esc(a.chef)+'</span></label><textarea id="res-'+id+'"></textarea>'
        + '<button onclick="aterrapportera(\''+id+'\')">Återrapportera till chefen</button>';
    }
    return '';
  }
  function msg(id, text, ok){ var m = document.getElementById('m-'+id) || document.getElementById('nymsg'); m.textContent = text; m.className = 'msg ' + (ok?'ok':'err'); }
  async function steg(id, url, body, okText){
    try { await api('/behov/api/arenden/'+id+url, body); await ladda(); msg(id, okText, true); }
    catch(e) { msg(id, e.message, false); }
  }
  function forankra(id, ja){ steg(id, '/forankra', {ja:ja, tid_avsatt:v('tid-'+id), kommentar:v('kom-'+id)}, ja?'Förankrat.':'Avslaget.'); }
  function kopplaApp(id){ steg(id, '/app', {app_id:v('app-'+id)}, 'Appen är kopplad.'); }
  function validera(id){
    var c = {}; Object.keys(VALIDERING).forEach(function(k){ c[k] = document.getElementById('v-'+id+'-'+k).checked; });
    steg(id, '/validera', {checklista:c, kommentar:v('vk-'+id)}, 'Validerat.');
  }
  function aterrapportera(id){ steg(id, '/aterrapport', {resultat:v('res-'+id)}, 'Återrapporterat till chefen.'); }
  async function skapa(e){
    e.preventDefault();
    var f = {}; ['verksamhet','titel','behov','typ','malgrupp','dataklass','tid_uppskattning','chef','systemagare','systemforvaltare'].forEach(function(k){ f[k] = v(k); });
    try {
      var a = await api('/behov/api/arenden', f);
      document.getElementById('ny').reset();
      var m = document.getElementById('nymsg'); m.textContent = AVSTANGD ? 'Registrerat. (Inget mejl skickades — funktionen är avstängd.)' : 'Registrerat och skickat till ' + a.chef + '.'; m.className = 'msg ok';
      location.hash = a.id; ladda();
    } catch(err) { var m2 = document.getElementById('nymsg'); m2.textContent = err.message; m2.className = 'msg err'; }
    return false;
  }
  ladda();
</script>
</body>
</html>""")
