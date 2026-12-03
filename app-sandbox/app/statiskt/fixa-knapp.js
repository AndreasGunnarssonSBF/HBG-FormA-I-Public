/*
 * "Skicka till Fixa" (2026-11-20): en knapp som BARA dyker upp när något går fel.
 *
 * Samma skript används i Forma (forma-ui), på serverns egna sidor (policy, t.ex.
 * omvärldsbevakningen) och i byggda appar (/app/<id>/). Det serveras från
 * /app/_vendor/fixa-knapp.js, alltså appens egen origin: appernas CSP (script-src 'self')
 * släpper igenom det, och inget skickas någonstans förrän användaren själv klickar.
 *
 * Vad räknas som ett problem:
 *  - ett JavaScript-fel eller ett obehandlat promise-fel på sidan,
 *  - ett anrop till servern som misslyckas (nätfel eller svar 500 och uppåt),
 *  - en felsida från servern (<meta name="fixa-fel">, sätts av policy vid 4xx/5xx),
 *  - händelsen "fixa:fel" (forma-ui skickar den när den loggar ett fel).
 *
 * Klick öppnar fix.<domän>/#text=… i en ny flik. Texten ligger efter # och når därför
 * aldrig någon server förrän användaren skickar anmälan i Fixa, där personuppgifter maskas.
 */
(function () {
  'use strict';
  if (window.__fixaKnapp) return;
  window.__fixaKnapp = true;

  var fel = [];            // senaste problemen, nyast sist
  var knapp = null;
  var stangd = false;
  var MAX_FEL = 8;
  var MAX_TEXT = 6000;

  function nu() {
    try { return new Date().toLocaleTimeString('sv-SE'); } catch (e) { return ''; }
  }

  function kort(s, n) {
    s = String(s == null ? '' : s);
    return s.length > n ? s.slice(0, n) + '…' : s;
  }

  function fixaAdress() {
    var vard = location.hostname;
    var delar = vard.split('.');
    var bas = 'formai.example';
    if (delar.length >= 3 && !/^\d+$/.test(delar[delar.length - 1])) bas = delar.slice(1).join('.');
    return 'https://fix.' + bas + '/';
  }

  function appId() {
    var m = location.pathname.match(/^\/app\/([^\/]+)\//);
    return m && m[1] !== '_vendor' ? m[1] : '';
  }

  function synligaFel() {
    var ut = [];
    try {
      var noder = document.querySelectorAll('[role="alert"], .error, .fel, [data-fixa-fel]');
      for (var i = 0; i < noder.length && ut.length < 3; i++) {
        var t = (noder[i].innerText || '').trim();
        if (t && !(knapp && knapp.contains(noder[i]))) ut.push(kort(t.replace(/\s+/g, ' '), 300));
      }
    } catch (e) { /* inget */ }
    return ut;
  }

  function byggText() {
    var r = [];
    r.push('[Skickat med knappen "Skicka till Fixa"]');
    r.push('Sida: ' + (document.title || '(utan titel)') + ' — ' + location.origin + location.pathname);
    if (appId()) r.push('App: ' + appId());
    r.push('Tid: ' + new Date().toLocaleString('sv-SE'));
    r.push('Webbläsare: ' + kort(navigator.userAgent, 160) + ' · fönster ' +
      window.innerWidth + '×' + window.innerHeight);
    var s = synligaFel();
    if (s.length) {
      r.push('');
      r.push('Felmeddelanden som syns på sidan:');
      s.forEach(function (t) { r.push('- ' + t); });
    }
    if (fel.length) {
      r.push('');
      r.push('Senaste problem (nyast först):');
      fel.slice().reverse().forEach(function (f) {
        r.push('- ' + f.tid + ' ' + f.typ + ': ' + f.text);
        if (f.stack) r.push('    ' + f.stack.split('\n').slice(0, 4).join('\n    '));
      });
    }
    r.push('');
    r.push('Vad försökte du göra, och vad hände? (skriv här)');
    r.push('');
    var text = r.join('\n');
    return text.length > MAX_TEXT ? text.slice(0, MAX_TEXT) + '\n…' : text;
  }

  function oppna() {
    try {
      window.open(fixaAdress() + '#text=' + encodeURIComponent(byggText()), '_blank', 'noopener');
    } catch (e) { /* inget */ }
  }

  function visa() {
    if (stangd || knapp || !document.body) return;
    knapp = document.createElement('div');
    knapp.setAttribute('role', 'status');
    knapp.style.cssText = 'position:fixed;left:12px;bottom:12px;z-index:2147483647;display:flex;' +
      'align-items:center;gap:4px;max-width:calc(100vw - 24px);padding:4px 4px 4px 12px;' +
      'border-radius:999px;background:#b3261e;color:#fff;box-shadow:0 2px 8px rgba(0,0,0,.3);' +
      "font:600 13px/1.3 system-ui,-apple-system,'Segoe UI',sans-serif";
    var b = document.createElement('button');
    b.type = 'button';
    b.textContent = '⚠️ Något gick fel – skicka till Fixa';
    b.title = 'Öppnar AI-felfixaren med sidan och felet ifyllt. Inget skickas förrän du trycker Skicka där.';
    b.style.cssText = 'all:unset;cursor:pointer;padding:4px 2px';
    b.onclick = oppna;
    var x = document.createElement('button');
    x.type = 'button';
    x.textContent = '×';
    x.setAttribute('aria-label', 'Dölj');
    x.style.cssText = 'all:unset;cursor:pointer;padding:2px 9px;font-size:16px;border-radius:999px';
    x.onclick = function () { stangd = true; if (knapp) knapp.remove(); knapp = null; };
    knapp.appendChild(b);
    knapp.appendChild(x);
    document.body.appendChild(knapp);
  }

  function notera(typ, text, stack) {
    try {
      text = kort(text, 500);
      if (!text) return;
      var sista = fel[fel.length - 1];
      if (sista && sista.typ === typ && sista.text === text) return;   // samma fel igen
      fel.push({ tid: nu(), typ: typ, text: text, stack: kort(stack || '', 600) });
      if (fel.length > MAX_FEL) fel.shift();
      if (document.body) visa();
      else document.addEventListener('DOMContentLoaded', visa);
    } catch (e) { /* får aldrig störa sidan */ }
  }

  window.addEventListener('error', function (e) {
    // Resursfel (en bild som inte laddar) har inget meddelande — de är sällan problemet.
    if (!e || (!e.message && !e.error)) return;
    // "Script error." = ett skript från en annan domän kraschade och webbläsaren döljer allt.
    if (!e.error && /^Script error\.?$/i.test(e.message || '')) return;
    notera('Fel i sidan', e.message || String(e.error), e.error && e.error.stack);
  });

  window.addEventListener('unhandledrejection', function (e) {
    var r = e && e.reason;
    if (r && r.name === 'AbortError') return;
    notera('Fel i sidan', r && r.message ? r.message : String(r), r && r.stack);
  });

  window.addEventListener('fixa:fel', function (e) {
    var d = (e && e.detail) || {};
    notera(d.context || 'Fel', d.message, d.stack);
  });

  if (window.fetch) {
    var orig = window.fetch;
    window.fetch = function (input, init) {
      var url = '';
      try { url = typeof input === 'string' ? input : (input && input.url) || ''; } catch (e) { /* */ }
      var stig = kort(String(url).split('?')[0], 120);
      return orig.apply(this, arguments).then(function (svar) {
        if (svar && svar.status >= 500) notera('Serverfel', svar.status + ' från ' + stig);
        return svar;
      }, function (err) {
        if (!(err && err.name === 'AbortError')) {
          notera('Nätverksfel', (err && err.message ? err.message : 'anropet misslyckades') + ' (' + stig + ')');
        }
        throw err;
      });
    };
  }

  function felsida() {
    var m = document.querySelector('meta[name="fixa-fel"]');
    if (m) notera('Felsida', m.getAttribute('content') || 'Sidan svarade med ett fel');
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', felsida);
  else felsida();
})();
