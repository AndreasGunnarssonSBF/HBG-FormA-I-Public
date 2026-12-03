"""Första sidan (välkomst + samtycke) och hjälpsidan för FormA(I) (F-25).

Serveras av policy-tjänsten: GET /welcome och GET /help. Användaren måste godkänna
villkoren (auto-klassning + granskning, endast testdata) innan hen fortsätter in i
byggytan. Lägg bakom SSO + Traefik (samma inloggning som resten)."""

import json
import os
import re
from urllib.parse import urlsplit
from . import profil
from .tokens import FONT_LINK, MARKOR, TOKENS_CSS

from . import funktioner, funktionsgrupper
from . import adresser

# Gemensam FormA(I)-navbar för de FRISTÅENDE policy-sidorna (intranet, sharepoint, welcome,
# hjälp, bild, transkribering, bakom-kulisserna). De renderas som egna HTML-dokument utanför
# forma-ui:s React-app och saknade därför top-baren. Injiceras via with_nav() vid serveringen.
# Självständig CSS (prefix .fnav) så den inte krockar med varje sidas egen stil. Relativa
# länkar → funkar på forma-hosten (Traefik routar varje väg till rätt tjänst).
_NAV_STYLE = """
<style>
  .fnav{position:sticky;top:0;z-index:50;background:#fff;border-bottom:1px solid var(--line);
    box-shadow:0 1px 3px rgba(12,45,72,.06);font-family:'Segoe UI',Roboto,Arial,sans-serif}
  .fnav .fin{max-width:1120px;margin:0 auto;padding:9px 20px;display:flex;align-items:center;gap:14px;flex-wrap:wrap}
  .fnav .flogo{font-size:20px;font-weight:800;letter-spacing:.3px;color:var(--ink);text-decoration:none;white-space:nowrap}
  .fnav .flogo b{color:var(--ink-2)}
  .fnav .fnav-links{display:flex;gap:2px;flex-wrap:wrap;margin-left:auto}
  .fnav a.flink{color:var(--ink);text-decoration:none;font-size:14px;padding:7px 11px;border-radius:8px;
    white-space:nowrap;transition:background .12s,color .12s}
  .fnav a.flink:hover{background:var(--bris);color:var(--ink)}
  .fnav a.flink[aria-current="page"]{background:var(--accent);color:#fff}
</style>
"""

# Menyns poster kopplade till sin funktionsflagga (funktioner.py). Det här är den
# ENA av husets två menyer — SPA:ns banner ligger i forma-ui/src/components/Header.tsx
# och filtreras mot samma /funktioner. Går de isär ser användaren länken på ena
# stället men inte på andra, vilket är svårare att felsöka än att den saknas överallt.
_NAV_LANKAR: list[tuple[str, str, str]] = [
    ("bygg", "/", "Bygg"),
    # Chatt borttagen ur menyn 2026-11-06: den nås från lägesväljaren i
    # promptrutan på startsidan. /chatt finns kvar för gamla länkar.
    ("intranat", "/intranet", "Fråga intranätet"),
    ("sharepoint", "/sharepoint", "Fråga SharePoint"),
    # Absolut adress: sidan finns bara i den öppna delen (skapa.formai.example).
    ("bevakning", f"{adresser.SKAPA}/bevakning", "Omvärldsbevakning"),
    ("bild", "/bild", "Bildskapare"),
    ("transkribering", "/transkribering", "Transkribering"),
    ("behovsprocess", "/behov", "Behov och förankring"),   # AV som standard (funktioner.py)
    ("hjalp", "/welcome", "Hjälp"),
    ("bakom-kulisserna", "/bakom-kulisserna", "Bakom kulisserna"),
]


def _nav_html(current: str = "", epost: str | None = None) -> str:
    """Bygg navbaren med bara de funktioner DEN HÄR läsaren ska se. Läget läses vid
    varje sidvisning (filen är liten) så att en växel i admin gäller direkt.

    Två filter, inte ett:
      * funktionsflaggan — av för alla, satt av admin;
      * funktionsgrupperna — verktygen utöver grunden visas bara för gruppens
        medlemmar och admins (beställarbeslut 2026-11-02).

    Utan det andra filtret stod verktygen kvar i policy-sidornas meny för alla, trots
    att forma-ui:s banner dolde dem — samma halva lösning som gjorde att Lyssna-gruppen
    såg trasig ut från början. Att dölja är ändå kosmetik: grinden sitter i
    endpointen (funktionsgrupper.krav_tillgang)."""
    pa = funktioner.lage()
    lankar = []
    for fid, href, namn in _NAV_LANKAR:
        if not pa.get(fid, True):
            continue
        if not funktionsgrupper.har_tillgang(fid, epost):
            continue
        aktiv = ' aria-current="page"' if current and href == current else ""
        lankar.append(f'    <a class="flink" href="{href}"{aktiv}>{namn}</a>')
    return (
        _NAV_STYLE
        + '<div class="fnav"><div class="fin">\n'
        + '  <a class="flogo" href="/">( Form&#923;<b>(I)</b> )</a>\n'
        + '  <div class="fnav-links">\n'
        + "\n".join(lankar)
        + "\n  </div>\n</div></div>\n"
    )


def with_nav(html: str, current: str = "", epost: str | None = None) -> str:
    """Injicera FormA(I)-navbaren + designtokens på en fristående sida. `current` (en
    href, t.ex. '/intranet') markerar aktiv flik. Idempotent nog: hoppar över om baren
    redan finns.

    Tokenblocket läggs i <head>, FÖRE sidans egen <style>, så att en sida som vill
    avvika kan göra det — men ingen sida behöver känna till paletten för att följa
    den. Här sitter alltså hela organisationens färgsättning för de server-renderade
    sidorna på ETT ställe (tokens.py). Typsnittslänken följer med samma väg."""
    if 'class="fnav"' in html:
        return html
    html = med_tokens(html)
    return re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + _nav_html(current, epost), html, count=1)


def med_tokens(html: str) -> str:
    """Lägg in designtokens (+ Roboto) sist i <head>. Saknas <head> — vissa admin-sidor
    är fragment — läggs blocket först i dokumentet i stället; CSS-variabler ärvs ner
    ändå. Idempotent: kör den två gånger och du får ett block."""
    if MARKOR in html:              # redan injicerat
        return html
    block = f"{FONT_LINK}<style>{TOKENS_CSS}{profil.palett_css_sidor()}</style>"
    if "</head>" in html:
        return html.replace("</head>", block + "</head>", 1)
    return block + html


_STYLE = """
  :root{--navy:var(--ink);--teal:var(--accent);--muted:var(--ink-2);--line:var(--line);--bg:var(--bris);--amber:var(--ink);}
  *{box-sizing:border-box}
  body{margin:0;font-family:'Segoe UI',Roboto,Arial,sans-serif;color:var(--navy);background:#fff}
  .wrap{max-width:820px;margin:0 auto;padding:40px 24px 64px}
  .brand{font-size:30px;font-weight:700;letter-spacing:.5px}
  .brand .b{color:var(--teal)}
  h1{font-size:26px;margin:18px 0 6px}
  h2{font-size:18px;margin:26px 0 8px}
  p{line-height:1.6}
  .lead{color:var(--muted);font-size:16px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin:18px 0}
  .card{border:1px solid var(--line);border-radius:12px;padding:16px}
  .card b{display:block;margin-bottom:4px}
  .card span{color:var(--muted);font-size:14px}
  .consent{background:var(--bg);border:1px solid var(--line);border-radius:12px;padding:20px;margin:26px 0}
  .consent label{display:flex;gap:12px;align-items:flex-start;cursor:pointer}
  .consent input{margin-top:4px;width:20px;height:20px;flex:none}
  .consent ul{margin:8px 0 0;padding-left:20px;color:var(--muted)}
  .warn{color:var(--amber);font-weight:600}
  .actions{display:flex;gap:14px;align-items:center;margin-top:18px;flex-wrap:wrap}
  button{font:inherit;border:none;border-radius:10px;padding:12px 22px;cursor:pointer;background:var(--teal);color:#fff;font-weight:600}
  button:disabled{background:var(--bris-solid);cursor:not-allowed}
  a{color:var(--teal)}
  .help-link{font-weight:600}
  .foot{color:var(--muted);font-size:13px;margin-top:30px;border-top:1px solid var(--line);padding-top:14px}
"""

WELCOME_HTML = """<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Välkommen till FormA(I)</title><style>""" + _STYLE + adresser.fyll("""</style></head>
<body><div class="wrap">
  <div class="brand">( Form&#923;<span class="b">(I)</span> )</div>
  <h1>Välkommen!</h1>
  <p class="lead">Här bygger du små, egna webbappar genom att beskriva vad du vill ha —
  AI:n bygger dem åt dig. Ingen programmering krävs.</p>

  <h2>Vad du kan göra</h2>
  <div class="grid">
    <div class="card"><b>Beskriv i text</b><span>Skriv vad appen ska göra, t.ex. ett anmälningsformulär eller en enkel dashboard.</span></div>
    <div class="card"><b>Utgå från en mall</b><span>Färdiga mallar för olika förvaltningar — välj en och bygg vidare.</span></div>
    <div class="card"><b>Se den live</b><span>Appen visas direkt bredvid texten och uppdateras medan du bygger.</span></div>
    <div class="card"><b>Publicera internt</b><span>När den är klar får den en egen adress bakom inloggning.</span></div>
  </div>

  <p><a class="help-link" href="/help" target="_blank">Så funkar det — hjälp &amp; detaljer ↗</a></p>

  <div class="consent">
    <label>
      <input type="checkbox" id="agree">
      <span>
        <b>Innan du börjar — godkänn villkoren:</b>
        <ul>
          <li>FormA(I) <b>läser och klassar automatiskt</b> det du bygger (auto-klassning),
              och osäkra fall <b>granskas av en person</b> innan de släpps vidare.</li>
          <li>Känslighetsnivån styr vilken AI som används. <b>Känsligt material hanteras bara av
              AI:n på organisationens egen server</b> och skickas aldrig till någon extern AI-tjänst.
              Servern drivs av [[DRIFTLEVERANTOR]] och står i Sverige – inte fysiskt
              i [[ORG_ORT]].</li>
          <li class="warn">I piloten använder jag endast testdata — inga riktiga känsliga
              personuppgifter matas in.</li>
        </ul>
      </span>
    </label>
  </div>

  <div class="actions">
    <button id="continue" disabled onclick="accept()">Fortsätt till FormA(I)</button>
    <span id="status" style="color:var(--muted);font-size:14px"></span>
  </div>

  <div class="foot">Ditt godkännande loggas (vem och när) för spårbarhet. Frågor om dataskydd?
  Kontakta plattformsteamet / dataskyddsombud.</div>
</div>
<script>
  var cb=document.getElementById('agree'), btn=document.getElementById('continue');
  cb.addEventListener('change',function(){btn.disabled=!cb.checked});
  // Har användaren redan godkänt? Hoppa då direkt.
  fetch('/consent/status').then(r=>r.json()).then(function(d){
    if(d && d.consented){ document.getElementById('status').textContent='Du har redan godkänt — du kan fortsätta.'; btn.disabled=false; cb.checked=true; }
  }).catch(function(){});
  async function accept(){
    btn.disabled=true; document.getElementById('status').textContent='Sparar…';
    try{ await fetch('/consent',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}); }catch(e){}
    window.location.href='/';
  }
</script>
</body></html>""")

HELP_HTML = """<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) — Så funkar det</title><style>""" + _STYLE + adresser.fyll("""</style></head>
<body><div class="wrap">
  <div class="brand">( Form&#923;<span class="b">(I)</span> )</div>
  <h1>Så funkar det</h1>
  <p class="lead">En guide i klarspråk — vad du kan bygga, hur du gör, och hur vi håller
  det tryggt.</p>

  <h2>1. Bygg en app, steg för steg</h2>
  <p>1) <b>Beskriv</b> vad du vill ha i chatten (eller välj en mall). 2) <b>AI:n bygger</b>
  appen och visar den live. 3) Be om <b>ändringar</b> i vanligt språk. 4) En kort
  <b>byggdagbok</b> skapas automatiskt. 5) När den är klar <b>publicerar</b> du den
  internt på en egen adress.</p>
  <p>Bygga, chatta och läsa Bakom kulisserna kan alla. Övriga verktyg, som transkribering och
  bildskaparen, öppnas per grupp: behöver du något av dem, be en administratör lägga till dig.</p>

  <h2>2. Mallar</h2>
  <p>Det finns färdiga startpunkter anpassade för olika förvaltningar (t.ex.
  klarspråksöversättning, samrådsanalys, fältinspektion, mötessammanfattning). Varje
  mall har redan rätt känslighetsnivå förifylld.</p>

  <h2>3. Vad får jag mata in? (viktigt)</h2>
  <p>I piloten gäller <b>endast testdata</b> — inga riktiga känsliga personuppgifter.
  Behöver appen hantera personuppgifter på riktigt görs det först efter en
  dataskyddsbedömning (DPIA) i nästa fas.</p>

  <h2>4. Auto-klassning — du behöver inte vara expert</h2>
  <p>AI:n bedömer automatiskt hur känsligt ditt innehåll är (öppen, intern,
  personuppgift, känslig) och anpassar vilken AI som får användas. Är något oklart
  väljs den <b>säkraste</b> nivån, och vid signal om personuppgifter ställs en enkel
  fråga. <b>Känsligt material hanteras bara av AI:n på organisationens egen server</b> och skickas aldrig
  till någon extern AI-tjänst. Servern drivs av [[DRIFTLEVERANTOR]] och står i
  Sverige – inte fysiskt i [[ORG_ORT]]. Osäkra fall granskas av en person.</p>

  <h2>5. Publicera, dela och ta bort</h2>
  <p>Färdiga appar får en egen intern adress bakom inloggning, sparas på organisationens
  servrar och överlever omstart. Du kan pausa, ändra eller ta bort en app när som helst.</p>

  <h2>6. Trygghet &amp; spårbarhet</h2>
  <p>Allt sker bakom inloggning med organisationens konto, allt loggas (vem byggde vad, med
  vilken AI), och plattformen är stängd utåt. Det är så vi kan göra detta tryggt för
  ett kommunalt verktyg.</p>

  <h2>7. Bygga eget program mot FormA(I) (API)</h2>
  <p>Ska du bygga en app utanför FormA(I) — eller ett n8n-flöde, eller en egen AI-agent —
  kan du få en <b>API-nyckel</b> och använda organisationens modeller, klassningen och registren
  direkt. Nyckeln beviljas av en admin efter ansökan.
  <a href="/api/portal">Utvecklarportalen: kom igång på fem minuter →</a></p>

  <p style="margin-top:24px"><a href="/welcome">← Tillbaka till startsidan</a></p>
</div></body></html>""")

# --- Bildskapande (egen sida) -------------------------------------------------
# Postar till POST /images (innehållssäkerhet + automatisk AI-märkning sker där).
# Bilden levereras som b64 PNG (märkt) eller url. Bakom samtycke + SSO via Traefik.
_BILD_STYLE = """
  .field{margin:18px 0}
  .field label{display:block;font-weight:600;margin-bottom:6px}
  textarea{width:100%;min-height:96px;padding:12px;border:1px solid var(--line);border-radius:10px;font:inherit;resize:vertical}
  select{padding:10px 12px;border:1px solid var(--line);border-radius:10px;font:inherit;background:#fff}
  .result{margin-top:24px}
  .imgcard{border:1px solid var(--line);border-radius:12px;padding:14px;margin-top:14px;display:inline-block;max-width:100%}
  .imgcard img{display:block;max-width:100%;height:auto;border-radius:8px}
  .imgcard .dl{display:inline-block;margin-top:10px;font-weight:600}
  .disclosure{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:12px 14px;color:var(--muted);font-size:14px;margin-top:14px}
  .err{color:var(--tegel);background:var(--tegel-bg);border:1px solid var(--tegel-line);border-radius:10px;padding:12px 14px;margin-top:14px}
  .spin{display:inline-block;width:18px;height:18px;border:3px solid var(--line);border-top-color:var(--teal);border-radius:50%;animation:sp .8s linear infinite;vertical-align:-4px;margin-right:8px}
  @keyframes sp{to{transform:rotate(360deg)}}
"""

BILD_HTML = """<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) — Skapa bild</title><style>""" + _STYLE + _BILD_STYLE + """</style></head>
<body><div class="wrap">
  <div class="brand">( Form&#923;<span class="b">(I)</span> )</div>
  <h1>Skapa bild</h1>
  <p class="lead">Beskriv bilden du vill ha så genererar AI:n den. Bilderna märks
  automatiskt som AI-genererade. Använd endast för icke-känsligt material.</p>

  <div class="field">
    <label for="prompt">Beskriv bilden</label>
    <textarea id="prompt" placeholder="T.ex. en akvarell av Exempelbys hamn i soluppgång, lugn stämning"></textarea>
  </div>

  <div class="field">
    <label for="size">Format</label>
    <select id="size">
      <option value="1024x1024">Kvadrat (1024×1024)</option>
      <option value="1536x1024">Liggande (1536×1024)</option>
      <option value="1024x1536">Stående (1024×1536)</option>
    </select>
  </div>

  <div class="actions">
    <button id="gen" onclick="generate()">Skapa bild</button>
    <span id="status" style="color:var(--muted);font-size:14px"></span>
  </div>

  <div class="result" id="result"></div>

  <div class="foot">Bildgenerering sker via en molntjänst med inbyggd innehållssäkerhet.
  Mata inte in känsliga personuppgifter. Bilderna märks som AI-genererade (etikett + metadata).</div>
</div>
<script>
  var btn=document.getElementById('gen'), st=document.getElementById('status'), res=document.getElementById('result');
  async function generate(){
    var prompt=document.getElementById('prompt').value.trim();
    var size=document.getElementById('size').value;
    res.innerHTML='';
    if(!prompt){ st.textContent='Skriv en beskrivning först.'; return; }
    btn.disabled=true; st.innerHTML='<span class="spin"></span>Skapar bild… (kan ta en stund)';
    try{
      var r=await fetch('/images',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({prompt:prompt,size:size,n:1})});
      var d=await r.json();
      if(!r.ok || d.ok===false){
        var msg=(d && d.reason) ? d.reason : ('Kunde inte skapa bild (fel '+r.status+').');
        res.innerHTML='<div class="err">'+msg+'</div>'; st.textContent=''; btn.disabled=false; return;
      }
      var items=(d.data||[]);
      if(!items.length){ res.innerHTML='<div class="err">Inget bildsvar mottogs.</div>'; st.textContent=''; btn.disabled=false; return; }
      var html='';
      items.forEach(function(it){
        var src = it.b64_json ? ('data:image/png;base64,'+it.b64_json) : (it.url||'');
        if(!src) return;
        html += '<div class="imgcard"><img src="'+src+'" alt="AI-genererad bild">'+
                '<a class="dl" href="'+src+'" download="forma-bild.png">Ladda ner ↓</a></div>';
      });
      if(d.disclosure){ html += '<div class="disclosure">ℹ️ '+d.disclosure+'</div>'; }
      res.innerHTML=html; st.textContent='Klart.';
    }catch(e){
      res.innerHTML='<div class="err">Något gick fel: '+e+'</div>'; st.textContent='';
    }
    btn.disabled=false;
  }
</script>
</body></html>"""


# --- Fråga intranätet — egen sida ---------------------------------
# Människo-yta för intranät-agenten. Samma motor som MCP-verktyget sok_intranat
# (intranat.answer) men via POST /intranet/fraga. Ligger bakom SSO (forma-hosten)
# → bara inloggad personal. Allt körs lokalt (embeddings + svar på organisationens server).
def _intranat_ursprung() -> str:
    """Intranätets ursprung (schema + värd) som JS-sträng för sidans källfilter. Tom när
    intranätet inte är kopplat – då är sidan ändå avstängd (funktioner.py)."""
    delar = urlsplit(os.getenv("INTRANET_BASE_URL", "").strip())
    ursprung = f"{delar.scheme}://{delar.netloc}" if delar.scheme in ("http", "https") and delar.netloc else ""
    return json.dumps(ursprung).replace("<", r"\u003c")


INTRANAT_HTML = adresser.fyll(r"""<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) — Fråga intranätet</title>
<style>
  :root{
    --navy:var(--ink); --navy-2:var(--ink); --teal:var(--accent); --teal-d:var(--accent-dk);
    --ink:var(--ink); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris); --bg-2:var(--bris);
    --card:#ffffff; --ring:rgba(14,149,148,.30); --shadow:0 16px 44px rgba(12,45,72,.14);
  }
  *{box-sizing:border-box}
  html,body{margin:0}
  body{
    font-family:'Segoe UI',system-ui,-apple-system,Roboto,Arial,sans-serif;
    color:var(--ink); background:linear-gradient(180deg,var(--bg-2),var(--bg)) no-repeat;
    background-attachment:fixed; min-height:100vh; line-height:1.6;
  }
  a{color:var(--teal-d);text-decoration:none} a:hover{text-decoration:underline}

  /* Topprad */
  .topbar{background:var(--card);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
  .topbar .inner{max-width:860px;margin:0 auto;padding:14px 22px;display:flex;align-items:center;justify-content:space-between}
  .brand{font-size:21px;font-weight:800;letter-spacing:.3px;color:var(--navy)}
  .brand .b{color:var(--teal)}
  .tag{font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;
    color:var(--teal-d);background:rgba(14,149,148,.10);border:1px solid rgba(14,149,148,.22);
    padding:5px 11px;border-radius:999px}

  .wrap{max-width:860px;margin:0 auto;padding:34px 22px 72px}

  /* Hero */
  .eyebrow{color:var(--teal-d);font-weight:800;font-size:12.5px;letter-spacing:.12em;text-transform:uppercase;margin:6px 0 8px}
  h1{font-size:32px;line-height:1.15;margin:0 0 10px;color:var(--navy);letter-spacing:-.01em}
  .lead{color:var(--muted);font-size:16.5px;margin:0 0 22px;max-width:60ch}

  /* Sökkort */
  .card{background:var(--card);border:1px solid var(--line);border-radius:18px;box-shadow:var(--shadow)}
  .search{padding:24px;border-top:5px solid var(--teal)}
  .search label{display:block;font-weight:800;color:var(--navy);margin:0 0 10px;font-size:16px}
  .ta-wrap{position:relative}
  .ta-wrap .ic{position:absolute;left:16px;top:16px;width:20px;height:20px;color:var(--teal-d);pointer-events:none}
  textarea{
    width:100%;min-height:128px;resize:vertical;padding:16px 16px 16px 48px;font-size:16.5px;font-family:inherit;color:var(--ink);
    border:2px solid var(--line);border-radius:14px;background:var(--bris);
    box-shadow:inset 0 1px 2px rgba(12,45,72,.05);transition:border-color .15s, box-shadow .15s, background .15s;
  }
  textarea::placeholder{color:var(--ink-2)}
  textarea:focus{outline:none;border-color:var(--teal);background:#fff;box-shadow:0 0 0 4px var(--ring)}

  .row{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-top:14px;flex-wrap:wrap}
  .chips{display:flex;gap:8px;flex-wrap:wrap;flex:1;min-width:0}
  .chip{background:#fff;border:1px solid var(--line);color:var(--muted);border-radius:999px;
    padding:7px 13px;font-size:13px;cursor:pointer;transition:all .15s;white-space:nowrap}
  .chip:hover{border-color:var(--teal);color:var(--teal-d);background:rgba(14,149,148,.06)}

  .btn{display:inline-flex;align-items:center;gap:9px;border:none;cursor:pointer;font:inherit;font-weight:700;
    color:#fff;background:linear-gradient(180deg,var(--teal),var(--teal-d));
    padding:12px 22px;border-radius:12px;box-shadow:0 6px 16px rgba(11,122,121,.28);
    transition:transform .12s, box-shadow .12s, opacity .12s;white-space:nowrap}
  .btn:hover{transform:translateY(-1px);box-shadow:0 10px 22px rgba(11,122,121,.34)}
  .btn:active{transform:translateY(0)}
  .btn:disabled{opacity:.6;cursor:not-allowed;transform:none;box-shadow:none}
  .btn svg{width:17px;height:17px;flex:none}
  .hint{color:var(--muted);font-size:12.5px;margin-top:10px}
  kbd{font:inherit;font-size:11.5px;background:var(--bris);border:1px solid var(--line);border-bottom-width:2px;border-radius:5px;padding:1px 6px;color:var(--muted)}

  /* Resultat */
  #result{margin-top:22px}
  .answer-card{padding:22px 22px 8px;border-left:4px solid var(--teal)}
  .ac-head{display:flex;align-items:center;gap:9px;margin-bottom:6px}
  .ac-head .dot{width:8px;height:8px;border-radius:50%;background:var(--teal)}
  .ac-head h2{font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:0;font-weight:800}
  .answer{color:var(--ink);font-size:16px}
  .answer p{margin:0 0 12px} .answer strong{color:var(--navy)}
  .answer .cite{font-size:11px;font-weight:700;color:var(--teal-d);vertical-align:super}

  .src{border-top:1px solid var(--line);margin:14px 0 0;padding:16px 22px 20px}
  .src h3{font-size:12.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:0 0 12px;font-weight:800}
  .src ol{list-style:none;margin:0;padding:0;display:grid;gap:9px}
  .src li{display:flex;align-items:flex-start;gap:11px}
  .src .n{flex:none;width:22px;height:22px;border-radius:6px;background:var(--navy);color:#fff;
    font-size:12px;font-weight:700;display:flex;align-items:center;justify-content:center;margin-top:1px}
  .src .lnk{min-width:0}
  .src .lnk a{color:var(--navy);font-weight:600;word-break:break-word;display:block;line-height:1.4}
  .src .lnk a:hover{color:var(--teal-d)}
  .src .path{color:var(--muted);font-size:12.5px}
  .src .sc{flex:none;color:var(--teal-d);background:rgba(14,149,148,.10);border-radius:999px;
    font-size:11.5px;font-weight:700;padding:2px 9px;margin-top:2px}

  /* Tillstånd */
  .status{display:flex;align-items:center;gap:10px;color:var(--muted);font-size:14.5px;padding:20px 22px}
  .spin{width:18px;height:18px;border:2.5px solid var(--line);border-top-color:var(--teal);border-radius:50%;
    animation:sp .8s linear infinite;flex:none}
  @keyframes sp{to{transform:rotate(360deg)}}
  .err{color:var(--tegel);background:var(--tegel-bg);border:1px solid var(--tegel-line);border-radius:14px;padding:16px 18px}

  .foot{color:var(--muted);font-size:13px;margin-top:26px;display:flex;gap:9px;align-items:flex-start}
  .foot svg{flex:none;width:16px;height:16px;margin-top:2px;color:var(--teal-d)}

  @media (max-width:560px){
    h1{font-size:26px} .btn{width:100%;justify-content:center} .row{flex-direction:column;align-items:stretch}
  }
</style></head>
<body>

  <div class="wrap">
    <div class="eyebrow">Fråga intranätet</div>
    <h1>Hitta svar i intranätet</h1>
    <p class="lead">Ställ en fråga i vanligt språk. AI:n söker i [[ORG_GENITIV]] intranät och
    svarar med länkar till källorna. Både frågan och svaret hanteras av AI:n på organisationens egen server
    och skickas aldrig till någon extern AI-tjänst. Servern drivs av [[DRIFTLEVERANTOR]] och står i Sverige – inte fysiskt i [[ORG_ORT]].</p>

    <div class="card search">
      <label for="q">Skriv din fråga här</label>
      <div class="ta-wrap">
        <svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"></circle><path d="m21 21-4.3-4.3"></path></svg>
        <textarea id="q" rows="3" placeholder="T.ex. Hur ansöker jag om semester? Var bokar jag ett konferensrum?"></textarea>
      </div>
      <div class="row">
        <div class="chips" id="chips">
          <button class="chip" type="button">Hur märker jag AI-genererat material?</button>
          <button class="chip" type="button">Vad är PRIMA-ramverket?</button>
          <button class="chip" type="button">Hur bokar jag ett konferensrum?</button>
        </div>
        <button class="btn" id="ask" type="button">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"></circle><path d="m21 21-4.3-4.3"></path></svg>
          Sök i intranätet
        </button>
      </div>
      <div class="hint">Tips: tryck <kbd>Ctrl</kbd>+<kbd>Enter</kbd> för att söka.</div>
    </div>

    <div id="result" aria-live="polite"></div>

    <div class="foot">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>
      <span>Svaret kommer från en AI som läst intranätets sidor och kan ha fel — följ alltid käll-länken
      för att bekräfta. Mata inte in känsliga personuppgifter i frågan.</span>
    </div>
  </div>

<script>
  var qEl=document.getElementById('q'), btn=document.getElementById('ask'), res=document.getElementById('result');
  document.getElementById('chips').addEventListener('click',function(e){
    if(e.target.classList.contains('chip')){ qEl.value=e.target.textContent.trim(); qEl.focus(); }
  });
  qEl.addEventListener('keydown',function(e){ if(e.key==='Enter' && (e.ctrlKey||e.metaKey)){ e.preventDefault(); fraga(); }});
  btn.addEventListener('click',fraga);

  function esc(s){ var d=document.createElement('div'); d.textContent=(s==null?'':String(s)); return d.innerHTML; }
  // Bara länkar till intranätets eget ursprung (INTRANET_BASE_URL) visas som källor.
  var INTRANAT=[[INTRANAT_URSPRUNG]];
  function safeUrl(u){ try{ return (typeof u==='string' && INTRANAT && new URL(u).origin===INTRANAT) ? u : ''; }catch(e){ return ''; } }
  function fmtAnswer(t){
    // Escapa forst, applicera sedan BARA kanda, sakra transformationer.
    var h=esc(t||'');
    h=h.replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');   // **fet**
    h=h.replace(/\[(\d+)\]/g,'<span class="cite">[$1]</span>'); // [1] citat
    h=h.split(/\n{2,}/).map(function(p){ return '<p>'+p.replace(/\n/g,'<br>')+'</p>'; }).join('');
    return h;
  }
  function pathOf(u){ try{ var x=new URL(u); return x.pathname; }catch(e){ return u; } }

  function setBusy(b){
    btn.disabled=b;
    if(b){ res.innerHTML='<div class="card"><div class="status"><span class="spin"></span>Söker i intranätet…</div></div>'; }
  }

  function renderIntranet(answerText, srcs){
    var html='<div class="card">';
    html+='<div class="answer-card"><div class="ac-head"><span class="dot"></span><h2>Svar</h2></div>'+
          '<div class="answer">'+fmtAnswer(answerText)+'</div></div>';
    var use=(srcs||[]).filter(function(s){ return safeUrl(s.url); });
    if(use.length){
      html+='<div class="src"><h3>Källor ('+use.length+')</h3><ol>';
      use.forEach(function(s,i){
        var u=safeUrl(s.url);
        html+='<li><span class="n">'+(i+1)+'</span><span class="lnk">'+
              '<a href="'+esc(u)+'" target="_blank" rel="noopener">'+esc(pathOf(u))+'</a>'+
              '<div class="path">'+esc(INTRANAT.replace(/^https?:\/\//,''))+'</div></span>'+
              (s.score!=null?'<span class="sc">'+esc((s.score*100).toFixed(0))+'%</span>':'')+'</li>';
      });
      html+='</ol></div>';
    }
    html+='</div>';
    res.innerHTML=html;
  }

  // Strömmande svar (SSE): tokens visas löpande i stället för att vänta på hela svaret.
  async function fraga(){
    var q=qEl.value.trim();
    if(!q){ res.innerHTML='<div class="card"><div class="status">Skriv en fråga först.</div></div>'; qEl.focus(); return; }
    setBusy(true);
    var answerText='', srcs=[], started=false;
    try{
      var r=await fetch('/intranet/fraga/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fraga:q})});
      if(!r.ok || !r.body){
        res.innerHTML='<div class="err">Kunde inte söka just nu (fel '+r.status+').</div>'; setBusy(false); return;
      }
      var reader=r.body.getReader(), dec=new TextDecoder(), buf='';
      while(true){
        var chunk=await reader.read();
        if(chunk.done) break;
        buf+=dec.decode(chunk.value,{stream:true});
        var parts=buf.split('\n\n'); buf=parts.pop();
        for(var i=0;i<parts.length;i++){
          var pos=parts[i].indexOf('data:'); if(pos<0) continue;
          var payload=parts[i].slice(pos+5).trim(); if(!payload) continue;
          var ev; try{ ev=JSON.parse(payload); }catch(e){ continue; }
          if(ev.type==='token'){ answerText+=ev.text; started=true; renderIntranet(answerText, srcs); }
          else if(ev.type==='sources'){ srcs=ev.sources||[]; renderIntranet(answerText, srcs); }
          else if(ev.type==='error'){ res.innerHTML='<div class="err">'+esc(ev.reason||'Kunde inte söka just nu.')+'</div>'; setBusy(false); return; }
        }
      }
      if(!started){ res.innerHTML='<div class="card"><div class="status">Inget svar.</div></div>'; }
    }catch(e){
      res.innerHTML='<div class="err">Något gick fel: '+esc(e)+'</div>';
    }
    setBusy(false);
  }
</script>
</body></html>""").replace("[[INTRANAT_URSPRUNG]]", _intranat_ursprung())


# --- Fråga SharePoint (kurerade stadsdokument) — egen sida -------------------
# Människo-yta för SharePoint-agenten. Samma motor som MCP-verktyget
# sok_sharepoint (sharepoint.answer) men via POST /sharepoint/fraga. Bakom SSO
# (forma-hosten) → bara inloggad personal. Allt körs lokalt (embeddings + svar).
# Källor kan vara klickbara SharePoint-länkar ELLER filnamn (om ingen URL angavs).
SHAREPOINT_HTML = adresser.fyll(r"""<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) — Fråga SharePoint</title>
<style>
  :root{
    --navy:var(--ink); --navy-2:var(--ink); --teal:var(--accent); --teal-d:var(--accent-dk);
    --ink:var(--ink); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris); --bg-2:var(--bris);
    --card:#ffffff; --ring:rgba(14,149,148,.30); --shadow:0 16px 44px rgba(12,45,72,.14);
  }
  *{box-sizing:border-box}
  html,body{margin:0}
  body{
    font-family:'Segoe UI',system-ui,-apple-system,Roboto,Arial,sans-serif;
    color:var(--ink); background:linear-gradient(180deg,var(--bg-2),var(--bg)) no-repeat;
    background-attachment:fixed; min-height:100vh; line-height:1.6;
  }
  a{color:var(--teal-d);text-decoration:none} a:hover{text-decoration:underline}
  .topbar{background:var(--card);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
  .topbar .inner{max-width:860px;margin:0 auto;padding:14px 22px;display:flex;align-items:center;justify-content:space-between}
  .brand{font-size:21px;font-weight:800;letter-spacing:.3px;color:var(--navy)}
  .brand .b{color:var(--teal)}
  .tag{font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;
    color:var(--teal-d);background:rgba(14,149,148,.10);border:1px solid rgba(14,149,148,.22);
    padding:5px 11px;border-radius:999px}
  .wrap{max-width:860px;margin:0 auto;padding:34px 22px 72px}
  .eyebrow{color:var(--teal-d);font-weight:800;font-size:12.5px;letter-spacing:.12em;text-transform:uppercase;margin:6px 0 8px}
  h1{font-size:32px;line-height:1.15;margin:0 0 10px;color:var(--navy);letter-spacing:-.01em}
  .lead{color:var(--muted);font-size:16.5px;margin:0 0 22px;max-width:60ch}
  .card{background:var(--card);border:1px solid var(--line);border-radius:18px;box-shadow:var(--shadow)}
  .search{padding:24px;border-top:5px solid var(--teal)}
  .search label{display:block;font-weight:800;color:var(--navy);margin:0 0 10px;font-size:16px}
  .ta-wrap{position:relative}
  .ta-wrap .ic{position:absolute;left:16px;top:16px;width:20px;height:20px;color:var(--teal-d);pointer-events:none}
  textarea{
    width:100%;min-height:128px;resize:vertical;padding:16px 16px 16px 48px;font-size:16.5px;font-family:inherit;color:var(--ink);
    border:2px solid var(--line);border-radius:14px;background:var(--bris);
    box-shadow:inset 0 1px 2px rgba(12,45,72,.05);transition:border-color .15s, box-shadow .15s, background .15s;
  }
  textarea::placeholder{color:var(--ink-2)}
  textarea:focus{outline:none;border-color:var(--teal);background:#fff;box-shadow:0 0 0 4px var(--ring)}
  .row{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-top:14px;flex-wrap:wrap}
  .chips{display:flex;gap:8px;flex-wrap:wrap;flex:1;min-width:0}
  .chip{background:#fff;border:1px solid var(--line);color:var(--muted);border-radius:999px;
    padding:7px 13px;font-size:13px;cursor:pointer;transition:all .15s;white-space:nowrap}
  .chip:hover{border-color:var(--teal);color:var(--teal-d);background:rgba(14,149,148,.06)}
  .btn{display:inline-flex;align-items:center;gap:9px;border:none;cursor:pointer;font:inherit;font-weight:700;
    color:#fff;background:linear-gradient(180deg,var(--teal),var(--teal-d));
    padding:12px 22px;border-radius:12px;box-shadow:0 6px 16px rgba(11,122,121,.28);
    transition:transform .12s, box-shadow .12s, opacity .12s;white-space:nowrap}
  .btn:hover{transform:translateY(-1px);box-shadow:0 10px 22px rgba(11,122,121,.34)}
  .btn:active{transform:translateY(0)}
  .btn:disabled{opacity:.6;cursor:not-allowed;transform:none;box-shadow:none}
  .btn svg{width:17px;height:17px;flex:none}
  .hint{color:var(--muted);font-size:12.5px;margin-top:10px}
  kbd{font:inherit;font-size:11.5px;background:var(--bris);border:1px solid var(--line);border-bottom-width:2px;border-radius:5px;padding:1px 6px;color:var(--muted)}
  #result{margin-top:22px}
  .answer-card{padding:22px 22px 8px;border-left:4px solid var(--teal)}
  .ac-head{display:flex;align-items:center;gap:9px;margin-bottom:6px}
  .ac-head .dot{width:8px;height:8px;border-radius:50%;background:var(--teal)}
  .ac-head h2{font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:0;font-weight:800}
  .answer{color:var(--ink);font-size:16px}
  .answer p{margin:0 0 12px} .answer strong{color:var(--navy)}
  .answer .cite{font-size:11px;font-weight:700;color:var(--teal-d);vertical-align:super}
  .src{border-top:1px solid var(--line);margin:14px 0 0;padding:16px 22px 20px}
  .src h3{font-size:12.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:0 0 12px;font-weight:800}
  .src ol{list-style:none;margin:0;padding:0;display:grid;gap:9px}
  .src li{display:flex;align-items:flex-start;gap:11px}
  .src .n{flex:none;width:22px;height:22px;border-radius:6px;background:var(--navy);color:#fff;
    font-size:12px;font-weight:700;display:flex;align-items:center;justify-content:center;margin-top:1px}
  .src .lnk{min-width:0}
  .src .lnk a{color:var(--navy);font-weight:600;word-break:break-word;display:block;line-height:1.4}
  .src .lnk a:hover{color:var(--teal-d)}
  .src .lnk .file{color:var(--navy);font-weight:600;word-break:break-word;display:block;line-height:1.4}
  .src .path{color:var(--muted);font-size:12.5px}
  .src .sc{flex:none;color:var(--teal-d);background:rgba(14,149,148,.10);border-radius:999px;
    font-size:11.5px;font-weight:700;padding:2px 9px;margin-top:2px}
  .status{display:flex;align-items:center;gap:10px;color:var(--muted);font-size:14.5px;padding:20px 22px}
  .spin{width:18px;height:18px;border:2.5px solid var(--line);border-top-color:var(--teal);border-radius:50%;
    animation:sp .8s linear infinite;flex:none}
  @keyframes sp{to{transform:rotate(360deg)}}
  .err{color:var(--tegel);background:var(--tegel-bg);border:1px solid var(--tegel-line);border-radius:14px;padding:16px 18px}
  .foot{color:var(--muted);font-size:13px;margin-top:26px;display:flex;gap:9px;align-items:flex-start}
  .foot svg{flex:none;width:16px;height:16px;margin-top:2px;color:var(--teal-d)}
  @media (max-width:560px){
    h1{font-size:26px} .btn{width:100%;justify-content:center} .row{flex-direction:column;align-items:stretch}
  }
</style></head>
<body>

  <div class="wrap">
    <div class="eyebrow">Fråga SharePoint</div>
    <h1>Hitta svar i organisationens dokument</h1>
    <p class="lead">Ställ en fråga i vanligt språk. AI:n söker i de dokument som laddats upp från
    SharePoint och svarar med hänvisning till källorna. Allt hanteras av AI:n på organisationens egen server
    och skickas aldrig till någon extern AI-tjänst. Servern drivs av [[DRIFTLEVERANTOR]] och står i Sverige – inte fysiskt i [[ORG_ORT]].</p>

    <div class="card search">
      <label for="q">Skriv din fråga här</label>
      <div class="ta-wrap">
        <svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"></circle><path d="m21 21-4.3-4.3"></path></svg>
        <textarea id="q" rows="3" placeholder="T.ex. Vad säger riktlinjen om distansarbete? Vilka steg gäller vid en incident?"></textarea>
      </div>
      <div class="row">
        <div class="chips" id="chips">
          <button class="chip" type="button">Vad säger riktlinjen om distansarbete?</button>
          <button class="chip" type="button">Vilka steg gäller vid en incident?</button>
          <button class="chip" type="button">Var hittar jag rutinen för inköp?</button>
        </div>
        <button class="btn" id="ask" type="button">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"></circle><path d="m21 21-4.3-4.3"></path></svg>
          Sök i dokumenten
        </button>
      </div>
      <div class="hint">Tips: tryck <kbd>Ctrl</kbd>+<kbd>Enter</kbd> för att söka.</div>
    </div>

    <div id="result" aria-live="polite"></div>

    <div class="foot">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>
      <span>Svaret kommer från en AI som läst organisationens uppladdade dokument och kan ha fel — följ alltid
      källan för att bekräfta. Mata inte in känsliga personuppgifter i frågan.</span>
    </div>
  </div>

<script>
  var qEl=document.getElementById('q'), btn=document.getElementById('ask'), res=document.getElementById('result');
  document.getElementById('chips').addEventListener('click',function(e){
    if(e.target.classList.contains('chip')){ qEl.value=e.target.textContent.trim(); qEl.focus(); }
  });
  qEl.addEventListener('keydown',function(e){ if(e.key==='Enter' && (e.ctrlKey||e.metaKey)){ e.preventDefault(); fraga(); }});
  btn.addEventListener('click',fraga);

  function esc(s){ var d=document.createElement('div'); d.textContent=(s==null?'':String(s)); return d.innerHTML; }
  // Källa kan vara en URL (klickbar) eller ett filnamn (visas som text). Tillåt bara http(s).
  function safeUrl(u){ return (typeof u==='string' && /^https?:\/\//i.test(u)) ? u : ''; }
  function hostOf(u){ try{ return new URL(u).host; }catch(e){ return ''; } }
  function labelOf(u){ try{ var x=new URL(u); return (x.pathname && x.pathname!=='/') ? x.pathname : x.host; }catch(e){ return u; } }
  function fmtAnswer(t){
    var h=esc(t||'');
    h=h.replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
    h=h.replace(/\[(\d+)\]/g,'<span class="cite">[$1]</span>');
    h=h.split(/\n{2,}/).map(function(p){ return '<p>'+p.replace(/\n/g,'<br>')+'</p>'; }).join('');
    return h;
  }
  function setBusy(b){
    btn.disabled=b;
    if(b){ res.innerHTML='<div class="card"><div class="status"><span class="spin"></span>Söker i dokumenten…</div></div>'; }
  }
  function renderSharepoint(answerText, srcs){
    var html='<div class="card">';
    html+='<div class="answer-card"><div class="ac-head"><span class="dot"></span><h2>Svar</h2></div>'+
          '<div class="answer">'+fmtAnswer(answerText)+'</div></div>';
    srcs=srcs||[];
    if(srcs.length){
      html+='<div class="src"><h3>Källor ('+srcs.length+')</h3><ol>';
      srcs.forEach(function(s,i){
        var u=safeUrl(s.url);
        var body = u
          ? '<a href="'+esc(u)+'" target="_blank" rel="noopener">'+esc(labelOf(u))+'</a>'+
            '<div class="path">'+esc(hostOf(u))+'</div>'
          : '<span class="file">'+esc(s.url)+'</span><div class="path">uppladdat dokument</div>';
        html+='<li><span class="n">'+(i+1)+'</span><span class="lnk">'+body+'</span>'+
              (s.score!=null?'<span class="sc">'+esc((s.score*100).toFixed(0))+'%</span>':'')+'</li>';
      });
      html+='</ol></div>';
    }
    html+='</div>';
    res.innerHTML=html;
  }

  // Strömmande svar (SSE): tokens visas löpande i stället för att vänta på hela svaret.
  async function fraga(){
    var q=qEl.value.trim();
    if(!q){ res.innerHTML='<div class="card"><div class="status">Skriv en fråga först.</div></div>'; qEl.focus(); return; }
    setBusy(true);
    var answerText='', srcs=[], started=false;
    try{
      var r=await fetch('/sharepoint/fraga/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fraga:q})});
      if(!r.ok || !r.body){
        res.innerHTML='<div class="err">Kunde inte söka just nu (fel '+r.status+').</div>'; setBusy(false); return;
      }
      var reader=r.body.getReader(), dec=new TextDecoder(), buf='';
      while(true){
        var chunk=await reader.read();
        if(chunk.done) break;
        buf+=dec.decode(chunk.value,{stream:true});
        var parts=buf.split('\n\n'); buf=parts.pop();
        for(var i=0;i<parts.length;i++){
          var pos=parts[i].indexOf('data:'); if(pos<0) continue;
          var payload=parts[i].slice(pos+5).trim(); if(!payload) continue;
          var ev; try{ ev=JSON.parse(payload); }catch(e){ continue; }
          if(ev.type==='token'){ answerText+=ev.text; started=true; renderSharepoint(answerText, srcs); }
          else if(ev.type==='sources'){ srcs=ev.sources||[]; renderSharepoint(answerText, srcs); }
          else if(ev.type==='error'){ res.innerHTML='<div class="err">'+esc(ev.reason||'Kunde inte söka just nu.')+'</div>'; setBusy(false); return; }
        }
      }
      if(!started){ res.innerHTML='<div class="card"><div class="status">Inget svar.</div></div>'; }
    }catch(e){
      res.innerHTML='<div class="err">Något gick fel: '+esc(e)+'</div>';
    }
    setBusy(false);
  }
</script>
</body></html>""")


# --- Ladda upp SharePoint-dokument (admin) — egen sida -----------------------
# DS-admin drar in filer + anger (valfritt) dokumentets SharePoint-URL. Postar
# multipart till POST /sharepoint/upload, som läser filen lokalt (OCR/Word) och
# indexerar med känslig-klass. Sidan gatas server-side (kräver DS-admin).
SHAREPOINT_ADMIN_HTML = adresser.fyll(r"""<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) — Ladda upp SharePoint-dokument</title>
<style>
  :root{--navy:var(--ink);--teal:var(--accent);--teal-d:var(--accent-dk);--ink:var(--ink);--muted:var(--ink-2);
    --line:var(--line);--bg:var(--bris);--bg-2:var(--bris);--card:#fff;--ring:rgba(14,149,148,.30);
    --shadow:0 16px 44px rgba(12,45,72,.14)}
  *{box-sizing:border-box} html,body{margin:0}
  body{font-family:'Segoe UI',system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--ink);
    background:linear-gradient(180deg,var(--bg-2),var(--bg)) no-repeat;background-attachment:fixed;
    min-height:100vh;line-height:1.6}
  a{color:var(--teal-d);text-decoration:none} a:hover{text-decoration:underline}
  .topbar{background:var(--card);border-bottom:1px solid var(--line)}
  .topbar .inner{max-width:820px;margin:0 auto;padding:14px 22px;display:flex;align-items:center;justify-content:space-between}
  .brand{font-size:21px;font-weight:800;color:var(--navy)} .brand .b{color:var(--teal)}
  .tag{font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--teal-d);
    background:rgba(14,149,148,.10);border:1px solid rgba(14,149,148,.22);padding:5px 11px;border-radius:999px}
  .wrap{max-width:820px;margin:0 auto;padding:34px 22px 72px}
  .eyebrow{color:var(--teal-d);font-weight:800;font-size:12.5px;letter-spacing:.12em;text-transform:uppercase;margin:6px 0 8px}
  h1{font-size:30px;margin:0 0 10px;color:var(--navy)}
  .lead{color:var(--muted);font-size:16px;margin:0 0 22px;max-width:64ch}
  .card{background:var(--card);border:1px solid var(--line);border-radius:18px;box-shadow:var(--shadow);padding:24px;border-top:5px solid var(--teal)}
  label{display:block;font-weight:800;color:var(--navy);margin:0 0 8px;font-size:15px}
  .drop{border:2px dashed var(--line);border-radius:14px;background:var(--bris);padding:28px;text-align:center;color:var(--muted);
    cursor:pointer;transition:border-color .15s, background .15s}
  .drop.over{border-color:var(--teal);background:#fff}
  .drop strong{color:var(--navy)}
  .files{list-style:none;margin:12px 0 0;padding:0;display:grid;gap:6px;font-size:14px}
  .files li{display:flex;justify-content:space-between;gap:10px;background:var(--bris);border:1px solid var(--line);border-radius:10px;padding:8px 12px}
  input[type=text]{width:100%;padding:12px 14px;font-size:15px;font-family:inherit;color:var(--ink);
    border:2px solid var(--line);border-radius:12px;background:var(--bris);margin-bottom:6px}
  input[type=text]:focus{outline:none;border-color:var(--teal);background:#fff;box-shadow:0 0 0 4px var(--ring)}
  .field{margin-top:18px}
  .btn{display:inline-flex;align-items:center;gap:9px;border:none;cursor:pointer;font:inherit;font-weight:700;color:#fff;
    background:linear-gradient(180deg,var(--teal),var(--teal-d));padding:12px 22px;border-radius:12px;
    box-shadow:0 6px 16px rgba(11,122,121,.28);margin-top:18px}
  .btn:disabled{opacity:.6;cursor:not-allowed}
  .hint{color:var(--muted);font-size:12.5px;margin-top:8px}
  .note{margin-top:14px;color:var(--muted);font-size:13px;background:var(--bris);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
  .stat{margin-top:18px;color:var(--muted);font-size:14px}
  .out{margin-top:16px;display:grid;gap:8px}
  .ok{color:var(--gran);background:var(--gran-bg);border:1px solid var(--gran-line);border-radius:12px;padding:12px 14px;font-size:14px}
  .bad{color:var(--tegel);background:var(--tegel-bg);border:1px solid var(--tegel-line);border-radius:12px;padding:12px 14px;font-size:14px}
  .foot{color:var(--muted);font-size:13px;margin-top:22px}
</style></head>
<body>
  <div class="wrap">
    <div class="eyebrow">Kunskapsbank</div>
    <h1>Ladda upp SharePoint-dokument</h1>
    <p class="lead">Dra in dokument (PDF, Word, text eller bild). De läses lokalt (OCR vid behov) och
    indexeras så att personal kan fråga dem på <a href="/sharepoint">Fråga SharePoint</a>. Ange gärna
    dokumentets SharePoint-adress så blir källan en klickbar länk.</p>

    <div class="card">
      <label>1. Välj dokument</label>
      <div class="drop" id="drop">
        <strong>Släpp filer här</strong> eller klicka för att välja.<br>
        <span class="hint">PDF · DOCX · ODT · TXT/MD/CSV · PNG/JPG (OCR)</span>
        <input id="file" type="file" multiple style="display:none">
      </div>
      <ul class="files" id="files"></ul>

      <div class="field">
        <label for="url">2. SharePoint-URL (valfritt — gäller alla filer i denna uppladdning)</label>
        <input id="url" type="text" placeholder="https://kommun.sharepoint.com/…">
        <div class="hint">Lämna tomt så används filnamnet som källa.</div>
      </div>

      <button class="btn" id="up" type="button" disabled>Ladda upp &amp; indexera</button>
      <div class="note">⚠️ Dokumenten indexeras med klass <strong>känslig</strong> och hanteras
      därför bara av AI:n på organisationens egen server – de skickas aldrig till någon extern AI-tjänst.
      Servern drivs av [[DRIFTLEVERANTOR]] och står i Sverige, inte fysiskt i
      [[ORG_ORT]].</div>
      <div class="out" id="out"></div>
      <div class="stat" id="stat"></div>
    </div>
    <div class="foot"><a href="/sharepoint">&larr; Till Fråga SharePoint</a></div>
  </div>
<script>
  var drop=document.getElementById('drop'), fileEl=document.getElementById('file'),
      filesUl=document.getElementById('files'), urlEl=document.getElementById('url'),
      up=document.getElementById('up'), out=document.getElementById('out'), stat=document.getElementById('stat');
  var chosen=[];
  function esc(s){ var d=document.createElement('div'); d.textContent=(s==null?'':String(s)); return d.innerHTML; }
  function render(){
    filesUl.innerHTML=chosen.map(function(f){ return '<li><span>'+esc(f.name)+'</span><span>'+(f.size/1024|0)+' kB</span></li>'; }).join('');
    up.disabled=chosen.length===0;
  }
  drop.addEventListener('click',function(){ fileEl.click(); });
  fileEl.addEventListener('change',function(){ chosen=Array.from(fileEl.files); render(); });
  ['dragover','dragenter'].forEach(function(ev){ drop.addEventListener(ev,function(e){ e.preventDefault(); drop.classList.add('over'); }); });
  ['dragleave','drop'].forEach(function(ev){ drop.addEventListener(ev,function(e){ e.preventDefault(); drop.classList.remove('over'); }); });
  drop.addEventListener('drop',function(e){ chosen=Array.from(e.dataTransfer.files); render(); });

  async function refreshStat(){
    try{ var r=await fetch('/sharepoint/docs'); var d=await r.json();
      if(d&&d.ok){ stat.textContent='Indexerat just nu: '+(d.docs||0)+' dokument, '+(d.chunks||0)+' textbitar.'; } }catch(e){}
  }
  up.addEventListener('click',async function(){
    if(!chosen.length) return;
    up.disabled=true; out.innerHTML='';
    for(var i=0;i<chosen.length;i++){
      var f=chosen[i];
      var fd=new FormData(); fd.append('file',f); fd.append('url',urlEl.value.trim());
      try{
        var r=await fetch('/sharepoint/upload',{method:'POST',body:fd});
        var d=await r.json();
        if(!r.ok || d.ok===false){
          out.innerHTML+='<div class="bad">'+esc(f.name)+': '+esc((d&&(d.reason||d.detail))||('fel '+r.status))+'</div>';
        }else{
          var meta=[d.chunks+' textbitar', d.method].filter(Boolean).join(' · ');
          if(d.ocr_pages){ meta+=' · '+d.ocr_pages+' OCR-sidor'; }
          out.innerHTML+='<div class="ok">'+esc(f.name)+': indexerat ('+esc(meta)+').</div>';
        }
      }catch(e){ out.innerHTML+='<div class="bad">'+esc(f.name)+': '+esc(e)+'</div>'; }
    }
    chosen=[]; fileEl.value=''; render(); up.disabled=false; refreshStat();
  });
  refreshStat();
</script>
</body></html>""")


# --- Enkel chatt (egen sida) --------------------------------------------------
# För den som bara vill prata med en AI. Lägesväljaren styr AVSIKT (öppet/internt);
# klassningen i chatt.py sätter golvet och kan tvinga ned till lokal modell — då
# visas det i modell-chippet, aldrig tyst. Ingen historik sparas på servern.
CHATT_HTML = r"""<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) — Chatt</title>
<style>
  :root{--navy:var(--ink);--teal:var(--accent);--teal-d:var(--accent-dk);--ink:var(--ink);--muted:var(--ink-2);
    --line:var(--line);--bg:var(--bris);--bg-2:var(--bris);--card:#fff;--ring:rgba(14,149,148,.30);
    --shadow:0 16px 44px rgba(12,45,72,.14);--amber:var(--ink);--amber-bg:var(--sommar-bg)}
  *{box-sizing:border-box} html,body{margin:0}
  body{font-family:'Segoe UI',system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--ink);
    background:linear-gradient(180deg,var(--bg-2),var(--bg)) no-repeat;background-attachment:fixed;
    min-height:100vh;line-height:1.6}
  a{color:var(--teal-d);text-decoration:none} a:hover{text-decoration:underline}
  .wrap{max-width:860px;margin:0 auto;padding:28px 22px 40px}
  .eyebrow{color:var(--teal-d);font-weight:800;font-size:12.5px;letter-spacing:.12em;text-transform:uppercase;margin:6px 0 8px}
  h1{font-size:30px;line-height:1.15;margin:0 0 10px;color:var(--navy)}
  .lead{color:var(--muted);font-size:16px;margin:0 0 18px;max-width:62ch}
  .card{background:var(--card);border:1px solid var(--line);border-radius:18px;box-shadow:var(--shadow)}

  /* Lägesväljare */
  .lagen{display:flex;gap:10px;margin:0 0 16px;flex-wrap:wrap}
  .lage{flex:1;min-width:240px;border:2px solid var(--line);background:#fff;border-radius:14px;
    padding:13px 15px;cursor:pointer;text-align:left;font:inherit;transition:all .15s}
  .lage:hover{border-color:var(--teal)}
  .lage[aria-pressed="true"]{border-color:var(--teal);background:rgba(14,149,148,.07);
    box-shadow:0 0 0 3px var(--ring)}
  .lage b{display:block;color:var(--navy);font-size:15px}
  .lage span{color:var(--muted);font-size:13px}

  /* Samtal */
  #samtal{display:flex;flex-direction:column;gap:14px;padding:20px;min-height:120px}
  .rad{display:flex;gap:11px;align-items:flex-start}
  .rad.jag{flex-direction:row-reverse}
  .avatar{flex:none;width:30px;height:30px;border-radius:9px;display:flex;align-items:center;
    justify-content:center;font-size:12.5px;font-weight:800;color:#fff;background:var(--navy)}
  .rad.jag .avatar{background:var(--teal-d)}
  .bubbla{max-width:72%;padding:11px 15px;border-radius:14px;background:var(--bris);
    border:1px solid var(--line);white-space:pre-wrap;word-wrap:break-word}
  .rad.jag .bubbla{background:rgba(14,149,148,.10);border-color:rgba(14,149,148,.25)}
  .bubbla p{margin:0 0 10px} .bubbla p:last-child{margin:0} .bubbla strong{color:var(--navy)}
  .tom{color:var(--muted);text-align:center;padding:26px 12px}

  /* Modell-chip: visar VILKEN AI som svarar och varför */
  .modell{font-size:12.5px;color:var(--muted);margin:2px 0 0 41px;display:flex;gap:7px;align-items:center;flex-wrap:wrap}
  .pill{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:3px 10px;font-weight:700;font-size:11.5px}
  .pill.lokal{background:rgba(14,149,148,.10);color:var(--teal-d);border:1px solid rgba(14,149,148,.25)}
  .pill.moln{background:var(--bris);color:var(--navy);border:1px solid var(--line)}
  .tvingad{background:var(--amber-bg);color:var(--amber);border:1px solid var(--sommar-line);border-radius:10px;
    padding:9px 12px;font-size:13px;margin:8px 0 0 41px;max-width:72%}

  /* Skrivfält */
  .skriv{padding:16px 20px 20px;border-top:1px solid var(--line)}
  .ta-wrap{position:relative}
  textarea{width:100%;min-height:74px;resize:vertical;padding:13px 15px;font-size:16px;font-family:inherit;
    color:var(--ink);border:2px solid var(--line);border-radius:13px;background:var(--bris);
    box-shadow:inset 0 1px 2px rgba(12,45,72,.05);transition:border-color .15s,box-shadow .15s,background .15s}
  textarea:focus{outline:none;border-color:var(--teal);background:#fff;box-shadow:0 0 0 4px var(--ring)}
  .rad2{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-top:11px;flex-wrap:wrap}
  .btn{display:inline-flex;align-items:center;gap:8px;border:none;cursor:pointer;font:inherit;font-weight:700;
    color:#fff;background:linear-gradient(180deg,var(--teal),var(--teal-d));padding:11px 21px;border-radius:12px;
    box-shadow:0 6px 16px rgba(11,122,121,.28);transition:transform .12s,box-shadow .12s,opacity .12s}
  .btn:hover{transform:translateY(-1px)} .btn:disabled{opacity:.55;cursor:not-allowed;transform:none;box-shadow:none}
  .btn.rensa{background:none;color:var(--muted);box-shadow:none;font-weight:600;padding:11px 14px}
  .btn.rensa:hover{color:var(--navy);text-decoration:underline}
  .hint{color:var(--muted);font-size:12.5px}
  kbd{font:inherit;font-size:11.5px;background:var(--bris);border:1px solid var(--line);border-bottom-width:2px;
    border-radius:5px;padding:1px 6px;color:var(--muted)}
  .spin{display:inline-block;width:15px;height:15px;border:2.5px solid var(--line);border-top-color:var(--teal);
    border-radius:50%;animation:sp .8s linear infinite;vertical-align:-3px}
  @keyframes sp{to{transform:rotate(360deg)}}
  .err{color:var(--tegel);background:var(--tegel-bg);border:1px solid var(--tegel-line);border-radius:12px;padding:12px 15px;margin:0 20px}
  .foot{color:var(--muted);font-size:13px;margin-top:18px;display:flex;gap:9px;align-items:flex-start}
  .foot svg{flex:none;width:16px;height:16px;margin-top:2px;color:var(--teal-d)}
  @media (max-width:560px){h1{font-size:25px} .bubbla{max-width:86%} .tvingad{max-width:86%}}
</style></head>
<body>
  <div class="wrap">
    <div class="eyebrow">Chatt</div>
    <h1>Fråga AI:n</h1>
    <p class="lead">För dig som bara vill prata med en AI — utan att bygga en app. Välj läge
    nedan; FormA(I) kontrollerar alltid innehållet och flyttar svaret till organisationens egen server
    om du skriver något som rör personuppgifter.</p>

    <div class="lagen">
      <button class="lage" type="button" id="lage-oppet" aria-pressed="false">
        <b>Öppet läge</b>
        <span>Snabbast. Molnmodell. Använd för allmänna frågor, texter och idéer — inget känsligt.</span>
      </button>
      <button class="lage" type="button" id="lage-internt" aria-pressed="true">
        <b>Internt läge</b>
        <span>Allt stannar på organisationens egen server i Sverige. Långsammare, men inget lämnar huset.</span>
      </button>
    </div>

    <div class="card">
      <div id="samtal"><div class="tom">Skriv en fråga så sätter vi igång.</div></div>
      <div id="fel"></div>
      <div class="skriv">
        <div class="ta-wrap">
          <textarea id="q" rows="3" placeholder="Skriv ditt meddelande…"></textarea>
        </div>
        <div class="rad2">
          <span class="hint">Tryck <kbd>Ctrl</kbd>+<kbd>Enter</kbd> för att skicka. Inget sparas —
          stänger du fliken är samtalet borta.</span>
          <span>
            <button class="btn rensa" type="button" id="rensa">Rensa samtal</button>
            <button class="btn" type="button" id="skicka">Skicka</button>
          </span>
        </div>
      </div>
    </div>

    <div class="foot">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>
      <span>AI:n kan ha fel — kontrollera viktiga uppgifter. Gäller frågan organisationens egna dokument
      eller intranät, använd Fråga intranätet eller Fråga SharePoint i stället, om de är
      öppnade för dig — de svarar med källor.</span>
    </div>
  </div>

<script>
  var qEl=document.getElementById('q'), samtal=document.getElementById('samtal'),
      skicka=document.getElementById('skicka'), rensa=document.getElementById('rensa'),
      felEl=document.getElementById('fel'),
      bOppet=document.getElementById('lage-oppet'), bInternt=document.getElementById('lage-internt');
  var historik=[], oppet=false, upptagen=false;

  function esc(s){ var d=document.createElement('div'); d.textContent=(s==null?'':String(s)); return d.innerHTML; }
  function fmt(t){
    var h=esc(t||'');
    h=h.replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
    return h.split(/\n{2,}/).map(function(p){ return '<p>'+p.replace(/\n/g,'<br>')+'</p>'; }).join('');
  }
  function setLage(o){
    oppet=o;
    bOppet.setAttribute('aria-pressed', o ? 'true':'false');
    bInternt.setAttribute('aria-pressed', o ? 'false':'true');
  }
  bOppet.addEventListener('click', function(){ setLage(true); });
  bInternt.addEventListener('click', function(){ setLage(false); });

  function bubbla(roll, text){
    var tom=samtal.querySelector('.tom'); if(tom) tom.remove();
    var rad=document.createElement('div');
    rad.className='rad'+(roll==='user'?' jag':'');
    rad.innerHTML='<div class="avatar">'+(roll==='user'?'DU':'AI')+'</div>'+
                  '<div class="bubbla">'+(roll==='user'?esc(text):fmt(text))+'</div>';
    samtal.appendChild(rad);
    samtal.scrollIntoView({block:'end', behavior:'smooth'});
    return rad.querySelector('.bubbla');
  }
  function modellChip(v){
    var lokal = v.klass !== 'öppen';
    var d=document.createElement('div');
    d.className='modell';
    d.innerHTML='<span class="pill '+(lokal?'lokal':'moln')+'">'+
                (lokal?'Organisationens egen server':'Molnmodell')+'</span><span>'+esc(v.orsak||'')+'</span>';
    samtal.appendChild(d);
    if(v.tvingad_lokal){
      var w=document.createElement('div');
      w.className='tvingad';
      w.textContent='Du valde öppet läge, men eftersom meddelandet ser ut att röra personuppgifter '+
                    'besvaras det av AI:n på organisationens egen server i stället. Inget skickades till någon molntjänst.';
      samtal.appendChild(w);
    }
  }

  // Omvärldsbevakningens verktyg (öppet läge): visa vad chatten använde, och rita varje
  // FÖRSLAG med knappar. Inget ändras förrän människan klickar Bekräfta.
  var VERKTYGSNAMN={lista_bevakningar:'Läste dina bevakningar', visa_traffar:'Hämtade träffar',
    visa_kallkatalog:'Läste källkatalogen', snabbrapport:'Skrev en snabbrapport', skapa_bevakning:'Tog fram ett förslag'};
  function verktygChip(namn){
    var d=document.createElement('div'); d.className='modell';
    var s=document.createElement('span'); s.className='pill moln';
    s.textContent='🛰️ '+(VERKTYGSNAMN[namn]||'Förberedde en ändring');
    d.appendChild(s); samtal.appendChild(d);
  }
  function forslagKort(id, text){
    var k=document.createElement('div'); k.className='tvingad';
    var r=document.createElement('div'); r.style.fontWeight='700'; r.textContent='Förslag — inget är ändrat än';
    var t=document.createElement('div'); t.textContent=text||'';
    var knappar=document.createElement('div'); knappar.style.marginTop='8px';
    var ja=document.createElement('button'); ja.className='btn'; ja.type='button'; ja.textContent='Bekräfta';
    var nej=document.createElement('button'); nej.className='btn rensa'; nej.type='button'; nej.textContent='Avbryt';
    var svar=document.createElement('div'); svar.style.marginTop='6px';
    async function skickaSvar(bekrafta){
      ja.disabled=true; nej.disabled=true;
      try{
        var res=await fetch('/chatt/bekrafta',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({id:id, bekrafta:bekrafta})});
        var j=null; try{ j=await res.json(); }catch(e){}
        svar.textContent=res.ok ? (j&&j.text||'Klart.') : ((j&&typeof j.detail==='string')?j.detail:'Det gick inte ('+res.status+').');
        if(res.ok) knappar.remove(); else { ja.disabled=false; nej.disabled=false; }
      }catch(e){ svar.textContent='Kunde inte nå servern.'; ja.disabled=false; nej.disabled=false; }
    }
    ja.addEventListener('click', function(){ skickaSvar(true); });
    nej.addEventListener('click', function(){ skickaSvar(false); });
    knappar.appendChild(ja); knappar.appendChild(nej);
    k.appendChild(r); k.appendChild(t); k.appendChild(knappar); k.appendChild(svar);
    samtal.appendChild(k);
  }

  qEl.addEventListener('keydown', function(e){
    if(e.key==='Enter' && (e.ctrlKey||e.metaKey)){ e.preventDefault(); fraga(); }
  });
  skicka.addEventListener('click', fraga);
  rensa.addEventListener('click', function(){
    historik=[]; samtal.innerHTML='<div class="tom">Skriv en fråga så sätter vi igång.</div>'; felEl.innerHTML='';
  });

  async function fraga(){
    if(upptagen) return;
    var text=qEl.value.trim();
    if(!text){ qEl.focus(); return; }
    felEl.innerHTML='';
    bubbla('user', text);
    qEl.value='';
    upptagen=true; skicka.disabled=true; skicka.innerHTML='<span class="spin"></span> Svarar…';

    var svarEl=null, svarText='';
    try{
      var r=await fetch('/chatt/stream',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({fraga:text, historik:historik, oppet_lage:oppet})});
      if(!r.ok || !r.body){ felEl.innerHTML='<div class="err">Kunde inte svara just nu (fel '+r.status+').</div>'; }
      else{
        var reader=r.body.getReader(), dec=new TextDecoder(), buf='';
        while(true){
          var chunk=await reader.read();
          if(chunk.done) break;
          buf+=dec.decode(chunk.value,{stream:true});
          var delar=buf.split('\n\n'); buf=delar.pop();
          for(var i=0;i<delar.length;i++){
            var pos=delar[i].indexOf('data:'); if(pos<0) continue;
            var payload=delar[i].slice(pos+5).trim(); if(!payload) continue;
            var ev; try{ ev=JSON.parse(payload); }catch(e){ continue; }
            if(ev.type==='modell'){ modellChip(ev); }
            else if(ev.type==='token'){
              if(!svarEl) svarEl=bubbla('assistant','');
              svarText+=ev.text; svarEl.innerHTML=fmt(svarText);
              samtal.scrollIntoView({block:'end'});
            }
            else if(ev.type==='error'){ felEl.innerHTML='<div class="err">'+esc(ev.reason||'Något gick fel.')+'</div>'; }
            else if(ev.type==='verktyg'){ verktygChip(ev.namn); }
            else if(ev.type==='bekrafta'){ forslagKort(ev.id, ev.text); }
          }
        }
      }
    }catch(e){
      felEl.innerHTML='<div class="err">Något gick fel: '+esc(e)+'</div>';
    }
    if(svarText){
      historik.push({role:'user', content:text});
      historik.push({role:'assistant', content:svarText});
    }
    upptagen=false; skicka.disabled=false; skicka.textContent='Skicka';
    qEl.focus();
  }
</script>
</body></html>"""


# --- Mötestranskribering (egen sida) -----------------------------------------
# Laddar upp ljud/video och postar till POST /transcribe, som proxar till den
# lokala KB-Whisper-tjänsten (svensk-tränad). Inget ljud lämnar servern.
TRANSKRIBERING_HTML = """<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) — Transkribera möte</title><style>""" + _STYLE + _BILD_STYLE + adresser.fyll("""
  input[type=file]{padding:10px;border:1px dashed var(--line);border-radius:10px;width:100%;background:var(--bg)}
  .out{width:100%;min-height:220px;padding:14px;border:1px solid var(--line);border-radius:10px;font:inherit;margin-top:14px;white-space:pre-wrap}
</style></head>
<body><div class="wrap">
  <div class="brand">( Form&#923;<span class="b">(I)</span> )</div>
  <h1>Transkribera möte</h1>
  <p class="lead">Ladda upp en ljud- eller videofil så skriver KB-Whisper (svensk-tränad)
  ut texten. Allt sker på organisationens egen server och ljudet skickas aldrig till någon extern tjänst.
  Servern drivs av [[DRIFTLEVERANTOR]] och står i Sverige – inte fysiskt i [[ORG_ORT]].
  Word-, PDF- och textfiler innehåller inget tal att känna igen — de <b>läses</b> i
  stället (texten plockas ut lokalt) så att du kan arbeta vidare med innehållet.</p>

  <p class="lead">Vill du spela in mötet direkt i webbläsaren i stället?
  Använd <a href="/transkript">FormA(I) — Transkript</a>.</p>

  <div class="field">
    <label for="file">Ljud/video (mp3, wav, m4a, mp4 …) eller dokument (Word, PDF, text)</label>
    <input type="file" id="file" accept="audio/*,video/*,.docx,.odt,.pdf,.txt,.md,.csv,image/*">
  </div>

  <div class="field">
    <label for="language">Språk</label>
    <select id="language">
      <option value="sv">Svenska</option>
      <option value="en">Engelska</option>
      <option value="">Auto-detektera</option>
    </select>
  </div>

  <div class="actions">
    <button id="go" onclick="transcribe()">Transkribera</button>
    <span id="status" style="color:var(--muted);font-size:14px"></span>
  </div>

  <div class="result" id="result"></div>

  <div class="foot">Transkriberingen körs på en lokal, svensk-tränad modell (KB-Whisper).
  Mata gärna in mötesinspelningar — för känsligt material gäller pilotens testdataregel.</div>
</div>
<script>
  var btn=document.getElementById('go'), st=document.getElementById('status'), res=document.getElementById('result');
  async function transcribe(){
    var f=document.getElementById('file').files[0];
    var lang=document.getElementById('language').value;
    res.innerHTML='';
    if(!f){ st.textContent='Välj en fil först.'; return; }
    btn.disabled=true; st.innerHTML='<span class="spin"></span>Transkriberar… (kan ta en stund för långa filer)';
    try{
      var fd=new FormData();
      fd.append('file', f);
      if(lang){ fd.append('language', lang); }
      var r=await fetch('/transcribe',{method:'POST',body:fd});
      var d=await r.json();
      if(!r.ok || d.ok===false){
        var msg=(d && d.detail) ? d.detail : ('Kunde inte transkribera (fel '+r.status+').');
        res.innerHTML='<div class="err">'+msg+'</div>'; st.textContent=''; btn.disabled=false; return;
      }
      var text=(d.text||'').trim();
      if(!text){ res.innerHTML='<div class="err">Ingen text kunde tas fram.</div>'; st.textContent=''; btn.disabled=false; return; }
      res.innerHTML='<textarea class="out" id="txt" readonly></textarea>'+
                    '<div class="actions"><button onclick="copyText()">Kopiera text</button>'+
                    '<a class="dl" id="dl" download="transkribering.txt">Ladda ner ↓</a></div>';
      document.getElementById('txt').value=text;
      document.getElementById('dl').href='data:text/plain;charset=utf-8,'+encodeURIComponent(text);
      st.textContent='Klart.';
    }catch(e){
      res.innerHTML='<div class="err">Något gick fel: '+e+'</div>'; st.textContent='';
    }
    btn.disabled=false;
  }
  function copyText(){
    var t=document.getElementById('txt'); if(!t){return;}
    t.select(); document.execCommand('copy');
  }
</script>
</body></html>""")
