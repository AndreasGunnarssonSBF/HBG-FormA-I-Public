"""FormA(I) — Transkript: spela in ett möte i webbläsaren och transkribera det
LOKALT (KB-Whisper), plus mötesanteckningar från en LOKAL modell.

Varför en egen sida (och inte bara /transkribering)?
  • /transkribering tar en FÄRDIG ljud-/videofil. Den här sidan spelar in mötet
    direkt i webbläsaren — mikrofon + (valfritt) mötesljudet från Teams-fönstret
    via skärmdelning — så att man inte behöver leta upp en inspelningsfil först.
  • Långa möten klaras genom SEGMENTERING: inspelningen roteras varje
    SEGMENT-intervall till en komplett ljudfil som skickas till /transcribe och
    läggs till i texten. Därför växer texten under mötet i stället för att komma
    som en enda stor uppladdning på slutet (som riskerar timeout).

Allt stannar internt: ljudet går till organisationens egen whisper-container och texten
sammanfattas av den LOKALA modellen (ingen molnleverantör inblandad).

MOBIL (iOS Safari) — fyra saker som annars går TYST fel, åtgärdade 2026-09-08
efter GRANSKNING_transkript_i_mobilen_2026-09-08.md:
  1. Wake Lock hålls under inspelning; utan den släcker telefonen skärmen efter
     ~30 s, Safari fryser sidan och inspelningen upphör utan felmeddelande.
  2. Fryser sidan ändå (appbyte, skärmlås) markeras en LUCKA i texten i stället
     för att luckan tyst ser ut som tystnad i mötet.
  3. Ljudgrafen kopplas till ctx.destination via en nollställd GainNode och
     kontexten resumas — annars kan iOS lämna den 'suspended' och spela in
     TYSTNAD. En nivåvakt varnar om inget hörs de första 8 sekunderna.
  4. Segmenten köas i IndexedDB och raderas först när servern kvitterat, så ett
     nätglapp inte kastar ljudet (mobilnät och gäst-wifi glappar).
"""
from __future__ import annotations

import httpx

from .config import settings
from .gateway import resonemang_for
from .llm_user import pseudonym
from .welcome import _BILD_STYLE, _STYLE

# Mötesanteckningsmall — samma struktur som "Mötes AI Transkriberingsmall".
_SUMMARY_PROMPT = """Du är mötessekreterare i en svensk kommun. Nedan är en
rå transkribering av ett möte (talspråk, kan innehålla fel från taligenkänningen).

Skriv mötesanteckningar på svenska i markdown med EXAKT dessa rubriker:

## Sammanfattning
## Beslut
## Åtgärder (vem gör vad, när)
## Öppna frågor

Regler:
- Hitta inte på något som inte sägs i transkriberingen. Saknas underlag för en
  rubrik skriver du "—".
- Skriv namn bara om de tydligt nämns i mötet.
- Korta punkter, klarspråk, inga inledande artighetsfraser.

TRANSKRIBERING:
"""


async def summarize(text: str, user_email: str | None = None) -> str:
    """Mötesanteckningar ur en transkribering — via den LOKALA modellen.

    Transkriberingar kan innehålla persondata och känsliga uppgifter, så detta
    anrop får ALDRIG gå till en molnmodell: vi låser modellen till
    settings.transcript_model (lokal Ollama-modell i litellm/config.yaml)."""
    url = settings.gateway_base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": settings.transcript_model,
        "messages": [{"role": "user", "content": _SUMMARY_PROMPT + text}],
        "user": pseudonym(user_email),
    }
    if resonemang_for(settings.transcript_model):
        payload["reasoning_effort"] = resonemang_for(settings.transcript_model)   # 20,9 → 4,0 s (2026-11-29)
    headers = {
        "Authorization": f"Bearer {settings.gateway_api_key}",
        "Content-Type": "application/json",
    }
    # Lokal modell på CPU/GPU är långsammare än moln — ge den gott om tid.
    async with httpx.AsyncClient(timeout=settings.transcript_summary_timeout) as client:
        r = await client.post(url, json=payload, headers=headers)
        r.raise_for_status()
        data = r.json()
    try:
        return (data["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError):
        return ""


TRANSKRIPT_HTML = """<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) &mdash; Transkript</title><style>""" + _STYLE + _BILD_STYLE + """
  input[type=file]{padding:10px;border:1px dashed var(--line);border-radius:10px;width:100%;background:var(--bg)}
  .out{width:100%;min-height:220px;padding:14px;border:1px solid var(--line);border-radius:10px;font:inherit;margin-top:14px;white-space:pre-wrap}
  .rec{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
  .dot{width:12px;height:12px;border-radius:50%;background:#c00;display:inline-block}
  .dot.off{background:var(--line)}
  .time{font-variant-numeric:tabular-nums;font-size:22px;font-weight:600}
  .note{border:1px solid var(--line);border-left:4px solid #c00;border-radius:8px;padding:12px 14px;margin:16px 0;background:var(--bg)}
  .warn{border:1px solid var(--line);border-left:4px solid #c60;border-radius:8px;padding:10px 12px;margin:14px 0;background:var(--bg);font-size:14px}
  .row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
  label.cb{display:flex;gap:8px;align-items:center;font-size:14px;color:var(--muted)}
  .seg{font-size:13px;color:var(--muted)}
</style></head>
<body><div class="wrap">
  <div class="brand">( Form&#923;<span class="b">(I)</span> )</div>
  <h1>FormA(I) &mdash; Transkript</h1>
  <p class="lead">Spela in ett m&ouml;te och f&aring; texten l&ouml;pande. Ljudet skickas till organisationens
  <b>egen</b> KB-Whisper (svensk-tr&auml;nad) p&aring; servern &mdash; inget l&auml;mnar kommunen, och ingen
  ljudfil sparas hos oss. Du kan ocks&aring; ladda upp en f&auml;rdig ljud-, video-, Word- eller PDF-fil.</p>

  <!-- Guidad rundtur (rundtur.js visar knappen när texterna hämtats; dölj den annars). -->
  <button id="rundtur-start" hidden>Visa mig hur</button>

  <div class="note"><b>Innan du startar:</b> ber&auml;tta f&ouml;r deltagarna att m&ouml;tet transkriberas
  och vad texten ska anv&auml;ndas till. Under piloten g&auml;ller regeln om testdata &mdash;
  transkribera inte m&ouml;ten med k&auml;nsliga personuppgifter.</div>

  <h2 style="font-size:19px;margin-top:26px">1. Spela in m&ouml;tet</h2>
  <div class="field" id="rec-options">
    <div class="row">
      <label class="cb"><input type="checkbox" id="mic" checked> Mikrofon (du i rummet)</label>
      <label class="cb" id="tab-wrap"><input type="checkbox" id="tab"> M&ouml;tesljud (Teams-f&ouml;nstret &mdash; via sk&auml;rmdelning)</label>
    </div>
    <p class="seg" id="tab-hint">F&ouml;r ett Teams-m&ouml;te: kryssa i <b>M&ouml;tesljud</b>, v&auml;lj Teams-f&ouml;nstret/fliken i
    dialogen och se till att <b>&rdquo;Dela ljud&rdquo;</b> &auml;r p&aring;slaget &mdash; d&aring; f&aring;ngas &auml;ven de andra deltagarna.</p>
  </div>

  <div class="field">
    <label for="language">Spr&aring;k</label>
    <select id="language">
      <option value="sv">Svenska</option>
      <option value="en">Engelska</option>
      <option value="">Auto-detektera</option>
    </select>
  </div>

  <div class="actions rec">
    <button id="start" onclick="startRec()">&#9679; Starta inspelning</button>
    <button id="pause" onclick="togglePause()" disabled>Pausa</button>
    <button id="stop" onclick="stopRec()" disabled>Stoppa &amp; slutf&ouml;r</button>
    <span class="dot off" id="dot"></span><span class="time" id="time">00:00</span>
    <span class="seg" id="seg"></span>
  </div>
  <div class="warn" id="warn" hidden></div>

  <h2 style="font-size:19px;margin-top:30px">2. eller ladda upp en fil</h2>
  <div class="field" id="file-field">
    <label for="file">Ljud, video, Word, PDF eller text</label>
    <input type="file" id="file" accept="audio/*,video/*,.docx,.odt,.pdf,.txt,.md,.csv,.rtf,.doc,image/*">
  </div>
  <div class="actions">
    <button id="go" onclick="uploadFile()">Transkribera / l&auml;s in fil</button>
    <span id="status" style="color:var(--muted);font-size:14px"></span>
  </div>

  <div class="result" id="result"></div>

  <div class="foot">Taligenk&auml;nning: KB-Whisper (lokal, svensk-tr&auml;nad). M&ouml;tesanteckningarna
  skrivs av den <b>lokala</b> modellen p&aring; organisationens server. Texten sparas inte automatiskt &mdash;
  kopiera eller ladda ner den du vill beh&aring;lla.</div>
</div>
<script>
// --- Inspelning ------------------------------------------------------------
// MediaRecorder spelar in i segment: var SEG_MS roteras inspelningen till en
// KOMPLETT fil (egna headers) som skickas till /transcribe direkt. Det gör
// att långa möten fungerar (ingen jättefil på slutet) och att texten växer under
// mötet. Rotationen ger en teoretisk lucka på några millisekunder.
//
// Rotationen är också det som gör att iPhone fungerar: Safari spelar in i mp4,
// och en mp4 går bara att avkoda om filen har sitt init-segment. Mätt mot vår
// egen whisper 2026-09-08: komplett mp4 -> HTTP 200, svansfragment -> HTTP 415.
// Skicka därför ALDRIG råa timeslice-chunkar. Se
// GRANSKNING_transkript_i_mobilen_2026-09-08.md.
var IS_MOBIL = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent) ||
               (navigator.maxTouchPoints > 1 && /Mac/.test(navigator.platform));
var SEG_MS = IS_MOBIL ? 30000 : 120000;   // kortare segment på mobil = mindre att förlora
var HAR_SKARMDELNING = !!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia);
var rec = null, stream = null, chunks = [], parts = [], segNo = 0;
var t0 = 0, elapsed = 0, timer = null, paused = false, stopping = false, rotating = false;
var wake = null, hiddenAt = 0, analyser = null, levelTimer = null, sawSound = false;

function el(id){ return document.getElementById(id); }
function fmt(ms){ var s=Math.floor(ms/1000); var m=Math.floor(s/60); s=s%60;
  return (m<10?'0':'')+m+':'+(s<10?'0':'')+s; }
function tick(){ el('time').textContent = fmt(elapsed + (paused?0:(Date.now()-t0))); }
function setSeg(){
  var klara = parts.filter(function(p){ return !p.lucka; }).length;
  var txt = klara + ' avsnitt klara';
  if(queued){ txt += ' · ' + queued + (sending ? ' transkriberas…' : ' väntar på nätet'); }
  el('seg').textContent = txt;
}
function warn(msg){
  var w = el('warn');
  if(!msg){ w.hidden = true; w.textContent = ''; return; }
  w.hidden = false; w.textContent = msg;
}

// Wake Lock: utan den släcker telefonen skärmen efter ~30 s, Safari fryser sidan
// och inspelningen upphör tyst. Nekas låset (t.ex. Låg effekt-läge) är det inte
// ett fel som ska stoppa inspelningen — men användaren måste få veta.
async function wakeOn(){
  if(!('wakeLock' in navigator) || wake){ return !!wake; }
  try{
    wake = await navigator.wakeLock.request('screen');
    wake.addEventListener('release', function(){ wake = null; });
    return true;
  }catch(e){ wake = null; return false; }
}
function wakeOff(){ if(wake){ try{ wake.release(); }catch(e){} wake = null; } }

async function buildStream(){
  var want = { mic: el('mic').checked, tab: el('tab').checked && HAR_SKARMDELNING };
  if(!want.mic && !want.tab){ throw new Error('Välj mikrofon och/eller mötesljud.'); }
  var ctx = new (window.AudioContext||window.webkitAudioContext)();
  var dest = ctx.createMediaStreamDestination();
  var mix = ctx.createGain();
  var raw = [];
  try{
    if(want.mic){
      var mic = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true}});
      raw.push(mic); ctx.createMediaStreamSource(mic).connect(mix);
    }
    if(want.tab){
      var disp = await navigator.mediaDevices.getDisplayMedia({video:true, audio:true});
      raw.push(disp);
      if(!disp.getAudioTracks().length){
        throw new Error('Inget ljudspår i delningen — kryssa i "Dela ljud" i dialogen.');
      }
      ctx.createMediaStreamSource(disp).connect(mix);
      // Videon behövs inte — spara CPU.
      disp.getVideoTracks().forEach(function(t){ t.stop(); });
    }
  }catch(e){
    // Städa ALLT som hann öppnas. Utan detta stod mikrofonen kvar och lyssnade
    // (röd prick i statusfältet) när mötesljudet fallerade efter mic-tillstånd.
    raw.forEach(function(s){ s.getTracks().forEach(function(t){ t.stop(); }); });
    try{ ctx.close(); }catch(e2){}
    throw e;
  }
  mix.connect(dest);
  // Safari kör inte ljudgrafen om ingenting når ctx.destination, och en ny
  // AudioContext startar ofta 'suspended' på iOS. Utan de här två raderna kan
  // inspelningen bli HELT TYST utan att något syns. Gain 0 = inget återkopplat ljud.
  var tyst = ctx.createGain(); tyst.gain.value = 0;
  mix.connect(tyst); tyst.connect(ctx.destination);
  analyser = ctx.createAnalyser(); analyser.fftSize = 2048; mix.connect(analyser);
  if(ctx.state === 'suspended'){ try{ await ctx.resume(); }catch(e){} }
  dest.stream._raw = raw; dest.stream._ctx = ctx;
  return dest.stream;
}

// Nivåvakt: bältet till hängslena ovan. Hörs ingenting alls efter 8 sekunder är
// något fel (blockerad mikrofon, suspenderad kontext) — säg det medan mötet pågår
// i stället för att lämna över ett tomt transkript efteråt.
function startLevelGuard(){
  sawSound = false;
  var buf = new Uint8Array(analyser.fftSize), sek = 0;
  levelTimer = setInterval(function(){
    if(!analyser || paused){ return; }
    analyser.getByteTimeDomainData(buf);
    var max = 0;
    for(var i=0;i<buf.length;i++){ var d = Math.abs(buf[i]-128); if(d>max){ max = d; } }
    if(max > 2){ sawSound = true; }
    sek++;
    if(sek === 8 && !sawSound){
      warn('Ingen ljudnivå upptäcks — mikrofonen kan vara blockerad eller avstängd. Kontrollera innan du fortsätter.');
    }
  }, 1000);
}

function extFor(mime){ return (mime||'').indexOf('mp4') >= 0 ? 'mp4' : 'webm'; }

function newRecorder(){
  var opts = {};
  if(window.MediaRecorder && MediaRecorder.isTypeSupported('audio/webm;codecs=opus')){
    opts.mimeType = 'audio/webm;codecs=opus';
  }
  // iOS Safari saknar webm och väljer själv audio/mp4. Whisper klarar båda så
  // länge segmentet är en komplett fil — filändelsen sätts efter det som blev.
  var r = new MediaRecorder(stream, opts);
  chunks = [];
  r.ondataavailable = function(e){ if(e.data && e.data.size) chunks.push(e.data); };
  r.onstop = function(){
    var typ = r.mimeType || 'audio/webm';
    var blob = new Blob(chunks, {type: typ});
    chunks = [];
    if(blob.size > 2000){ enqueue(blob, ++segNo, extFor(typ)); }
    if(rotating){ rotating = false; rec = newRecorder(); rec.start(); }
    else if(stopping){ finishRec(); }
  };
  return r;
}

async function startRec(){
  warn('');
  try{ stream = await buildStream(); }
  catch(e){ el('status').textContent = e.message || String(e); return; }
  parts = []; segNo = 0; elapsed = 0; paused = false; stopping = false;
  el('result').innerHTML = '<textarea class="out" id="txt" placeholder="Texten dyker upp här under mötet…"></textarea>';
  rec = newRecorder(); rec.start();
  t0 = Date.now(); timer = setInterval(tick, 500); tick(); setSeg();
  el('dot').className = 'dot'; el('start').disabled = true;
  el('pause').disabled = false; el('stop').disabled = false;
  el('status').textContent = 'Spelar in — allt transkriberas lokalt.';
  window.rotator = setInterval(rotate, SEG_MS);
  startLevelGuard();
  var last = await wakeOn();
  if(!last){
    warn(IS_MOBIL
      ? 'Skärmen kan slockna av sig själv. Håll sidan öppen och tänd — annars stoppar telefonen inspelningen.'
      : 'Skärmsläckaren kan inte hållas tillbaka i den här webbläsaren. Låt sidan ligga framme.');
  }
}

// Fryser telefonen sidan (skärmlås, appbyte) kan vi inte spela in — men vi kan
// vägra göra det tyst. Luckan markeras i texten och syns i varningsrutan.
document.addEventListener('visibilitychange', function(){
  if(document.hidden){ hiddenAt = Date.now(); return; }
  flushQueue();                       // nätet är ofta tillbaka när användaren är det
  if(!rec){ hiddenAt = 0; return; }
  wakeOn();                           // låset släpps automatiskt när sidan göms
  var borta = hiddenAt ? Date.now() - hiddenAt : 0;
  hiddenAt = 0;
  var dott = (stream && stream._raw || []).some(function(s){
    return s.getAudioTracks().some(function(t){ return t.readyState === 'ended'; });
  });
  if(borta > 1500 || dott){ noteGap(borta, dott); }
});

function noteGap(ms, dott){
  var sek = Math.round(ms/1000);
  parts.push({n: segNo + 0.5, lucka: true,
              text: '[LUCKA: sidan låg i bakgrunden ~' + sek + ' s — ljudet därifrån saknas]'});
  renderText();
  if(dott){
    warn('Telefonen stoppade inspelningen när sidan lämnades. Avsnitten som hann skickas finns kvar — starta om för att fortsätta.');
    stopRec();
  }else{
    warn('Sidan låg i bakgrunden i ~' + sek + ' s. Ljudet därifrån saknas — en lucka är markerad i texten.');
  }
}

function rotate(){
  if(!rec || paused || rec.state !== 'recording'){ return; }
  rotating = true; rec.stop();      // onstop skickar segmentet + startar nytt
}

function togglePause(){
  if(!rec){ return; }
  if(!paused){ rec.pause(); paused = true; elapsed += Date.now()-t0;
    el('pause').textContent='Återuppta'; el('dot').className='dot off'; }
  else { rec.resume(); paused = false; t0 = Date.now();
    el('pause').textContent='Pausa'; el('dot').className='dot'; }
}

function stopRec(){
  if(!rec){ return; }
  stopping = true; rotating = false;
  clearInterval(window.rotator); clearInterval(timer);
  if(!paused){ elapsed += Date.now()-t0; }
  paused = false; tick();
  if(rec.state !== 'inactive'){ rec.stop(); } else { finishRec(); }
}

function finishRec(){
  (stream && stream._raw || []).forEach(function(s){ s.getTracks().forEach(function(t){ t.stop(); }); });
  if(stream && stream._ctx){ try{ stream._ctx.close(); }catch(e){} }
  rec = null; stream = null; analyser = null;
  clearInterval(levelTimer); levelTimer = null;
  wakeOff();
  el('dot').className='dot off'; el('start').disabled=false; el('pause').disabled=true;
  el('pause').textContent='Pausa'; el('stop').disabled=true;
  el('status').textContent = queued ? 'Inspelning klar — sista avsnitten transkriberas…'
                                    : 'Inspelning klar.';
  flushQueue();
  maybeDone();
}

// --- Segmentkö -------------------------------------------------------------
// Varje segment sparas i IndexedDB FÖRST och tas bort först när servern kvitterat.
// Innan detta kastades ljudet vid första nätfel: två minuter samtal borta, ersatt
// av en felrad. På mobilnät och gäst-wifi är det inte ett kantfall.
var DB_NAMN = 'formai-transkript', DB_STORE = 'segment';
var dbp = null, queued = 0, sending = false, minne = [], minneId = 0;

function db(){
  if(dbp){ return dbp; }
  dbp = new Promise(function(res, rej){
    if(!window.indexedDB){ rej(new Error('ingen indexedDB')); return; }
    var req = indexedDB.open(DB_NAMN, 1);
    req.onupgradeneeded = function(){ req.result.createObjectStore(DB_STORE, {keyPath:'id', autoIncrement:true}); };
    req.onsuccess = function(){ res(req.result); };
    req.onerror = function(){ rej(req.error); };
  });
  dbp.catch(function(){ dbp = null; });     // privat läge m.m. -> minnesreserv nedan
  return dbp;
}

function tx(mode, fn){
  return db().then(function(d){
    return new Promise(function(res, rej){
      var t = d.transaction(DB_STORE, mode), req = fn(t.objectStore(DB_STORE));
      t.oncomplete = function(){ res(req ? req.result : undefined); };
      t.onerror = function(){ rej(t.error); };
      t.onabort = function(){ rej(t.error); };
    });
  });
}

function koLagg(post){
  return tx('readwrite', function(s){ return s.add(post); })
    .catch(function(){ post.id = 'm' + (++minneId); minne.push(post); return post.id; });
}
function koTaBort(id){
  return tx('readwrite', function(s){ return s.delete(id); })
    .catch(function(){ minne = minne.filter(function(p){ return p.id !== id; }); });
}
function koSpara(post){
  return tx('readwrite', function(s){ return s.put(post); }).catch(function(){});
}
function koAlla(){
  return tx('readonly', function(s){ return s.getAll(); })
    .catch(function(){ return minne.slice(); });
}

async function enqueue(blob, n, ext){
  var post = {n:n, blob:blob, namn:'mote-del-' + n + '.' + ext,
              sprak: el('language').value, forsok:0};
  post.id = await koLagg(post);
  queued++; setSeg();
  flushQueue();
}

// Skickar kön i tur och ordning. Nätfel avbryter utan att kasta något — nästa
// försök kommer från timern, 'online'-händelsen eller när sidan blir synlig igen.
var flushIgen = false;
async function flushQueue(){
  if(sending){ flushIgen = true; return; }   // nytt segment kom mitt i en runda
  sending = true;
  try{
    var kvar = await koAlla();
    kvar.sort(function(a,b){ return a.n - b.n; });
    queued = kvar.length; setSeg();
    for(var i=0;i<kvar.length;i++){
      var p = kvar[i];
      setSeg();
      try{
        var text = await postAudio(p.blob, p.namn, p.sprak);
        parts.push({n:p.n, text:text});
        await koTaBort(p.id);
        queued = Math.max(0, queued - 1);
        el('status').textContent = rec ? 'Spelar in — allt transkriberas lokalt.' : el('status').textContent;
      }catch(e){
        if(e && e.nat){
          el('status').textContent = 'Nätverket svarar inte — ' + queued +
            ' avsnitt ligger sparade och skickas automatiskt när uppkopplingen är tillbaka.';
          break;                        // ljudet ligger kvar i kön, inget kastas
        }
        p.forsok = (p.forsok||0) + 1;   // servern svarade, men med fel
        if(p.forsok >= 5){
          parts.push({n:p.n, text:'[avsnitt ' + p.n + ' kunde inte transkriberas: ' + (e.message||e) + ']'});
          await koTaBort(p.id);
          queued = Math.max(0, queued - 1);
        }else{
          await koSpara(p);
          break;                        // vila till nästa runda
        }
      }
      setSeg(); renderText();
    }
  }catch(e){ /* kön gick inte att läsa — nästa runda försöker igen */ }
  sending = false;
  setSeg(); renderText(); maybeDone();
  if(flushIgen){ flushIgen = false; flushQueue(); }
}

setInterval(function(){ if(queued){ flushQueue(); } }, 15000);
window.addEventListener('online', flushQueue);

// Kvarglömt från en kraschad flik: ljudet finns kvar, skicka in det.
window.addEventListener('load', function(){
  koAlla().then(function(kvar){
    if(!kvar || !kvar.length){ return; }
    warn(kvar.length + ' avsnitt från en tidigare inspelning låg osänt kvar. De skickas nu.');
    if(!el('txt')){ el('result').innerHTML = '<textarea class="out" id="txt"></textarea>'; }
    flushQueue();
  }).catch(function(){});
});

function renderText(){
  var box = el('txt'); if(!box){ return; }
  parts.sort(function(a,b){ return a.n-b.n; });
  box.value = parts.map(function(p){ return p.text; }).join('\\n\\n').trim();
}

function maybeDone(){
  if(rec || queued){ return; }
  renderText();
  if(!parts.length){ return; }
  if(!el('tools')){ addTools(); }
  el('status').textContent = 'Klart.';
}

// --- Uppladdning av färdig fil --------------------------------------------
async function postAudio(blob, name, sprak){
  var fd = new FormData();
  fd.append('file', blob, name);
  var lang = (sprak === undefined || sprak === null) ? el('language').value : sprak;
  if(lang){ fd.append('language', lang); }
  var r;
  // Nätfel och serverfel måste skiljas åt: nätfel får kön att vänta (ljudet
  // sparas), serverfel räknas upp och ger till slut upp för just det avsnittet.
  try{ r = await fetch('/transcribe', {method:'POST', body:fd}); }
  catch(e){ var natfel = new Error('nätverket svarar inte'); natfel.nat = true; throw natfel; }
  var d = await r.json().catch(function(){ return {}; });
  if(!r.ok || d.ok === false){ throw new Error(d.detail || ('fel ' + r.status)); }
  return (d.text||'').trim();
}

async function uploadFile(){
  var f = el('file').files[0];
  if(!f){ el('status').textContent='Välj en fil först.'; return; }
  el('go').disabled = true;
  el('status').innerHTML = '<span class="spin"></span>Bearbetar… (långa filer tar en stund)';
  try{
    var text = await postAudio(f, f.name);
    if(!text){ throw new Error('Ingen text kunde tas fram ur filen.'); }
    parts = [{n:1, text:text}];
    el('result').innerHTML = '<textarea class="out" id="txt"></textarea>';
    renderText(); addTools(); el('status').textContent='Klart.';
  }catch(e){
    el('result').innerHTML = '<div class="err">' + (e.message||e) + '</div>';
    el('status').textContent = '';
  }
  el('go').disabled = false;
}

// --- Mötesanteckningar + nedladdning --------------------------------------
function addTools(){
  var d = document.createElement('div');
  d.className='actions'; d.id='tools';
  d.innerHTML = '<button onclick="summarize()">Skriv mötesanteckningar (lokalt)</button>' +
                '<button onclick="copyText()">Kopiera text</button>' +
                '<a class="dl" id="dl" download="transkribering.txt">Ladda ner ↓</a>' +
                '<span id="sumstatus" style="color:var(--muted);font-size:14px"></span>';
  el('result').appendChild(d);
  var box = el('txt');
  el('dl').href = 'data:text/plain;charset=utf-8,' + encodeURIComponent(box ? box.value : '');
  if(box){ box.addEventListener('input', function(){
    el('dl').href = 'data:text/plain;charset=utf-8,' + encodeURIComponent(box.value); }); }
}

// iOS Safari: t.select() + execCommand är opålitligt och misslyckas tyst.
async function copyText(){
  var t = el('txt'); if(!t){ return; }
  var s = t.value, ok = false;
  try{ await navigator.clipboard.writeText(s); ok = true; }
  catch(e){
    try{ t.focus(); t.setSelectionRange(0, s.length); ok = document.execCommand('copy'); }
    catch(e2){ ok = false; }
  }
  var st = el('sumstatus');
  if(st){ st.textContent = ok ? 'Kopierat.' : 'Kunde inte kopiera — markera texten och kopiera manuellt.'; }
}

// Mötesljud kräver skärmdelning, som inte finns i Safari på iOS. Visa inte en
// kryssruta som garanterat kastar ett fel på telefonen.
if(!HAR_SKARMDELNING){
  if(el('tab')){ el('tab').checked = false; }
  if(el('tab-wrap')){ el('tab-wrap').hidden = true; }
  if(el('tab-hint')){ el('tab-hint').textContent =
    'Mötesljud från ett Teams-fönster kan bara fångas på dator. Här spelas mötet in via mikrofonen.'; }
}

async function summarize(){
  var box = el('txt'); if(!box || !box.value.trim()){ return; }
  el('sumstatus').innerHTML = '<span class="spin"></span>Skriver anteckningar…';
  try{
    var r = await fetch('/transkript/summarize', {method:'POST',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify({text: box.value})});
    var d = await r.json().catch(function(){ return {}; });
    if(!r.ok || d.ok === false){ throw new Error(d.detail || ('fel ' + r.status)); }
    var s = document.getElementById('summary');
    if(!s){ s = document.createElement('textarea'); s.className='out'; s.id='summary';
            el('result').appendChild(s); }
    s.value = d.summary || '';
    el('sumstatus').textContent = 'Klart (lokal modell).';
  }catch(e){
    el('sumstatus').textContent = 'Kunde inte skriva anteckningar: ' + (e.message||e);
  }
}
</script>
<!-- Guidad rundtur: motorn ligger hos forma-ui (samma domän), texten i /tours.json.
     `mal` = vilket element varje steg spotlightar; tom sträng = centrerad bubbla. -->
<script>window.RUNDTUR = { id: 'transkript',
  mal: ['', '#rec-options', '#start', '#file-field', '#go', '#result', ''] };</script>
<script defer src="/rundtur.js"></script>
</body></html>"""
