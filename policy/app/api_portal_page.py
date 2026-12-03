"""Utvecklarportalen för det publika API:et (S4).

`GET /api/portal` på `forma.formai.example` — bakom organisationens inloggning.

## Varför portalen ligger bakom SSO och inte på den publika hosten

PLAN §7 skrev `formaapi.formai.example/docs`. Vi lägger den i stället bakom SSO, av två skäl:

1. **Målgruppen har redan inloggning.** Läsaren är en medarbetare eller en upphandlad
   utvecklare med organisationens konto — samma personer som ansöker om nyckeln två klick bort.
2. **Den publika hosten ska bara ha `/v1`.** En publik dokumentationssida beskriver vår
   inre struktur för vem som helst på internet utan att ge någon behörig läsare något extra.
   Ytan är nyckelskyddad ändå, men minsta möjliga publika yta är billigare än att motivera
   en större.

Maskinen kommer däremot åt schemat utan SSO: `GET /v1/openapi.json` med en giltig nyckel.
Det är den vägen en konsuments AI-agent behöver, och den är gatad av samma nyckelkontroll
som resten av `/v1`.

Sidan är **server-renderad** (samma lärdom som admin-sidan, LOGG #89): dokumentationen får
inte kunna bli tom om ett fetch fallerar. Behörighetsbeskrivningarna återanvänds ur
`api_keys_page.doc_html()` så att portalen, ansökan och admin-sidan aldrig kan säga olika
saker om samma behörighet.
"""
from __future__ import annotations

from .api_keys_page import _e, doc_html
from .api_openapi import PUBLIC_BASE_URL

#: Kodexemplen. Ett per vanlig konsumenttyp — och medvetet KOMPLETTA (inklusive
#: felhantering respektive nyckelhämtning ur miljön), eftersom exempel kopieras rakt in.
#: Nyckeln står ALDRIG i koden i något exempel; den läses ur en miljövariabel.
_EXEMPEL: list[tuple[str, str, str]] = [
    (
        "curl",
        "Snabbast för att se att nyckeln fungerar",
        f"""export FORMAI_API_KEY="formai_live_..."   # aldrig i koden, aldrig i git

curl -s {PUBLIC_BASE_URL}/v1/ai/chat/completions \\
  -H "Authorization: Bearer $FORMAI_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{{
        "messages": [{{"role": "user", "content": "Sammanfatta i en mening: ..."}}]
      }}'""",
    ),
    (
        "Python (openai-biblioteket)",
        "Chatten är OpenAI-kompatibel — byt base_url och nyckel, inget annat",
        f"""import os
from openai import OpenAI

klient = OpenAI(
    api_key=os.environ["FORMAI_API_KEY"],
    base_url="{PUBLIC_BASE_URL}/v1/ai",
)

svar = klient.chat.completions.create(
    model="formai-coder",                 # utelamna helt = nyckelklassens standardmodell
    messages=[{{"role": "user", "content": "Sammanfatta i en mening: ..."}}],
)
print(svar.choices[0].message.content)""",
    ),
    (
        "Python (utan beroenden)",
        "Registret och de övriga vägarna är vanlig JSON",
        f"""import os, urllib.request, json

def formai(vag: str, kropp: dict | None = None):
    req = urllib.request.Request(
        "{PUBLIC_BASE_URL}" + vag,
        data=json.dumps(kropp).encode() if kropp else None,
        headers={{"Authorization": "Bearer " + os.environ["FORMAI_API_KEY"],
                 "Content-Type": "application/json"}},
        method="POST" if kropp else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            print("kvar i fonstret:", r.headers.get("X-RateLimit-Remaining"))
            return json.load(r)
    except urllib.error.HTTPError as e:
        fel = json.load(e)["error"]
        # request_id racker for att vi ska hitta anropet i revisionsloggen
        raise RuntimeError(f"{{fel['code']}}: {{fel['message']}} (request_id {{fel['request_id']}})")

print(len(formai("/v1/registry")["entries"]), "appar i AI-registret")
print(formai("/v1/klassning", {{"text": "Appen hanterar personnummer."}})["klass"])""",
    ),
    (
        "JavaScript / TypeScript",
        "Strömmande svar (SSE) fungerar precis som mot OpenAI",
        f"""const svar = await fetch("{PUBLIC_BASE_URL}/v1/ai/chat/completions", {{
  method: "POST",
  headers: {{
    Authorization: `Bearer ${{process.env.FORMAI_API_KEY}}`,
    "Content-Type": "application/json",
  }},
  body: JSON.stringify({{
    messages: [{{ role: "user", content: "Sammanfatta i en mening: ..." }}],
    stream: true,
  }}),
}});

if (!svar.ok) {{
  const {{ error }} = await svar.json();
  throw new Error(`${{error.code}}: ${{error.message}} (${{error.request_id}})`);
}}

const lasare = svar.body.getReader();
const avkodare = new TextDecoder();
for (;;) {{
  const {{ done, value }} = await lasare.read();
  if (done) break;
  process.stdout.write(avkodare.decode(value));   // rader av "data: {{...}}"
}}""",
    ),
    (
        "n8n",
        "Låt nyckeln ligga i n8n:s credentials, inte i flödesfilen",
        f"""HTTP Request-nod:
  Method:        POST
  URL:           {PUBLIC_BASE_URL}/v1/ai/chat/completions
  Authentication: Generic Credential Type -> Header Auth
                  Name:  Authorization
                  Value: Bearer <din nyckel>      (sparas i n8n:s credentials)
  Body (JSON):   {{ "messages": [{{ "role": "user",
                    "content": "={{{{ $json.text }}}}" }}] }}

Tips: satt "Retry On Fail" och lat noden respektera Retry-After vid 429.""",
    ),
]


def _exempel_html() -> str:
    delar = []
    for i, (titel, undertext, kod) in enumerate(_EXEMPEL):
        delar.append(
            f'<details class="doc"{" open" if i == 0 else ""}>'
            f"<summary>{_e(titel)} — <span class=\"meta\">{_e(undertext)}</span></summary>"
            f"<pre><code>{_e(kod)}</code></pre></details>"
        )
    return "".join(delar)


def render_portal(dok: dict) -> str:
    """Portalen, med behörighetsdokumentationen och taken inbakade."""
    st = dok["standard"]
    return _PORTAL_HTML.replace("<!--DOKUMENTATION-->", doc_html(dok, for_admin=False)) \
        .replace("<!--EXEMPEL-->", _exempel_html()) \
        .replace("<!--TAK-->",
                 f"{_e(st['rate_limit_per_min'])} anrop/minut och "
                 f"{_e(st['manadsbudget_usd'])} USD/månad som standard; "
                 f"nyckeln gäller {_e(st['giltighet_dagar'])} dagar")


_PORTAL_HTML = r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FormA(I) API — kom igång</title>
<style>
  :root { --navy:var(--ink); --teal:var(--accent); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris);
          --red:var(--tegel); --amber:var(--ink); --green:var(--gran); }
  * { box-sizing:border-box; }
  body { margin:0; font-family:'Segoe UI', Roboto, Arial, sans-serif; color:var(--navy); }
  header { padding:22px 28px; border-bottom:1px solid var(--line); }
  h1 { font-size:22px; margin:0 0 4px; }
  h2 { font-size:17px; margin:28px 0 10px; }
  h3 { font-size:15px; margin:0 0 6px; }
  main { padding:20px 28px 70px; max-width:900px; }
  p, li { line-height:1.55; }
  .lead { color:var(--muted); max-width:75ch; }
  .meta { color:var(--muted); font-size:14px; font-weight:400; }
  a { color:var(--teal); }
  code, pre { font-family:Consolas, 'Courier New', monospace; font-size:13px; }
  pre { background:var(--bg); border:1px solid var(--line); border-radius:10px;
        padding:12px 14px; overflow:auto; line-height:1.45; }
  table { border-collapse:collapse; width:100%; font-size:14px; margin:8px 0; }
  th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
  th { color:var(--muted); font-weight:600; font-size:13px; }
  details.doc { border:1px solid var(--line); border-radius:10px; padding:10px 12px; margin-bottom:8px; }
  details.doc summary { cursor:pointer; font-weight:600; }
  details.doc ul { margin:6px 0 6px 18px; }
  details.doc li { margin:3px 0; }
  .doc .cant { color:var(--red); }
  .steg { border:1px solid var(--line); border-radius:12px; padding:16px; margin-bottom:12px; }
  .steg h3 { display:flex; align-items:center; gap:8px; }
  .nr { display:inline-flex; align-items:center; justify-content:center; width:24px; height:24px;
        border-radius:999px; background:var(--teal); color:#fff; font-size:13px; font-weight:700; }
  .cta { display:inline-block; background:var(--teal); color:#fff; text-decoration:none;
         padding:10px 16px; border-radius:8px; font-weight:600; }
  .warn { background:var(--sommar-bg); border-left:4px solid var(--amber); padding:10px 12px;
          border-radius:8px; margin:10px 0; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(200px,1fr)); gap:10px; }
  .badge { font-size:12px; font-weight:700; padding:3px 9px; border-radius:999px; color:#fff;
           background:var(--teal); }
  .b-personuppgift, .b-kanslig { background:var(--red); }
  .pill { font-size:12px; color:var(--muted); border:1px solid var(--line);
          padding:2px 8px; border-radius:999px; }
  .risk-hög { color:var(--red); font-weight:700; } .risk-medel { color:var(--amber); font-weight:700; }
  .risk-låg { color:var(--green); font-weight:700; }
</style>
</head>
<body>
<header>
  <h1>FormA(I) API — bygg din egen app mot organisationens AI</h1>
  <div class="meta">Adress: <code>https://formaapi.formai.example</code> ·
    Schema: <a href="/api/openapi.json">/api/openapi.json</a> ·
    <a href="/api/ansok">Ansök om nyckel</a></div>
</header>
<main>

  <p class="lead">
    Med en API-nyckel kan ditt program använda FormA(I): organisationens AI-modeller, klassningen och
    registren. Chatten är <b>OpenAI-kompatibel</b>, så ett befintligt program kommer i gång
    genom att byta <code>base_url</code> och nyckel. Nycklar beviljas av en admin efter
    ansökan — de skapas aldrig automatiskt.
  </p>

  <h2>Kom igång på fem minuter</h2>

  <div class="steg">
    <h3><span class="nr">1</span> Ansök om en nyckel</h3>
    <p class="meta">Fyll i syfte, vilken data appen skickar in och vilka behörigheter du
      behöver. En admin läser ansökan och beslutar. Du får nyckeln av admin — den visas en
      enda gång och kan aldrig hämtas igen.</p>
    <p><a class="cta" href="/api/ansok">Till ansökan →</a></p>
  </div>

  <div class="steg">
    <h3><span class="nr">2</span> Lägg nyckeln i en miljövariabel</h3>
    <pre><code>export FORMAI_API_KEY="formai_live_..."</code></pre>
    <p class="meta">Aldrig i koden, aldrig i git, aldrig i en flödesfil. Prefixet
      <code>formai_live_</code> gör att läckta nycklar kan hittas av hemlighetsskannrar — och
      hittar vi din i en commit spärrar vi den.</p>
  </div>

  <div class="steg">
    <h3><span class="nr">3</span> Gör ett anrop</h3>
    <pre><code>curl -s https://formaapi.formai.example/v1/registry \
  -H "Authorization: Bearer $FORMAI_API_KEY"</code></pre>
    <p class="meta">Får du <code>401</code>: kontrollera att headern är
      <code>Authorization: Bearer …</code> och att nyckeln inte gått ut.
      <code>403</code> betyder att nyckeln saknar just den behörigheten — meddelandet räknar
      upp vilka du har.</p>
  </div>

  <div class="steg">
    <h3><span class="nr">4</span> Läs schemat — eller låt din AI göra det</h3>
    <pre><code>curl -s https://formaapi.formai.example/v1/openapi.json \
  -H "Authorization: Bearer $FORMAI_API_KEY"</code></pre>
    <p class="meta">Ett komplett OpenAPI-schema över alla vägar, med vilken behörighet var och
      en kräver. Klistra in det i din AI-assistent och be om en klient i valfritt språk —
      det är den snabbaste vägen från nyckel till fungerande integration.</p>
  </div>

  <h2>Kodexempel</h2>
  <!--EXEMPEL-->

  <h2>Behörigheter</h2>
  <p class="meta">Du får de behörigheter du kan motivera i ansökan — inte fler. Öppna raderna
    nedan: där står vad var och en ger och vad den <b>inte</b> ger.</p>
  <!--DOKUMENTATION-->

  <h2>Gränser och regler</h2>
  <table>
    <tr><th>Tak</th><td><!--TAK-->. Svaret bär <code>X-RateLimit-Remaining</code>;
      över taket kommer <code>429</code> med <code>Retry-After</code> — respektera det.</td></tr>
    <tr><th>Modellval</th><td>Nyckelns <b>dataklass</b> avgör vilka modeller som är tillåtna.
      Utelämnar du <code>model</code> används klassens standardmodell, vilket nästan alltid är
      det du vill. Fel modell ger <code>403 model_not_allowed</code>.</td></tr>
    <tr><th>Personuppgifter</th><td>Skicka inte in mer än din nyckels klass tillåter. Anrop mot
      molnmodeller PII-maskas automatiskt, men det är inget skydd du ska luta dig mot: rätt
      klass på nyckeln är skyddet.</td></tr>
    <tr><th>Loggning</th><td>Vi loggar vem som anropade vad, när, med vilken status och vad det
      kostade — <b>aldrig innehållet</b>. Ingen prompt, inget svar, ingen request-body.</td></tr>
    <tr><th>Giltighet</th><td>Nyckeln har ett utgångsdatum och spärras automatiskt om den inte
      används. Behöver du byta nyckel utan avbrott: begär rotation, då fungerar gammal och ny
      samtidigt under ett övergångsfönster.</td></tr>
    <tr><th>Om något går fel</th><td>Skicka <code>request_id</code> ur felsvaret (finns också i
      svarsheadern <code>X-Formai-Request-Id</code>) till FormA(I)-admin. Det är allt vi behöver
      för att hitta anropet.</td></tr>
  </table>

  <div class="warn">
    <b>Tappad nyckel = ny nyckel.</b> Vi lagrar bara en hash av din nyckel och kan aldrig visa
    den igen. Misstänker du att den läckt: säg till direkt, då spärrar vi den och du får en ny.
  </div>

  <h2>Frågor</h2>
  <p class="meta">Kontakta FormA(I)-admin (samma personer som godkänner nycklarna). Behöver du
    en behörighet som står som <i>ej tillgänglig ännu</i> — säg till, det påverkar
    prioriteringen.</p>

</main>
</body>
</html>"""
