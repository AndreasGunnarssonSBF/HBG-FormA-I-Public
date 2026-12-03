"""FormA(I) — Lyssna: skicka in organisationens egen mötesbot i ett Teams-möte.

Sidan är människo-ytan; själva boten är en egen container (`lyssna`) som bara
finns på formai-net. Policy proxar hit så att inträdet går genom Entra-SSO och
funktionsflaggan — boten har medvetet ingen egen inloggning, för den ska inte
gå att nå utifrån.

**Varför den här vägen finns.** Teams egna transkript via Graph
(`OnlineMeetingTranscript.Read.All`) kräver admin-consent och en application
access policy; beställningen ligger hos IT sedan 2026-09-07. Gäst-joinen kräver
ingen behörighet alls — det är samma väg de externa konsulternas mötesbottar
redan tar in i organisationens möten. Skillnaden är vart ljudet tar vägen: deras går till
en extern leverantörs moln, vår stannar på organisationens server.

**Tre saker som gör vägen försvarbar och som inte får tas bort:** boten heter vad
den är i deltagarlistan, den skriver i möteschatten vad den gör, och den kommer
bara in om någon aktivt släpper in den ur lobbyn.
"""
from __future__ import annotations

import os

import httpx

from .welcome import _BILD_STYLE, _STYLE

LYSSNA_URL = os.environ.get("LYSSNA_URL", "http://lyssna:8100").rstrip("/")
_TIMEOUT = 30.0


class LyssnaNere(RuntimeError):
    """Botcontainern svarar inte. Eget undantag så att sidan kan säga det rakt ut
    i stället för att visa ett anonymt 500."""


async def _anrop(metod: str, vag: str, json_kropp: dict | None = None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as klient:
            r = await klient.request(metod, f"{LYSSNA_URL}{vag}", json=json_kropp)
    except httpx.HTTPError as e:
        raise LyssnaNere(f"Mötesboten svarar inte: {e}") from e
    if r.status_code >= 400:
        try:
            detalj = r.json().get("detail")
        except ValueError:
            detalj = None
        raise LyssnaNere(detalj or f"Mötesboten svarade {r.status_code}.")
    return r.json()


async def starta(lank: str, sprak: str, bestallare: str, mottagare: str = "") -> dict:
    """`mottagare` ar SSO-adressen och kommer fran policy, aldrig fran webbsidan
    — annars kunde vem som helst lata boten mejla motesinnehall vart som helst."""
    return await _anrop("POST", "/moten",
                        {"lank": lank, "sprak": sprak, "bestallare": bestallare,
                         "mottagare": mottagare})


async def status(sid: str) -> dict:
    return await _anrop("GET", f"/moten/{sid}")


async def stoppa(sid: str) -> dict:
    return await _anrop("POST", f"/moten/{sid}/stopp")


async def lista() -> dict:
    return await _anrop("GET", "/moten")


MOTEN_HTML = """<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) &mdash; Lyssna</title><style>""" + _STYLE + _BILD_STYLE + """
  .out{width:100%;min-height:220px;padding:14px;border:1px solid var(--line);border-radius:10px;font:inherit;margin-top:14px;white-space:pre-wrap}
  .note{border:1px solid var(--line);border-left:4px solid #c00;border-radius:8px;padding:12px 14px;margin:16px 0;background:var(--bg)}
  .warn{border:1px solid var(--line);border-left:4px solid #c60;border-radius:8px;padding:10px 12px;margin:14px 0;background:var(--bg);font-size:14px}
  .steg{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}
  .steg div{flex:1 1 160px;border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:14px;background:var(--bg)}
  .steg b{display:block;font-size:13px;color:var(--muted);font-weight:600}
  .lage{font-variant-numeric:tabular-nums;font-size:15px;font-weight:600}
</style></head>
<body><div class="wrap">
  <div class="brand">( Form&#923;<span class="b">(I)</span> )</div>
  <h1>Lyssna &mdash; organisationens egen m&ouml;tesbot</h1>
  <p class="lead">Klistra in l&auml;nken till ett Teams-m&ouml;te s&aring; ansluter <b>Lyssna</b> som g&auml;st och
  skriver ned m&ouml;tet l&ouml;pande. Ljudet transkriberas av organisationens egen KB-Whisper p&aring; servern och
  <b>raderas s&aring; fort det blivit text</b> &mdash; inget skickas till n&aring;gon extern AI-leverant&ouml;r.</p>

  <div class="note"><b>Innan du skickar in den:</b> ber&auml;tta f&ouml;r deltagarna att m&ouml;tet
  transkriberas. Lyssna syns i deltagarlistan med sitt namn och skriver sj&auml;lv ett meddelande i
  m&ouml;teschatten n&auml;r den kommer in &mdash; men det ers&auml;tter inte att du s&auml;ger det.
  Under piloten g&auml;ller regeln om testdata: transkribera inte m&ouml;ten med k&auml;nsliga
  personuppgifter.<br><br>
  <b>N&auml;r m&ouml;tet &auml;r slut mejlas transkriptet till din inloggade adress.</b>
  Ljudet och transkriberingen sker p&aring; organisationens egen server, men sj&auml;lva mejlet g&aring;r
  under piloten via ett <b>externt e-postrel&auml;</b> &mdash; texten passerar allts&aring; en
  extern leverant&ouml;r p&aring; v&auml;gen till din inkorg. Det &auml;r ytterligare ett sk&auml;l
  att h&aring;lla k&auml;nsliga personuppgifter utanf&ouml;r under piloten.</div>

  <div class="steg">
    <div><b>1</b> Du klistrar in m&ouml;tesl&auml;nken h&auml;r</div>
    <div><b>2</b> Lyssna st&auml;ller sig i lobbyn</div>
    <div><b>3</b> <b style="color:#c60">N&aring;gon i m&ouml;tet sl&auml;pper in den</b> &mdash; annars kommer den inte in</div>
    <div><b>4</b> Texten v&auml;xer h&auml;r under m&ouml;tet</div>
  </div>

  <div class="field">
    <label for="lank">M&ouml;tesl&auml;nk (Teams)</label>
    <input type="text" id="lank" placeholder="https://teams.microsoft.com/meet/... eller .../l/meetup-join/..." style="width:100%;padding:12px;border:1px solid var(--line);border-radius:10px;font:inherit;background:var(--bg)">
  </div>
  <div class="field">
    <label for="sprak">Spr&aring;k</label>
    <select id="sprak">
      <option value="sv">Svenska</option>
      <option value="en">Engelska</option>
      <option value="">Auto-detektera</option>
    </select>
  </div>
  <div class="actions">
    <button id="skicka" onclick="skickaIn()">Skicka in Lyssna i m&ouml;tet</button>
    <button id="stopp" onclick="stoppa()" disabled>H&auml;mta hem den</button>
    <span class="lage" id="lage"></span>
    <span id="status" style="color:var(--muted);font-size:14px"></span>
  </div>
  <div class="warn" id="warn" hidden></div>

  <div class="result" id="result"></div>

  <!-- Mina m&ouml;ten. Fanns inte f&ouml;rr, och det var hela problemet: texten l&aring;g kvar p&aring;
       servern men gick bara att n&aring; via mejlet. Kom mejlet inte fram (eller hamnade i
       skr&auml;pposten) var m&ouml;tet i praktiken borta f&ouml;r anv&auml;ndaren. Rapporterat 2026-09-18. -->
  <div id="minaWrap" hidden>
    <h2 style="font-size:17px;margin:26px 0 8px">Mina tidigare m&ouml;ten</h2>
    <div id="mina"></div>
  </div>

  <div class="foot">Taligenk&auml;nning: KB-Whisper (lokal, svensk-tr&auml;nad). M&ouml;tesanteckningarna
  skrivs av den <b>lokala</b> modellen p&aring; organisationens server. Texten ligger kvar p&aring; servern
  och n&aring;s under <b>Mina tidigare m&ouml;ten</b> &mdash; du beh&ouml;ver allts&aring; inte mejlet f&ouml;r
  att f&aring; tag i den.</div>
</div>
<script>
var sid = null, poll = null;
function el(id){ return document.getElementById(id); }
// Mötesrubriker och fel-texter går genom innerHTML i listan nedan — de kommer från
// servern, men ska ändå aldrig kunna bära med sig markup.
function esc(s){ var d=document.createElement('div'); d.textContent=(s==null?'':String(s)); return d.innerHTML; }
function warn(m){ var w=el('warn'); if(!m){ w.hidden=true; w.textContent=''; return; }
  w.hidden=false; w.textContent=m; }

var LAGEN = {
  startar: 'Startar webbläsaren…',
  vantar_i_lobby: '⏳ Står i lobbyn — någon i mötet måste släppa in den',
  spelar_in: '🔴 Är med i mötet och skriver ned',
  stoppar: 'Lämnar mötet…',
  klar: '✅ Klar',
  fel: '⚠️ Stoppad'
};

// Läser ett svar som KAN vara HTML. `r.json()` rakt av gör att ett HTML-svar
// (utloggad -> inloggningssida, Cloudflare-felsida, SPA:ns index.html vid en
// felaktig Traefik-rutt) visas for anvandaren som "Unexpected token '<'" i
// stallet for det som faktiskt hande. Det doljde ett 502 fran motesboten vid
// forsta e2e-forsoket. Returnerar alltid ett objekt.
async function lasSvar(r){
  var text = await r.text();
  try{ return JSON.parse(text); }
  catch(e){
    if(r.status === 401 || r.status === 403 || /<!DOCTYPE/i.test(text)){
      return {detail: 'Din inloggning verkar ha gatt ut. Ladda om sidan och logga in igen. (svar ' + r.status + ')'};
    }
    return {detail: 'Servern svarade nagot ovantat (' + r.status + ').'};
  }
}

async function skickaIn(){
  var lank = el('lank').value.trim();
  if(!lank){ el('status').textContent = 'Klistra in en möteslänk först.'; return; }
  el('skicka').disabled = true; warn('');
  el('status').innerHTML = '<span class="spin"></span>Skickar in…';
  try{
    var r = await fetch('/moten/starta', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({lank: lank, sprak: el('sprak').value})});
    var d = await lasSvar(r);
    if(!r.ok || d.ok === false){ throw new Error(d.detail || ('fel ' + r.status)); }
    sid = d.id;
    el('stopp').disabled = false;
    el('result').innerHTML = '<textarea class="out" id="txt" placeholder="Texten dyker upp här under mötet…"></textarea>';
    el('status').textContent = '';
    poll = setInterval(uppdatera, 5000);
    uppdatera();
  }catch(e){
    el('status').textContent = '';
    warn(e.message || String(e));
    el('skicka').disabled = false;
  }
}

async function uppdatera(){
  if(!sid){ return; }
  try{
    var r = await fetch('/moten/status/' + sid);
    var d = await lasSvar(r);
    if(!r.ok){ throw new Error(d.detail || ('fel ' + r.status)); }
    el('lage').textContent = LAGEN[d.status] || d.status;
    var box = el('txt');
    if(box && d.transkript !== undefined && !d.ej_mitt_mote){ box.value = d.transkript; }
    if(d.ej_mitt_mote){ el('skicka').disabled = (d.status !== 'klar' && d.status !== 'fel'); }
    if(d.status === 'spelar_in' && d.chatt_meddelad === false){
      warn('Lyssna kom in men kunde inte skriva i möteschatten. Säg själv till deltagarna att mötet transkriberas.');
    }
    if(d.status === 'fel'){ warn(d.fel || 'Något gick fel.'); }
    // Mejlutfallet ska synas. Gick det inte fram ar texten pa sidan enda kopian.
    if(d.mejlat === true){ el('lage').textContent = (LAGEN[d.status]||d.status) + ' — transkriptet mejlat till dig'; }
    if(d.mejlat === false && d.mejl_forklaring){ warn('Transkriptet kunde inte mejlas: ' + d.mejl_forklaring + '. Texten finns kvar här — kopiera eller ladda ner den.'); }
    if(d.slutorsak === 'tystnad'){ el('lage').textContent = 'Klar — boten gick hem själv efter en längre tystnad'; }
    if(d.slutorsak === 'ensam_i_motet'){ el('lage').textContent = 'Klar — alla andra lämnade mötet, boten gick hem själv'; }
    if(d.status === 'klar' || d.status === 'fel'){
      clearInterval(poll); poll = null;
      el('skicka').disabled = false; el('stopp').disabled = true;
      if(d.transkript && !el('tools')){ addTools(); }
    }
  }catch(e){ /* nästa poll försöker igen */ }
}

async function stoppa(){
  // Tidigare: tyst return om sid saknades, och ingen aterkoppling alls om det
  // gick. Bada gjorde att knappen kandes trasig (rapporterat 2026-09-08).
  if(!sid){ warn('Hittar inget pågående möte att hämta hem. Ladda om sidan.'); return; }
  el('stopp').disabled = true;
  el('status').innerHTML = '<span class="spin"></span>Hämtar hem boten…';
  try{
    var r = await fetch('/moten/' + sid + '/stopp', {method:'POST'});
    var d = await lasSvar(r);
    if(!r.ok){ throw new Error(d.detail || ('fel ' + r.status)); }
    el('status').textContent = 'Boten lämnar mötet — det tar upp till en halv minut.';
    if(!poll){ poll = setInterval(uppdatera, 5000); }
    uppdatera();
  }catch(e){
    el('status').textContent = '';
    warn('Kunde inte hämta hem boten: ' + (e.message||e));
    el('stopp').disabled = false;
  }
}

// Hittar tillbaka till ett mote som redan pagar. `sid` levde forr BARA i den
// flik som startade motet: laddade man om sidan var knappen dod och boten gick
// inte att kalla hem alls. Kors vid sidladdning.
async function aterupptaPagaende(){
  try{
    var r = await fetch('/moten/aktivt');
    if(!r.ok){ return; }
    var d = await lasSvar(r);
    if(!d.aktivt){ return; }
    sid = d.aktivt.id;
    el('stopp').disabled = false;
    el('skicka').disabled = true;
    if(d.aktivt.ar_mitt){
      el('result').innerHTML = '<textarea class="out" id="txt"></textarea>';
      el('status').textContent = 'Återupptog ditt pågående möte.';
    }else{
      // Boten ska ga att hamta hem aven av nagon annan i gruppen — annars
      // blockerar ett glomt mote alla. Men motet ska inte ga att LASA.
      warn('Ett möte pågår, inskickat av ' + (d.aktivt.bestallare || 'någon annan') +
           '. Du kan hämta hem boten, men texten visas bara för den som skickade in den.');
    }
    poll = setInterval(uppdatera, 5000);
    uppdatera();
  }catch(e){ /* sidan fungerar anda */ }
}
aterupptaPagaende();

// --- Mina tidigare möten -----------------------------------------------------
// Utan den här listan var ett avslutat möte oåtkomligt i gränssnittet: sidan
// visar bara PÅGÅENDE möten, och texten fanns därefter bara i mejlet.
function tid(s){ return (s || '').replace('T', ' ').slice(0, 16); }
function slut(m){
  if(m.status === 'fel'){ return m.fel || 'Stoppad'; }
  if(m.slutorsak === 'tystnad'){ return 'Boten gick hem efter en längre tystnad'; }
  if(m.slutorsak === 'motet_avslutades'){ return 'Mötet avslutades'; }
  if(m.slutorsak === 'ensam_i_motet'){ return 'Alla andra lämnade — boten gick hem'; }
  if(m.slutorsak === 'boten_ar_inte_kvar'){ return 'Boten togs ur mötet'; }
  if(m.slutorsak === 'motestak'){ return 'Mötestaket nåddes'; }
  return m.status === 'klar' ? 'Klar' : (LAGEN[m.status] || m.status);
}
async function listaMina(){
  try{
    var r = await fetch('/moten/mina');
    if(!r.ok){ return; }
    var d = await lasSvar(r);
    var rader = d.moten || [];
    if(!rader.length){ return; }
    el('minaWrap').hidden = false;
    el('mina').innerHTML = rader.map(function(m){
      var mejl = m.mejlat === true ? 'mejlat' : (m.mejlat === false ? '<b>mejlet gick inte fram</b>' : 'inte mejlat');
      return '<div class="steg" style="margin:6px 0"><div style="flex:1 1 100%">' +
        '<b>' + esc(tid(m.skapad)) + '</b> — ' + esc(slut(m)) +
        ' · ' + (m.tecken ? (m.tecken + ' tecken · ' + mejl) : 'ingen text') +
        // data-attribut + this.dataset: inga citattecken att escapa. Med escapade
        // enkelfnuttar åt Python bort dem ur strängen och knappen blev visaMote('').
        (m.tecken ? ' <button style="margin-left:10px" data-mote="' + esc(m.id) +
                    '" onclick="visaMote(this.dataset.mote)">Visa texten</button>' : '') +
        '</div></div>';
    }).join('');
  }catch(e){ /* listan är en bonus — sidan ska fungera utan den */ }
}
async function visaMote(id){
  el('status').innerHTML = '<span class="spin"></span>Hämtar texten…';
  try{
    var r = await fetch('/moten/status/' + encodeURIComponent(id));
    var d = await lasSvar(r);
    if(!r.ok){ throw new Error(d.detail || ('fel ' + r.status)); }
    if(poll){ clearInterval(poll); poll = null; }
    sid = null;                       // ett gammalt möte ska inte gå att "hämta hem"
    el('stopp').disabled = true; el('skicka').disabled = false;
    el('lage').textContent = LAGEN[d.status] || d.status;
    el('result').innerHTML = '<textarea class="out" id="txt"></textarea>';
    el('txt').value = d.transkript || '';
    el('status').textContent = '';
    if(d.transkript){ addTools(); }
    el('result').scrollIntoView({behavior:'smooth', block:'nearest'});
  }catch(e){ el('status').textContent = ''; warn('Kunde inte hämta mötet: ' + (e.message||e)); }
}
listaMina();

function addTools(){
  var d = document.createElement('div');
  d.className='actions'; d.id='tools';
  d.innerHTML = '<button onclick="summera()">Skriv mötesanteckningar (lokalt)</button>' +
                '<button onclick="kopiera()">Kopiera text</button>' +
                '<a class="dl" id="dl" download="motestranskript.txt">Ladda ner ↓</a>' +
                '<span id="sumstatus" style="color:var(--muted);font-size:14px"></span>';
  el('result').appendChild(d);
  var box = el('txt');
  el('dl').href = 'data:text/plain;charset=utf-8,' + encodeURIComponent(box ? box.value : '');
}

async function kopiera(){
  var t = el('txt'); if(!t){ return; }
  var ok = false;
  try{ await navigator.clipboard.writeText(t.value); ok = true; }
  catch(e){ try{ t.focus(); t.setSelectionRange(0, t.value.length); ok = document.execCommand('copy'); }catch(e2){} }
  var st = el('sumstatus'); if(st){ st.textContent = ok ? 'Kopierat.' : 'Kunde inte kopiera — markera texten manuellt.'; }
}

async function summera(){
  var box = el('txt'); if(!box || !box.value.trim()){ return; }
  el('sumstatus').innerHTML = '<span class="spin"></span>Skriver anteckningar…';
  try{
    var r = await fetch('/transkript/summarize', {method:'POST',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify({text: box.value})});
    var d = await lasSvar(r);
    if(!r.ok || d.ok === false){ throw new Error(d.detail || ('fel ' + r.status)); }
    var s = document.getElementById('summary');
    if(!s){ s = document.createElement('textarea'); s.className='out'; s.id='summary';
            el('result').appendChild(s); }
    s.value = d.summary || '';
    el('sumstatus').textContent = 'Klart (lokal modell).';
  }catch(e){ el('sumstatus').textContent = 'Kunde inte skriva anteckningar: ' + (e.message||e); }
}
</script>
</body></html>"""
