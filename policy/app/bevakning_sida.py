from . import adresser
"""HTML för /bevakning (Fas 2). Serveras av routers/bevakning.py med with_nav().

All text från servern sätts med textContent — aldrig innerHTML — eftersom den kommer från
nyhetsrubriker och modellsvar vi inte kontrollerar. Länkar är redan filtrerade till
http(s) på servern (bevakning.saker_lank) och kontrolleras en gång till här.
"""

BEVAKNING_HTML = adresser.fyll(r"""<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Skapa — Omvärldsbevakning</title>
<style>
  :root{--navy:var(--ink);--teal:var(--accent);--teal-d:var(--accent-dk);--muted:var(--ink-2);
    --bg:var(--bris);--card:#fff;--ring:rgba(14,149,148,.30);--shadow:0 1px 2px rgba(12,45,72,.05),0 6px 18px rgba(12,45,72,.06);
    --soft:rgba(14,149,148,.07);--soft-line:rgba(14,149,148,.28)}
  *{box-sizing:border-box} html,body{margin:0}
  body{font-family:'Segoe UI',system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--ink);
    background:var(--bg);min-height:100vh;line-height:1.55;font-size:15px}
  a{color:var(--teal-d);text-decoration:none} a:hover{text-decoration:underline}
  .wrap{max-width:980px;margin:0 auto;padding:24px 16px 96px}
  h1{font-size:26px;line-height:1.2;margin:0;color:var(--navy);letter-spacing:-.01em}
  h2{font-size:19px;margin:0 0 4px;color:var(--navy)} h3{font-size:16px;margin:0 0 6px;color:var(--navy)}
  .muted{color:var(--muted)} .liten{font-size:13px} .dold{display:none !important}

  /* Sidhuvud */
  .topp{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap;margin:0 0 18px}
  .topp .lead{color:var(--muted);margin:4px 0 0;max-width:62ch}
  .badge{display:flex;flex-wrap:wrap;align-items:center;gap:4px 6px;font-size:12px;font-weight:700;letter-spacing:.06em;
    text-transform:uppercase;color:var(--teal-d);margin:0 0 6px}
  .badge .prick{width:7px;height:7px;border-radius:50%;background:var(--teal)}
  .badge span.info{font-weight:500;letter-spacing:0;text-transform:none;color:var(--muted);font-size:12.5px}

  /* Flikar */
  .tabs{display:flex;gap:2px;border-bottom:1px solid var(--line);margin:0 0 20px;overflow-x:auto;scrollbar-width:none}
  .tab{border:none;background:none;font:inherit;font-weight:600;color:var(--muted);padding:10px 14px;cursor:pointer;
    border-bottom:2px solid transparent;margin-bottom:-1px;white-space:nowrap}
  .tab:hover{color:var(--navy)}
  .tab[aria-selected="true"]{color:var(--navy);border-bottom-color:var(--teal)}
  .tab:focus-visible,.btn:focus-visible,.lista-rad:focus-visible{outline:none;box-shadow:0 0 0 3px var(--ring);border-radius:8px}

  /* Kort och knappar */
  .card{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);padding:20px;margin:0 0 14px}
  .card-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;margin:0 0 12px}
  .btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;border:1px solid transparent;cursor:pointer;font:inherit;
    font-weight:600;font-size:14px;color:#fff;background:var(--teal-d);padding:9px 16px;border-radius:9px;text-decoration:none;white-space:nowrap}
  .btn:hover{filter:brightness(1.08);text-decoration:none}
  .btn:disabled{opacity:.55;cursor:not-allowed}
  .btn.sek{background:#fff;color:var(--navy);border-color:var(--line)} .btn.sek:hover{border-color:var(--teal);filter:none}
  .btn.liten{padding:6px 11px;font-size:13px;border-radius:8px}
  .btn.fara{background:#fff;color:var(--tegel);border-color:var(--tegel-line)}
  .btn.text{background:none;border:none;color:var(--teal-d);padding:4px 2px}
  .knappar{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}
  .spin{display:inline-block;width:14px;height:14px;border:2.5px solid rgba(255,255,255,.5);border-top-color:#fff;
    border-radius:50%;animation:sp .8s linear infinite} .btn.sek .spin{border-color:var(--line);border-top-color:var(--teal)}
  @keyframes sp{to{transform:rotate(360deg)}}
  .fel{color:var(--tegel);background:var(--tegel-bg);border:1px solid var(--tegel-line);border-radius:10px;padding:10px 13px;margin:12px 0}
  .ok{background:var(--soft);border:1px solid var(--soft-line);border-radius:10px;padding:10px 13px;margin:12px 0}
  .tomt{text-align:center;padding:36px 16px} .tomt p{max-width:46ch;margin:6px auto 16px}

  /* Formulär */
  label{display:block;font-weight:600;font-size:14px;margin:14px 0 5px;color:var(--navy)}
  label .muted{font-weight:400}
  .hjalp{font-size:13px;color:var(--muted);margin:2px 0 6px}
  input[type=text],input[type=date],textarea,select{width:100%;padding:9px 11px;font:inherit;font-size:15px;color:var(--ink);
    border:1px solid var(--line);border-radius:9px;background:#fff}
  textarea{min-height:84px;resize:vertical}
  input:focus,textarea:focus,select:focus{outline:none;border-color:var(--teal);box-shadow:0 0 0 3px var(--ring)}
  input[type=range]{width:100%;accent-color:var(--teal-d)}
  .rad{display:flex;gap:8px;align-items:center;margin:0 0 6px}
  .rad input[type=text]{flex:1}
  .tva{display:grid;grid-template-columns:1fr 1fr;gap:0 18px}
  @media (max-width:640px){.tva{grid-template-columns:1fr}}
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:8px 14px}
  .val{display:flex;gap:8px;align-items:flex-start;font-size:14px;font-weight:400;margin:0;color:var(--ink)}
  .val input{margin-top:4px;accent-color:var(--teal-d)}
  .val.ruta{border:1px solid var(--line);border-radius:10px;padding:9px 11px;background:#fff}
  .val.ruta:has(input:checked){border-color:var(--soft-line);background:var(--soft)}

  /* Redigeraren */
  .stegnav{position:sticky;top:0;z-index:5;display:flex;gap:6px;overflow-x:auto;padding:10px 0;margin:0 0 6px;
    background:var(--bg);scrollbar-width:none}
  .stegnav a{font-size:13px;font-weight:600;color:var(--muted);border:1px solid var(--line);background:#fff;border-radius:999px;
    padding:5px 12px;white-space:nowrap} .stegnav a:hover{color:var(--navy);text-decoration:none;border-color:var(--teal)}
  .sektion{scroll-margin-top:60px}
  .sektion > h3{display:flex;align-items:center;gap:10px;font-size:17px}
  .sektion > h3 .nr{display:inline-flex;width:24px;height:24px;border-radius:50%;background:var(--navy);color:#fff;
    font-size:12.5px;align-items:center;justify-content:center;flex:none}
  .sektion > .hjalp{margin:0 0 4px 34px}
  .lage{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:10px 0 4px}
  @media (max-width:640px){.lage{grid-template-columns:1fr}}
  .lage label{margin:0;border:1.5px solid var(--line);border-radius:12px;padding:12px 14px;cursor:pointer;font-weight:400;background:#fff}
  .lage label b{display:block;color:var(--navy);font-size:15px}
  .lage label:has(input:checked){border-color:var(--teal);background:var(--soft)}
  .lage input{position:absolute;opacity:0;pointer-events:none}
  .actionbar{position:sticky;bottom:0;z-index:6;display:flex;gap:8px;flex-wrap:wrap;align-items:center;justify-content:flex-end;
    background:rgba(255,255,255,.96);backdrop-filter:blur(6px);border:1px solid var(--line);border-radius:14px;
    box-shadow:0 -4px 20px rgba(12,45,72,.08);padding:10px 14px;margin:6px 0 14px}
  .actionbar .muted{margin-right:auto}
  .hatt{border:1px solid var(--line);border-radius:10px;padding:10px;margin:0 0 8px;background:var(--bg)}
  .hatt textarea{min-height:56px;margin-top:6px}
  .behov{border:1px solid var(--line);border-radius:10px;padding:8px 10px;margin:0 0 8px;background:#fff}
  .behov input{margin:0 0 6px} .behov input:last-child{margin:0}
  details.mer{margin:8px 0 0} details.mer summary{cursor:pointer;font-size:13.5px;color:var(--teal-d);font-weight:600}

  /* Listan */
  .lista-rad{display:block;width:100%;text-align:left;font:inherit;color:inherit;cursor:pointer;background:var(--card);
    border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);padding:16px 18px;margin:0 0 10px}
  .lista-rad:hover{border-color:var(--teal)}
  .lista-rad .rubrikrad{display:flex;align-items:center;gap:10px;justify-content:space-between}
  .lista-rad h3{margin:0;font-size:16.5px}
  .lista-rad .meta{font-size:13px;color:var(--muted);margin:4px 0 0}
  .status{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;font-weight:600;color:var(--muted);white-space:nowrap}
  .status::before{content:"";width:8px;height:8px;border-radius:50%;background:#b5bcc4}
  .status.pa{color:var(--teal-d)} .status.pa::before{background:#1aa36a}
  .chips{margin:8px 0 0;display:flex;flex-wrap:wrap;gap:6px}
  .chip{display:inline-block;border-radius:999px;padding:2px 9px;font-size:12px;font-weight:600;
    background:var(--bg);border:1px solid var(--line);color:var(--muted)}
  .chip.pa{background:var(--soft);color:var(--teal-d);border-color:var(--soft-line)}

  /* Detaljvyn */
  .detalj-head{display:flex;justify-content:space-between;align-items:flex-start;gap:14px;flex-wrap:wrap;margin:0 0 4px}
  .tillbaka{font-size:13.5px;font-weight:600;display:inline-block;margin:0 0 8px}
  .dtabs{display:flex;gap:2px;border-bottom:1px solid var(--line);margin:14px 0 16px;overflow-x:auto;scrollbar-width:none}

  /* Träffar och analyser */
  .post{border-top:1px solid var(--line);padding:12px 0;display:flex;gap:12px}
  .post:first-child{border-top:none}
  .poang{flex:none;width:52px;height:28px;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:13.5px;
    color:var(--teal-d);background:var(--soft);border-radius:8px}
  .post.under .poang,.post.ej .poang{color:var(--muted);background:var(--bg)}
  .post .titel{font-weight:600}
  .post.under,.post.ej{opacity:.78}
  .tumme{border:1px solid var(--line);background:#fff;border-radius:8px;cursor:pointer;padding:2px 8px;font-size:15px}
  .tumme[aria-pressed="true"]{background:var(--navy);border-color:var(--navy)}
  .panel{font-size:13px;background:var(--bg);border-radius:8px;padding:6px 10px;margin:6px 0 0}
  .panel div{margin:2px 0}
  .sammanf{border-left:4px solid var(--teal);background:var(--soft);border-radius:8px;padding:10px 12px;margin:0 0 14px;font-size:14px}
  .ide{border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin:0 0 12px}
  .ide p{margin:4px 0;font-size:14px}
  .tema{margin:0 0 14px} .tema p{margin:4px 0}
  .kallista{font-size:13px;color:var(--muted);padding-left:20px}
  .punkt{border:1px solid var(--line);border-radius:12px;padding:14px;margin:0 0 14px}
  .punkt h3{margin:0 0 6px}
  .kalla-orig{border-left:3px solid var(--line);padding:6px 10px;margin:6px 0;font-size:14px}
  .kalla-orig .utdrag{color:var(--ink);margin:4px 0 0}
  .beslut-klart{background:var(--soft);border:1px solid var(--soft-line);border-radius:10px;padding:10px 12px;margin:10px 0 0;font-size:14px}
  .beslut-form{background:var(--bg);border-radius:10px;padding:12px;margin:10px 0 0}
  .tal{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin:16px 0}
  .tal div{border:1px solid var(--line);border-radius:12px;padding:10px 12px;background:#fff}
  .tal b{display:block;font-size:24px;color:var(--navy);line-height:1.2}
  .tal span{font-size:12.5px;color:var(--muted)}
  .tal .varn b{color:var(--tegel)}
  .stapel{display:flex;height:14px;border-radius:7px;overflow:hidden;background:var(--line);margin:6px 0 4px}
  .stapel i{display:block;height:100%}
  table.logg{border-collapse:collapse;width:100%;font-size:13px}
  table.logg th,table.logg td{border-bottom:1px solid var(--line);padding:7px 8px;text-align:left;vertical-align:top}
  table.logg th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
  @media print{.tabs,.dtabs,.ej-utskrift,.topp,nav,header,.actionbar{display:none !important}
    .card{box-shadow:none;border:none} body{background:#fff}}
</style></head>
<body>
<main class="wrap">
  <div class="topp">
    <div>
      <div class="badge"><span class="prick"></span><span style="white-space:nowrap">Öppen del</span>
        <span class="info">· bara publika källor, inga personuppgifter · AI:n är en molnmodell</span></div>
      <h1>Omvärldsbevakning</h1>
      <p class="lead">Håll koll på det som rör din verksamhet. AI:n sållar varje morgon och skickar det viktigaste till dig.</p>
    </div>
    <button class="btn" id="ny-knapp">+ Ny bevakning</button>
  </div>

  <div class="tabs" role="tablist" aria-label="Omvärldsbevakning">
    <button class="tab" role="tab" data-vy="mina" aria-selected="true">Bevakningar</button>
    <button class="tab" role="tab" data-vy="fraga" aria-selected="false">Fråga</button>
    <button class="tab" role="tab" data-vy="rapport" aria-selected="false">Snabbrapport</button>
    <button class="tab" role="tab" data-vy="ledning" aria-selected="false">Ledningsrapport</button>
    <button class="tab dold" role="tab" data-vy="forvaltning" aria-selected="false" id="flik-forvaltning">Förvaltning</button>
  </div>

  <div id="globalfel" class="fel dold"></div>

  <!-- EN BEVAKNING: huvud och flikar (gäller träffar, analyser, idéer, nyhetsbrev, inställningar) -->
  <div id="detalj" class="dold">
    <a href="#" class="tillbaka" id="d-tillbaka">← Alla bevakningar</a>
    <div class="detalj-head">
      <div>
        <h2 id="d-namn" style="font-size:22px"></h2>
        <div class="muted liten" id="d-meta"></div>
      </div>
      <div class="knappar ej-utskrift" style="margin:0">
        <button class="btn sek liten" id="d-prov">Skicka ett prov till mig</button>
        <button class="btn fara liten" id="d-ta-bort">Ta bort</button>
      </div>
    </div>
    <div id="d-pm"></div>
    <div class="dtabs" role="tablist" aria-label="Bevakningen">
      <button class="tab" role="tab" data-d="traffar">Träffar</button>
      <button class="tab" role="tab" data-d="cykler">Analyser och beslut</button>
      <button class="tab" role="tab" data-d="ideer" id="d-flik-ideer">Projektidéer</button>
      <button class="tab" role="tab" data-d="brev">Nyhetsbrev</button>
      <button class="tab" role="tab" data-d="installningar" id="d-flik-inst">Inställningar</button>
    </div>
  </div>

  <!-- MINA -->
  <section id="v-mina">
    <div id="mina-lista"><p class="muted">Hämtar…</p></div>
  </section>

  <!-- NY / INSTÄLLNINGAR -->
  <section id="v-ny" class="dold">
    <div id="ny-huvud">
      <a href="#" class="tillbaka" id="ny-tillbaka">← Alla bevakningar</a>
      <h2 style="font-size:22px;margin:0 0 14px">Ny bevakning</h2>
    </div>
    <div class="card" id="steg1">
      <h3>Beskriv vad du vill hålla koll på</h3>
      <p class="hjalp">Vem är du, vad ansvarar du för och vad vill du inte missa? AI:n föreslår namn, frågor och källor — du ändrar sedan fritt.</p>
      <textarea id="beskriv" placeholder="Till exempel: Jag är verksamhetsutvecklare inom äldreomsorgen och vill veta vad andra kommuner gör med välfärdsteknik och AI, och vilka nya regler som är på väg."></textarea>
      <div class="knappar">
        <button class="btn" id="foresla">Föreslå frågor och källor</button>
        <button class="btn sek" id="sjalv">Fyll i själv</button>
      </div>
      <div id="steg1-fel" class="fel dold"></div>
    </div>

    <div class="dold" id="steg2">
      <h2 id="steg2-rubrik" class="dold"></h2>
      <nav class="stegnav" aria-label="Avsnitt">
        <a href="#s-innehall">1 Innehåll</a><a href="#s-kallor">2 Källor</a><a href="#s-urval">3 Urval och granskning</a>
        <a href="#s-analys">4 Analys</a><a href="#s-leverans">5 Leverans</a><a href="#s-team">6 Team</a>
      </nav>

      <div class="card sektion" id="s-innehall">
        <h3><span class="nr">1</span>Vad ska bevakas?</h3>
        <p class="hjalp">Namnet syns i mejlen. Meningen om vem bevakningen är till för hjälper AI:n att bedöma vad som är viktigt.</p>
        <div class="tva">
          <div><label for="f-namn">Namn</label><input type="text" id="f-namn" maxlength="80"></div>
          <div><label for="f-besk">Till vem? <span class="muted">— en mening</span></label>
            <input type="text" id="f-besk" maxlength="500" placeholder="t.ex. verksamhetsutvecklare inom äldreomsorgen"></div>
        </div>
        <label>Vad vill du hitta?</label>
        <div class="lage" role="radiogroup">
          <label><input type="radio" name="lage" value="fragor" checked><b>Nyheter och signaler om ett ämne</b>
            <span class="muted liten">Du skriver bevakningsfrågor — AI:n bedömer varje nyhet mot dem.</span></label>
          <label><input type="radio" name="lage" value="behov"><b>Finansiering till våra behov</b>
            <span class="muted liten">Behov ur t.ex. en verksamhetsplan matchas mot utlysningar och blir projektidéer.</span></label>
        </div>
        <div id="f-fragor-ruta">
          <label>Bevakningsfrågor <span class="muted">— 1 till 5</span></label>
          <div id="f-fragor"></div>
          <button class="btn sek liten" id="ny-fraga">+ Fråga</button>
        </div>
        <div id="f-behov-ruta" class="dold">
          <label for="f-dok">Hämta behov ur ett dokument <span class="muted">— valfritt</span></label>
          <p class="hjalp">PDF eller Word, ett publikt dokument. Det sparas inte — namn, e-post och telefonnummer tas bort innan AI:n läser.</p>
          <div class="rad"><input type="file" id="f-dok" accept=".pdf,.docx,.odt,.txt">
            <button class="btn sek liten" id="las-dok">Hitta behov</button></div>
          <div id="dok-besked"></div>
          <div id="dok-forslag"></div>
          <label>Behov <span class="muted">— högst 8. Behovsägaren får projektidéerna; tomt = du.</span></label>
          <div id="f-behov"></div>
          <button class="btn sek liten" id="ny-behov">+ Behov</button>
          <label class="val" style="margin-top:12px"><input type="checkbox" id="f-ideer" checked> Skriv projektidéer och mejla dem till behovsägaren</label>
          <p class="hjalp" id="f-fragor-behov">Tips: välj källan <b>Vinnova (öppna utlysningar)</b> under Källor.</p>
        </div>
      </div>

      <div class="card sektion" id="s-kallor">
        <h3><span class="nr">2</span>Källor</h3>
        <p class="hjalp">Var ska AI:n leta? Kontrollerade källor är provade; nyhetssökningar fungerar som i Google News.</p>
        <label>Kontrollerade källor</label>
        <div class="grid" id="f-katalog"></div>
        <label>Nyhetssökningar <span class="muted">— 2–4 ord per sökning</span></label>
        <div id="f-nyheter"></div>
        <button class="btn sek liten" id="ny-nyhet">+ Sökning</button>
        <label for="f-forsk">Forskning <span class="muted">— sökord på engelska, valfritt</span></label>
        <input type="text" id="f-forsk" maxlength="150" placeholder="t.ex. welfare technology elderly care">
        <label for="f-egen-url">Egna källor <span class="muted">— RSS-flöde, blogg (t.ex. Substack), nyhetsbrevsarkiv eller en webbsida med nyheter</span></label>
        <div id="f-egna"></div>
        <div class="rad"><input type="text" id="f-egen-url" maxlength="500" autocomplete="off" spellcheck="false"
          placeholder="Klistra in en adress, t.ex. https://exempel.substack.com eller https://www.exempel.se/nyheter">
          <button class="btn sek liten" id="prova-egen">Prova</button></div>
        <div id="egen-besked"></div>
        <p class="hjalp">Plattformen tar själv reda på om adressen har ett RSS-flöde eller en lista med nyheter, och visar vad den hittar
          innan du lägger till den. LinkedIn och andra sociala medier går inte att bevaka.</p>
        <label>Nyhetsbrev via e-post</label>
        <p class="hjalp" style="margin-top:0">Bevakningen kan få en egen e-postadress. Prenumerera på nyhetsbrev med den, så delas
          varje utskick upp i artiklar som AI:n bedömer som allt annat. E-postadresser och telefonnummer i breven tas bort.</p>
        <div id="f-inkorg"></div>
      </div>

      <div class="card sektion" id="s-urval">
        <h3><span class="nr">3</span>Urval och granskning</h3>
        <p class="hjalp">Hur viktigt måste något vara för att du ska få det? Allt som sållas bort finns kvar under "Visa dolda".</p>
        <label for="f-troskel">Tröskel <span class="muted" id="f-troskel-varde"></span></label>
        <input type="range" id="f-troskel" min="40" max="95" step="5" value="70">
        <div class="hjalp">Lägre = fler träffar och mer brus. Högre = färre men säkrare.</div>
        <label>Granskningspanel <span class="muted">— valfritt</span></label>
        <p class="hjalp" style="margin-top:0">Låt 1–3 AI-modeller med olika roller (hattar) läsa dagens träffar innan de skickas.
          Panelen läser originaltexten; varje hatt är ett AI-anrop per körning.</p>
        <div id="f-hattar"></div>
        <select id="f-hattmall" style="width:auto"><option value="">+ Lägg till en hatt…</option></select>
        <div class="dold" id="f-panel-val">
          <label for="f-regel">Vad får panelen bestämma?</label>
          <select id="f-regel">
            <option value="kommentar">Hattarna kommenterar — urvalet bestämmer</option>
            <option value="snitt">Snittet av urvalet och hattarna avgör</option>
            <option value="majoritet">Skickas bara om minst hälften av hattarna håller med</option>
          </select>
          <label class="val" style="margin-top:10px"><input type="checkbox" id="f-sammanfatta" checked> Skriv en sammanfattning av dagen överst i mejlet</label>
        </div>
      </div>

      <div class="card sektion" id="s-analys">
        <h3><span class="nr">4</span>Analys och beslut</h3>
        <p class="hjalp">En sammanställning av perioden som du tar ställning till: agera, bevaka vidare eller ingen åtgärd.</p>
        <div class="tva">
          <div><label for="f-mall">Analysmall</label>
            <select id="f-mall">
              <option value="">Ingen analys — bara dagliga träffar</option>
              <option value="trendsyntes">Trendsyntes — mönster, starka och svaga signaler</option>
              <option value="signalkort">Signalkort — de viktigaste enskilda signalerna</option>
              <option value="pestel">PESTEL — politik, ekonomi, socialt, teknik, miljö, juridik</option>
              <option value="swot">SWOT — möjligheter och hot för organisationen</option>
              <option value="konsekvens">Konsekvensanalys — vad det betyder för verksamheterna</option>
              <option value="framsyn">Framsyn — drivkrafter, osäkerheter och scenarier</option>
              <option value="aktorer">Aktörsanalys — vilka rör sig, och åt vilket håll</option>
              <option value="egen">Egen instruktion</option>
            </select></div>
          <div><label for="f-cykel">Hur ofta?</label>
            <select id="f-cykel"><option value="veckovis">Varje vecka (måndag)</option><option value="manadsvis">Varje månad (den 1:a)</option></select></div>
        </div>
        <textarea id="f-instruktion" class="dold" style="margin-top:10px" maxlength="1000" placeholder="Vad ska analysen göra? T.ex. 'Jämför med organisationens digitaliseringsstrategi och peka ut vad vi borde pröva.'"></textarea>
      </div>

      <div class="card sektion" id="s-leverans">
        <h3><span class="nr">5</span>Leverans</h3>
        <p class="hjalp">När och till vem. Bara adresser i organisationen (@[[MEJLDOMAN]]).</p>
        <div class="tva">
          <div><label for="f-kadens">Hur ofta?</label>
            <select id="f-kadens">
              <option value="vardagar">Vardagar kl 06:30</option>
              <option value="dagligen">Varje dag kl 06:30</option>
              <option value="veckovis">En gång i veckan (måndag)</option>
            </select></div>
          <div><label for="f-direkt">Direktnotis</label>
            <select id="f-direkt">
              <option value="0">Av — allt kommer i morgonens utskick</option>
              <option value="95">Direkt vid minst 95 % relevans</option>
              <option value="90">Direkt vid minst 90 % relevans</option>
              <option value="85">Direkt vid minst 85 % relevans</option>
            </select></div>
        </div>
        <label>Mottagare <span class="muted">— välj vad var och en ska få</span></label>
        <div id="f-mott"></div>
        <button class="btn sek liten" id="ny-mott">+ Mottagare</button>
        <details class="mer" id="f-teams-ruta">
          <summary>Teams-kanal (valfritt)</summary>
          <p class="hjalp">Träffarna och analyserna postas också i en kanal. <span id="f-teams-status"></span></p>
          <input type="text" id="f-teams" maxlength="1000" autocomplete="off" spellcheck="false"
            placeholder="https://…logic.azure.com/workflows/…  eller  https://…powerplatform.com/…">
          <details class="liten" style="margin:6px 0"><summary>Så skapar du adressen (2 minuter)</summary>
            <ol style="margin:6px 0;padding-left:20px">
              <li>Gå till kanalen i Teams och klicka på <b>···</b> → <b>Arbetsflöden</b> (Workflows).</li>
              <li>Välj mallen <b>"Post to a channel when a webhook request is received"</b>.</li>
              <li>Ge flödet ett namn, välj team och kanal och klicka <b>Lägg till arbetsflöde</b>.</li>
              <li>Kopiera adressen hit och tryck <b>Skicka provmeddelande</b>.</li>
            </ol>
            Adressen fungerar som en nyckel till kanalen: den sparas på servern och visas aldrig igen här.
          </details>
          <div class="rad" style="flex-wrap:wrap;margin-top:6px">
            <button class="btn sek liten" id="teams-prova">Skicka provmeddelande</button>
            <label class="val dold" id="f-teams-bort-rad"><input type="checkbox" id="f-teams-bort"> Koppla bort Teams</label>
          </div>
          <div id="teams-besked"></div>
        </details>
      </div>

      <div class="card sektion" id="s-team">
        <h3><span class="nr">6</span>Team och status</h3>
        <p class="hjalp">Medägare kan se, ändra och besluta som du. Bara ägaren ändrar listan och kan ta bort bevakningen.</p>
        <div id="f-med"></div>
        <button class="btn sek liten" id="ny-med">+ Medägare</button>
        <div class="hjalp dold" id="f-med-info">Bara ägaren kan ändra vilka som är medägare.</div>
        <label class="val ruta" style="margin-top:14px"><input type="checkbox" id="f-aktiv" checked>
          <span><b>Aktiv</b><br><span class="muted liten">Körs varje morgon. Avbocka för att pausa utan att ta bort.</span></span></label>
      </div>

      <div id="steg2-fel" class="fel dold"></div>
      <div id="prov" class="card dold"></div>
      <div class="actionbar">
        <span class="muted liten">Provkör för att se vad du skulle få — inget skickas.</span>
        <button class="btn sek" id="avbryt">Avbryt</button>
        <button class="btn sek" id="provkor">Provkör</button>
        <button class="btn" id="spara">Spara</button>
      </div>
    </div>
  </section>

  <!-- TRÄFFAR -->
  <section id="v-traffar" class="dold">
    <div class="card">
      <div class="card-head">
        <div><h3>Träffar</h3><div class="muted liten" id="t-info"></div></div>
        <div class="knappar" style="margin:0">
          <label class="val" style="align-items:center"><input type="checkbox" id="t-dolda" style="margin:0"> Visa dolda</label>
          <a class="btn sek liten" id="t-csv" href="#" title="Träffar och dolda det senaste halvåret">Ladda ner (CSV)</a>
        </div>
      </div>
      <p class="hjalp">👍 och 👎 lär bevakningen vad som är relevant — de följer med som exempel nästa morgon.</p>
      <div id="t-lista"></div>
    </div>
  </section>

  <!-- PROJEKTIDÉER -->
  <section id="v-ideer" class="dold">
    <div class="card">
      <h3>Projektidéer</h3>
      <p class="hjalp">Det senaste halvåret: AI-förslag ur utlysningar som passar behoven. Läs alltid utlysningen innan ni går vidare.</p>
      <div id="i-lista"></div>
    </div>
  </section>

  <!-- ANALYSER (cykler) -->
  <section id="v-cykler" class="dold">
    <div class="card">
      <div class="card-head">
        <div><h3>Analyser och beslut</h3><div class="muted liten" id="c-info"></div></div>
        <div class="knappar" style="margin:0">
          <button class="btn liten" id="c-nu">Gör analys nu</button>
          <button class="btn sek liten" id="c-logg">Beslutslogg</button>
        </div>
      </div>
      <p class="hjalp">Analyser och beslut sparas och raderas inte — de kan vara allmänna handlingar. Beslutsloggen går att ladda ner för diarieföring.</p>
      <div id="c-fel" class="fel dold"></div>
      <div id="c-lista"></div>
    </div>
  </section>

  <!-- EN ANALYS -->
  <section id="v-cykel" class="dold">
    <div class="card">
      <a href="#" class="tillbaka" id="k-tillbaka">← Alla analyser</a>
      <h3 id="k-rubrik"></h3><div class="muted liten" id="k-info"></div>
      <p id="k-sammanfattning"></p>
      <p class="muted liten" id="k-saknas"></p>
      <div id="k-punkter"></div>
    </div>
  </section>

  <!-- BESLUTSLOGG -->
  <section id="v-logg" class="dold">
    <div class="card">
      <a href="#" class="tillbaka" id="l-tillbaka">← Alla analyser</a>
      <div class="card-head">
        <div><h3>Beslutslogg</h3><div class="muted liten">Alla beslut, nyast först.</div></div>
        <a class="btn sek liten" id="l-csv" href="#">Ladda ner (CSV)</a>
      </div>
      <div id="l-lista" style="overflow-x:auto"></div>
    </div>
  </section>

  <!-- NYHETSBREV -->
  <section id="v-brev" class="dold">
    <div class="card">
      <h3>Nyhetsbrev</h3>
      <p class="hjalp">AI:n skriver ett utkast ur bevakningens träffar — du läser, ändrar och skickar själv vidare.
        Länkarna kommer alltid från källorna, aldrig från AI:n.</p>
      <div class="tva">
        <div><label for="b-dagar">Period</label><select id="b-dagar"><option value="7">Senaste veckan</option>
          <option value="14" selected>Senaste två veckorna</option><option value="30">Senaste månaden</option></select></div>
        <div><label for="b-ton">Ton</label><select id="b-ton"><option value="saklig">Saklig</option><option value="lattsam">Lättsam</option>
          <option value="ledning">För en ledningsgrupp</option></select></div>
        <div><label for="b-antal">Antal puffar</label><select id="b-antal"><option value="3">3</option><option value="5" selected>5</option>
          <option value="8">8</option></select></div>
        <div><label for="b-malgrupp">Vem läser?</label>
          <input type="text" id="b-malgrupp" maxlength="200" placeholder="t.ex. chefer inom äldreomsorgen"></div>
      </div>
      <label class="val" style="margin-top:12px"><input type="checkbox" id="b-beslut" checked> Ta med periodens beslut</label>
      <div class="knappar"><button class="btn" id="b-skriv">Skriv utkast</button></div>
      <div id="b-fel" class="fel dold"></div>
      <div id="b-sparade"></div>
    </div>
    <div class="card dold" id="b-redigera">
      <h3>Redigera utkastet</h3>
      <label for="b-rubrik">Rubrik</label><input type="text" id="b-rubrik" maxlength="200">
      <label for="b-ingress">Ingress</label><textarea id="b-ingress" maxlength="1500"></textarea>
      <div id="b-val"></div>
      <label>Puffar <span class="muted">— ändra ordning, text eller ta bort</span></label>
      <div id="b-puffar"></div>
      <div id="b-beslutlista"></div>
      <label for="b-avslut">Avslutning</label><input type="text" id="b-avslut" maxlength="500">
      <div class="knappar">
        <button class="btn" id="b-forhand">Förhandsgranska</button>
        <button class="btn sek" id="b-kopiera">Kopiera till Outlook</button>
        <button class="btn sek" id="b-ladda">Ladda ner (HTML)</button>
        <button class="btn sek" id="b-spara">Spara utkast</button>
        <button class="btn sek" id="b-mejla">Mejla till mig</button>
      </div>
      <div id="b-besked"></div>
      <iframe id="b-forhandsvisning" class="dold" sandbox="" title="Förhandsvisning av nyhetsbrevet"
        style="width:100%;min-height:600px;border:1px solid var(--line);border-radius:12px;margin-top:14px;background:#fff"></iframe>
    </div>
  </section>

  <!-- FRÅGA BEVAKNINGEN -->
  <section id="v-fraga" class="dold">
    <div class="card">
      <h2>Fråga dina bevakningar</h2>
      <p class="hjalp">Fråga allt bevakningarna samlat in det senaste halvåret — även det som sållades bort — och analyserna
        och besluten. Svaret bygger bara på det underlaget och visar källorna.</p>
      <div class="tva">
        <div><label for="q-profil">Bevakning</label><select id="q-profil"></select></div>
        <div></div>
      </div>
      <label for="q-fraga">Fråga</label>
      <div class="rad"><input type="text" id="q-fraga" maxlength="500" placeholder="t.ex. Vad gör andra kommuner med AI i hemtjänsten?">
        <button class="btn" id="q-kor">Fråga</button></div>
      <div id="q-fel" class="fel dold"></div>
      <div id="q-ut"></div>
    </div>
  </section>

  <!-- SNABBRAPPORT -->
  <section id="v-rapport" class="dold">
    <div class="card">
      <h2>Snabbrapport</h2>
      <p class="hjalp">En engångslägesbild om ett ämne utan att bygga en bevakning. Bygger på nyhetsrubriker på svenska och
        engelska — rapporten säger själv var underlaget inte räcker.</p>
      <div class="tva">
        <div><label for="r-amne">Ämne</label><input type="text" id="r-amne" maxlength="200" placeholder="t.ex. AI i skolan"></div>
        <div><label for="r-dagar">Period</label>
          <select id="r-dagar"><option value="7">Senaste veckan</option><option value="14">Senaste två veckorna</option>
            <option value="30" selected>Senaste månaden</option><option value="90">Senaste tre månaderna</option></select></div>
      </div>
      <div class="knappar"><button class="btn" id="r-kor">Skriv rapport</button></div>
      <div id="r-fel" class="fel dold"></div>
      <div id="r-ut"></div>
    </div>
  </section>

  <!-- LEDNINGSRAPPORT -->
  <section id="v-ledning" class="dold">
    <div class="card">
      <div class="card-head">
        <div><h2 id="lr-rubrik">Ledningsrapport</h2>
          <div class="muted liten" id="lr-info">Vad bevakningen ledde till: träffar, beslut och uppföljning. Ren statistik — ingen AI.</div></div>
        <div class="knappar ej-utskrift" style="margin:0">
          <a class="btn sek liten" id="lr-csv" href="#">Ladda ner (CSV)</a>
          <button class="btn sek liten" id="lr-skriv">Skriv ut</button>
          <button class="btn sek liten" id="lr-mejla">Mejla till mig</button>
        </div>
      </div>
      <div class="tva ej-utskrift">
        <div><select id="lr-period" aria-label="Period"></select></div>
        <div><select id="lr-profil" aria-label="Bevakning"></select></div>
      </div>
      <div id="lr-fel" class="fel dold"></div>
      <div id="lr-ut"></div>
    </div>
  </section>

  <!-- FÖRVALTNING (admin) -->
  <section id="v-forvaltning" class="dold">
    <div class="card">
      <h2>Förvaltning</h2>
      <p class="hjalp">Alla bevakningar i tjänsten: ägare, senaste körning, larm, leveransfel och källor som slutat svara.</p>
      <div id="fv-fel" class="fel dold"></div>
      <div id="fv-ut"><p class="muted">Hämtar…</p></div>
    </div>
  </section>
</main>

<script>
(() => {
  const $ = (id) => document.getElementById(id);
  let START = null, REDIGERAR = null, TRAFFAR = null;

  // Allt skapas med textContent — rubriker och modellsvar är inte betrodda.
  function el(tag, attrs, ...barn) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
    }
    for (const b of barn) if (b != null) e.append(b instanceof Node ? b : document.createTextNode(String(b)));
    return e;
  }
  // replaceChildren skriver ut null som texten "null" — filtrera bort tomma delar först.
  const fyll = (e, ...barn) => e.replaceChildren(...barn.filter(b => b != null));
  const st = (n, en, fler) => `${n} ${n === 1 ? en : fler}`;
  const lank = (u, text) => /^https?:\/\//i.test(u || '') ? el('a', {href: u, target: '_blank', rel: 'noopener noreferrer', text}) : el('span', {text});
  function visaFel(id, msg) { const e = $(id); e.textContent = msg || ''; e.classList.toggle('dold', !msg); }

  async function api(vag, metod = 'GET', data) {
    const r = await fetch('/bevakning/api' + vag, {method: metod, credentials: 'same-origin',
      headers: data ? {'Content-Type': 'application/json'} : {}, body: data ? JSON.stringify(data) : undefined});
    let j = null; try { j = await r.json(); } catch (_) {}
    if (!r.ok) throw new Error((j && j.detail) ? (typeof j.detail === 'string' ? j.detail : 'Ogiltiga uppgifter.') : `Fel (${r.status})`);
    return j;
  }
  async function medSpinn(knapp, fn) {
    const text = knapp.textContent; knapp.disabled = true; knapp.textContent = ''; knapp.append(el('span', {class: 'spin'}), ' Arbetar…');
    try { return await fn(); } finally { knapp.disabled = false; knapp.textContent = text; }
  }

  // ---- flikar
  // Vyerna som hör till EN bevakning visas under bevakningens huvud och flikar (#detalj).
  const PROFILVY = {traffar: 'traffar', ideer: 'ideer', cykler: 'cykler', cykel: 'cykler', logg: 'cykler', brev: 'brev'};
  let AKTIV = null;      // den öppna bevakningen
  function vy(namn) {
    for (const v of ['mina', 'ny', 'traffar', 'ideer', 'fraga', 'rapport', 'ledning', 'forvaltning', 'brev', 'cykler', 'cykel', 'logg']) $('v-' + v).classList.toggle('dold', v !== namn);
    const iProfil = !!AKTIV && (namn in PROFILVY || (namn === 'ny' && REDIGERAR));
    $('detalj').classList.toggle('dold', !iProfil);
    $('ny-huvud').classList.toggle('dold', namn === 'ny' && !!REDIGERAR);
    const dflik = namn === 'ny' ? 'installningar' : PROFILVY[namn];
    document.querySelectorAll('.dtabs .tab').forEach(f => f.setAttribute('aria-selected', String(f.dataset.d === dflik)));
    const topp = (namn in PROFILVY || namn === 'ny') ? 'mina' : namn;
    document.querySelectorAll('.tabs .tab').forEach(f => f.setAttribute('aria-selected', String(f.dataset.vy === topp)));
    visaFel('globalfel', '');
    window.scrollTo({top: 0});
  }
  document.querySelectorAll('.tabs .tab').forEach(f => f.addEventListener('click', () => {
    AKTIV = null;
    if (f.dataset.vy === 'fraga') visaFraga(''); else if (f.dataset.vy === 'ledning') visaLedning(); else if (f.dataset.vy === 'forvaltning') visaForvaltning(); else vy(f.dataset.vy);
  }));
  $('ny-knapp').onclick = () => { AKTIV = null; nyBevakning(); };
  $('ny-tillbaka').onclick = (e) => { e.preventDefault(); AKTIV = null; vy('mina'); };
  $('d-tillbaka').onclick = (e) => { e.preventDefault(); AKTIV = null; vy('mina'); laddaMina(); };

  // ---- en bevakning: huvud, flikar och åtgärder
  function hittaProfil(pid) { return ((START && START.profiler) || []).find(p => p.id === pid) || null; }
  function satsAktiv(p) {
    AKTIV = p;
    $('d-namn').textContent = p.namn;
    const senast = p.senast && p.senast.tid
      ? `senast ${p.senast.tid.slice(0, 10)}: ${st(p.senast.traffar ?? 0, 'träff', 'träffar')} av ${p.senast.bedomda ?? 0}`
      : 'har inte körts än';
    $('d-meta').textContent = [p.aktiv ? 'Aktiv' : 'Pausad', KADENS[p.kadens] || p.kadens, st((p.kallor || []).length, 'källa', 'källor'),
      senast, p.roll === 'medagare' ? `du är medägare · ägare ${p.agare}` : ''].filter(Boolean).join(' · ');
    const egen = p.ursprung === 'egen';
    $('d-flik-inst').classList.toggle('dold', !egen);
    $('d-flik-ideer').classList.toggle('dold', !(p.behov && p.behov.length));
    $('d-ta-bort').classList.toggle('dold', !egen || p.roll === 'medagare');
    fyll($('d-pm'));
  }
  function oppnaProfil(p, flik) {
    if (!p) return;
    satsAktiv(p);
    ({traffar: () => visaTraffar(p.id), cykler: () => visaCykler(p.id), ideer: () => visaIdeer(p),
      brev: () => visaBrev(p), installningar: () => redigera(p)}[flik || 'traffar'])();
  }
  document.querySelectorAll('.dtabs .tab').forEach(f => f.addEventListener('click', () => oppnaProfil(AKTIV, f.dataset.d)));
  $('d-prov').onclick = (ev) => AKTIV && provmejl(AKTIV.id, ev.currentTarget);
  $('d-ta-bort').onclick = () => AKTIV && taBort(AKTIV);

  // ---- mina bevakningar
  const KADENS = {dagligen: 'varje dag', vardagar: 'vardagar', veckovis: 'måndagar'};
  const MALLNAMN = {trendsyntes: 'Trendsyntes', signalkort: 'Signalkort', pestel: 'PESTEL', swot: 'SWOT',
    konsekvens: 'Konsekvensanalys', framsyn: 'Framsyn', aktorer: 'Aktörsanalys', egen: 'Egen analys'};
  const BESLUTNAMN = {agera: 'Agera', bevaka: 'Bevaka vidare', ingen: 'Ingen åtgärd'};
  const NIVANAMN = {bada: 'Träffar och analys', signaler: 'Bara dagliga träffar', analys: 'Bara analysen'};
  async function laddaMina() {
    try { START = await api('/start'); } catch (e) { $('mina-lista').replaceChildren(el('div', {class: 'fel', text: e.message})); return; }
    $('flik-forvaltning').classList.toggle('dold', !START.admin);       // servern kräver admin ändå
    const lista = $('mina-lista');
    if (!START.profiler.length) {
      lista.replaceChildren(el('div', {class: 'card tomt'}, el('h3', {text: 'Du har inga bevakningar än'}),
        el('p', {class: 'muted', text: 'Beskriv vad du vill hålla koll på, så föreslår AI:n frågor och källor. Det tar ett par minuter.'}),
        el('button', {class: 'btn', text: '+ Ny bevakning', onclick: nyBevakning})));
      return;
    }
    lista.replaceChildren(...START.profiler.map(p => {
      const senast = p.senast && p.senast.tid
        ? `Senast ${p.senast.tid.slice(0, 10)}: ${st(p.senast.traffar ?? 0, 'träff', 'träffar')} av ${p.senast.bedomda ?? 0} bedömda${p.senast.larm ? ' — ⚠️ gick inte att läsa ut' : ''}`
        : 'Har inte körts än — första körningen sker nästa morgon.';
      const chips = [
        p.behov && p.behov.length ? el('span', {class: 'chip pa', text: `💡 ${p.behov.length} behov → projektidéer`}) : null,
        p.analys && p.analys.mall ? el('span', {class: 'chip', text: `${MALLNAMN[p.analys.mall] || p.analys.mall} ${p.analys.cykel === 'manadsvis' ? 'varje månad' : 'varje vecka'}`}) : null,
        p.granskning && p.granskning.hattar && p.granskning.hattar.length ? el('span', {class: 'chip', text: `Panel: ${p.granskning.hattar.map(h => h.namn).join(', ')}`}) : null,
        p.teams && p.teams.kopplad ? el('span', {class: 'chip', text: 'Teams'}) : null,
        p.direkt_troskel ? el('span', {class: 'chip', text: `⚡ direkt ≥ ${p.direkt_troskel} %`}) : null,
        p.medagare && p.medagare.length ? el('span', {class: 'chip', text: `Team: ${p.medagare.length + 1} personer`}) : null,
        p.roll === 'medagare' ? el('span', {class: 'chip', text: 'Du är medägare'}) : null,
        p.ursprung === 'system' ? el('span', {class: 'chip', text: 'Systemprofil'}) : null,
        START.admin && p.agare !== START.epost ? el('span', {class: 'chip', text: p.agare}) : null].filter(Boolean);
      return el('button', {class: 'lista-rad', type: 'button', onclick: () => oppnaProfil(p, 'traffar'),
          'aria-label': `Öppna ${p.namn}`},
        el('div', {class: 'rubrikrad'}, el('h3', {text: p.namn}),
          el('span', {class: 'status' + (p.aktiv ? ' pa' : ''), text: p.aktiv ? 'Aktiv' : 'Pausad'})),
        el('div', {class: 'meta', text: `${KADENS[p.kadens] || p.kadens} · ${st(p.kallor.length, 'källa', 'källor')} · ${senast}`}),
        chips.length ? el('div', {class: 'chips'}, ...chips) : null,
        kallvarning(p));
    }));
  }
  // Källhälsa: källor som inte svarade i senaste körningen. Utan den här raden ser en
  // bevakning med hälften av källorna döda precis lika levande ut som en frisk.
  function kallvarning(p) {
    const doda = Object.entries(p.doda_kallor || {});
    if (!doda.length) return null;
    return el('div', {class: 'fel liten', style: 'margin:8px 0 0;padding:6px 10px'},
      `⚠️ ${doda.length === 1 ? 'En källa' : doda.length + ' källor'} svarade inte i senaste körningen: ` +
      doda.map(([n, k]) => k > 1 ? `${n} (${k} gånger i rad)` : n).join(' · ') +
      (p.ursprung === 'egen' ? '. Byt eller ta bort den under Inställningar.' : '. Systemprofil — säg till förvaltningen.'));
  }
  async function taBort(p) {
    if (!confirm(`Ta bort "${p.namn}"? Den slutar köras. Historiken sparas.`)) return;
    try { await api('/profiler/' + encodeURIComponent(p.id), 'DELETE'); AKTIV = null; vy('mina'); laddaMina(); }
    catch (e) { visaFel('globalfel', e.message); }
  }
  async function provmejl(pid, knapp) {
    const ut = $('d-pm');
    try {
      const r = await medSpinn(knapp, () => api('/profiler/' + encodeURIComponent(pid) + '/provmejl', 'POST'));
      ut.replaceChildren(el('div', {class: r.ok ? 'ok' : 'fel', text: r.besked}));
    } catch (e) { ut.replaceChildren(el('div', {class: 'fel', text: e.message})); }
  }

  // ---- formuläret
  function fragaRad(v) {
    return el('div', {class: 'rad'}, el('input', {type: 'text', class: 'fraga', maxlength: '300', value: v || ''}),
      el('button', {class: 'btn sek liten', text: '✕', 'aria-label': 'Ta bort frågan', onclick: (e) => e.currentTarget.parentNode.remove()}));
  }
  function nyhetRad(v) {
    const sel = el('select', {class: 'sprak', style: 'width:auto'}, el('option', {value: 'sv', text: 'svenska'}), el('option', {value: 'en', text: 'engelska'}));
    sel.value = (v && v.sprak) || 'sv';
    return el('div', {class: 'rad'}, el('input', {type: 'text', class: 'nyhet', maxlength: '150', value: (v && v.sok) || ''}), sel,
      el('button', {class: 'btn sek liten', text: '✕', 'aria-label': 'Ta bort sökningen', onclick: (e) => e.currentTarget.parentNode.remove()}));
  }
  function mottRad(adress, niva) {
    const sel = el('select', {class: 'niva', style: 'width:auto'},
      ...Object.entries(NIVANAMN).map(([v, t]) => el('option', {value: v, text: t})));
    sel.value = niva || 'bada';
    return el('div', {class: 'rad'}, el('input', {type: 'text', class: 'mott', maxlength: '120', value: adress || ''}), sel,
      el('button', {class: 'btn sek liten', text: '✕', 'aria-label': 'Ta bort mottagaren', onclick: (e) => e.currentTarget.parentNode.remove()}));
  }
  $('ny-mott').onclick = () => { if ($('f-mott').children.length < START.tak.mottagare) $('f-mott').append(mottRad('', 'bada')); };
  function medRad(adress) {
    return el('div', {class: 'rad'}, el('input', {type: 'text', class: 'med', maxlength: '120', value: adress || '', placeholder: 'namn.efternamn@[[MEJLDOMAN]]'}),
      el('button', {class: 'btn sek liten', text: '✕', 'aria-label': 'Ta bort medägaren', onclick: (e) => e.currentTarget.parentNode.remove()}));
  }
  $('ny-med').onclick = () => { if ($('f-med').children.length < START.tak.mottagare) $('f-med').append(medRad('')); };
  $('f-mall').onchange = () => $('f-instruktion').classList.toggle('dold', $('f-mall').value !== 'egen');
  $('ny-fraga').onclick = () => { if ($('f-fragor').children.length < START.tak.fragor) $('f-fragor').append(fragaRad()); };
  $('ny-nyhet').onclick = () => $('f-nyheter').append(nyhetRad());
  $('f-troskel').oninput = () => { $('f-troskel-varde').textContent = `— minst ${$('f-troskel').value} %`; };

  // ---- granskningspanelen (hattar)
  function hattRad(h) {
    const modell = el('select', {class: 'h-modell', style: 'width:auto'},
      ...Object.entries(START.panel.modeller).map(([v, t]) => el('option', {value: v, text: t})));
    modell.value = (h && h.modell) || 'formai-cloud';
    return el('div', {class: 'hatt'},
      el('div', {class: 'rad'}, el('input', {type: 'text', class: 'h-namn', maxlength: '40', value: (h && h.namn) || '', placeholder: 'Hattens namn'}), modell,
        el('button', {class: 'btn sek liten', text: '✕', 'aria-label': 'Ta bort hatten', onclick: (e) => { e.currentTarget.closest('.hatt').remove(); panelVal(); }})),
      el('textarea', {class: 'h-instr', maxlength: '600', placeholder: 'Vad ska den här hatten titta efter?'}, (h && h.instruktion) || ''));
  }
  function panelVal() {
    const n = $('f-hattar').children.length;
    $('f-panel-val').classList.toggle('dold', !n);
    $('f-hattmall').disabled = n >= START.tak.hattar;
  }
  $('f-hattmall').onchange = () => {
    const v = $('f-hattmall').value; $('f-hattmall').value = '';
    if (!v || $('f-hattar').children.length >= START.tak.hattar) return;
    $('f-hattar').append(hattRad(v === 'egen' ? {} : START.panel.mallar[Number(v)])); panelVal();
  };

  // ---- egna källor (provas på servern innan de läggs till)
  const FORM = {rss: 'RSS-flöde', sida: 'Webbsida'};
  function egenRad(v) {
    const rad = el('div', {class: 'behov egen'},
      el('div', {class: 'rad', style: 'margin:0'},
        el('div', {style: 'flex:1;min-width:0'}, el('b', {text: v.namn}), ' ', el('span', {class: 'chip', text: FORM[v.form] || v.form}),
          el('div', {class: 'muted liten', style: 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap', text: v.url + (v.monster ? `  (länkar med "${v.monster}")` : '')})),
        el('button', {class: 'btn sek liten', text: '✕', 'aria-label': 'Ta bort källan', onclick: (e) => e.currentTarget.closest('.egen').remove()})));
    rad.dataset.kalla = JSON.stringify({typ: 'egen', url: v.url, form: v.form, namn: v.namn, monster: v.monster || ''});
    return rad;
  }
  async function provaEgen(knapp, monster) {
    const ut = $('egen-besked'), url = $('f-egen-url').value.trim();
    if (!url) { fyll(ut, el('div', {class: 'fel', text: 'Klistra in en adress först.'})); return; }
    try {
      const r = await medSpinn(knapp, () => api('/prova-kalla', 'POST', {url, monster: monster || ''}));
      const finns = [...document.querySelectorAll('#f-egna .egen')].some(x => JSON.parse(x.dataset.kalla).url === r.url);
      const namn = el('input', {type: 'text', maxlength: '60', value: r.namn, 'aria-label': 'Namn på källan'});
      const mon = r.form === 'sida' ? el('input', {type: 'text', maxlength: '80', value: r.monster, 'aria-label': 'Mönster'}) : null;
      fyll(ut, el('div', {class: 'ok'},
        el('div', {}, el('b', {text: `✓ ${FORM[r.form]}`}), ` · ${st(r.antal, 'post', 'poster')} hittades just nu`),
        el('ul', {class: 'liten', style: 'margin:6px 0'}, ...r.exempel.map(x => el('li', {text: x.titel + (x.publicerad ? ` (${x.publicerad})` : '')}))),
        el('label', {text: 'Namn', style: 'margin-top:6px'}), namn,
        mon ? el('div', {}, el('label', {text: 'Bara länkar som innehåller'}), mon,
          el('div', {class: 'hjalp', text: 'Sidan har inget RSS-flöde, så bevakningen läser nyhetslistan. Mönstret skiljer nyheterna från menyer och annat — ändra och prova igen om exemplen inte stämmer.'}),
          el('button', {class: 'btn sek liten', text: 'Prova igen', onclick: (e) => provaEgen(e.currentTarget, mon.value)})) : null,
        el('div', {class: 'knappar', style: 'margin-top:8px'}, finns ? el('span', {class: 'muted liten', text: 'Källan finns redan i listan.'}) :
          el('button', {class: 'btn liten', text: 'Lägg till källan', onclick: () => {
            if ($('f-egna').children.length >= START.tak.egna) { fyll(ut, el('div', {class: 'fel', text: `Högst ${START.tak.egna} egna källor.`})); return; }
            $('f-egna').append(egenRad({url: r.url, form: r.form, namn: namn.value.trim() || r.namn, monster: mon ? mon.value.trim() : ''}));
            $('f-egen-url').value = ''; fyll(ut); }}))));
    } catch (e) { fyll(ut, el('div', {class: 'fel', text: e.message})); }
  }
  $('prova-egen').onclick = (ev) => provaEgen(ev.currentTarget);
  $('f-egen-url').onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); provaEgen($('prova-egen')); } };

  // ---- e-postinkorg för nyhetsbrev
  async function laddaInkorg() {
    const ut = $('f-inkorg');
    if (!REDIGERAR) { fyll(ut, el('div', {class: 'muted liten', text: 'Spara bevakningen först — sedan kan den få en egen e-postadress.'})); return; }
    fyll(ut, el('p', {class: 'muted liten', text: 'Hämtar…'}));
    let d;
    try { d = await api(pidUrl(REDIGERAR) + '/inkorg'); } catch (e) { fyll(ut, el('div', {class: 'fel', text: e.message})); return; }
    ritaInkorg(d);
  }
  function ritaInkorg(d) {
    const ut = $('f-inkorg'), besked = el('div');
    const anrop = async (knapp, vag, metod) => {
      try { const r = await medSpinn(knapp, () => api(pidUrl(REDIGERAR) + '/inkorg' + vag, metod));
        if (vag === '/prov') { fyll(besked, el('div', {class: r.ok ? 'ok' : 'fel', text: r.besked})); setTimeout(laddaInkorg, 45000); }
        else ritaInkorg(r);
      } catch (e) { fyll(besked, el('div', {class: 'fel', text: e.message})); }
    };
    if (!d.adress) {
      fyll(ut, el('button', {class: 'btn sek liten', text: 'Skapa en e-postadress för nyhetsbrev', onclick: (e) => anrop(e.currentTarget, '', 'POST')}), besked);
      return;
    }
    const falt = el('input', {type: 'text', readonly: '', value: d.adress, 'aria-label': 'Bevakningens e-postadress', style: 'font-family:ui-monospace,Consolas,monospace'});
    fyll(ut,
      el('div', {class: 'rad'}, falt,
        el('button', {class: 'btn sek liten', text: 'Kopiera', onclick: async (e) => {
          const k = e.currentTarget; try { await navigator.clipboard.writeText(d.adress); k.textContent = 'Kopierad ✓'; } catch (_) { falt.select(); } }})),
      el('div', {class: 'hjalp', text: 'Använd adressen när du anmäler dig till ett nyhetsbrev. Dela den inte i övrigt — den som har den kan skicka in brev.'}),
      el('div', {class: 'knappar', style: 'margin-top:6px'},
        el('button', {class: 'btn sek liten', text: 'Skicka ett provbrev', onclick: (e) => anrop(e.currentTarget, '/prov', 'POST')}),
        el('button', {class: 'btn sek liten', text: 'Uppdatera', onclick: () => laddaInkorg()}),
        el('button', {class: 'btn fara liten', text: 'Ta bort adressen', onclick: (e) => {
          if (confirm('Ta bort adressen? Brev till den studsar sedan, och prenumerationerna slutar fungera.')) anrop(e.currentTarget, '', 'DELETE'); }})),
      besked,
      d.brev.length ? el('div', {style: 'margin-top:10px'}, el('b', {class: 'liten', text: 'Senast mottagna'}),
        ...d.brev.map(b => el('div', {class: 'behov'},
          el('div', {}, el('b', {text: b.amne}), ' ',
            b.bekraftelse ? el('span', {class: 'chip pa', text: 'Bekräfta prenumerationen'}) : el('span', {class: 'chip', text: st(b.artiklar, 'artikel', 'artiklar')})),
          el('div', {class: 'muted liten', text: `${(b.mottaget || '').slice(0, 16).replace('T', ' ')} · ${b.fran}`}),
          b.bekraftelse ? el('div', {class: 'liten', style: 'margin-top:4px'},
            'Öppna bekräftelselänken för att starta prenumerationen: ',
            ...(b.lankar || []).slice(0, 5).flatMap((l, i) => [i ? ' · ' : '', lank(l.url, l.text)])) : null)))
        : el('p', {class: 'muted liten', text: 'Inga brev än.'}));
  }

  // ---- behov → utlysningar → projektidéer
  function behovRad(b) {
    return el('div', {class: 'behov'},
      el('div', {class: 'rad'}, el('input', {type: 'text', class: 'b-titel', maxlength: '120', value: (b && b.titel) || '', placeholder: 'Behovet i korthet'}),
        el('button', {class: 'btn sek liten', text: '✕', 'aria-label': 'Ta bort behovet', onclick: (e) => { e.currentTarget.closest('.behov').remove(); behovVal(); }})),
      el('input', {type: 'text', class: 'b-besk', maxlength: '500', value: (b && b.beskrivning) || '', placeholder: 'En till två meningar'}),
      el('input', {type: 'text', class: 'b-agare', maxlength: '120', value: (b && b.agare) || '', placeholder: 'Behovsägare: namn.efternamn@[[MEJLDOMAN]] (tomt = du)'}));
  }
  // Två lägen: frågor (nyheter om ett ämne) eller behov (finansiering → projektidéer).
  const lage = () => (document.querySelector('input[name="lage"]:checked') || {}).value || 'fragor';
  function behovVal() {
    const b = lage() === 'behov';
    $('f-fragor-ruta').classList.toggle('dold', b);
    $('f-behov-ruta').classList.toggle('dold', !b);
    $('ny-behov').disabled = $('f-behov').children.length >= START.tak.behov;
    if (b && !$('f-behov').children.length) $('f-behov').append(behovRad());
  }
  document.querySelectorAll('input[name="lage"]').forEach(r => r.addEventListener('change', behovVal));
  $('ny-behov').onclick = () => { if ($('f-behov').children.length < START.tak.behov) { $('f-behov').append(behovRad()); behovVal(); } };
  $('las-dok').onclick = async (ev) => {
    const fil = $('f-dok').files[0], ut = $('dok-besked');
    if (!fil) { fyll(ut, el('div', {class: 'fel', text: 'Välj ett dokument först.'})); return; }
    fyll(ut); fyll($('dok-forslag'));
    try {
      const d = await medSpinn(ev.currentTarget, async () => {
        const fd = new FormData(); fd.append('fil', fil);
        const r = await fetch('/bevakning/api/behov-ur-dokument', {method: 'POST', credentials: 'same-origin', body: fd});
        let j = null; try { j = await r.json(); } catch (_) {}
        if (!r.ok) throw new Error((j && typeof j.detail === 'string') ? j.detail : `Fel (${r.status})`);
        return j;
      });
      fyll(ut, el('div', {class: 'ok', text: `AI:n hittade ${st(d.behov.length, 'behov', 'behov')}` +
        (d.maskerade ? ` · ${d.maskerade} namn/adresser togs bort innan den läste` : '') +
        (d.kapad ? ' · dokumentet var långt, bara början lästes' : '') + '. Välj vilka som ska med.'}));
      fyll($('dok-forslag'), ...d.behov.map(b => el('label', {class: 'val', style: 'margin:0 0 6px'},
        el('input', {type: 'checkbox', class: 'dok-val', onchange: (e) => {
          if (!e.currentTarget.checked) return;
          if ($('f-behov').children.length >= START.tak.behov) { e.currentTarget.checked = false; return; }
          $('f-behov').append(behovRad(b)); behovVal(); e.currentTarget.disabled = true; }}),
        el('span', {}, el('b', {text: b.titel}), el('br'), el('span', {class: 'muted liten', text: [b.beskrivning, b.avsnitt].filter(Boolean).join(' · ')})))));
    } catch (e) { fyll(ut, el('div', {class: 'fel', text: e.message})); }
  };

  function fyllFormular(u) {
    $('f-namn').value = u.namn || ''; $('f-besk').value = u.beskrivning || '';
    $('f-fragor').replaceChildren(...((u.fragor && u.fragor.length ? u.fragor : ['']).map(fragaRad)));
    const kv = u.kallval || [];
    $('f-nyheter').replaceChildren(...kv.filter(k => k.typ === 'nyheter').map(nyhetRad));
    const valda = new Set(kv.filter(k => k.typ === 'katalog').map(k => k.id));
    $('f-katalog').replaceChildren(...START.katalog.map(k => el('label', {class: 'val'},
      Object.assign(el('input', {type: 'checkbox', class: 'kat', value: k.id}), {checked: valda.has(k.id)}),
      el('span', {}, el('b', {text: k.namn}), el('br'), el('span', {class: 'muted liten', text: k.amne})))));
    $('f-forsk').value = (kv.find(k => k.typ === 'forskning') || {}).sok || '';
    $('f-egna').replaceChildren(...kv.filter(k => k.typ === 'egen').map(egenRad));
    $('f-egen-url').value = ''; fyll($('egen-besked'));
    laddaInkorg();
    $('f-kadens').value = u.kadens || 'vardagar';
    $('f-troskel').value = u.troskel || 70; $('f-troskel').oninput();
    const niva = u.mottagare_niva || {};
    $('f-mott').replaceChildren(...(u.mottagare && u.mottagare.length ? u.mottagare : [START.epost])
      .map(m => mottRad(m, niva[m.toLowerCase()])));
    const an = u.analys || {};
    $('f-mall').value = an.mall || ''; $('f-cykel').value = an.cykel || 'veckovis';
    $('f-instruktion').value = an.instruktion || ''; $('f-mall').onchange();
    $('f-aktiv').checked = u.aktiv !== false;
    // Teams: adressen kommer aldrig tillbaka från servern — bara om den finns och hur den slutar.
    const t = u.teams || {};
    $('f-teams').value = ''; $('f-teams-bort').checked = false; fyll($('teams-besked'));
    $('f-teams-status').textContent = t.kopplad
      ? (t.via === 'profil' ? `Kopplad till en kanal (adressen slutar på ${t.slut}). Klistra in en ny adress för att byta.`
                            : 'Kopplad via servern (systemprofil).')
      : 'Ingen Teams-kanal kopplad.';
    $('f-teams-bort-rad').classList.toggle('dold', !(t.kopplad && t.via === 'profil'));
    $('f-direkt').value = String(u.direkt_troskel || 0);
    // Medägare: bara ägaren ändrar listan (servern behåller den annars ändå).
    const arMed = u.roll === 'medagare';
    $('f-med').replaceChildren(...(u.medagare || []).map(medRad));
    $('f-med').querySelectorAll('input,button').forEach(x => { x.disabled = arMed; });
    $('ny-med').classList.toggle('dold', arMed); $('f-med-info').classList.toggle('dold', !arMed);
    // Panel och behov
    $('f-hattmall').replaceChildren(el('option', {value: '', text: '+ Lägg till en hatt…'}),
      ...START.panel.mallar.map((h, i) => el('option', {value: String(i), text: `${h.namn} (${START.panel.modeller[h.modell]})`})),
      el('option', {value: 'egen', text: 'Egen hatt'}));
    const g = u.granskning || {};
    $('f-hattar').replaceChildren(...(g.hattar || []).map(hattRad));
    $('f-regel').value = g.regel || 'kommentar'; $('f-sammanfatta').checked = g.sammanfatta !== false; panelVal();
    $('f-behov').replaceChildren(...(u.behov || []).map(behovRad));
    $('f-ideer').checked = u.projektideer !== false;
    document.querySelector(`input[name="lage"][value="${u.behov && u.behov.length ? 'behov' : 'fragor'}"]`).checked = true;
    $('f-teams-ruta').open = !!t.kopplad;
    fyll($('dok-besked')); fyll($('dok-forslag')); $('f-dok').value = ''; behovVal();
    $('prov').classList.add('dold'); visaFel('steg2-fel', '');
  }
  function lasFormular() {
    const kallval = [];
    document.querySelectorAll('#f-katalog .kat:checked').forEach(c => kallval.push({typ: 'katalog', id: c.value}));
    document.querySelectorAll('#f-nyheter .rad').forEach(r => {
      const sok = r.querySelector('.nyhet').value.trim();
      if (sok) kallval.push({typ: 'nyheter', sok, sprak: r.querySelector('.sprak').value});
    });
    if ($('f-forsk').value.trim()) kallval.push({typ: 'forskning', sok: $('f-forsk').value.trim()});
    document.querySelectorAll('#f-egna .egen').forEach(r => kallval.push(JSON.parse(r.dataset.kalla)));
    const mottagare = [], mottagare_niva = {};
    document.querySelectorAll('#f-mott .rad').forEach(r => {
      const a = r.querySelector('.mott').value.trim().toLowerCase();
      if (a) { mottagare.push(a); mottagare_niva[a] = r.querySelector('.niva').value; }
    });
    const analys = $('f-mall').value
      ? {mall: $('f-mall').value, cykel: $('f-cykel').value, instruktion: $('f-instruktion').value.trim()} : {};
    // Teams: utelämnat = behåll den sparade adressen, "" = koppla bort, en adress = byt.
    const teams = $('f-teams-bort').checked ? {teams_webhook: ''}
      : ($('f-teams').value.trim() ? {teams_webhook: $('f-teams').value.trim()} : {});
    return {...teams, direkt_troskel: Number($('f-direkt').value),
      namn: $('f-namn').value.trim(), beskrivning: $('f-besk').value.trim(),
      fragor: lage() === 'behov' ? [] : [...document.querySelectorAll('#f-fragor .fraga')].map(i => i.value.trim()).filter(Boolean),
      kallval, kadens: $('f-kadens').value, troskel: Number($('f-troskel').value),
      mottagare, mottagare_niva, analys, aktiv: $('f-aktiv').checked,
      medagare: [...document.querySelectorAll('#f-med .med')].map(i => i.value.trim().toLowerCase()).filter(Boolean),
      granskning: {hattar: [...document.querySelectorAll('#f-hattar .hatt')].map(h => ({
          namn: h.querySelector('.h-namn').value.trim(), modell: h.querySelector('.h-modell').value,
          instruktion: h.querySelector('.h-instr').value.trim()})).filter(h => h.namn || h.instruktion),
        regel: $('f-regel').value, sammanfatta: $('f-sammanfatta').checked},
      behov: lage() !== 'behov' ? [] : [...document.querySelectorAll('#f-behov .behov')].map(b => ({
          titel: b.querySelector('.b-titel').value.trim(), beskrivning: b.querySelector('.b-besk').value.trim(),
          agare: b.querySelector('.b-agare').value.trim().toLowerCase()})).filter(b => b.titel),
      projektideer: $('f-ideer').checked};
  }
  $('teams-prova').onclick = async (ev) => {
    const ut = $('teams-besked'), url = $('f-teams').value.trim();
    if (!url && !REDIGERAR) { fyll(ut, el('div', {class: 'fel', text: 'Klistra in adressen från Teams först.'})); return; }
    try {
      const r = await medSpinn(ev.currentTarget, () => api('/teams-test', 'POST', url ? {url} : {profil: REDIGERAR}));
      fyll(ut, el('div', {class: r.ok ? 'ok' : 'fel', text: r.besked}));
    } catch (e) { fyll(ut, el('div', {class: 'fel', text: e.message})); }
  };
  function nyBevakning() {
    REDIGERAR = null; vy('ny');
    $('steg1').classList.remove('dold'); $('steg2').classList.add('dold'); visaFel('steg1-fel', '');
    $('beskriv').focus();
  }
  function redigera(p) {
    REDIGERAR = p.id; vy('ny');
    $('steg1').classList.add('dold'); $('steg2').classList.remove('dold');
    fyllFormular(p);
  }
  function visaSteg2() {
    $('steg1').classList.add('dold'); $('steg2').classList.remove('dold'); window.scrollTo({top: 0});
  }
  $('foresla').onclick = async (ev) => {
    visaFel('steg1-fel', '');
    try {
      const u = await medSpinn(ev.currentTarget, () => api('/forslag', 'POST', {beskrivning: $('beskriv').value}));
      fyllFormular(u); visaSteg2();
    } catch (e) { visaFel('steg1-fel', e.message); }
  };
  $('sjalv').onclick = () => { fyllFormular({}); visaSteg2(); };
  $('avbryt').onclick = () => { if (REDIGERAR && AKTIV) oppnaProfil(AKTIV, 'traffar'); else { AKTIV = null; vy('mina'); } };

  $('provkor').onclick = async (ev) => {
    visaFel('steg2-fel', '');
    const ut = $('prov');
    try {
      const r = await medSpinn(ev.currentTarget, () => api('/provkor', 'POST', {utkast: lasFormular(), id: REDIGERAR}));
      const doda = r.kallor.filter(k => k.fel);
      const over = r.bedomda.filter(o => o.relevans >= r.troskel);
      fyll(ut,
        el('h3', {text: `Provkörning: ${st(over.length, 'träff', 'träffar')} över ${r.troskel} %`}),
        el('p', {class: 'muted liten', text: `${r.poster} poster från ${r.kallor.length - doda.length} av ${r.kallor.length} källor. De ${r.bedomda_antal} senaste bedömdes. Inget skickades och inget sparades.`}),
        doda.length ? el('div', {class: 'fel', text: 'Svarade inte: ' + doda.map(k => `${k.namn} (${k.fel})`).join(', ')}) : null,
        r.larm ? el('div', {class: 'fel', text: 'AI:n svarade inte begripligt just nu. Försök igen om en stund.'}) : null,
        r.panel && r.panel.fel && r.panel.fel.length ? el('div', {class: 'fel liten', text: 'Panelen: ' + r.panel.fel.join(' · ')}) : null,
        r.sammanfattning ? el('div', {class: 'sammanf'}, el('b', {text: 'Dagens sammanfattning'}), el('br'), r.sammanfattning) : null,
        r.projektideer && r.projektideer.length ? el('div', {}, el('h3', {text: `💡 ${st(r.projektideer.length, 'projektidé', 'projektidéer')} (skickas till behovsägarna när bevakningen körs)`}),
          ...r.projektideer.map(ideKort)) : null,
        ...r.bedomda.map(o => postRad({...o, status: o.relevans >= r.troskel && !o.panel_avvisad ? 'traff' : 'dold'}, null)),
        r.bedomda.length ? null : el('p', {class: 'muted', text: 'Inget av det som hittades bedömdes som relevant. Pröva andra sökord eller en lägre tröskel.'}));
      ut.classList.remove('dold'); ut.scrollIntoView({behavior: 'smooth'});
    } catch (e) { visaFel('steg2-fel', e.message); }
  };
  $('spara').onclick = async (ev) => {
    visaFel('steg2-fel', '');
    try {
      const sparad = await medSpinn(ev.currentTarget, () => REDIGERAR
        ? api('/profiler/' + encodeURIComponent(REDIGERAR), 'PUT', {utkast: lasFormular()})
        : api('/profiler', 'POST', {utkast: lasFormular()}));
      const ny = !REDIGERAR;
      await laddaMina();
      const p = hittaProfil(sparad.id);
      if (p) { oppnaProfil(p, 'traffar');
        fyll($('d-pm'), el('div', {class: 'ok', text: ny ? 'Bevakningen är skapad. Den körs första gången i morgon bitti — provkör eller skicka ett prov för att se den redan nu.' : 'Ändringarna är sparade.'})); }
      else { AKTIV = null; vy('mina'); }
    } catch (e) { visaFel('steg2-fel', e.message); }
  };

  // ---- träffar
  function postRad(o, pid) {
    const klass = o.status === 'traff' ? '' : (o.status === 'dold' ? ' under' : ' ej');
    const mitt = el('div', {style: 'flex:1'},
      el('div', {class: 'titel'}, lank(o.lank, o.titel || '(utan rubrik)')),
      o.varfor ? el('div', {class: 'liten', text: o.varfor}) : null,
      o.granskning && o.granskning.length ? el('div', {class: 'panel'},
        ...o.granskning.map(g => el('div', {}, el('b', {text: g.hatt}), ` (${(START.panel.modeller || {})[g.modell] || g.modell}, ${g.relevans} %) — ${g.kommentar}`)),
        o.relevans_urval != null && o.relevans_urval !== o.relevans ? el('div', {class: 'muted', text: `Urvalet sa ${o.relevans_urval} %`}) : null) : null,
      el('div', {class: 'muted liten', text: [o.datum, o.kalla, o.sista_dag ? 'sista dag ' + o.sista_dag : '',
        o.panel_avvisad ? 'stoppad av panelen' : (o.status === 'dold' ? 'under tröskeln' : (o.status === 'ej_relevant' ? 'inte bedömd som relevant' : ''))].filter(Boolean).join(' · ')}));
    const rad = el('div', {class: 'post' + klass}, el('div', {class: 'poang', text: o.relevans == null ? '–' : o.relevans + '%'}), mitt);
    if (pid && o.lank) {
      const tumme = (betyg, tecken, namn) => el('button', {class: 'tumme', 'aria-label': namn, 'aria-pressed': String(o.betyg === betyg), text: tecken,
        onclick: async (e) => {
          // currentTarget är null efter await — ta knappen INNAN anropet.
          const knapp = e.currentTarget, nytt = o.betyg === betyg ? 0 : betyg;
          try { await api('/profiler/' + encodeURIComponent(pid) + '/aterkoppling', 'POST', {lank: o.lank, titel: o.titel, betyg: nytt});
            o.betyg = nytt; knapp.parentNode.querySelectorAll('.tumme').forEach((b, i) => b.setAttribute('aria-pressed', String(nytt === (i === 0 ? 1 : -1))));
          } catch (err) { visaFel('globalfel', err.message); }
        }});
      rad.append(el('div', {style: 'flex:none;display:flex;gap:4px;align-items:flex-start'}, tumme(1, '👍', 'Relevant'), tumme(-1, '👎', 'Inte relevant')));
    }
    return rad;
  }
  async function visaTraffar(pid) {
    vy('traffar'); $('t-lista').replaceChildren(el('p', {class: 'muted', text: 'Hämtar…'}));
    $('t-csv').href = '/bevakning/api/profiler/' + encodeURIComponent(pid) + '/traffar?format=csv&dagar=180';
    try { TRAFFAR = await api('/profiler/' + encodeURIComponent(pid) + '/traffar?dagar=14'); }
    catch (e) { $('t-lista').replaceChildren(el('div', {class: 'fel', text: e.message})); return; }
    ritaTraffar();
  }
  function ritaTraffar() {
    const alla = TRAFFAR.rader, visaDolda = $('t-dolda').checked;
    const synliga = alla.filter(o => visaDolda || o.status === 'traff');
    const antal = alla.filter(o => o.status === 'traff').length;
    $('t-info').textContent = `Senaste 14 dagarna · ${st(antal, 'träff', 'träffar')} över ${TRAFFAR.troskel} % · ${alla.length - antal} dolda`;
    $('t-lista').replaceChildren(...(synliga.length ? synliga.map(o => postRad(o, TRAFFAR.id))
      : [el('p', {class: 'muted', text: alla.length ? 'Inga träffar över tröskeln de senaste 14 dagarna. Kryssa i "Visa dolda" för att se vad som sållades bort.' : 'Inget har bedömts än — bevakningen körs nästa morgon.'})]));
  }
  $('t-dolda').onchange = () => TRAFFAR && ritaTraffar();

  // ---- projektidéer
  function ideKort(i) {
    return el('div', {class: 'ide'},
      el('div', {class: 'muted liten', text: `Behov: ${i.behov}` + (i.datum ? ` · ${i.datum}` : '') + (i.skickad_till ? ` · skickad till ${i.skickad_till}` : '')}),
      el('h3', {text: i.titel}),
      el('div', {class: 'liten'}, 'Utlysning: ', lank(i.lank, i.utlysning || i.lank), i.sista_dag ? ` · sista dag ${i.sista_dag}` : ''),
      el('p', {text: i.ide}),
      i.varfor ? el('p', {}, el('b', {text: 'Varför den passar: '}), i.varfor) : null,
      i.nasta_steg ? el('p', {}, el('b', {text: 'Nästa steg: '}), i.nasta_steg) : null);
  }
  async function visaIdeer(p) {
    vy('ideer');
    $('i-lista').replaceChildren(el('p', {class: 'muted', text: 'Hämtar…'}));
    try {
      const d = await api(pidUrl(p.id) + '/projektideer');
      fyll($('i-lista'), ...(d.ideer.length ? d.ideer.map(ideKort)
        : [el('p', {class: 'muted', text: 'Inga projektidéer än. De kommer när en utlysning passar ett behov — provkör under Ändra för att se hur de blir.'})]));
    } catch (e) { $('i-lista').replaceChildren(el('div', {class: 'fel', text: e.message})); }
  }


  // ---- analyser och beslut (Fas 3)
  let CYKELPROFIL = null;
  const idagIso = () => new Date().toISOString().slice(0, 10);
  const pidUrl = (pid) => '/profiler/' + encodeURIComponent(pid);

  async function visaCykler(pid) {
    CYKELPROFIL = pid; vy('cykler'); visaFel('c-fel', '');
    $('c-lista').replaceChildren(el('p', {class: 'muted', text: 'Hämtar…'}));
    let d;
    try { d = await api(pidUrl(pid) + '/cykler'); } catch (e) { visaFel('c-fel', e.message); $('c-lista').replaceChildren(); return; }
    $('c-info').textContent = d.analys && d.analys.mall
      ? `${MALLNAMN[d.analys.mall]} ${d.analys.cykel === 'manadsvis' ? 'den 1:a varje månad' : 'varje måndag'} — analysen mejlas och hamnar här.`
      : 'Ingen analys inställd. Välj en analysmall under Inställningar.';
    $('c-nu').disabled = !(d.analys && d.analys.mall);
    fyll($('c-lista'), ...(d.cykler.length ? d.cykler.map(c => el('div', {class: 'post'},
      el('div', {style: 'flex:1'},
        el('div', {class: 'titel'}, el('a', {href: '#', text: `${c.fran} – ${c.till}`, onclick: (e) => { e.preventDefault(); visaCykel(pid, c.id); }})),
        el('div', {class: 'muted liten', text: `${MALLNAMN[c.mall] || c.mall} · ${st(c.underlag, 'träff', 'träffar')} i underlaget · ${st(c.punkter, 'punkt', 'punkter')}`})),
      el('span', {class: 'chip' + (c.punkter && c.beslutade === c.punkter ? ' pa' : ''),
        text: c.punkter ? `${c.beslutade}/${c.punkter} beslutade` : 'inget att besluta'})))
      : [el('p', {class: 'muted', text: 'Inga analyser än. Den första kommer när perioden är slut — eller tryck "Gör analys nu".'})]));
  }
  $('c-nu').onclick = async (ev) => {
    visaFel('c-fel', '');
    try {
      const r = await medSpinn(ev.currentTarget, () => api(pidUrl(CYKELPROFIL) + '/cykler', 'POST'));
      visaCykel(CYKELPROFIL, r.id);
    } catch (e) { visaFel('c-fel', e.message); }
  };
  $('c-logg').onclick = () => visaLogg(CYKELPROFIL);

  function kallaOriginal(u) {
    // Beslutet ska fattas på källan, inte på sammanfattningen — därför står originalet här.
    return el('div', {class: 'kalla-orig'},
      el('div', {}, lank(u.lank, u.originaltitel || u.titel || '(utan rubrik)')),
      el('div', {class: 'muted liten', text: [u.kalla, u.publicerad || u.datum, u.relevans != null ? u.relevans + '% relevans' : ''].filter(Boolean).join(' · ')}),
      u.text ? el('div', {class: 'utdrag liten', text: u.text}) : null,
      u.varfor ? el('div', {class: 'muted liten', text: 'AI:ns bedömning: ' + u.varfor}) : null);
  }

  function beslutForm(pid, cid, p, igen) {
    const f = el('div', {class: 'beslut-form'});
    const namn = 'b-' + p.id;
    const val = el('div', {class: 'rad', style: 'flex-wrap:wrap'}, ...Object.entries(BESLUTNAMN).map(([v, t]) =>
      el('label', {class: 'val'}, Object.assign(el('input', {type: 'radio', name: namn, value: v}), {checked: (p.beslut || {}).beslut === v}), t)));
    const mot = el('textarea', {maxlength: '1000', placeholder: 'Motivering — varför, och vad som ska göras', style: 'min-height:60px'});
    mot.value = (p.beslut || {}).motivering || '';
    const ansv = el('input', {type: 'text', value: (p.beslut || {}).ansvarig || START.epost, 'aria-label': 'Ansvarig'});
    const datum = el('input', {type: 'date', min: idagIso(), value: (p.beslut || {}).uppfoljning || '', 'aria-label': 'Uppföljningsdatum'});
    const behov = el('input', {type: 'checkbox'});
    const omrade = el('input', {type: 'text', placeholder: 'Förvaltning/verksamhet (valfritt)', maxlength: '100'});
    const agera = el('div', {class: 'dold'},
      el('label', {text: 'Följ upp senast'}), datum,
      p.beslut && p.beslut.behov_id ? el('p', {class: 'muted liten', text: 'Finns i behovsregistret (' + p.beslut.behov_id + ').'})
        : el('div', {}, el('label', {class: 'val'}, behov, 'Lägg i behovsregistret — så att det kan matchas mot utlysningar och byggda appar'), omrade));
    const synk = () => agera.classList.toggle('dold', (f.querySelector(`input[name="${namn}"]:checked`) || {}).value !== 'agera');
    val.querySelectorAll('input').forEach(i => i.addEventListener('change', synk));
    const fel = el('div', {class: 'fel dold'});
    const spara = el('button', {class: 'btn liten', text: igen ? 'Spara ändrat beslut' : 'Spara beslut', onclick: async (ev) => {
      fel.classList.add('dold');
      const vald = f.querySelector(`input[name="${namn}"]:checked`);
      if (!vald) { fel.textContent = 'Välj ett beslut.'; fel.classList.remove('dold'); return; }
      try {
        await medSpinn(ev.currentTarget, () => api(pidUrl(pid) + '/cykler/' + encodeURIComponent(cid) + '/beslut', 'POST',
          {punkt: p.id, beslut: vald.value, motivering: mot.value, ansvarig: ansv.value, uppfoljning: datum.value,
           till_behov: behov.checked, omrade: omrade.value}));
        visaCykel(pid, cid);
      } catch (e) { fel.textContent = e.message; fel.classList.remove('dold'); }
    }});
    f.append(val, mot, el('label', {text: 'Ansvarig'}), ansv, agera, fel, el('div', {class: 'knappar', style: 'margin-top:8px'}, spara));
    synk();
    return f;
  }

  async function visaCykel(pid, cid) {
    CYKELPROFIL = pid; vy('cykel');
    $('k-punkter').replaceChildren(el('p', {class: 'muted', text: 'Hämtar…'}));
    let c;
    try { c = await api(pidUrl(pid) + '/cykler/' + encodeURIComponent(cid)); }
    catch (e) { $('k-punkter').replaceChildren(el('div', {class: 'fel', text: e.message})); return; }
    if (!START) { try { START = await api('/start'); } catch (_) {} }
    $('k-rubrik').textContent = c.mallnamn;
    $('k-info').textContent = `${c.fran} – ${c.till} · ${st(c.underlag.length, 'träff', 'träffar')} i underlaget`;
    $('k-sammanfattning').textContent = c.sammanfattning;
    $('k-saknas').textContent = c.saknas ? 'Underlaget räcker inte till: ' + c.saknas : '';
    const underlag = new Map(c.underlag.map(u => [u.n, u]));
    fyll($('k-punkter'), ...c.punkter.map(p => {
      const b = p.beslut;
      const kort = el('div', {class: 'punkt'},
        el('h3', {text: p.rubrik}), el('p', {text: p.text}),
        p.forslag ? el('p', {class: 'liten'}, el('b', {text: 'Förslag: '}), p.forslag) : null,
        p.koppling ? el('p', {class: 'muted liten', text: 'Rör tidigare beslut: ' + p.koppling}) : null,
        el('details', {open: ''}, el('summary', {class: 'liten', text: `Originalkällor (${p.kallor.length}) — läs dem innan du beslutar`}),
          ...p.kallor.map(n => underlag.get(n)).filter(Boolean).map(kallaOriginal)));
      if (b) {
        const klart = el('div', {class: 'beslut-klart'},
          el('div', {}, el('b', {text: BESLUTNAMN[b.beslut]}), ` — ${b.beslutad_av}, ${b.tid.slice(0, 10)}`),
          b.motivering ? el('div', {text: b.motivering}) : null,
          el('div', {class: 'muted liten', text: [`Ansvarig: ${b.ansvarig}`, b.uppfoljning ? `följ upp ${b.uppfoljning}` : '',
            b.behov_id ? `i behovsregistret (${b.behov_id})` : '', p.historik && p.historik.length ? `ändrat ${p.historik.length} gång(er)` : ''].filter(Boolean).join(' · ')}),
          b.uppfoljd ? el('div', {class: 'liten', text: `✓ Uppföljd ${b.uppfoljd.tid.slice(0, 10)} av ${b.uppfoljd.av}${b.uppfoljd.kommentar ? ': ' + b.uppfoljd.kommentar : ''}`}) : null);
        const knappar = el('div', {class: 'knappar', style: 'margin-top:8px'},
          el('button', {class: 'btn sek liten', text: 'Ändra beslut', onclick: (e) => { e.currentTarget.parentNode.replaceWith(beslutForm(pid, cid, p, true)); }}));
        if (b.beslut === 'agera' && !b.uppfoljd) {
          knappar.append(el('button', {class: 'btn liten', text: 'Markera uppföljd', onclick: async (ev) => {
            const kommentar = prompt('Vad blev resultatet? (valfritt)') ?? null;
            if (kommentar === null) return;
            try { await medSpinn(ev.currentTarget, () => api(pidUrl(pid) + '/cykler/' + encodeURIComponent(cid) + '/uppfoljd', 'POST', {punkt: p.id, kommentar}));
              visaCykel(pid, cid); } catch (e) { alert(e.message); }
          }}));
        }
        klart.append(knappar);
        kort.append(klart);
      } else {
        kort.append(beslutForm(pid, cid, p, false));
      }
      return kort;
    }), c.punkter.length ? null : el('p', {class: 'muted', text: 'Inga punkter att ta ställning till i den här perioden.'}));
  }
  $('k-tillbaka').onclick = (e) => { e.preventDefault(); visaCykler(CYKELPROFIL); };

  async function visaLogg(pid) {
    vy('logg');
    $('l-csv').href = '/bevakning/api' + pidUrl(pid) + '/beslutslogg?format=csv';
    $('l-lista').replaceChildren(el('p', {class: 'muted', text: 'Hämtar…'}));
    let d;
    try { d = await api(pidUrl(pid) + '/beslutslogg'); } catch (e) { $('l-lista').replaceChildren(el('div', {class: 'fel', text: e.message})); return; }
    if (!d.beslut.length) { $('l-lista').replaceChildren(el('p', {class: 'muted', text: 'Inga beslut än.'})); return; }
    const rad = (celler, th) => el('tr', {}, ...celler.map(c => el(th ? 'th' : 'td', {text: c ?? ''})));
    $('l-lista').replaceChildren(el('table', {class: 'logg'},
      el('thead', {}, rad(['Datum', 'Punkt', 'Beslut', 'Motivering', 'Ansvarig', 'Uppföljning', 'Uppföljd'], true)),
      el('tbody', {}, ...d.beslut.map(b => rad([b.tid.slice(0, 10), b.rubrik, BESLUTNAMN[b.beslut], b.motivering, b.ansvarig,
        b.uppfoljning, b.uppfoljd ? b.uppfoljd.tid.slice(0, 10) : '']))))) ;
  }
  $('l-tillbaka').onclick = (e) => { e.preventDefault(); visaCykler(CYKELPROFIL); };

  // ---- fråga bevakningen
  function visaFraga(pid) {
    vy('fraga'); visaFel('q-fel', '');
    const profiler = (START && START.profiler) || [];
    fyll($('q-profil'), el('option', {value: '', text: 'Alla mina bevakningar'}),
      ...profiler.map(p => el('option', {value: p.id, text: p.namn})));
    $('q-profil').value = pid || '';
    $('q-fraga').focus();
  }
  async function stallFraga(ev) {
    visaFel('q-fel', ''); const ut = $('q-ut'); ut.replaceChildren();
    try {
      const r = await medSpinn($('q-kor'), () => api('/fraga', 'POST', {fraga: $('q-fraga').value, profil: $('q-profil').value || null}));
      const kallor = new Map(r.kallor.map(k => [k.n, k]));
      fyll(ut,
        el('p', {style: 'margin-top:18px', text: r.svar}),
        r.saknas ? el('p', {class: 'muted liten', text: 'Underlaget räcker inte till: ' + r.saknas}) : null,
        r.kallor.length ? el('ol', {class: 'kallista'}, ...r.kallor.map(k => el('li', {value: String(k.n)},
          lank(k.lank, k.titel), ` (${[k.kalla, k.publicerad].filter(Boolean).join(', ')})`))) : null,
        el('div', {class: 'muted liten', text: `Svaret bygger på ${st(r.underlag, 'post', 'poster')} ur bevakningen` +
          (r.sokord && r.sokord.length ? ` (sökord: ${r.sokord.join(', ')}).` : '.')}));
    } catch (e) { visaFel('q-fel', e.message); }
  }
  $('q-kor').onclick = stallFraga;
  $('q-fraga').onkeydown = (e) => { if (e.key === 'Enter') stallFraga(e); };

  // ---- nyhetsbrevsutkast
  let BREVPROFIL = null, BREV = null;
  const brevUrl = (sv) => pidUrl(BREVPROFIL.id) + '/nyhetsbrev' + (sv ? '/' + sv : '');
  async function visaBrev(p) {
    BREVPROFIL = p; BREV = null; vy('brev'); visaFel('b-fel', '');
    $('b-redigera').classList.add('dold');
    let d;
    try { d = await api(brevUrl()); } catch (e) { visaFel('b-fel', e.message); return; }
    fyll($('b-sparade'), d.utkast.length ? el('div', {style: 'margin-top:16px'}, el('h3', {text: 'Sparade utkast'}),
      ...d.utkast.map(u => el('div', {class: 'post'}, el('div', {style: 'flex:1'},
        el('div', {class: 'titel'}, el('a', {href: '#', text: u.rubrik, onclick: async (e) => {
          e.preventDefault();
          try { visaUtkast(await api(brevUrl(u.id))); } catch (err) { visaFel('b-fel', err.message); } }})),
        el('div', {class: 'muted liten', text: `${u.fran} – ${u.till} · ${st(u.puffar, 'puff', 'puffar')} · sparat ${u.sparad.slice(0, 10)} av ${u.sparad_av}`}))))) : null);
  }
  $('b-skriv').onclick = async (ev) => {
    visaFel('b-fel', '');
    try {
      const b = await medSpinn(ev.currentTarget, () => api(brevUrl(), 'POST', {dagar: Number($('b-dagar').value),
        ton: $('b-ton').value, antal: Number($('b-antal').value), malgrupp: $('b-malgrupp').value, med_beslut: $('b-beslut').checked}));
      visaUtkast(b);
    } catch (e) { visaFel('b-fel', e.message); }
  };
  function puffKort(p, i, arVal) {
    const kalla = el('div', {class: 'muted liten'}, [p.kalla, p.publicerad].filter(Boolean).join(' · ') + ' · ', lank(p.lank, p.originaltitel || 'källan'));
    const flytta = (steg) => { lasUtkast(); const j = i + steg; if (j < 0 || j >= BREV.puffar.length) return;
      [BREV.puffar[i], BREV.puffar[j]] = [BREV.puffar[j], BREV.puffar[i]]; ritaUtkast(); };
    return el('div', {class: 'punkt' + (arVal ? ' ar-val' : ''), 'data-i': String(i)},
      arVal ? el('div', {class: 'eyebrow', text: 'Redaktörens val'}) : null,
      el('input', {type: 'text', class: 'p-rubrik', maxlength: '200', value: p.rubrik}),
      el('textarea', {class: 'p-text', maxlength: '1200', style: 'min-height:70px;margin-top:6px'}, p.text),
      kalla,
      el('div', {class: 'knappar', style: 'margin-top:8px'},
        arVal ? null : el('button', {class: 'btn sek liten', text: '↑', 'aria-label': 'Flytta upp', onclick: () => flytta(-1)}),
        arVal ? null : el('button', {class: 'btn sek liten', text: '↓', 'aria-label': 'Flytta ner', onclick: () => flytta(1)}),
        arVal ? null : el('button', {class: 'btn sek liten', text: 'Gör till redaktörens val', onclick: () => {
          lasUtkast(); const ny = BREV.puffar.splice(i, 1)[0]; if (BREV.val) BREV.puffar.unshift(BREV.val); BREV.val = ny; ritaUtkast(); }}),
        el('button', {class: 'btn fara liten', text: 'Ta bort', onclick: () => {
          lasUtkast(); if (arVal) BREV.val = null; else BREV.puffar.splice(i, 1); ritaUtkast(); }})));
  }
  function ritaUtkast() {
    $('b-rubrik').value = BREV.rubrik || ''; $('b-ingress').value = BREV.ingress || ''; $('b-avslut').value = BREV.avslutning || '';
    fyll($('b-val'), BREV.val ? puffKort(BREV.val, -1, true) : null);
    $('b-puffar').replaceChildren(...BREV.puffar.map((p, i) => puffKort(p, i, false)));
    fyll($('b-beslutlista'), BREV.beslut && BREV.beslut.length ? el('div', {class: 'punkt'},
      el('div', {class: 'eyebrow', text: 'Vad vi har beslutat'}),
      el('ul', {class: 'liten'}, ...BREV.beslut.map(b => el('li', {text: `${BESLUTNAMN[b.beslut] || b.beslut}: ${b.rubrik}`}))),
      el('button', {class: 'btn fara liten', text: 'Ta bort avsnittet', onclick: () => { lasUtkast(); BREV.beslut = []; ritaUtkast(); }})) : null);
    $('b-forhandsvisning').classList.add('dold');
  }
  function lasUtkast() {
    BREV.rubrik = $('b-rubrik').value; BREV.ingress = $('b-ingress').value; BREV.avslutning = $('b-avslut').value;
    const las = (kort, p) => { p.rubrik = kort.querySelector('.p-rubrik').value; p.text = kort.querySelector('.p-text').value; };
    const valKort = $('b-val').querySelector('.punkt'); if (valKort && BREV.val) las(valKort, BREV.val);
    $('b-puffar').querySelectorAll('.punkt').forEach((k, i) => las(k, BREV.puffar[i]));
    return BREV;
  }
  function visaUtkast(b) {
    BREV = b; $('b-redigera').classList.remove('dold'); $('b-besked').replaceChildren(); ritaUtkast();
    $('b-redigera').scrollIntoView({behavior: 'smooth'});
  }
  const brevBesked = (ok, text) => $('b-besked').replaceChildren(el('div', {class: ok ? 'ok' : 'fel', text}));
  const forhand = () => api(brevUrl('forhandsgranska'), 'POST', {brev: lasUtkast()});
  $('b-forhand').onclick = async (ev) => {
    try { const r = await medSpinn(ev.currentTarget, forhand);
      // Sandlådad iframe utan skript: HTML:en är byggd och escapad på servern.
      $('b-forhandsvisning').srcdoc = r.html; $('b-forhandsvisning').classList.remove('dold');
    } catch (e) { brevBesked(false, e.message); }
  };
  $('b-kopiera').onclick = async (ev) => {
    try { const r = await medSpinn(ev.currentTarget, forhand);
      if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
        await navigator.clipboard.write([new ClipboardItem({'text/html': new Blob([r.html], {type: 'text/html'}),
          'text/plain': new Blob([r.text], {type: 'text/plain'})})]);
        brevBesked(true, 'Kopierat med formatering — klistra in i ett nytt mejl i Outlook.');
      } else { await navigator.clipboard.writeText(r.text); brevBesked(true, 'Kopierat som text (webbläsaren kunde inte kopiera formateringen).'); }
    } catch (e) { brevBesked(false, 'Kunde inte kopiera: ' + e.message); }
  };
  $('b-ladda').onclick = async (ev) => {
    try { const r = await medSpinn(ev.currentTarget, forhand);
      const dok = '<!DOCTYPE html><html lang="sv"><head><meta charset="utf-8"><title>' + r.amne.replace(/[<>&"]/g, '') +
        '</title></head><body style="margin:0;padding:24px 16px;background:#fff">' + r.html + '</body></html>';
      const a = el('a', {href: URL.createObjectURL(new Blob([dok], {type: 'text/html'})), download: 'nyhetsbrev-' + (BREV.till || 'utkast') + '.html'});
      document.body.append(a); a.click(); a.remove();
    } catch (e) { brevBesked(false, e.message); }
  };
  $('b-spara').onclick = async (ev) => {
    try { const b = await medSpinn(ev.currentTarget, () => api(brevUrl('spara'), 'POST', {brev: lasUtkast()}));
      // visaBrev nollställer BREV — håll kvar det sparade och visa det igen när listan är uppdaterad.
      const sparat = b; await visaBrev(BREVPROFIL); visaUtkast(sparat); brevBesked(true, 'Utkastet är sparat.');
    } catch (e) { brevBesked(false, e.message); }
  };
  $('b-mejla').onclick = async (ev) => {
    try { const r = await medSpinn(ev.currentTarget, () => api(brevUrl('mejla'), 'POST', {brev: lasUtkast()}));
      brevBesked(r.ok, r.besked);
    } catch (e) { brevBesked(false, e.message); }
  };

  // ---- ledningsrapport (statistik — servern räknar, sidan ritar)
  const STATUS = {forsenad: 'Försenad', pagar: 'Pågår', uppfoljd: 'Uppföljd'};
  function lrFraga() {
    const q = new URLSearchParams({period: $('lr-period').value || 'forra_manaden'});
    if ($('lr-profil').value) q.set('profil', $('lr-profil').value);
    return q;
  }
  function visaLedning() {
    vy('ledning');
    if (!$('lr-profil').options.length) {
      fyll($('lr-profil'), el('option', {value: '', text: (START && START.admin) ? 'Alla bevakningar' : 'Alla mina bevakningar'}),
        ...((START && START.profiler) || []).map(p => el('option', {value: p.id, text: p.namn})));
    }
    laddaLedning();
  }
  const tal = (varde, text, varn) => el('div', {class: varn ? 'varn' : ''}, el('b', {text: String(varde)}), el('span', {text}));
  async function laddaLedning() {
    visaFel('lr-fel', ''); const ut = $('lr-ut');
    ut.replaceChildren(el('p', {class: 'muted', text: 'Räknar…'}));
    let r;
    try { r = await api('/rapport?' + lrFraga().toString()); } catch (e) { ut.replaceChildren(); visaFel('lr-fel', e.message); return; }
    if (!$('lr-period').options.length) {
      fyll($('lr-period'), ...Object.entries(r.perioder).map(([v, t]) => el('option', {value: v, text: t})));
      $('lr-period').value = r.period.typ;
    }
    $('lr-csv').href = '/bevakning/api/rapport?' + lrFraga().toString() + '&format=csv';
    $('lr-rubrik').textContent = `Ledningsrapport: ${r.period.namn}`;
    $('lr-info').textContent = `${r.period.fran} – ${r.period.till} · ${st(r.totalt.bevakningar, 'bevakning', 'bevakningar')} · uppföljningsläget per ${r.period.uppfoljning_per}. Ren statistik — ingen AI.`;
    const t = r.totalt;
    const andel = (n) => t.totalt ? (100 * n / t.totalt) + '%' : '0';
    fyll(ut,
      el('div', {class: 'tal'},
        tal(t.traffar, `träffar av ${t.bedomda} bedömda (${t.andel} %)`),
        tal(t.analyser, `analyser · ${t.punkter} punkter`),
        tal(t.totalt, `beslut · ${t.beslutade} av ${t.punkter} punkter beslutade`),
        tal(t.till_behov, 'till behovsregistret'),
        tal(t.ledtid_median_dagar == null ? '–' : String(t.ledtid_median_dagar).replace('.', ','), 'dagar från analys till beslut (median)'),
        tal(t.forsenade, `försenade uppföljningar · ${t.pagar} pågår · ${t.uppfoljda} uppföljda`, t.forsenade > 0)),
      t.totalt ? el('div', {},
        el('div', {class: 'stapel', role: 'img', 'aria-label': `Agera ${t.agera}, bevaka ${t.bevaka}, ingen åtgärd ${t.ingen}`},
          el('i', {style: `width:${andel(t.agera)};background:var(--teal)`}),
          el('i', {style: `width:${andel(t.bevaka)};background:var(--navy)`}),
          el('i', {style: `width:${andel(t.ingen)};background:var(--muted)`})),
        el('div', {class: 'muted liten', text: `Agera ${t.agera} · Bevaka vidare ${t.bevaka} · Ingen åtgärd ${t.ingen}`})) : null,
      ...r.profiler.map(s => {
        const b = s.bevakning, u = s.uppfoljning, be = s.beslut;
        const lista = u.lista.length ? el('table', {class: 'logg', style: 'margin-top:8px'},
          el('tr', {}, ...['Status', 'Agera', 'Ansvarig', 'Uppföljning'].map(h => el('th', {text: h}))),
          ...u.lista.map(a => el('tr', {},
            el('td', {}, el('span', {class: 'chip' + (a.status === 'uppfoljd' ? ' pa' : ''), style: a.status === 'forsenad' ? 'color:var(--tegel);border-color:var(--tegel-line)' : '', text: STATUS[a.status]})),
            el('td', {}, el('a', {href: '#', text: a.rubrik, onclick: (e) => { e.preventDefault(); const p = hittaProfil(s.id); if (p) satsAktiv(p); visaCykel(s.id, a.cykel); }}),
              a.behov ? el('span', {class: 'muted liten', text: ' · i behovsregistret'}) : null,
              a.kommentar ? el('div', {class: 'muted liten', text: 'Uppföljning: ' + a.kommentar}) : null),
            el('td', {text: a.ansvarig}), el('td', {text: a.uppfoljning || '–'})))) : null;
        return el('div', {class: 'punkt'},
          el('h3', {text: s.namn}),
          el('div', {class: 'muted liten', text: `${b.traffar} träffar av ${b.bedomda} bedömda (${b.andel} %) · ${b.korningar} körningar · 👍 ${b.tumme_upp} · 👎 ${b.tumme_ner} · ${s.analys.analyser} analyser · ${be.totalt} beslut (agera ${be.agera}, bevaka ${be.bevaka}, ingen ${be.ingen})` + (be.andrade ? ` · ${be.andrade} ändrade` : '')}),
          lista,
          b.kallor.some(k => k.traffar) ? el('div', {class: 'liten', style: 'margin-top:8px'}, el('b', {text: 'Källor med träffar: '}),
            b.kallor.filter(k => k.traffar).map(k => `${k.namn} (${k.traffar})`).join(' · ')) : null,
          b.kallor_utan_traff.length ? el('div', {class: 'muted liten', style: 'margin-top:4px', text: `Utan en enda träff i perioden — byt ut? ${b.kallor_utan_traff.join(' · ')}`}) : null);
      }),
      r.profiler.length ? null : el('p', {class: 'muted', text: 'Inga bevakningar att rapportera om.'}));
  }
  $('lr-period').onchange = laddaLedning;
  $('lr-profil').onchange = laddaLedning;
  $('lr-skriv').onclick = () => window.print();
  $('lr-mejla').onclick = async (ev) => {
    visaFel('lr-fel', '');
    try {
      const r = await medSpinn(ev.currentTarget, () => api('/rapport/mejla', 'POST', {period: $('lr-period').value || 'forra_manaden', profil: $('lr-profil').value || null}));
      visaFel('lr-fel', r.ok ? '' : r.besked);
      if (r.ok) $('lr-ut').prepend(el('div', {class: 'ok', text: r.besked}));
    } catch (e) { visaFel('lr-fel', e.message); }
  };

  // ---- förvaltningsvyn (admin)
  async function visaForvaltning() {
    vy('forvaltning'); visaFel('fv-fel', '');
    const ut = $('fv-ut');
    let d;
    try { d = await api('/forvaltning'); } catch (e) { ut.replaceChildren(); visaFel('fv-fel', e.message); return; }
    const t = d.totalt;
    const pausKnapp = (p) => p.ursprung !== 'egen' ? el('span', {class: 'muted liten', text: 'systemprofil'})
      : el('button', {class: 'btn sek liten', text: p.aktiv ? 'Pausa' : 'Aktivera', onclick: async (e) => {
          const knapp = e.currentTarget;
          try { await medSpinn(knapp, () => api(pidUrl(p.id) + '/aktiv', 'POST', {aktiv: !p.aktiv})); visaForvaltning(); }
          catch (err) { visaFel('fv-fel', err.message); } }});
    fyll(ut,
      el('div', {class: 'tal'},
        tal(t.bevakningar, `bevakningar · ${t.aktiva} aktiva`), tal(t.personer, 'ägare och medägare'),
        tal(t.med_teams, 'levererar till Teams'), tal(t.med_direkt, 'med direktnotis'),
        tal(t.doda_kallor, 'källor svarade inte senast', t.doda_kallor > 0), tal(t.larm_30, 'larm senaste 30 dagarna', t.larm_30 > 0)),
      d.profilfel.length ? el('div', {class: 'fel'}, el('b', {text: 'Profilfiler som inte går att läsa: '}), d.profilfel.join(' · ')) : null,
      el('div', {style: 'overflow-x:auto'}, el('table', {class: 'logg'},
        el('tr', {}, ...['Bevakning', 'Ägare', 'Senaste körning', '30 dagar', 'Källor', 'Leverans', ''].map(h => el('th', {text: h}))),
        ...d.profiler.map(p => {
          const doda = Object.entries(p.doda_kallor || {});
          const s = p.senast;
          return el('tr', {style: p.aktiv ? '' : 'opacity:.6'},
            el('td', {}, el('a', {href: '#', text: p.namn, onclick: (e) => { e.preventDefault(); const h = hittaProfil(p.id); if (h) oppnaProfil(h, 'traffar'); else visaTraffar(p.id); }}),
              el('div', {class: 'muted liten', text: `${p.ursprung === 'system' ? 'system' : 'egen'} · ${p.aktiv ? KADENS[p.kadens] || p.kadens : 'PAUSAD'}`})),
            el('td', {}, el('div', {text: p.agare}), p.medagare.length ? el('div', {class: 'muted liten', text: `+ ${p.medagare.length} medägare`}) : null),
            el('td', {}, s && s.tid ? el('div', {text: s.tid.slice(0, 16).replace('T', ' ')}) : el('span', {class: 'muted', text: 'aldrig'}),
              s && s.tid ? el('div', {class: 'muted liten', text: `${s.traffar ?? 0} träffar / ${s.bedomda ?? 0}` + (s.larm ? ' · ⚠️ larm' : '')}) : null),
            el('td', {}, el('div', {text: `${p.korningar_30} körningar · ${p.traffar_30} träffar`}),
              (p.larm_30 || p.leveransfel_30) ? el('div', {class: 'liten', style: 'color:var(--tegel)', text: `${p.larm_30} larm · ${p.leveransfel_30} leveransfel`}) : null),
            el('td', {}, el('div', {text: `${p.antal_kallor}`}),
              doda.length ? el('div', {class: 'liten', style: 'color:var(--tegel)', text: '⚠️ ' + doda.map(([n, k]) => `${n} (${k})`).join(', ')}) : null),
            el('td', {class: 'liten', text: [`${p.mottagare.length} mejl`, p.teams.kopplad ? 'Teams' : '', p.direkt_troskel ? `⚡${p.direkt_troskel}` : '',
              p.analys && p.analys.mall ? MALLNAMN[p.analys.mall] : ''].filter(Boolean).join(' · ')}),
            el('td', {}, pausKnapp(p)));
        }))),
      el('h3', {style: 'margin-top:22px', text: 'Egna källor'}),
      el('p', {class: 'hjalp', text: 'Källor som ägarna själva har lagt till. De är öppna — vilken publik webbplats som helst — men en domän kan spärras här. Spärren gäller all hämtning, även underdomäner.'}),
      (d.egna_kallor || []).length ? el('div', {style: 'overflow-x:auto'}, el('table', {class: 'logg'},
        el('tr', {}, ...['Domän', 'Källor', 'Bevakningar', ''].map(h => el('th', {text: h}))),
        ...d.egna_kallor.map(r => el('tr', {},
          el('td', {text: r.doman}),
          el('td', {}, ...r.kallor.map(k => el('div', {}, lank(k.url, k.namn), el('span', {class: 'muted liten', text: ` · ${FORM[k.form] || k.form}`})))),
          el('td', {class: 'liten', text: [...new Set(r.bevakningar)].join(' · ')}),
          el('td', {}, d.sparrade && d.sparrade[r.doman] ? el('span', {class: 'chip', text: 'spärrad'}) :
            el('button', {class: 'btn fara liten', text: 'Spärra', onclick: (e) => sparrDoman(e.currentTarget, r.doman)})))))) :
        el('p', {class: 'muted liten', text: 'Inga egna källor än.'}),
      Object.keys(d.sparrade || {}).length ? el('div', {},
        el('h3', {style: 'margin-top:18px', text: 'Spärrade domäner'}),
        ...Object.entries(d.sparrade).map(([dom, s]) => el('div', {class: 'rad'},
          el('span', {style: 'flex:1'}, el('b', {text: dom}), el('span', {class: 'muted liten', text: ` · spärrad ${(s.tid || '').slice(0, 10)} av ${s.av}${s.skal ? ' — ' + s.skal : ''}`})),
          el('button', {class: 'btn sek liten', text: 'Ta bort spärren', onclick: async (e) => {
            const knapp = e.currentTarget;
            try { await medSpinn(knapp, () => api('/sparrade-domaner/' + encodeURIComponent(dom), 'DELETE')); visaForvaltning(); }
            catch (err) { visaFel('fv-fel', err.message); } }})))) : null);
  }
  async function sparrDoman(knapp, dom) {
    const skal = prompt(`Spärra ${dom} för all omvärldsbevakning? Skriv gärna varför (syns för andra admins).`);
    if (skal === null) return;
    try { await medSpinn(knapp, () => api('/sparrade-domaner', 'POST', {doman: dom, skal})); visaForvaltning(); }
    catch (e) { visaFel('fv-fel', e.message); }
  }

  // ---- snabbrapport
  $('r-kor').onclick = async (ev) => {
    visaFel('r-fel', ''); const ut = $('r-ut'); ut.replaceChildren();
    try {
      const r = await medSpinn(ev.currentTarget, () => api('/snabbrapport', 'POST', {amne: $('r-amne').value, dagar: Number($('r-dagar').value)}));
      const kallor = new Map(r.kallor.map(k => [k.n, k]));
      fyll(ut,
        el('h3', {style: 'margin-top:18px', text: `${r.amne} — senaste ${r.dagar} dagarna`}),
        el('p', {text: r.sammanfattning}),
        ...r.teman.map(t => el('div', {class: 'tema'}, el('b', {text: t.rubrik}), el('p', {text: t.text}),
          t.kallor.length ? el('div', {class: 'muted liten'}, 'Källor: ', ...t.kallor.flatMap((n, i) => [i ? ', ' : '', lank((kallor.get(n) || {}).lank, `[${n}]`)])) : null)),
        r.saknas ? el('p', {class: 'muted liten', text: 'Underlaget räcker inte till: ' + r.saknas}) : null,
        r.kallor.length ? el('details', {}, el('summary', {class: 'liten', text: `Underlag (${r.kallor.length} rubriker)`}),
          el('ol', {class: 'kallista'}, ...r.kallor.map(k => el('li', {}, lank(k.lank, k.titel), k.publicerad ? ` (${k.publicerad})` : '')))) : null);
    } catch (e) { visaFel('r-fel', e.message); }
  };

  // Länken i analysmejlet (#cykel=<profil>/<cykel>) öppnar analysen direkt.
  laddaMina().then(() => {
    const m = /^#cykel=([^/]+)\/(.+)$/.exec(location.hash);
    if (m) { const p = hittaProfil(decodeURIComponent(m[1])); if (p) satsAktiv(p); visaCykel(decodeURIComponent(m[1]), decodeURIComponent(m[2])); }
    else if (location.hash === '#ledningsrapport') visaLedning();      // länken i månadsmejlet
  });
})();
</script>
</body></html>
""")
