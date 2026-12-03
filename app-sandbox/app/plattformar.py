"""Appar från andra vibe coding-plattformar: känn igen extern backend i källkoden (2026-11-23).

Lovable och Bolt bygger på Supabase, Base44 på sin egen backend, Firebase-appar på Google och
AI Studio-appar anropar Gemini direkt. Sådana anrop fungerar aldrig i FormA(I): appen får bara
prata med sin egen server (connect-src 'self'), och data ska ligga i FormA(I):s databas på
driftleverantören. Igenkänningen styr två saker:
- byggstatusen (`backend_utanfor`) och därmed knappen "Flytta in backend" i gränssnittet;
- receptet FLYTTA IN i byggprompten (generate.py), så att AI:n vet hur anropen görs om.
Bara läsning av källkoden; inget anropas.
"""
from __future__ import annotations

import os
import re

# (namn, mönster i källkod eller package.json)
BACKENDS: list[tuple[str, re.Pattern]] = [
    ("supabase", re.compile(r"@supabase/supabase-js|\.supabase\.(?:co|in)\b|createClient\(\s*SUPABASE")),
    ("firebase", re.compile(r"""["']firebase(?:/[a-z-]+)?["']|firebaseio\.com|initializeApp\(\s*firebaseConfig""")),
    ("base44", re.compile(r"@base44/sdk|base44\.(?:entities|auth|integrations)\.")),
    ("gemini", re.compile(r"@google/genai|@google/generative-ai|generativelanguage\.googleapis\.com")),
    ("openai", re.compile(r"""from\s+["']openai["']|api\.openai\.com""")),
    ("anthropic", re.compile(r"@anthropic-ai/sdk|api\.anthropic\.com")),
    # En egen server (Replit, Next.js API-vägar …): klienten anropar /api/... på sin egen origin.
    # Själva serverkoden i server/ räknas inte: den körs aldrig här och kan ligga kvar som död kod
    # efter flytten (filer kan inte tas bort). Det är klientens anrop som avgör.
    ("express", re.compile(r"""from\s+["']express["']|require\(\s*["']express["']\s*\)|["'`]/api/[\w$-]""")),
]
_BARA_KLIENT = {"express"}
_SKIP = {"node_modules", "dist", "build", "out", ".git"}
_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".html", ".json")
_MAX_BYTE = 400_000
# Låsfiler räknas inte: ett paket i package-lock.json är inte kod som anropar något, och
# låsfilen ligger kvar med det gamla paketet efter flytten (Migdalor, 2026-11-24).
_LASFILER = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "npm-shrinkwrap.json"}


def extern_backend_i_filer(filer: list[tuple[str, str]]) -> list[str]:
    """Vilka externa backends källkoden använder. `filer` = [(relativ sökväg, innehåll)]."""
    from .appcheck import PLATTFORMSKATALOGER   # supabase/ m.fl. ligger kvar som underlag efter flytten
    hoppa = ("node_modules/", "dist/") + tuple(f"{d}/" for d in PLATTFORMSKATALOGER)
    hittade: set[str] = set()
    for rel, innehall in filer:
        if rel.startswith(hoppa) or not rel.endswith(_EXT) or os.path.basename(rel) in _LASFILER:
            continue
        for namn, monster in BACKENDS:
            if namn in _BARA_KLIENT and rel.startswith("server/"):
                continue
            if namn not in hittade and monster.search(innehall or ""):
                hittade.add(namn)
    return sorted(hittade)


def extern_backend_i_katalog(rot: str) -> list[str]:
    filer: list[tuple[str, str]] = []
    for dirpath, dirs, namn in os.walk(rot):
        dirs[:] = [d for d in dirs if d not in _SKIP]
        for n in namn:
            if not n.endswith(_EXT) or n in _LASFILER:
                continue
            p = os.path.join(dirpath, n)
            try:
                if os.path.getsize(p) > _MAX_BYTE:
                    continue
                with open(p, encoding="utf-8", errors="replace") as fh:
                    filer.append((os.path.relpath(p, rot).replace(os.sep, "/"), fh.read()))
            except OSError:
                continue
    return extern_backend_i_filer(filer)


FLYTTA_IN_RECEPT = """FLYTTA IN BACKEND (appen kommer från en annan plattform — recept): appens kod använder en extern backend ({backends}). Sådana anrop fungerar ALDRIG här: appen får bara prata med sin egen server, och data ska ligga i FormA(I):s databas på organisationens server, aldrig hos Supabase eller någon annan. Ber användaren dig flytta in backend, eller rör en ändring de delarna → skriv om datalagret till plattformens vägar. Behåll utseende, texter och logik i övrigt. Gör så här:
  - Supabase-tabeller → ./data/<tabell> (samma namn). supabase.from('t').select('*') → GET ./data/t (posterna i records[], fälten i records[i].data, id i records[i].id). .eq('f', v) → ?f=v. .gt/.gte/.lt/.lte/.neq/.in → ?f__gt=v osv. (se DATA). .ilike('f','%x%') → ?f__contains=x. .order('f',{{ascending:false}}) → ?order=f&order_dir=desc. .limit(n) → ?limit=n. .eq('id',id).single() → GET ./data/t/<id>. .insert(obj) → POST ./data/t. .update(obj).eq('id',id) → PUT ./data/t/<id> med hela posten. .delete().eq('id',id) → DELETE ./data/t/<id>. Flera ändringar på en gång → POST ./data/_batch. Räkna och summera med _sammanstall, inte genom att hämta allt.
  - Platta ut svaren till samma form som koden hade förut, t.ex. rows = records.map(r => ({{ ...r.data, id: r.id, created_at: r.created_at }})), så att resten av appen fungerar oförändrad. Lägg anropen i en liten modul (t.ex. src/lib/data.ts) och låt den ersätta den gamla klienten.
  - Inloggning (supabase.auth, Firebase Auth, base44.auth) → ta bort den. Användaren är redan inloggad med organisationens konto: GET ./me → {{ email, name }}. Ta bort inloggnings- och registreringssidor och "logga ut".
  - Lagring (Supabase Storage, Firebase Storage) → ./files (se FILER). Realtid (channel/subscribe, onSnapshot) → hämta listan igen efter varje ändring (eller var 15:e sekund när flera arbetar samtidigt).
  - Regler per rad (RLS, "bara egna rader", security rules) → ett förslag i formai-behorighet.json (se BEHÖRIGHET). Filtrera aldrig själv på e-post i webbläsaren.
  - Tabelldefinitioner (supabase/migrations/*.sql, typer i src/integrations/supabase/types.ts) → formai-datamodell.json (se DATA: typ, krav, val, unik).
  - Edge functions (supabase/functions) och Express-vägar → gör logiken i webbläsaren mot ./data. Finns receptet SERVERFUNKTIONER nedan och får regeln inte gå att fuska med → en serverfunktion.
  - Gemini, OpenAI och Anthropic → POST ./ai/chat {{ messages: [{{ role: 'user', content }}] }} → svaret i choices[0].message.content. Klassen styr modellen; välj aldrig modell eller leverantör i koden.
  - Base44: entiteterna (base44.entities.X, ofta via src/api/entities.js) → ./data/X. X.list('-created_date') → GET ./data/X?order=created_at&order_dir=desc. X.filter({{ f: v }}) → GET ./data/X?f=v. X.create(obj) → POST. X.update(id, ändringar) → hämta posten och PUT ./data/X/<id> med hela posten. X.delete(id) → DELETE. Base44:s fält created_date heter created_at här (platta ut så att koden får samma namn som förut). Entitetsscheman (entities/*.json, entities/<Namn> utan filändelse eller base44/entities/*.jsonc; JSON Schema, i .jsonc med kommentarer) → formai-datamodell.json. User.me() / base44.auth.me() → GET ./me (full_name → name). Base44:s egen inloggning (src/lib/AuthContext.jsx, src/lib/app-params.js, UserNotRegisteredError, redirectToLogin) → en AuthContext som bara läser ./me; skriv över app-params.js med `export {{}};` om inget annat använder den. Integrationer (src/api/integrations.js): InvokeLLM({{ prompt }}) → POST ./ai/chat och svaret som text (begärs JSON: be om JSON i prompten och JSON.parse svaret). UploadFile({{ file }}) → ./files, file_url → filens adress i ./files. SendEmail → ./paminnelser (se PÅMINNELSER) med dagens datum, annars ta bort funktionen. Ta bort Base44-ikonen och andra länkar till base44.com i index.html.
  - Replit och andra appar med egen server (Express-server i server/*.ts, tabeller i shared/schema.ts; FormA(I) flyttade klienten från client/ till roten vid importen, så den ligger i src/ som vanligt): klientens anrop till den egna servern, fetch('/api/x') och apiRequest('POST', '/api/x', …) samt queryKey ['/api/x'] i TanStack Query, → ./data/x på samma sätt som ovan (relativ sökväg, aldrig '/api'). Standardfrågan (getQueryFn i src/lib/queryClient.ts) bygger adressen av queryKey, så queryKey blir ['./data/x'] (eller ['./data/x', id]); ett queryKey som ['x'] ger fetch('x') och 404 (prov 2026-11-24). Läs server/routes.ts och server/storage.ts för vad varje väg gör. Kontroller i vägarna (t.ex. "max 30", obligatoriska fält) → krav i formai-datamodell.json eller kontroll i webbläsaren; får regeln inte gå att fuska med och finns SERVERFUNKTIONER nedan → en serverfunktion. Tabellerna (pgTable i shared/schema.ts) → formai-datamodell.json; behåll shared/schema.ts bara om klienten använder dess zod-scheman för formulär, annars skriv över den. Inloggning (passport, passport-local, express-session, Replit Auth i server/replitAuth.ts eller server/replit_integrations/auth/, vägarna /api/login, /api/logout, /api/register, /api/user och /api/auth/user): organisationens inloggning gäller redan, så appen loggar aldrig in själv. Skriv om hooken (useAuth i src/hooks/use-auth.ts(x) eller useAuth.ts) så att den hämtar GET ./me ({{ email, name }}) och ger samma form som förut: user med id = email, username = email, displayName/firstName/name = name, isAuthenticated = true när ./me svarar, isLoading som förut. 401 från ./me = inte inloggad (visa en rad om att ladda om sidan). Inloggnings- och registreringssidan (auth-page, Login, Landing med 'Logga in') och deras route → Redirect till '/'. ProtectedRoute släpper igenom. Knappar för att logga ut tas bort, och redirectToLogin / window.location.href = '/api/login' laddar om sidan i stället. Tabellerna users och sessions och fält för lösenord tas INTE med i datamodellen; användaren identifieras med e-posten från ./me, och plattformen sätter postens skapare själv. Gå igenom VARJE klientfil, också src/lib/queryClient.ts (getQueryFn, apiRequest, throwIfResNotOk och dess hantering av 401) och inställnings- och profilsidor: när du är klar finns inte en enda sträng '/api' kvar i index.html eller src/ (prov 2026-11-24: queryClient.ts och Settings.tsx blev annars kvar). Skriv ÖVER varje fil i server/ (.ts) och drizzle.config.ts med `export {{}};`. Ändra den befintliga klienten (index.html och src/ i roten); skriv INTE en ny app bredvid den, för den gamla koden kan inte tas bort och skulle bli kvar.
  - Ta bort de externa paketen ur package.json (@supabase/supabase-js, firebase, @base44/sdk, @google/genai, @google/generative-ai, openai, @anthropic-ai/sdk, express och övriga serverpaket som pg, @neondatabase/serverless, drizzle-kit, passport, express-session, ws, tsx och @replit/*).
  - Filer kan inte tas bort i en ändring. Skriv därför ÖVER varje fil som bara skapar den gamla klienten eller håller nycklar (t.ex. src/integrations/supabase/client.ts, src/integrations/supabase/types.ts, src/lib/supabase.ts, src/firebase.ts, src/api/base44Client.js, src/api/entities.js, src/api/integrations.js, server/*.ts, .env, .env.local) med en enda rad: `export {{}};` i kodfiler och en tom fil för .env. Ingen nyckel, ingen adress till den gamla tjänsten och ingen import av den får finnas kvar i NÅGON fil.
  - Skriv sist en kort rad till användaren om att data som redan ligger i den gamla tjänsten inte följer med. Ägaren exporterar varje tabell som CSV och läser in den under Mina appar → Behörighet → "Läs in data från en fil". Fältnamnen ska vara samma som kolumnerna i den gamla tabellen (det gamla id:t hamnar i fältet importerat_id), så behåll kolumnnamnen när du gör datamodellen.

"""


def flytta_in_recept(backends: list[str]) -> str:
    return FLYTTA_IN_RECEPT.format(backends=", ".join(backends)) if backends else ""
