"""SVG-illustrationer för utbildningen (inline, skalbara, on-brand).

Palett: navy #1B2A38, teal #0E9594, muted #5E7080, line #E4EDF3, bg #F2F7FA,
grön #1E8E5A, gul #E0A100, röd #B23A48. Alla SVG:er har viewBox och skalar i kortet.
"""
from __future__ import annotations

NAVY = "#1B2A38"; TEAL = "#0E9594"; MUTED = "#5E7080"; LINE = "#E4EDF3"; BG = "#F2F7FA"
GREEN = "#1E8E5A"; YELLOW = "#E0A100"; RED = "#B23A48"

# --- flödet: beskriv -> bygg -> kör ------------------------------------------
FLOW = f'''<svg viewBox="0 0 720 200" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Så blir en app till">
<defs><marker id="ah" markerWidth="10" markerHeight="10" refX="6" refY="3" orient="auto">
<path d="M0,0 L6,3 L0,6 Z" fill="{TEAL}"/></marker></defs>
<g font-family="Segoe UI,Arial" font-size="15">
<rect x="20" y="55" width="190" height="90" rx="12" fill="{BG}" stroke="{LINE}"/>
<text x="115" y="90" text-anchor="middle" font-size="30">✍️</text>
<text x="115" y="125" text-anchor="middle" fill="{NAVY}" font-weight="700">1. Beskriv i klarspråk</text>
<rect x="265" y="55" width="190" height="90" rx="12" fill="{BG}" stroke="{LINE}"/>
<text x="360" y="90" text-anchor="middle" font-size="30">🤖</text>
<text x="360" y="125" text-anchor="middle" fill="{NAVY}" font-weight="700">2. AI:n bygger appen</text>
<rect x="510" y="55" width="190" height="90" rx="12" fill="{BG}" stroke="{LINE}"/>
<text x="605" y="90" text-anchor="middle" font-size="30">🏛️</text>
<text x="605" y="125" text-anchor="middle" fill="{NAVY}" font-weight="700">3. Körs på organisationens server</text>
<line x1="212" y1="100" x2="262" y2="100" stroke="{TEAL}" stroke-width="3" marker-end="url(#ah)"/>
<line x1="457" y1="100" x2="507" y2="100" stroke="{TEAL}" stroke-width="3" marker-end="url(#ah)"/>
</g></svg>'''

# --- trafikljuset -------------------------------------------------------------
TRAFFIC = f'''<svg viewBox="0 0 720 320" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Trafikljusmodellen">
<g font-family="Segoe UI,Arial">
<rect x="60" y="30" width="120" height="260" rx="24" fill="{NAVY}"/>
<circle cx="120" cy="90" r="38" fill="{GREEN}"/>
<circle cx="120" cy="160" r="38" fill="{YELLOW}"/>
<circle cx="120" cy="230" r="38" fill="{RED}"/>
<g font-size="20" font-weight="700">
<text x="220" y="86" fill="{GREEN}">🟢 GRÖN — Kör direkt</text>
<text x="220" y="156" fill="{YELLOW}">🟡 GUL — Gå vidare med extra steg</text>
<text x="220" y="226" fill="{RED}">🔴 RÖD — Stopp, byggs inte</text>
</g>
<g font-size="15" fill="{MUTED}">
<text x="248" y="110">Öppen/intern data, inga beslut om människor</text>
<text x="248" y="180">Personuppgifter, beslutsstöd eller genererat innehåll</text>
<text x="248" y="250">Förbjuden användning (AI Act / organisationens röda linjer)</text>
</g></g></svg>'''

# --- beslutsträdet ------------------------------------------------------------
DECISION = f'''<svg viewBox="0 0 720 360" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Beslutsträd grön gul röd">
<defs><marker id="a2" markerWidth="10" markerHeight="10" refX="6" refY="3" orient="auto">
<path d="M0,0 L6,3 L0,6 Z" fill="{MUTED}"/></marker></defs>
<g font-family="Segoe UI,Arial" font-size="14">
<rect x="250" y="15" width="220" height="50" rx="10" fill="{BG}" stroke="{LINE}"/>
<text x="360" y="38" text-anchor="middle" fill="{NAVY}" font-weight="700">Förbjuden användning?</text>
<text x="360" y="56" text-anchor="middle" fill="{MUTED}">(röd linje / AI Act art. 5)</text>
<rect x="520" y="20" width="170" height="42" rx="10" fill="{RED}"/>
<text x="605" y="46" text-anchor="middle" fill="#fff" font-weight="700">🔴 RÖD — stopp</text>
<line x1="470" y1="40" x2="518" y2="40" stroke="{MUTED}" stroke-width="2" marker-end="url(#a2)"/>
<text x="494" y="32" text-anchor="middle" fill="{RED}" font-weight="700">Ja</text>

<line x1="360" y1="65" x2="360" y2="120" stroke="{MUTED}" stroke-width="2" marker-end="url(#a2)"/>
<text x="375" y="95" fill="{MUTED}">Nej</text>
<rect x="210" y="120" width="300" height="60" rx="10" fill="{BG}" stroke="{LINE}"/>
<text x="360" y="145" text-anchor="middle" fill="{NAVY}" font-weight="700">Personuppgifter, beslut om</text>
<text x="360" y="165" text-anchor="middle" fill="{NAVY}" font-weight="700">människor, eller genererat innehåll?</text>
<rect x="520" y="128" width="170" height="42" rx="10" fill="{YELLOW}"/>
<text x="605" y="154" text-anchor="middle" fill="#fff" font-weight="700">🟡 GUL — extra steg</text>
<line x1="510" y1="150" x2="518" y2="150" stroke="{MUTED}" stroke-width="2" marker-end="url(#a2)"/>
<text x="500" y="120" text-anchor="middle" fill="{YELLOW}" font-weight="700">Ja</text>

<line x1="360" y1="180" x2="360" y2="245" stroke="{MUTED}" stroke-width="2" marker-end="url(#a2)"/>
<text x="375" y="215" fill="{MUTED}">Nej</text>
<rect x="250" y="245" width="220" height="46" rx="10" fill="{GREEN}"/>
<text x="360" y="273" text-anchor="middle" fill="#fff" font-weight="700">🟢 GRÖN — kör (märk AI-innehåll)</text>
</g></svg>'''

# --- dataklassning ------------------------------------------------------------
DATACLASS = f'''<svg viewBox="0 0 720 300" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Dataklassning styr modellval">
<g font-family="Segoe UI,Arial" font-size="14">
<text x="20" y="28" fill="{NAVY}" font-size="16" font-weight="700">Dataklass → tillåtna modeller</text>
<g>
<rect x="20" y="50" width="210" height="44" rx="8" fill="{GREEN}"/><text x="34" y="78" fill="#fff" font-weight="700">öppen</text>
<text x="250" y="78" fill="{MUTED}">lokalt + EU-moln + frontier</text></g>
<g><rect x="20" y="104" width="210" height="44" rx="8" fill="{TEAL}"/><text x="34" y="132" fill="#fff" font-weight="700">intern</text>
<text x="250" y="132" fill="{MUTED}">lokalt + EU-moln</text></g>
<g><rect x="20" y="158" width="210" height="44" rx="8" fill="{YELLOW}"/><text x="34" y="186" fill="#fff" font-weight="700">personuppgift</text>
<text x="250" y="186" fill="{MUTED}">endast lokalt (formai-coder)</text></g>
<g><rect x="20" y="212" width="210" height="44" rx="8" fill="{RED}"/><text x="34" y="240" fill="#fff" font-weight="700">känslig</text>
<text x="250" y="240" fill="{MUTED}">endast lokalt — stannar på servern</text></g>
<text x="20" y="284" fill="{MUTED}" font-size="13">AI:n sätter klassen automatiskt. Vid osäkerhet väljs alltid det säkraste.</text>
</g></svg>'''

# --- transparens --------------------------------------------------------------
TRANSPARENCY = f'''<svg viewBox="0 0 720 260" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Transparensmärkning">
<g font-family="Segoe UI,Arial" font-size="14">
<rect x="40" y="40" width="260" height="170" rx="10" fill="{BG}" stroke="{LINE}"/>
<circle cx="110" cy="100" r="26" fill="{YELLOW}"/><path d="M60 180 L140 110 L200 165 L250 130 L280 175 L280 200 L60 200 Z" fill="{TEAL}"/>
<rect x="52" y="176" width="150" height="26" rx="6" fill="rgba(0,0,0,0.55)"/>
<text x="62" y="194" fill="#fff" font-size="13" font-weight="700">AI-genererad bild</text>
<rect x="360" y="70" width="320" height="56" rx="10" fill="#fff" stroke="{TEAL}"/>
<text x="378" y="103" fill="{NAVY}">ℹ️ Innehållet kan vara AI-genererat</text>
<text x="360" y="165" fill="{NAVY}" font-weight="700" font-size="16">Märk alltid AI-genererat</text>
<text x="360" y="190" fill="{MUTED}">Bilder via FormA(I) märks automatiskt.</text>
<text x="360" y="210" fill="{MUTED}">Visa upplysningen där AI-text förekommer.</text>
</g></svg>'''

# --- säkerhet -----------------------------------------------------------------
SECURITY = f'''<svg viewBox="0 0 720 250" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Säkerhet">
<g font-family="Segoe UI,Arial" font-size="15">
<path d="M120 30 L210 60 L210 130 Q210 195 120 220 Q30 195 30 130 L30 60 Z" fill="{TEAL}" opacity="0.15" stroke="{TEAL}" stroke-width="2"/>
<text x="120" y="135" text-anchor="middle" font-size="46">🔒</text>
<g fill="{NAVY}" font-weight="700">
<text x="270" y="70">🔑 Inloggning med kommunkontot</text>
<text x="270" y="125">🚫 Stängt nät — inga öppna portar</text>
<text x="270" y="180">📋 Allt loggas centralt</text></g>
<g fill="{MUTED}" font-size="13">
<text x="298" y="92">Bara behöriga kommer in (SSO).</text>
<text x="298" y="147">Servern ringer själv ut via en säker tunnel.</text>
<text x="298" y="202">Spårbarhet för dataskydd och ansvar.</text></g>
</g></svg>'''

# --- AI-register --------------------------------------------------------------
REGISTER = f'''<svg viewBox="0 0 720 250" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="AI-registret">
<g font-family="Segoe UI,Arial" font-size="13">
<rect x="40" y="30" width="640" height="190" rx="10" fill="#fff" stroke="{LINE}"/>
<rect x="40" y="30" width="640" height="34" rx="10" fill="{NAVY}"/>
<text x="60" y="52" fill="#fff" font-weight="700">App</text><text x="250" y="52" fill="#fff" font-weight="700">Ägare</text>
<text x="400" y="52" fill="#fff" font-weight="700">Risknivå</text><text x="560" y="52" fill="#fff" font-weight="700">Status</text>
<g fill="{NAVY}">
<text x="60" y="92">Bokningsapp</text><text x="250" y="92">A. Svensson</text><circle cx="410" cy="88" r="7" fill="{GREEN}"/><text x="425" y="92">öppen</text><text x="560" y="92">aktiv</text>
<text x="60" y="130">Ärendesammanfattning</text><text x="250" y="130">B. Karlsson</text><circle cx="410" cy="126" r="7" fill="{YELLOW}"/><text x="425" y="130">personuppgift</text><text x="560" y="130">aktiv</text>
<text x="60" y="168">Mallgenerator</text><text x="250" y="168">C. Nilsson</text><circle cx="410" cy="164" r="7" fill="{TEAL}"/><text x="425" y="168">intern</text><text x="560" y="168">aktiv</text>
</g>
<text x="60" y="205" fill="{MUTED}">Alla appar förtecknas — ägare, risknivå, status, granskning, energi.</text>
</g></svg>'''

# --- röda linjer --------------------------------------------------------------
REDLINES = f'''<svg viewBox="0 0 720 250" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Röda linjer">
<g font-family="Segoe UI,Arial" font-size="14">
<circle cx="100" cy="115" r="55" fill="none" stroke="{RED}" stroke-width="10"/>
<line x1="62" y1="77" x2="138" y2="153" stroke="{RED}" stroke-width="10"/>
<g fill="{NAVY}" font-weight="700">
<text x="200" y="60">⛔ Social poängsättning</text>
<text x="200" y="100">⛔ Biometrisk massövervakning</text>
<text x="200" y="140">⛔ Profilering av barn</text>
<text x="200" y="180">⛔ Helautomatiska myndighetsbeslut</text></g>
<text x="200" y="212" fill="{MUTED}" font-size="13">Plattformen blockerar — sådana appar byggs aldrig.</text>
</g></svg>'''

# --- bias ---------------------------------------------------------------------
BIAS = f'''<svg viewBox="0 0 720 250" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Bias och rättvisa">
<g font-family="Segoe UI,Arial" font-size="14">
<line x1="150" y1="40" x2="150" y2="170" stroke="{NAVY}" stroke-width="4"/>
<line x1="70" y1="70" x2="230" y2="70" stroke="{NAVY}" stroke-width="4"/>
<path d="M70 70 L50 115 L90 115 Z" fill="{TEAL}" opacity="0.4"/>
<path d="M230 70 L210 115 L250 115 Z" fill="{TEAL}" opacity="0.4"/>
<circle cx="150" cy="185" r="14" fill="{NAVY}"/>
<g fill="{NAVY}" font-weight="700">
<text x="300" y="70">Vilka grupper påverkas?</text>
<text x="300" y="110">Vilken data är underlag?</text>
<text x="300" y="150">Hur testas rättvisa?</text>
<text x="300" y="190">Mänsklig kontroll & överklagande?</text></g>
</g></svg>'''

# --- tre försvarslinjer -------------------------------------------------------
DEFENSE = f'''<svg viewBox="0 0 720 220" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Tre försvarslinjer">
<defs><marker id="a3" markerWidth="10" markerHeight="10" refX="6" refY="3" orient="auto">
<path d="M0,0 L6,3 L0,6 Z" fill="{TEAL}"/></marker></defs>
<g font-family="Segoe UI,Arial" font-size="14">
<rect x="20" y="70" width="190" height="80" rx="12" fill="{BG}" stroke="{LINE}"/>
<text x="115" y="105" text-anchor="middle" fill="{NAVY}" font-weight="700">1. Ägare</text>
<text x="115" y="128" text-anchor="middle" fill="{MUTED}">äger appen</text>
<rect x="265" y="70" width="190" height="80" rx="12" fill="{BG}" stroke="{LINE}"/>
<text x="360" y="105" text-anchor="middle" fill="{NAVY}" font-weight="700">2. Compliance</text>
<text x="360" y="128" text-anchor="middle" fill="{MUTED}">granskar (plattformsteamet)</text>
<rect x="510" y="70" width="190" height="80" rx="12" fill="{BG}" stroke="{LINE}"/>
<text x="605" y="105" text-anchor="middle" fill="{NAVY}" font-weight="700">3. Revision</text>
<text x="605" y="128" text-anchor="middle" fill="{MUTED}">följer upp</text>
<line x1="212" y1="110" x2="262" y2="110" stroke="{TEAL}" stroke-width="3" marker-end="url(#a3)"/>
<line x1="457" y1="110" x2="507" y2="110" stroke="{TEAL}" stroke-width="3" marker-end="url(#a3)"/>
</g></svg>'''

# --- checklista ---------------------------------------------------------------
CHECK = f'''<svg viewBox="0 0 720 240" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Checklista">
<g font-family="Segoe UI,Arial" font-size="15">
<rect x="250" y="20" width="220" height="200" rx="12" fill="#fff" stroke="{LINE}"/>
<rect x="320" y="10" width="80" height="24" rx="6" fill="{TEAL}"/>
<g fill="{GREEN}" font-size="20" font-weight="700"><text x="270" y="75">✓</text><text x="270" y="115">✓</text><text x="270" y="155">✓</text><text x="270" y="195">✓</text></g>
<g fill="{NAVY}" font-size="13">
<text x="300" y="75">project.md ifylld</text>
<text x="300" y="115">Rätt dataklass</text>
<text x="300" y="155">AI-innehåll märkt</text>
<text x="300" y="195">Skickad till granskning</text></g>
</g></svg>'''

# --- grinden: utbildning låser upp FormA(I) ----------------------------------
GATE = f'''<svg viewBox="0 0 720 200" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Utbildning låser upp FormA(I)">
<defs><marker id="a4" markerWidth="10" markerHeight="10" refX="6" refY="3" orient="auto">
<path d="M0,0 L6,3 L0,6 Z" fill="{TEAL}"/></marker></defs>
<g font-family="Segoe UI,Arial" font-size="15">
<rect x="30" y="65" width="200" height="70" rx="12" fill="{BG}" stroke="{LINE}"/>
<text x="130" y="100" text-anchor="middle" font-size="26">🎓</text>
<text x="130" y="124" text-anchor="middle" fill="{NAVY}" font-weight="700">Klar utbildning</text>
<text x="360" y="105" text-anchor="middle" font-size="34">🔓</text>
<line x1="232" y1="100" x2="318" y2="100" stroke="{TEAL}" stroke-width="3" marker-end="url(#a4)"/>
<line x1="402" y1="100" x2="488" y2="100" stroke="{TEAL}" stroke-width="3" marker-end="url(#a4)"/>
<rect x="490" y="65" width="200" height="70" rx="12" fill="{TEAL}"/>
<text x="590" y="106" text-anchor="middle" fill="#fff" font-weight="700">Tillgång till FormA(I)</text>
</g></svg>'''

# --- bygg-steg (skriv -> förhandsgranska -> justera -> spara) ----------------
BUILD = f'''<svg viewBox="0 0 760 200" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Så bygger du steg för steg">
<defs><marker id="ab" markerWidth="10" markerHeight="10" refX="6" refY="3" orient="auto">
<path d="M0,0 L6,3 L0,6 Z" fill="{TEAL}"/></marker></defs>
<g font-family="Segoe UI,Arial" font-size="13">
{''.join(f'<rect x="{20+i*190}" y="55" width="150" height="95" rx="12" fill="{BG}" stroke="{LINE}"/><text x="{95+i*190}" y="92" text-anchor="middle" font-size="26">{ic}</text><text x="{95+i*190}" y="128" text-anchor="middle" fill="{NAVY}" font-weight="700">{i+1}. {lbl}</text>' for i,(ic,lbl) in enumerate([("✍️","Skriv vad du vill"),("👁️","Förhandsgranska"),("🔁","Justera i chatten"),("💾","Spara &amp; publicera")]))}
{''.join(f'<line x1="{170+i*190}" y1="102" x2="{210+i*190}" y2="102" stroke="{TEAL}" stroke-width="3" marker-end="url(#ab)"/>' for i in range(3))}
</g></svg>'''

# --- funktionsöversikt (rutnät med funktioner) -------------------------------
def _tile(x,y,ic,lbl):
    return (f'<rect x="{x}" y="{y}" width="165" height="70" rx="10" fill="{BG}" stroke="{LINE}"/>'
            f'<text x="{x+18}" y="{y+44}" font-size="24">{ic}</text>'
            f'<text x="{x+50}" y="{y+33}" fill="{NAVY}" font-weight="700" font-size="13">{lbl[0]}</text>'
            f'<text x="{x+50}" y="{y+52}" fill="{MUTED}" font-size="11">{lbl[1]}</text>')

_FN=[("💬",("Bygg i klarspråk","beskriv i chatten")),("👁️",("Förhandsvisning","se direkt")),
     ("🧩",("Mallar","färdiga startpunkter")),("🖼️",("Skapa bilder","i prompten")),
     ("📄",("Egna dokument","ställ frågor")),("📑",("Läs PDF:er","även inskannat")),
     ("💾",("Spara &amp; använd","på servern")),("🤝",("Dela","admin godkänner"))]
FUNCTIONS = ('<svg viewBox="0 0 760 280" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Funktioner">'
    '<g font-family="Segoe UI,Arial">'
    + ''.join(_tile(20+(i%4)*185, 20+(i//4)*95, ic, lbl) for i,(ic,lbl) in enumerate(_FN))
    + '</g></svg>')

# --- dokument + fråga --------------------------------------------------------
DOCS = f'''<svg viewBox="0 0 720 240" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Egna dokument">
<g font-family="Segoe UI,Arial" font-size="14">
<rect x="60" y="40" width="140" height="160" rx="8" fill="#fff" stroke="{LINE}"/>
<rect x="60" y="40" width="140" height="30" rx="8" fill="{TEAL}"/>
{''.join(f'<rect x="80" y="{95+i*22}" width="100" height="8" rx="4" fill="{LINE}"/>' for i in range(4))}
<text x="120" y="62" text-anchor="middle" fill="#fff" font-size="12" font-weight="700">PDF</text>
<text x="250" y="100" font-size="30">🔎</text>
<rect x="320" y="70" width="340" height="56" rx="10" fill="{BG}" stroke="{LINE}"/>
<text x="338" y="103" fill="{NAVY}">"Vad säger dokumentet om …?"</text>
<rect x="320" y="140" width="340" height="56" rx="10" fill="#fff" stroke="{TEAL}"/>
<text x="338" y="173" fill="{NAVY}">Svar — hämtat ur ditt material</text>
</g></svg>'''

# --- vad AI/LLM är: gissar nästa ord -----------------------------------------
AI_INTRO = f'''<svg viewBox="0 0 720 230" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Hur en språkmodell fungerar">
<defs><marker id="ai1" markerWidth="10" markerHeight="10" refX="6" refY="3" orient="auto">
<path d="M0,0 L6,3 L0,6 Z" fill="{TEAL}"/></marker></defs>
<g font-family="Segoe UI,Arial" font-size="14">
<rect x="30" y="80" width="180" height="70" rx="12" fill="{BG}" stroke="{LINE}"/>
<text x="120" y="112" text-anchor="middle" font-size="24">💬</text>
<text x="120" y="140" text-anchor="middle" fill="{NAVY}" font-weight="700">Din fråga</text>
<rect x="270" y="70" width="180" height="90" rx="12" fill="{TEAL}"/>
<text x="360" y="105" text-anchor="middle" font-size="24">🧠</text>
<text x="360" y="135" text-anchor="middle" fill="#fff" font-weight="700">Språkmodell</text>
<rect x="510" y="80" width="180" height="70" rx="12" fill="{BG}" stroke="{LINE}"/>
<text x="600" y="112" text-anchor="middle" font-size="24">✏️</text>
<text x="600" y="140" text-anchor="middle" fill="{NAVY}" font-weight="700">Svar</text>
<line x1="212" y1="115" x2="268" y2="115" stroke="{TEAL}" stroke-width="3" marker-end="url(#ai1)"/>
<line x1="452" y1="115" x2="508" y2="115" stroke="{TEAL}" stroke-width="3" marker-end="url(#ai1)"/>
<text x="360" y="200" text-anchor="middle" fill="{MUTED}" font-size="13">Känner igen mönster och gissar nästa ord — den "förstår" inte som en människa.</text>
</g></svg>'''

# --- AI kan ha fel: granska alltid -------------------------------------------
MISTAKES = f'''<svg viewBox="0 0 720 230" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="AI kan ha fel">
<g font-family="Segoe UI,Arial" font-size="14">
<path d="M120 35 L205 185 L35 185 Z" fill="none" stroke="{YELLOW}" stroke-width="8" stroke-linejoin="round"/>
<text x="120" y="170" text-anchor="middle" font-size="70" fill="{YELLOW}" font-weight="700">!</text>
<g fill="{NAVY}" font-weight="700" font-size="15">
<text x="270" y="70">Kan låta säker — fast den har fel</text>
<text x="270" y="110">Kan hitta på fakta ("hallucinationer")</text>
<text x="270" y="150">Kan spegla snedvridningar i datan</text></g>
<rect x="270" y="172" width="380" height="40" rx="10" fill="{TEAL}"/>
<text x="290" y="198" fill="#fff" font-weight="700">✔ Granska alltid resultatet — du ansvarar</text>
</g></svg>'''
