/* Guidad rundtur för de serverrenderade sidorna (t.ex. /transkript i policy-tjänsten).
 *
 * Samma idé som React-komponenten GuidedTour.tsx, men utan ramverk: sidorna i policy är
 * vanlig HTML från Python. Filen serveras av forma-ui på samma domän (forma.formai.example),
 * så policy-sidorna kan använda den med en enda script-tagg.
 *
 * Använd så här i sidans HTML:
 *   <script>window.RUNDTUR = { id: 'transkript', mal: ['', '#kort', '#start', ...] };</script>
 *   <script defer src="/rundtur.js"></script>
 *   <button id="rundtur-start">Visa mig hur</button>
 *
 * `mal[i]` = CSS-selektor för steg i (tom sträng = centrerad bubbla utan spotlight).
 * Texten hämtas från /tours.json (samma fil som React-sidorna och röstinspelningen läser),
 * rösten från /tour-audio/<id>/tour-<i>.mp3 med webbläsarens taluppläsning som reserv.
 */
(function () {
  'use strict';

  var cfg = window.RUNDTUR;
  if (!cfg || !cfg.id) return;

  var steg = [];          // [{ titel, text, mal }]
  var i = 0;
  var spelar = true;
  var tyst = false;
  var ljud = null;
  var timer = null;
  var rot = null;         // overlay-elementet
  var matIntervall = null;

  /* ---------- röst ---------- */

  function svenskRost() {
    if (!('speechSynthesis' in window)) return null;
    var r = window.speechSynthesis.getVoices();
    var sv = r.filter(function (v) { return /^sv/i.test(v.lang); });
    var bengt = sv.filter(function (v) { return /bengt/i.test(v.name); });
    return bengt[0] || sv[0] || null;
  }

  function tala(text, klar) {
    if (!('speechSynthesis' in window) || tyst) {
      // Ingen röst → låt steget stå kvar en läsbar stund (≈ 2,7 ord/sekund).
      var ms = Math.min(9000, Math.max(2800, (text.split(/\s+/).length / 2.7) * 1000));
      timer = window.setTimeout(klar, ms);
      return;
    }
    window.speechSynthesis.cancel();
    var u = new SpeechSynthesisUtterance(text);
    var v = svenskRost();
    if (v) u.voice = v;
    u.lang = 'sv-SE';
    u.onend = klar;
    u.onerror = klar;
    window.speechSynthesis.speak(u);
  }

  function stoppaLjud() {
    if (ljud) { ljud.onended = null; ljud.onerror = null; ljud.pause(); ljud = null; }
  }

  function nollstall() {
    if (timer) { window.clearTimeout(timer); timer = null; }
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    stoppaLjud();
  }

  function berätta(idx, text, klar) {
    stoppaLjud();
    if (tyst) { tala(text, klar); return; }
    var a = new Audio('/tour-audio/' + cfg.id + '/tour-' + idx + '.mp3');
    ljud = a;
    a.onended = function () { if (ljud === a) { ljud = null; klar(); } };
    a.onerror = function () { if (ljud === a) { ljud = null; tala(text, klar); } };
    a.play().catch(function () { if (ljud === a) { ljud = null; tala(text, klar); } });
  }

  /* ---------- overlay ---------- */

  var CSS =
    '.rt-overlay{position:fixed;inset:0;z-index:9998;font-family:inherit}' +
    '.rt-hal{position:absolute;border-radius:14px;box-shadow:0 0 0 9999px rgba(20,10,15,.62);' +
    'transition:all .25s ease;pointer-events:none;outline:3px solid #fff;outline-offset:2px}' +
    '.rt-tack{position:absolute;inset:0;background:rgba(20,10,15,.62)}' +
    '.rt-bubbla{position:fixed;z-index:9999;max-width:min(30rem,92vw);background:#fff;color:#2b2126;' +
    'border-radius:16px;padding:18px 20px;box-shadow:0 18px 48px rgba(0,0,0,.32);line-height:1.5}' +
    '.rt-bubbla h3{margin:0 0 6px;font-size:17px;color:#8b1a4a}' +
    '.rt-bubbla p{margin:0;font-size:15px}' +
    '.rt-rad{display:flex;align-items:center;gap:8px;margin-top:14px}' +
    '.rt-rad button{border:1px solid #e7d3dc;background:#fff;color:#2b2126;border-radius:9px;' +
    'padding:6px 11px;font-size:14px;cursor:pointer;font-family:inherit}' +
    '.rt-rad button:hover{background:#fbeef3}' +
    '.rt-rad .rt-primar{background:#8b1a4a;border-color:#8b1a4a;color:#fff}' +
    '.rt-rad .rt-primar:hover{background:#71133c}' +
    '.rt-raknare{margin-left:auto;font-size:13px;color:#7c6b73;font-variant-numeric:tabular-nums}';

  function el(tagg, klass, text) {
    var e = document.createElement(tagg);
    if (klass) e.className = klass;
    if (text) e.textContent = text;
    return e;
  }

  function bygg() {
    var stil = el('style');
    stil.textContent = CSS;
    document.head.appendChild(stil);

    rot = el('div', 'rt-overlay');
    rot.setAttribute('role', 'dialog');
    rot.setAttribute('aria-modal', 'true');
    rot.setAttribute('aria-label', 'Guidad rundtur');
    rot.innerHTML = '<div class="rt-tack"></div><div class="rt-hal" hidden></div>';

    var b = el('div', 'rt-bubbla');
    b.innerHTML = '<h3></h3><p></p>';
    var rad = el('div', 'rt-rad');
    rad.appendChild(knapp('rt-bak', 'Föregående', function () { ga(i - 1); }));
    rad.appendChild(knapp('rt-paus', 'Pausa', function () {
      spelar = !spelar;
      this.textContent = spelar ? 'Pausa' : 'Spela';
      if (spelar) visa(i); else nollstall();
    }));
    rad.appendChild(knapp('rt-ljud', 'Ljud av', function () {
      tyst = !tyst;
      this.textContent = tyst ? 'Ljud på' : 'Ljud av';
      nollstall();
      if (spelar) visa(i);
    }));
    var raknare = el('span', 'rt-raknare');
    rad.appendChild(raknare);
    rad.appendChild(knapp('rt-nasta rt-primar', 'Nästa', function () { ga(i + 1); }));
    rad.appendChild(knapp('rt-stang', 'Avsluta', stang));
    b.appendChild(rad);

    document.body.appendChild(rot);
    document.body.appendChild(b);
    rot.querySelector('.rt-tack').addEventListener('click', stang);
    return b;
  }

  function knapp(klass, text, fn) {
    var k = el('button', klass, text);
    k.type = 'button';
    k.addEventListener('click', fn);
    return k;
  }

  var bubbla = null;

  /* ---------- placering ---------- */

  function placera() {
    var hal = rot.querySelector('.rt-hal');
    var mal = steg[i] && steg[i].mal ? document.querySelector(steg[i].mal) : null;
    // Tomma element (t.ex. resultatrutan innan något transkriberats) har ingen yta att
    // spotlighta — då visar vi en centrerad bubbla i stället för ett streck på skärmen.
    if (mal && (mal.offsetWidth < 8 || mal.offsetHeight < 8)) mal = null;
    if (!mal) {
      hal.hidden = true;
      bubbla.style.left = '50%';
      bubbla.style.top = '50%';
      bubbla.style.transform = 'translate(-50%,-50%)';
      return;
    }
    var r = mal.getBoundingClientRect();
    var pad = 8;
    hal.hidden = false;
    hal.style.top = (r.top - pad) + 'px';
    hal.style.left = (r.left - pad) + 'px';
    hal.style.width = (r.width + pad * 2) + 'px';
    hal.style.height = (r.height + pad * 2) + 'px';

    // Bubblan under målet om det får plats, annars ovanför.
    var bh = bubbla.offsetHeight || 160;
    var under = r.bottom + 16 + bh < window.innerHeight;
    bubbla.style.transform = 'none';
    bubbla.style.top = (under ? r.bottom + 16 : Math.max(12, r.top - bh - 16)) + 'px';
    var bredd = bubbla.offsetWidth || 420;
    var vanster = Math.min(Math.max(12, r.left), window.innerWidth - bredd - 12);
    bubbla.style.left = vanster + 'px';
  }

  /* ---------- körning ---------- */

  function visa(idx) {
    nollstall();
    i = idx;
    var s = steg[i];
    bubbla.querySelector('h3').textContent = s.titel;
    bubbla.querySelector('p').textContent = s.text;
    bubbla.querySelector('.rt-raknare').textContent = (i + 1) + ' / ' + steg.length;
    bubbla.querySelector('.rt-bak').disabled = i === 0;
    bubbla.querySelector('.rt-nasta').textContent = i === steg.length - 1 ? 'Klar' : 'Nästa';

    var mal = s.mal ? document.querySelector(s.mal) : null;
    if (mal && mal.scrollIntoView) mal.scrollIntoView({ behavior: 'smooth', block: 'center' });

    window.setTimeout(function () {
      placera();
      if (spelar) berätta(i, s.text, function () { if (spelar) ga(i + 1); });
    }, 380);
  }

  function ga(nasta) {
    nollstall();
    if (nasta >= steg.length) { stang(); return; }
    visa(Math.max(0, nasta));
  }

  function tangent(e) {
    if (e.key === 'Escape') stang();
    else if (e.key === 'ArrowRight') ga(i + 1);
    else if (e.key === 'ArrowLeft') ga(i - 1);
  }

  function stang() {
    nollstall();
    if (matIntervall) { window.clearInterval(matIntervall); matIntervall = null; }
    window.removeEventListener('keydown', tangent);
    window.removeEventListener('resize', placera);
    window.removeEventListener('scroll', placera, true);
    if (rot) { rot.remove(); rot = null; }
    if (bubbla) { bubbla.remove(); bubbla = null; }
  }

  function starta() {
    if (rot) return; // redan igång
    i = 0; spelar = true;
    bubbla = bygg();
    window.addEventListener('keydown', tangent);
    window.addEventListener('resize', placera);
    window.addEventListener('scroll', placera, true);
    matIntervall = window.setInterval(placera, 500); // följ med när sidan ändrar layout
    visa(0);
  }

  /* ---------- start ---------- */

  fetch('/tours.json')
    .then(function (r) { return r.json(); })
    .then(function (data) {
      var def = data[cfg.id];
      if (!def || !def.steg || !def.steg.length) return;
      var mal = cfg.mal || [];
      steg = def.steg.map(function (s, n) {
        return { titel: s.titel, text: s.text, mal: mal[n] || '' };
      });
      var k = document.getElementById(cfg.knappId || 'rundtur-start');
      if (k) {
        k.hidden = false;
        if (def.knapp && !k.dataset.behallText) k.textContent = def.knapp;
        k.addEventListener('click', starta);
      }
    })
    .catch(function () { /* rundturen är en bonus — sidan fungerar utan den */ });
})();
