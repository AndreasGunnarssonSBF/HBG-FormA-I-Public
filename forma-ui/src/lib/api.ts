// Klient mot app-sandbox /apps/{id}/generate (B2, SSE). Läser strömmen och
// dispatchar typade events {type:start|token|file|done|error}.
//
// AUTH/HOSTING: i drift körs forma-ui på skapa.formai.example och anropar samma
// origin (VITE_API_BASE=''), skyddat av SSO (oauth2-proxy sätter identiteten) —
// admin-nyckeln finns ALDRIG i webbläsaren. För lokal dev kan VITE_API_BASE +
// VITE_ADMIN_KEY sättas i en (ej committad) .env för att testa mot servern.
import { reportError } from './obs';
import type { EtikettUt } from './attachments';
import * as ADR from './adresser';
import { natfel } from './inloggning';

export interface GenEvent {
  // 'queue' skickas bara medan man väntar på organisationens egen modell (som bygger en app i
  // taget). Den följs alltid av 'start' — den är informativ, inte ett sluttillstånd.
  // 'steg' skickas när organisationens egen modell planerar appen före koden eller kontrollerar
  // den efteråt — steg utan token-ström. Rent informativ, precis som 'queue' (gensteg.ts).
  type: 'start' | 'queue' | 'steg' | 'token' | 'file' | 'done' | 'error';
  // Följer med 'steg': 'planerar' | 'granskar'. Texten användaren ser står i `text`.
  steg?: string;
  model?: string;
  // Vad servern klassade beskrivningen som ('öppen' | 'intern' | 'personuppgift' | …).
  // Följer med 'start' och 'done'. Det är serverns beslut, inte UI:ts gissning — och
  // sedan lane-väljaren togs bort är det enda sättet att berätta för användaren varför
  // appen byggdes där den byggdes.
  klass?: string | null;
  // Följer med 'start' när servern behövt klippa bort de äldsta inläggen i samtalet
  // för att det ska rymmas i modellen. Ska VISAS: en modell som tyst tappat början
  // av samtalet kan svara märkligt, och då ska användaren veta varför (2026-09-25).
  notis?: string;
  text?: string;
  path?: string;
  content?: string;
  file_count?: number;
  // Följer med 'done' när modellens svar höggs av vid svarstaket. Då kan en fil ha
  // gått förlorad även om appen ser oförändrad ut — det ska sägas, inte döljas.
  avkortad?: boolean;
  message?: string;
  title?: string;
  position?: number;
  total?: number;
  eta_sec?: number;
}

export interface ChatMsg {
  role: 'user' | 'assistant';
  content: string;
}

const API_BASE: string = (import.meta as any).env?.VITE_API_BASE ?? '';
const ADMIN_KEY: string | undefined = (import.meta as any).env?.VITE_ADMIN_KEY;

function authHeaders(): Record<string, string> {
  const h: Record<string, string> = { 'Content-Type': 'application/json' };
  if (ADMIN_KEY) h['X-Admin-Key'] = ADMIN_KEY; // endast dev
  return h;
}

// Prompt-hjälp: skickar användarens utkast till app-sandbox som skriver om det till en tydligare,
// mer komplett bygg-beskrivning. project_id är en platshållare (utkastet hör ännu inte till en app).
// Samma klassningsgrind som bygget → ett känsligt utkast bearbetas lokalt och lämnar aldrig servern.
export async function improvePrompt(
  prompt: string,
  openLane: boolean,
): Promise<{ ok: boolean; improved?: string; reason?: string }> {
  try {
    const res = await fetch(`${API_BASE}/apps/_draft/improve-prompt`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ prompt, open_lane: openLane }),
    });
    const d = (await res.json().catch(() => ({}))) as { ok?: boolean; improved?: string; reason?: string };
    if (!res.ok || !d.ok) return { ok: false, reason: d.reason || `Servern svarade ${res.status}.` };
    return { ok: true, improved: d.improved };
  } catch {
    return { ok: false, reason: natfel() };
  }
}

export interface BuildFile {
  path: string;
  content: string;
  encoding?: string;
}

export interface BuildStatus {
  status?: 'queued' | 'building' | 'done' | 'error' | string;
  url?: string;
  errors?: string[];
  error?: string;
  log_tail?: string;
  // Vilket steg servern är på: 'preflight' | 'ko' | 'build-runner' | 'smoke-test' |
  // 'ok' | 'timeout'. Fanns i svaret men saknades i typen — och därför visade
  // importvyn bara "Bygger…" i upp till fem minuter (rapporterat 2026-09-21).
  stage?: string;
  // Kö (2026-09-10): servern bygger högst BUILD_CONCURRENCY appar samtidigt. Fälten
  // finns bara medan man VÄNTAR — `queue_position` är null när bygget är igång, så
  // frånvaro betyder "bygger", inte "ingen kö".
  queue_position?: number | null;
  queue_total?: number;
  queue_concurrency?: number;
  queue_eta_sec?: number | null;
  // Externa backends som appen använder (import från andra plattformar, 2026-11-23):
  // Supabase, Firebase, Base44, Gemini … Anropen fungerar inte i FormA(I).
  // Importvyn erbjuder då "Flytta in backend till FormA(I)".
  backend_utanfor?: { backend: string; anrop: number }[];
}

// B4: publicera filerna och starta server-bygget (vite build i isolerad buildbox).
// Speglar bolts api.publish-server-kontrakt. Returnerar direkt; status pollas separat.
export async function startBuild(
  projectId: string,
  files: BuildFile[],
  meta: { title?: string; owner_email?: string; description?: string; summary?: string; openLane?: boolean; note?: string;
          /** Versionen arbetsytan utgick från. undefined = skicka inte (ny app); null = inga versioner fanns. */
          basVersion?: number | null;
          /** Importera kod: servern läser källkodens personfält in i klassningen (LOGG #227). */
          importerad?: boolean } = {},
): Promise<{ ok: boolean; error?: string; gammalBas?: boolean }> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/build`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({
        title: meta.title || projectId,
        owner_email: meta.owner_email || '',
        description: meta.description || meta.title || '',
        summary: meta.summary || '',
        // Etikett i Historik: ändringen som gav det här bygget. Påverkar inte klassningen.
        note: meta.note || '',
        open_lane: meta.openLane ?? false, // Skapa öppen lane (resolveras serverside mot klassningen)
        files,
        // En gammal flik får inte skriva över en nyare version (servern svarar 409).
        ...(meta.basVersion !== undefined ? { bas_version: meta.basVersion } : {}),
        ...(meta.importerad ? { importerad: true } : {}),
      }),
    });
    if (res.status === 409) {
      const d = await res.json().catch(() => ({}));
      return { ok: false, gammalBas: true, error: (d as any).detail || 'Appen har ändrats sedan du öppnade den. Öppna den på nytt från Mina appar.' };
    }
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      reportError('build.response', `status ${res.status}`, { app_id: projectId });
      return { ok: false, error: (d as any).detail || (d as any).error || `Servern svarade ${res.status}.` };
    }
    return { ok: true };
  } catch (e) {
    reportError('build.fetch', e, { app_id: projectId });
    return { ok: false, error: natfel() };
  }
}

export async function getBuildStatus(projectId: string): Promise<BuildStatus> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/build/status`, {
      headers: authHeaders(),
    });
    return (await res.json()) as BuildStatus;
  } catch (e) {
    reportError('build.status', e, { app_id: projectId });
    return { status: 'error', error: natfel() };
  }
}

// A3 (GENOMGANG): appens project.md (översikt + datahantering/klassning). Finns först
// efter publicering (skapas serverside vid bygget). Tom sträng = inte tillgänglig än.
export async function fetchProjectMd(projectId: string): Promise<string> {
  try {
    const res = await fetch(`${API_BASE}/appar/${encodeURIComponent(projectId)}/project.md`, {
      headers: authHeaders(),
    });
    if (!res.ok) return '';
    return await res.text();
  } catch {
    return '';
  }
}

// ---- B5.1: identitet + admin-flagga (policy /admin/status) ------------------
// På skapa (dev basic-auth) saknas SSO-header → user=null, is_admin=false.
export interface Identity {
  user: string | null;
  is_admin: boolean;
}

export async function fetchIdentity(): Promise<Identity> {
  try {
    const res = await fetch(`${API_BASE}/admin/status`, { headers: authHeaders() });
    if (!res.ok) return { user: null, is_admin: false };
    const d = (await res.json()) as Partial<Identity>;
    return { user: d.user ?? null, is_admin: Boolean(d.is_admin) };
  } catch {
    return { user: null, is_admin: false };
  }
}

// ---- B5.2: mallar (policy /templates) ---------------------------------------
export interface TemplateMeta {
  id: string;
  namn: string;
  beskrivning: string;
  kategori: string;
  ikon: string;
  nar?: string; // "Välj den här när…" — vägledning (valfri; tom om policy ej uppdaterad)
  dataklass: string;
  startprompt: string;
  has_scaffold: boolean;
  exakt?: boolean; // skelettet är den färdiga appen (byggs utan modell om prompten är orörd)
}

export async function fetchTemplates(): Promise<TemplateMeta[]> {
  const res = await fetch(`${API_BASE}/templates`, { headers: authHeaders() });
  if (!res.ok) throw new Error(`Servern svarade ${res.status}.`);
  const d = (await res.json()) as { templates?: TemplateMeta[] };
  return Array.isArray(d.templates) ? d.templates : [];
}

// B5.4: mallens körbara kod-skelett ([{path,content}]). Tomt om mallen saknar skelett
// eller vid fel → anroparen faller då tillbaka till fri generering (samma som A4).
export interface ScaffoldFile {
  path: string;
  content: string;
}

export async function fetchScaffold(templateId: string): Promise<ScaffoldFile[]> {
  try {
    const res = await fetch(`${API_BASE}/templates/${encodeURIComponent(templateId)}/scaffold`, {
      headers: authHeaders(),
    });
    if (!res.ok) return [];
    const d = (await res.json()) as { files?: ScaffoldFile[] };
    return Array.isArray(d.files) ? d.files : [];
  } catch {
    return [];
  }
}

// ---- "Öppna & fortsätt redigera": läs tillbaka en app:s källkod -------------
export interface AppSource {
  files: { path: string; content: string }[];
  title: string | null;
  open_lane: boolean;
}

export async function fetchAppSource(projectId: string): Promise<AppSource> {
  const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/source`, {
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error(`Servern svarade ${res.status}.`);
  const d = (await res.json()) as Partial<AppSource>;
  return {
    files: Array.isArray(d.files) ? d.files : [],
    title: d.title ?? null,
    open_lane: !!d.open_lane,
  };
}

// ---- Bilder i appen (öppna läget) — app-sandbox/app/bilder.py ----------------
// Bilderna bor på servern och läggs in i appen vid varje bygge (./bilder/<namn>).
// Modellen får bara veta VILKA bilder som finns, aldrig deras innehåll.
export interface AppBild {
  namn: string;
  sokvag: string;   // "./bilder/logga.png" — så refererar appen till den
  bytes: number;
  typ: string;
}

export const BILD_MAX_BYTES = 5 * 1024 * 1024;
export const BILD_TYPER = /\.(png|jpe?g|gif|webp|svg)$/i;

async function bildSvar(res: Response): Promise<AppBild[]> {
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((d as any).detail || `Servern svarade ${res.status}.`);
  return Array.isArray((d as any).bilder) ? (d as any).bilder : [];
}

export async function listaBilder(projectId: string): Promise<AppBild[]> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/bilder`, { headers: authHeaders() });
    return res.ok ? await bildSvar(res) : [];
  } catch {
    return [];
  }
}

export async function laddaUppBild(
  projectId: string, fil: File, openLane: boolean,
): Promise<{ bild: AppBild; bilder: AppBild[] }> {
  if (fil.size > BILD_MAX_BYTES) {
    throw new Error(`${fil.name} är för stor (${(fil.size / 1024 / 1024).toFixed(1)} MB) — högst 5 MB per bild.`);
  }
  const data = await new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',')[1] ?? '');
    r.onerror = () => reject(new Error(`Kunde inte läsa ${fil.name}.`));
    r.readAsDataURL(fil);
  });
  const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/bilder`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ namn: fil.name, data_base64: data, open_lane: openLane }),
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((d as any).detail || `Servern svarade ${res.status}.`);
  return { bild: (d as any).bild, bilder: Array.isArray((d as any).bilder) ? (d as any).bilder : [] };
}

export async function taBortBild(projectId: string, namn: string): Promise<AppBild[]> {
  const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/bilder/${encodeURIComponent(namn)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  return bildSvar(res);
}

/** Blocket som läggs i följdfrågan så att modellen vet vilka bilder appen har. */
export function bildBlock(bilder: AppBild[], nya: string[] = []): string {
  if (!bilder.length) return '';
  return (
    '\n\n=== BILDER I APPEN (uppladdade av användaren) ===\n' +
    'De här bilderna finns redan i appen och serveras på sökvägarna nedan (Vite: public/bilder/). ' +
    'Använd dem med EXAKT den relativa sökvägen, t.ex. <img src="./bilder/logga.png" alt="…">, ' +
    'och ge alltid en beskrivande alt-text. Skapa, skriv om eller ta INTE bort bildfilerna, och ' +
    'hitta inte på andra bildfiler.' +
    (nya.length ? ` Nyss uppladdade: ${nya.join(', ')}.` : '') + '\n' +
    bilder.map((b) => `- ${b.sokvag} (${b.typ.replace('image/', '').toUpperCase()}, ${Math.max(1, Math.round(b.bytes / 1024))} kB)`).join('\n')
  );
}

// ---- Versionshistorik: en väg tillbaka när modellen förstört något ----------
// Servern sparar källkod + bygge vid varje lyckat bygge. En återgång är därför en
// filkopiering, inte ett nytt bygge — appen är tillbaka direkt.
export interface AppVersion {
  version: number;
  created_at?: number;
  note?: string;
  author?: string;
  files?: number;
  bytes?: number;
  restorable?: boolean;
  current?: boolean;
  // Sparad = gallras aldrig (användarens "den här vill jag kunna komma tillbaka till").
  sparad?: boolean;
  namn?: string;
  // Utkastläget: live = den version kollegorna ser; utkast = den du ser i förhandsvisningen.
  live?: boolean;
  utkast?: boolean;
  publicerad?: number;
}

export interface UtkastStatus {
  har_utkast: boolean;
  har_live: boolean;
  opublicerat: boolean;
  utkast_version?: number | null;
  live_version?: number | null;
}

export async function fetchUtkastStatus(projectId: string): Promise<UtkastStatus | null> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/utkast`, { headers: authHeaders() });
    if (!res.ok) return null;
    return (await res.json()) as UtkastStatus;
  } catch (e) {
    reportError('utkast.status', e, { app_id: projectId });
    return null;
  }
}

// ---- Flytta in backend i steg (2026-11-24) ---------------------------------
// En stor app från en annan plattform ryms inte i den lokala modellen i ett svar. Servern
// räknar ut vad som återstår ur källkoden: först grunden (utan AI), sedan steg om några
// filer i taget. Gränssnittet frågar efter varje bygge och föreslår nästa steg.
export interface FlyttaInSteg {
  typ: 'grund' | 'datalager' | 'inloggning' | 'sidor';
  rubrik: string;
  filer: string[];
  tecken: number;
  backends: string[];
  prompt?: string;
}
export interface FlyttaInPlan {
  backends: string[];
  filer_med_backend: number;
  lage: 'lokal' | 'moln';
  steg: FlyttaInSteg[];
  bilder_att_ladda_upp: string[];
}

export async function hamtaFlyttaIn(projectId: string): Promise<FlyttaInPlan | null> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/flytta-in`, { headers: authHeaders() });
    if (!res.ok) return null;
    return (await res.json()) as FlyttaInPlan;
  } catch (e) {
    reportError('flyttain.plan', e, { app_id: projectId });
    return null;
  }
}

/** Grunden utan AI: filerna som ska ändras. Servern skriver inget; arbetsytan bygger. */
export async function flyttaInGrund(projectId: string): Promise<{ path: string; content: string }[]> {
  const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/flytta-in/grund`, {
    method: 'POST',
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error(`Grunden kunde inte räknas ut (${res.status}).`);
  return ((await res.json()) as { filer: { path: string; content: string }[] }).filer || [];
}

// Släng utkastet: tillbaka till den publicerade versionen. Historiken behålls.
export async function slangUtkast(projectId: string): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/utkast/slang`, {
      method: 'POST',
      headers: authHeaders(),
    });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) return { ok: false, error: (d as any).detail || `Servern svarade ${res.status}.` };
    return { ok: true };
  } catch (e) {
    reportError('utkast.slang', e, { app_id: projectId });
    return { ok: false, error: natfel() };
  }
}

// Gör utkastet live. Inte samma sak som att begära att appen blir PUBLIK (admin-godkänt).
export async function publiceraUtkast(projectId: string): Promise<{ ok: boolean; error?: string; url?: string }> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/publicera`, {
      method: 'POST',
      headers: authHeaders(),
    });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) return { ok: false, error: (d as any).detail || `Servern svarade ${res.status}.` };
    return { ok: true, url: (d as any).url };
  } catch (e) {
    reportError('utkast.publicera', e, { app_id: projectId });
    return { ok: false, error: natfel() };
  }
}

export async function fetchVersions(projectId: string): Promise<AppVersion[]> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/versions`, {
      headers: authHeaders(),
    });
    if (!res.ok) return [];
    const d = (await res.json()) as { versions?: AppVersion[] };
    return Array.isArray(d.versions) ? d.versions : [];
  } catch (e) {
    reportError('versions.hamta', e, { app_id: projectId });
    return [];
  }
}

export async function sparaVersion(
  projectId: string,
  version: number,
  sparad: boolean,
  namn = '',
): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await fetch(
      `${API_BASE}/apps/${encodeURIComponent(projectId)}/versions/${version}/spara`,
      { method: 'POST', headers: authHeaders(), body: JSON.stringify({ sparad, namn }) },
    );
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      return { ok: false, error: (d as any).detail || `Servern svarade ${res.status}.` };
    }
    return { ok: true };
  } catch (e) {
    reportError('versions.spara', e, { app_id: projectId });
    return { ok: false, error: natfel() };
  }
}

export async function revertToVersion(
  projectId: string,
  version: number,
): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/revert`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ version }),
    });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      return { ok: false, error: (d as any).detail || `Servern svarade ${res.status}.` };
    }
    return { ok: true };
  } catch (e) {
    reportError('versions.revert', e, { app_id: projectId });
    return { ok: false, error: natfel() };
  }
}

// ---- B5.3: Mina appar (app-sandbox /apps) -----------------------------------
export interface AppItem {
  project_id: string;
  title: string | null;
  status: string | null;
  created_at: string | null;
  last_seen: string | null;
  owner_email: string | null;
  // F-45: 'intern' (default) eller 'publik'. Valfria — äldre svar saknar dem.
  // Åtkomstnivå som GÄLLER: 'intern' (= Privat), 'organisationen' (alla med stadskonto) eller
  // 'publik' (utan inloggning). atkomst_till = slutdatum (null = ingen tidsgräns).
  visibility?: string | null;
  atkomst_till?: string | null;
  publish_status?: string | null;   // null / pending / approved / denied
  publish_level?: string | null;    // begärd nivå: 'organisationen' | 'publik'
  publish_months?: number | null;   // begärd period: 3 | 6 | 12
  // Dataklassen ur project.md: 'öppen' | 'intern' | 'personuppgift' | 'känslig'.
  // null = inte klassad än. app-sandbox läser den lokalt; VARFÖR appen fick klassen
  // äger policy och hämtas med hamtaKlassning() när användaren vill veta.
  dataklass?: string | null;
  // Godkänd som publik, men dataklassen håller den stängd (t.ex. höjd av ett ombygge).
  publik_stoppad?: boolean;
  // Appen är inte min — den är DELAD med mig (godkänd delning). Ägarknapparna ska
  // då bort: servern nekar dem ändå, och en knapp som alltid ger 403 är värre än
  // ingen knapp. Saknas fältet i svaret är appen min, som förut.
  delad_med_mig?: boolean;
  // Mina egna appars delningar: aktiva (godkända) och väntande. Saknas för appar
  // som är delade MED mig — där är det inte mitt att se vem mer som har åtkomst.
  delningar?: { aktiva: number; vantar: number };
}

// ⚠️ Publika appar serveras BARA på forma.formai.example: Traefik-regeln är
// Host(`forma.formai.example`) && PathPrefix(`/app/`) (docker-compose.yml). GUI:t körs
// även på skapa.formai.example, så window.location.origin hade gett en död länk — och
// det är precis den adressen ägaren skickar vidare till andra. Därför pinnad host.
const PUBLIK_APP_BAS: string =
  (import.meta as any).env?.VITE_PUBLIC_APP_BASE ?? ADR.FORMA;

/** Adressen där en PUBLIK app nås utan inloggning. Bara meningsfull när
 *  visibility === 'publik' — samma URL på en intern app kräver stadskonto. */
export function publikAppUrl(projectId: string): string {
  return `${PUBLIK_APP_BAS}/app/${encodeURIComponent(projectId)}/`;
}

// Trafikljuset för en dataklass. Följer pilotguiden och utbildningen sedan 2026-11-12:
// grön = öppen eller intern utan personuppgifter, gul = personuppgifter, röd = känsliga
// uppgifter. Förut var intern gul och personuppgift röd, så en kontaktlista visades röd
// fast utbildningen säger att röd betyder "byggs inte". Står på ETT ställe till, i
// policy/app/klassfarg.py — ändras den ska båda ändras.
export type KlassFarg = 'grön' | 'gul' | 'röd' | 'grå';

const KLASS_FARG: Record<string, KlassFarg> = {
  'öppen': 'grön',
  oppen: 'grön',
  intern: 'grön',
  personuppgift: 'gul',
  'känslig': 'röd',
  kanslig: 'röd',
};

const KLASS_ETIKETT: Record<string, string> = {
  'öppen': 'Öppen information',
  oppen: 'Öppen information',
  intern: 'Intern information',
  personuppgift: 'Personuppgifter',
  'känslig': 'Känsliga personuppgifter',
  kanslig: 'Känsliga personuppgifter',
};

export function klassFarg(klass?: string | null): KlassFarg {
  return KLASS_FARG[(klass || '').trim().toLowerCase()] ?? 'grå';
}

export function klassEtikett(klass?: string | null): string {
  return KLASS_ETIKETT[(klass || '').trim().toLowerCase()] ?? 'Ej klassad';
}

/** Miljön appen körs i: Öppen eller Säker (utvecklarpaketet §7).
 *
 * Härleds ur dataklassen, inte ur ett eget fält — det är EXAKT samma regel som
 * servern använder (`_app_is_open_lane` i app-sandbox/app/routers/manage.py):
 * "öppen" → öppna lanen, allt annat OCH saknad klass → säker. Att räkna om den
 * här i stället för att spara den separat gör att etiketten aldrig kan hamna i
 * otakt med var appen faktiskt körs — höjs klassen vid ett ombygge följer
 * etiketten med av sig själv.
 *
 * Observera att MILJÖ och DATAKLASS är olika saker: klassen säger vad appen
 * hanterar, miljön var den byggs och körs. De visas som två märken, inte ett. */
export function arOppenMiljo(dataklass?: string | null): boolean {
  const v = (dataklass || '').trim().toLowerCase();
  return v.includes('öppen') || v.includes('oppen');
}

export function miljoEtikett(dataklass?: string | null): string {
  return arOppenMiljo(dataklass) ? 'Öppen miljö' : 'Säker miljö';
}

export interface Klassning {
  klass: string;
  farg: KlassFarg;
  etikett: string;
  innebord: string;
  motivering: string;
  signaler: string[];
  overstyrd: boolean;
}

/** Varför fick appen sin klass? Policy äger reglerna — vi frågar, gissar aldrig. */
export async function hamtaKlassning(projectId: string): Promise<Klassning | null> {
  try {
    const res = await fetch(`${API_BASE}/klassning/${encodeURIComponent(projectId)}`, {
      headers: authHeaders(),
    });
    if (!res.ok) return null;
    if (!(res.headers.get('content-type') || '').includes('application/json')) return null;
    return (await res.json()) as Klassning;
  } catch (e) {
    reportError('klassning.hamta', e, { app_id: projectId });
    return null;
  }
}

// mine=true → ägar-scopad lista (auth-bryggan): bara anroparens egna appar (identiteten
// sätts serverside av nginx). På skapa = dev-identiteten; vid cutover = SSO-användaren.
export async function listApps(opts: { status?: string; mine?: boolean } = {}): Promise<AppItem[]> {
  const params = new URLSearchParams();
  if (opts.status) params.set('status', opts.status);
  if (opts.mine) params.set('mine', '1');
  const q = params.toString();
  const res = await fetch(`${API_BASE}/apps${q ? `?${q}` : ''}`, { headers: authHeaders() });
  if (!res.ok) throw new Error(`Servern svarade ${res.status}.`);
  const d = (await res.json()) as { apps?: AppItem[] };
  return Array.isArray(d.apps) ? d.apps : [];
}

export async function deleteApp(projectId: string): Promise<boolean> {
  const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  return res.ok;
}

// Arkivera ('archived') eller återuppta ('active') en app.
export async function setAppStatus(projectId: string, action: 'archive' | 'resume'): Promise<boolean> {
  const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/${action}`, {
    method: 'POST',
    headers: authHeaders(),
  });
  return res.ok;
}

// Namnet som står i registret just nu (GET /apps/{id}). null om appen inte är registrerad
// än (första bygget) eller om svaret uteblir – då gäller Bygg-flikens eget namn.
export async function hamtaRegistretsNamn(projectId: string): Promise<string | null> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}`, { headers: authHeaders() });
    if (!res.ok) return null;
    const d = (await res.json().catch(() => ({}))) as { title?: string | null };
    return typeof d.title === 'string' ? d.title : null;
  } catch {
    return null;
  }
}

// Byt namn på appen (namnet i Mina appar). Bara ägaren eller en admin – servern svarar 403
// annars. Ändrar bara namnet: inte appens kod, ägare, nivå eller delningar. Se lib/appnamn.ts.
export async function bytAppnamn(
  projectId: string,
  title: string,
): Promise<{ ok: boolean; app?: AppItem; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/title`, {
      method: 'PUT',
      headers: authHeaders(),
      body: JSON.stringify({ title }),
    });
    const d = (await res.json().catch(() => ({}))) as { app?: AppItem; detail?: unknown };
    if (!res.ok) {
      if (res.status === 403) return { ok: false, error: 'Bara appens ägare eller en admin kan byta namn på den.' };
      return { ok: false, error: typeof d.detail === 'string' ? d.detail : `Servern svarade ${res.status}.` };
    }
    return { ok: true, app: d.app };
  } catch {
    return { ok: false, error: natfel() };
  }
}

// ---- B5.5 / AB.5: dela en egen app -----------------------------------------
// POST /app/{id}/share {email}. app-sandbox kräver att anroparen är ägaren (via
// X-Auth-Request-Email, satt serverside av nginx) ELLER admin. Delningen blir aktiv
// FÖRST efter admin-godkännande (/shares approve) — vi visar därför "väntar på
// godkännande" vid lyckat svar. 403 = inte ägare (annan identitet byggde appen).
/**
 * Överlåt appen till någon annan — ansvaret OCH behörigheten.
 *
 * Skiljer sig från systemägaren i AI-registret: den säger vem som ANSVARAR, den här
 * flyttar vem som får redigera, dela, publicera och radera. Rapporterat 2026-09-23,
 * när en ny systemägare fortfarande bara kunde öppna appen.
 */
export async function overlatApp(
  projectId: string,
  email: string,
): Promise<{ ok: boolean; info?: string; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/app/${encodeURIComponent(projectId)}/overlat`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ email }),
    });
    const d = (await res.json().catch(() => ({}))) as { info?: string; detail?: string; error?: string };
    if (!res.ok) {
      return { ok: false, error: d.detail || d.error || `Servern svarade ${res.status}.` };
    }
    return { ok: true, info: d.info || 'Appen är överlåten.' };
  } catch {
    return { ok: false, error: natfel() };
  }
}

export async function shareApp(
  projectId: string,
  email: string,
): Promise<{ ok: boolean; info?: string; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/app/${encodeURIComponent(projectId)}/share`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ email }),
    });
    const d = (await res.json().catch(() => ({}))) as { info?: string; detail?: string; error?: string };
    if (!res.ok) {
      return { ok: false, error: d.detail || d.error || `Servern svarade ${res.status}.` };
    }
    return { ok: true, info: d.info || 'Delning begärd. Väntar på admin-godkännande.' };
  } catch {
    return { ok: false, error: natfel() };
  }
}

// ---- Ägarens vy av delningarna (2026-10-16) ---------------------------------
// Ägaren kunde inte se vem appen var delad med. Sara byggde om sin app som en ny,
// trodde att kollegan fortfarande hade åtkomst — och kunde inte upptäcka att den nya
// appen saknade delning. Samma /app/-väg som shareApp: identiteten sätts av nginx.

/** Appens delningar (godkända, väntande, nekade). Tom lista om servern inte svarar. */
export async function listAppShares(projectId: string): Promise<ShareItem[]> {
  try {
    const res = await fetch(`${API_BASE}/app/${encodeURIComponent(projectId)}/shares`, {
      headers: authHeaders(),
    });
    if (!res.ok) return [];
    const d = (await res.json()) as { shares?: ShareItem[] };
    return Array.isArray(d.shares) ? d.shares : [];
  } catch {
    return [];
  }
}

export async function revokeAppShare(projectId: string, email: string): Promise<boolean> {
  try {
    const res = await fetch(
      `${API_BASE}/app/${encodeURIComponent(projectId)}/share?email=${encodeURIComponent(email)}`,
      { method: 'DELETE', headers: authHeaders() },
    );
    return res.ok;
  } catch {
    return false;
  }
}

export interface ShareForslag {
  email: string;
  /** Appen personen senast fick tillgång till (kan vara raderad). */
  app: string | null;
  senast: string | null;
}

/** Personer ägaren tidigare delat appar med. Ett förslag ger ingen åtkomst — att
 *  välja det skapar en vanlig begäran som en admin måste godkänna. */
export async function shareForslag(projectId: string): Promise<ShareForslag[]> {
  try {
    const res = await fetch(`${API_BASE}/app/${encodeURIComponent(projectId)}/share/forslag`, {
      headers: authHeaders(),
    });
    if (!res.ok) return [];
    const d = (await res.json()) as { forslag?: ShareForslag[] };
    return Array.isArray(d.forslag) ? d.forslag : [];
  } catch {
    return [];
  }
}

// ---- B5.5 admin: delningsbegäranden (app-sandbox /shares) -------------------
// Admin-only: kräver master-nyckel (nginx injicerar serverside på /shares). UI-länken
// gated på is_admin. decided_by sätts från Cf-Access-identiteten (nginx vidarebefordrar).
export interface ShareItem {
  id: number;
  project_id: string;
  email: string;
  status: string;
  requested_by: string | null;
  requested_at: string | null;
  decided_by: string | null;
  decided_at: string | null;
  /** Admin-kön: appens namn, och om en admin redan godkänt samma person för samma ägare. */
  app_title?: string | null;
  tidigare_godkand?: boolean;
}

export async function listShares(status: string = 'pending'): Promise<ShareItem[]> {
  const res = await fetch(`${API_BASE}/shares?status=${encodeURIComponent(status)}`, {
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error(`Servern svarade ${res.status}.`);
  const d = (await res.json()) as { shares?: ShareItem[] };
  return Array.isArray(d.shares) ? d.shares : [];
}

export async function decideShare(shareId: number, approve: boolean): Promise<boolean> {
  const res = await fetch(`${API_BASE}/shares/${shareId}/${approve ? 'approve' : 'deny'}`, {
    method: 'POST',
    headers: authHeaders(),
  });
  return res.ok;
}

// ---- Skapa: DS-Admin redigerar egress-allowlisten (öppen lane) --------------
export interface EgressConfig {
  baseline_hosts: string[];
  baseline_suffixes: string[];
  added: string[];
  removed: string[];
  effective: string[];
  style_cdn: string[];
  font_cdn: string[];
}

export async function fetchEgress(): Promise<EgressConfig> {
  const res = await fetch(`${API_BASE}/apps/_egress`, { headers: authHeaders() });
  if (!res.ok) {
    throw new Error(res.status === 403
      ? 'Kräver dataskydds-admin (DS-Admin) för att redigera domänlistan.'
      : `Servern svarade ${res.status}.`);
  }
  return (await res.json()) as EgressConfig;
}

export async function updateEgress(
  action: 'add' | 'remove', domain: string,
): Promise<{ ok: boolean; config?: EgressConfig; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/apps/_egress`, {
      method: 'PUT',
      headers: authHeaders(),
      body: JSON.stringify({ action, domain }),
    });
    const d = (await res.json().catch(() => ({}))) as { config?: EgressConfig; detail?: string };
    if (!res.ok) return { ok: false, error: d.detail || `Servern svarade ${res.status}.` };
    return { ok: true, config: d.config };
  } catch {
    return { ok: false, error: natfel() };
  }
}

// ---- F-45: publicera en app öppet -----------------------------------------
// Appar är interna som default. Att göra en publik är ett publiceringsbeslut:
// ägaren begär, en admin godkänner. Samma väg återkallar en publicering.
export type Atkomstniva = 'intern' | 'organisationen' | 'publik';

export async function requestPublish(
  projectId: string,
  niva: 'organisationen' | 'publik' = 'publik',
  manader: 3 | 6 | 12 = 12,
): Promise<{ ok: boolean; error?: string; info?: string }> {
  try {
    const res = await fetch(`${API_BASE}/appar/${encodeURIComponent(projectId)}/publish`, {
      method: 'POST', headers: authHeaders(), body: JSON.stringify({ niva, manader }),
    });
    const d = (await res.json().catch(() => ({}))) as { ok?: boolean; error?: string; info?: string; detail?: string };
    if (!res.ok) return { ok: false, error: d.detail || d.error || `Servern svarade ${res.status}.` };
    return { ok: d.ok !== false, error: d.error, info: d.info };
  } catch {
    return { ok: false, error: natfel() };
  }
}

// Sänk åtkomsten direkt (ägare/admin, inget godkännande): publik → organisationen → intern.
export async function sankAtkomst(projectId: string, niva: 'organisationen' | 'intern'): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/appar/${encodeURIComponent(projectId)}/atkomst/sank`, {
      method: 'POST', headers: authHeaders(), body: JSON.stringify({ niva }),
    });
    const d = (await res.json().catch(() => ({}))) as { ok?: boolean; error?: string; detail?: string };
    if (!res.ok) return { ok: false, error: d.detail || d.error || `Servern svarade ${res.status}.` };
    return { ok: d.ok !== false, error: d.error };
  } catch {
    return { ok: false, error: natfel() };
  }
}

export async function decidePublish(
  projectId: string, approve: boolean, bekraftaOppen = false,
): Promise<{ ok: boolean; publik?: boolean; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/appar/${encodeURIComponent(projectId)}/publish/decide`, {
      method: 'POST', headers: authHeaders(), body: JSON.stringify({ approve, bekrafta_oppen: bekraftaOppen }),
    });
    const d = (await res.json().catch(() => ({}))) as { ok?: boolean; publik?: boolean; error?: string; detail?: string };
    if (!res.ok) return { ok: false, error: d.detail || d.error || `Servern svarade ${res.status}.` };
    return { ok: d.ok !== false, publik: d.publik, error: d.error };
  } catch {
    return { ok: false, error: natfel() };
  }
}

export interface PublishRequest {
  project_id: string;
  title?: string;
  owner_email?: string;
  publish_requested_by?: string;
  publish_requested_at?: string;
  publish_level?: string | null;
  publish_months?: number | null;
  visibility?: string;
  dataklass?: string | null;
}

export async function fetchPublishRequests(status = 'pending'): Promise<PublishRequest[]> {
  try {
    const res = await fetch(`${API_BASE}/publiceringar?status=${encodeURIComponent(status)}`, { headers: authHeaders() });
    if (!res.ok) return [];
    const d = (await res.json()) as { requests?: PublishRequest[] };
    return d.requests ?? [];
  } catch {
    return [];
  }
}

// Appar som kodgranskningen stoppat: bara en admin kan släppa dem, med motivering.
export interface KodAttGranska {
  project_id: string;
  title?: string | null;
  owner_email?: string | null;
  begard?: { av?: string; tid?: number } | null;
  findings: { kind: string; file: string; line: number; detail: string; excerpt: string }[];
}

export async function fetchKodAttGranska(): Promise<KodAttGranska[]> {
  try {
    const res = await fetch(`${API_BASE}/apps/_kodgranskning`, { headers: authHeaders() });
    if (!res.ok) return [];
    const d = (await res.json()) as { appar?: KodAttGranska[] };
    return d.appar ?? [];
  } catch {
    return [];
  }
}

export async function godkannKod(projectId: string, motivering: string): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/codereview/godkann`, {
      method: 'POST', headers: authHeaders(), body: JSON.stringify({ motivering }),
    });
    const d = (await res.json().catch(() => ({}))) as { detail?: string };
    return res.ok ? { ok: true } : { ok: false, error: d.detail || `Servern svarade ${res.status}.` };
  } catch {
    return { ok: false, error: natfel() };
  }
}

// ---- Klassning: förhandsvisning medan man skriver -------------------------
// Klassningen har alltid styrt vad som händer med texten; det som saknades var
// att den syntes i tid för att gå att påverka. Servern räknar — klienten får
// aldrig gissa klassen själv, för då kan visningen gå isär med verkligheten.
export interface KlassForhandsvisning {
  klass: string | null;
  modell?: string;
  lokal?: boolean;      // körs på organisationens egen server
  tvingad?: boolean;    // användaren valde öppet, klassningen drog ned det
  orsak?: string;
  blockerad?: boolean;  // röd linje — får inte byggas alls
  // Testdata (2026-11-06): faktiska uppgifter som hittades, om beskrivningen redan säger
  // testdata, och om "Bygg med testdata" skulle flytta bygget till öppna läget.
  faktiska?: string[];
  testdata?: boolean;
  testdata_hjalper?: boolean;
  testdata_mening?: string;
}

// Testdata-meningen (klassningens alternativ C, 2026-11-06). Servern känner igen den på
// "bygg med påhittade testdata" (policy classification.TESTDATA_MENING) — samma ordalydelse.
export const TESTDATA_MENING = 'Bygg med påhittade testdata – inga riktiga personuppgifter.';
export const TESTDATA_RE = /bygg\s+med\s+påhittade\s+testdata/i;

export async function forhandsvisaKlass(
  opts: { text: string; oppetLage: boolean; lage: 'bygg' | 'chatt' | 'bild'; signal?: AbortSignal },
): Promise<KlassForhandsvisning | null> {
  try {
    const res = await fetch(`${API_BASE}/classification/forhandsvisning`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ text: opts.text, oppet_lage: opts.oppetLage, lage: opts.lage }),
      signal: opts.signal,
    });
    if (!res.ok) return null;
    const ct = res.headers.get('content-type') || '';
    // Samma fälla som chatten: på en värd utan policy-routern svarar forma-ui:s
    // catch-all index.html med 200. Hellre ingen visning än en påhittad.
    if (!ct.includes('application/json')) return null;
    return (await res.json()) as KlassForhandsvisning;
  } catch {
    return null; // avbruten eller nere — visa hellre inget än fel klass
  }
}

// ---- Funktionsflaggor (policy /funktioner) ---------------------------------
// Vilka poster i bannern som är påslagna. Admin styr dem från /admin/funktioner.
//
// FAIL-OPEN med flit: går anropet inte fram visar vi HELA menyn. Alternativet vore
// att en tillfälligt onåbar policy-tjänst tömde bannern och såg ut som att halva
// plattformen lagts ner. Den riktiga grinden sitter ändå i endpointen — menyn är
// bara kosmetik (se policy/app/funktioner.py).
export interface Funktion {
  id: string;
  namn: string;
  sidvag: string;
  pa: boolean;
  alltid_pa?: boolean;
  beskrivning?: string;
}

export async function fetchFunktioner(): Promise<Record<string, boolean>> {
  try {
    const res = await fetch(`${API_BASE}/funktioner`, { headers: authHeaders() });
    if (!res.ok) return {};
    // Samma fälla som klassningsvisningen: på en värd utan policy-routern svarar
    // forma-ui:s catch-all med index.html och 200. Hellre hela menyn än en gissning.
    if (!(res.headers.get('content-type') || '').includes('application/json')) return {};
    const d = (await res.json()) as { funktioner?: Funktion[] };
    const ut: Record<string, boolean> = {};
    for (const f of d.funktioner ?? []) ut[f.id] = f.pa;
    return ut;
  } catch {
    return {};
  }
}

// ---- Bildgenerering (policy /images) ---------------------------------------
// Läget "Skapa bild" i promptrutan går till SAMMA endpoint som den fristående
// /bild-sidan. Innehållssäkerhet, persondatagrind, AI-märkning och kostnadsföring
// sker där — klienten går aldrig runt den (se policy/app/routers/core.py).
export interface BildSvar {
  ok: boolean;
  bilder: string[];      // färdiga src-värden (data: eller url)
  disclosure?: string;   // AI-märkningstext att visa intill bilden
  reason?: string;
}

export async function skapaBild(prompt: string, size = '1024x1024'): Promise<BildSvar> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/images`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ prompt, size, n: 1 }),
    });
  } catch (e) {
    reportError('bild.fetch', e);
    return { ok: false, bilder: [], reason: natfel() };
  }
  if (!(res.headers.get('content-type') || '').includes('application/json')) {
    return { ok: false, bilder: [], reason: 'Bildtjänsten svarade inte som väntat.' };
  }
  const d = await res.json().catch(() => null);
  if (!res.ok || !d || d.ok === false) {
    // 404 = funktionen avstängd av admin; annars blockerad prompt eller tekniskt fel.
    const reason =
      d?.reason || d?.detail || (res.status === 404
        ? 'Bildskaparen är avstängd just nu.'
        : `Kunde inte skapa bild (fel ${res.status}).`);
    return { ok: false, bilder: [], reason };
  }
  const bilder = (d.data ?? [])
    .map((it: { b64_json?: string; url?: string }) =>
      it.b64_json ? `data:image/png;base64,${it.b64_json}` : it.url || '')
    .filter(Boolean);
  if (!bilder.length) return { ok: false, bilder: [], reason: 'Inget bildsvar mottogs.' };
  return { ok: true, bilder, disclosure: d.disclosure };
}

// ---- Chatt (policy /chatt/stream) -----------------------------------------
// Samma ruttningsregel som resten av huset: användaren väljer AVSIKT (lanen på
// startsidan), klassningen sätter GOLVET. Första händelsen är alltid `modell`, så
// gränssnittet kan visa vilken AI som svarar INNAN texten börjar komma — ett tyst
// modellbyte vore sämre än inget byte alls.
//
// Ingenting sparas på servern; historiken bor i webbläsaren och skickas med varje
// fråga. Servern beskär den och filtrerar bort allt utom user/assistant, så klienten
// kan inte smyga in en egen systemprompt.
export interface ChattEvent {
  type: 'modell' | 'token' | 'done' | 'error' | 'verktyg' | 'bekrafta';
  // type=modell
  modell?: string;
  klass?: string;
  tvingad_lokal?: boolean;
  orsak?: string;
  // type=token / done / error
  text?: string;
  model?: string;
  reason?: string;
  // type=verktyg: vilket bevakningsverktyg chatten använde (öppet läge)
  namn?: string;
  // type=bekrafta: ett FÖRSLAG som väntar på användarens knapp — text + id
  id?: string;
}

// Människans knapptryck på ett förslag från chattens bevakningsverktyg. Det enda sättet
// en ändring från chatten genomförs; modellen själv kan inte anropa den här.
export async function chattBekrafta(id: string, bekrafta: boolean): Promise<{ ok: boolean; text: string }> {
  try {
    const res = await fetch(`${API_BASE}/chatt/bekrafta`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ id, bekrafta }),
    });
    const j = await res.json().catch(() => null);
    if (!res.ok) return { ok: false, text: (j && typeof j.detail === 'string') ? j.detail : `Servern svarade ${res.status}.` };
    return { ok: true, text: j?.text ?? 'Klart.' };
  } catch {
    return { ok: false, text: natfel() };
  }
}

export async function chattStream(
  opts: { fraga: string; historik?: ChatMsg[]; oppetLage?: boolean; signal?: AbortSignal },
  onEvent: (e: ChattEvent) => void,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/chatt/stream`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({
        fraga: opts.fraga,
        historik: opts.historik ?? [],
        oppet_lage: opts.oppetLage ?? false,
      }),
      signal: opts.signal,
    });
  } catch (e) {
    if (!opts.signal?.aborted) reportError('chatt.fetch', e);
    onEvent({ type: 'error', reason: natfel() });
    return;
  }
  if (!res.ok || !res.body) {
    reportError('chatt.response', `status ${res.status}`);
    onEvent({ type: 'error', reason: `Servern svarade ${res.status}.` });
    return;
  }
  // /chatt är en policy-väg och routas bara på forma-värden. På en värd utan den
  // routern fångar forma-ui:s catch-all anropet och svarar index.html med 200 —
  // strömmen skulle då tyst sluta utan ett enda tecken. Kräv därför rätt content-type
  // och säg ifrån i klartext i stället.
  const ct = res.headers.get('content-type') || '';
  if (!ct.includes('text/event-stream')) {
    reportError('chatt.response', `oväntad content-type: ${ct || 'saknas'}`);
    onEvent({ type: 'error', reason: `Chatten är inte tillgänglig på den här adressen. Öppna FormA(I) via forma.${ADR.DOMAN}.` });
    return;
  }
  await readSse(res.body, opts.signal, (e) => onEvent(e as ChattEvent), 'chatt');
}

// Delad SSE-läsare: bryter strömmen i \n\n-block och plockar `data:`-raden.
// Watchdog: servern skickar heartbeat, så inga bytes alls inom READ_TIMEOUT_MS
// betyder att anslutningen är död (t.ex. proxyn har släppt strömmen).
async function readSse(
  body: ReadableStream<Uint8Array>,
  signal: AbortSignal | undefined,
  onEvent: (e: unknown) => void,
  kalla: string,
): Promise<void> {
  const reader = body.getReader();
  const dec = new TextDecoder();
  let buf = '';
  const READ_TIMEOUT_MS = 45000;
  for (;;) {
    let chunk: ReadableStreamReadResult<Uint8Array>;
    try {
      chunk = await Promise.race([
        reader.read(),
        new Promise<never>((_, rej) => setTimeout(() => rej(new Error('stream-timeout')), READ_TIMEOUT_MS)),
      ]);
    } catch {
      try { await reader.cancel(); } catch { /* redan stängd */ }
      if (!signal?.aborted) reportError(`${kalla}.stalled`, 'inga bytes inom timeout');
      onEvent({ type: 'error', reason: 'Tappade kontakten till servern. Försök igen.' });
      return;
    }
    const { value, done } = chunk;
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx: number;
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      const line = block.split('\n').find((l) => l.startsWith('data:'));
      if (!line) continue;
      const data = line.slice(5).trim();
      if (!data) continue;
      try {
        onEvent(JSON.parse(data));
      } catch {
        // ofullständig/oparsbar rad — hoppa
      }
    }
  }
}

export async function generateStream(
  opts: {
    projectId: string; prompt?: string; model?: string; messages?: ChatMsg[]; openLane?: boolean;
    // Purview-etiketterna på den här turens bilagor. Servern avgör om de påverkar klassen.
    etiketter?: EtikettUt[];
    /** Skärmdumpar (data-URL:er) som AI:n får se — bara med den här frågan, bara öppna läget. */
    skarmdumpar?: string[];
    /** Flytta in i steg: bara de här filerna ur appen skickas till modellen. */
    filer?: string[];
    signal?: AbortSignal;
  },
  onEvent: (e: GenEvent) => void,
): Promise<void> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (ADMIN_KEY) headers['X-Admin-Key'] = ADMIN_KEY; // endast dev

  let res: Response;
  try {
    res = await fetch(`${API_BASE}/apps/${encodeURIComponent(opts.projectId)}/generate`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        prompt: opts.prompt, model: opts.model, messages: opts.messages, open_lane: opts.openLane ?? false,
        etiketter: opts.etiketter?.length ? opts.etiketter : undefined,
        skarmdumpar: opts.skarmdumpar?.length ? opts.skarmdumpar : undefined,
        filer: opts.filer?.length ? opts.filer : undefined,
      }),
      signal: opts.signal,
    });
  } catch (e) {
    if (!opts.signal?.aborted) reportError('generate.fetch', e, { app_id: opts.projectId });
    onEvent({ type: 'error', message: natfel() });
    return;
  }
  if (!res.ok || !res.body) {
    reportError('generate.response', `status ${res.status}`, { app_id: opts.projectId });
    onEvent({ type: 'error', message: `Servern svarade ${res.status}.` });
    return;
  }

  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = '';
  // Watchdog: servern skickar en heartbeat var ~15s även under långsam generering, så om
  // INGA bytes alls kommer på 45s är anslutningen död (t.ex. proxy/Cloudflare har släppt
  // strömmen). Då ger vi ett rent fel + retry-läge i stället för att fastna i "Genererar".
  const READ_TIMEOUT_MS = 45000;
  for (;;) {
    let chunk: ReadableStreamReadResult<Uint8Array>;
    try {
      chunk = await Promise.race([
        reader.read(),
        new Promise<never>((_, rej) => setTimeout(() => rej(new Error('stream-timeout')), READ_TIMEOUT_MS)),
      ]);
    } catch {
      try { await reader.cancel(); } catch { /* redan stängd */ }
      if (!opts.signal?.aborted) reportError('generate.stalled', 'inga bytes inom timeout', { app_id: opts.projectId });
      onEvent({ type: 'error', message: 'Tappade kontakten till servern under genereringen. Försök igen.' });
      return;
    }
    const { value, done } = chunk;
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx: number;
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      const line = block.split('\n').find((l) => l.startsWith('data:'));
      if (!line) continue;
      const data = line.slice(5).trim();
      if (!data) continue;
      try {
        onEvent(JSON.parse(data) as GenEvent);
      } catch {
        // ofullständig/oparsbar rad — hoppa
      }
    }
  }
}

// ---- Flödes-detektor: erbjud n8n INNAN någon skriver en kravspec vi inte kan bygga ---
// Anropas medan användaren skriver, samma rytm som klass-förhandsvisningen. Ren
// strängmatchning serverside — inget modellanrop, ingen kostnad, ingen väntan.
export interface FlodeSvar {
  flode: boolean;
  kategorier?: Record<string, string[]>;
  varfor?: string[];
}

export async function kollaFlode(text: string, signal?: AbortSignal): Promise<FlodeSvar> {
  try {
    const res = await fetch(`${API_BASE}/automation/kolla`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
      signal,
    });
    if (!res.ok) return { flode: false };
    return (await res.json()) as FlodeSvar;
  } catch {
    // Detektorn är ett erbjudande, inte en grind: går den inte att nå ska bygget
    // fungera precis som förut. Tyst false, ingen felruta.
    return { flode: false };
  }
}

/** Status för MIN egen n8n-nyckel. Innehåller aldrig nyckeln — bara svansen. */
export interface N8nNyckelStatus {
  finns: boolean;
  svans?: string;
  sparad?: string;
}

export async function hamtaN8nNyckel(): Promise<N8nNyckelStatus> {
  try {
    const res = await fetch(`${API_BASE}/automation/n8n-nyckel`, { headers: authHeaders() });
    if (!res.ok) return { finns: false };
    return await res.json();
  } catch {
    return { finns: false };
  }
}

export async function sparaN8nNyckel(nyckel: string): Promise<{ ok: boolean; fel?: string }> {
  try {
    const res = await fetch(`${API_BASE}/automation/n8n-nyckel`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ nyckel }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return { ok: false, fel: data?.detail || `Servern svarade ${res.status}.` };
    return { ok: true };
  } catch (e) {
    reportError('sparaN8nNyckel', e);
    return { ok: false, fel: natfel() };
  }
}

export async function taBortN8nNyckel(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/automation/n8n-nyckel`, {
      method: 'DELETE', headers: authHeaders(),
    });
    return res.ok;
  } catch {
    return false;
  }
}

/** En beställning av ett n8n-flöde, ur kön. */
export interface Flodesbegaran {
  id: string;
  prompt: string;
  av: string | null;
  app_id: string | null;
  status: string;            // ny | pabörjad | klar | avvisad (fritt fält)
  skapad: string;
  uppdaterad?: string;
  kategorier: string[];
}

export async function hamtaFlodesbegaranden(status?: string): Promise<Flodesbegaran[]> {
  const q = status && status !== 'alla' ? `?status=${encodeURIComponent(status)}` : '';
  const res = await fetch(`${API_BASE}/automation/begaranden${q}`, { headers: authHeaders() });
  if (!res.ok) throw new Error(res.status === 403 ? 'Kräver admin-behörighet.' : `Servern svarade ${res.status}.`);
  const data = await res.json();
  return Array.isArray(data?.begaranden) ? data.begaranden : [];
}

export async function sattFlodesstatus(id: string, nyStatus: string): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/automation/begaranden/${encodeURIComponent(id)}/status`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ ny_status: nyStatus }),
    });
    return res.ok;
  } catch (e) {
    reportError('sattFlodesstatus', e);
    return false;
  }
}

/** Ett byggt n8n-flöde. `importerat` = det ligger i n8n (alltid avaktiverat). */
export interface ByggtFlode {
  ok: boolean;
  fel?: string;
  flode?: unknown;
  importerat?: boolean;
  n8n_id?: string;
  n8n_namn?: string;
  // false = flödet byggdes med plattformens nyckel och hamnade därmed i DESS ägares
  // n8n-vy, inte i byggarens. Utan det här fältet blir "det ligger i n8n" osant för
  // den som inte lagt in en egen nyckel.
  egen_nyckel?: boolean;
}

/** Bygg ett n8n-flöde ur beskrivningen. Admin-väg; flödet landar avaktiverat. */
export async function byggFlode(prompt: string, begaranId?: string): Promise<ByggtFlode> {
  try {
    const res = await fetch(`${API_BASE}/automation/bygg`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ prompt, begaran_id: begaranId ?? null }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      // Servern svarar med VAD som gick fel (tomt modellsvar, saknad nyckel, n8n sa
      // nej). Den texten är skriven för att visas — släpp inte den för ett "något gick fel".
      return { ok: false, fel: data?.detail || `Servern svarade ${res.status}.` };
    }
    if (data?.ok === false) {
      // Flödet byggdes men föll på valideringen. Felen är listade och konkreta.
      const fel = Array.isArray(data.fel) ? data.fel.join(' ') : 'Flödet godkändes inte.';
      return { ok: false, fel };
    }
    return { ok: true, ...data };
  } catch (e) {
    reportError('byggFlode', e);
    return { ok: false, fel: natfel() };
  }
}

export async function begarFlode(prompt: string, appId?: string): Promise<{ ok: boolean }> {
  try {
    const res = await fetch(`${API_BASE}/automation/begar`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt, app_id: appId ?? null }),
    });
    return { ok: res.ok };
  } catch {
    return { ok: false };
  }
}

// ---- Onboarding (utvecklarpaketet 2026-11-09) ------------------------------------
// Utbildningen visas här, men rätta svar, rättningen och förbindelsen finns bara i
// utbildningstjänsten (nginx: /utbildning-api/ → training /api/onboarding/).

export interface OnboardingStatus {
  nya_onboardingen: boolean;   // false = gamla flödet (utbildning.formai.example)
  utbildad: boolean;
  utbildad_tid: string | null;
  test_godkant: boolean;       // testet klarat, förbindelsen inte godkänd än
}

export async function hamtaOnboardingStatus(): Promise<OnboardingStatus | null> {
  try {
    const res = await fetch(`${API_BASE}/utbildning-api/status`, { headers: authHeaders() });
    if (!res.ok || !(res.headers.get('content-type') || '').includes('json')) return null;
    return (await res.json()) as OnboardingStatus;
  } catch {
    return null;
  }
}

export interface Testfraga {
  id: number;
  text: string;
  viktig: boolean;
  alternativ: { id: string; text: string }[];
}

export interface Kunskapstest {
  titel: string;
  intro: string;
  minsta_antal_ratt: number;
  antal: number;
  fragor: Testfraga[];
}

export async function hamtaKunskapstest(): Promise<Kunskapstest | null> {
  try {
    const res = await fetch(`${API_BASE}/utbildning-api/test`, { headers: authHeaders() });
    return res.ok ? ((await res.json()) as Kunskapstest) : null;
  } catch {
    return null;
  }
}

export interface Testresultat {
  ratt: number;
  antal: number;
  minsta_antal_ratt: number;
  missade_viktiga: number;
  godkand: boolean;
  fel: { id: number; text: string; viktig: boolean; ditt_svar: string | null; ratt_svar: string; forklaring: string | null }[];
}

export async function lamnaInTest(svar: Record<string, string>): Promise<{ ok: true; res: Testresultat } | { ok: false; error: string }> {
  try {
    const res = await fetch(`${API_BASE}/utbildning-api/test`, {
      method: 'POST', headers: authHeaders(), body: JSON.stringify({ svar }),
    });
    const d = await res.json().catch(() => ({}));
    if (res.ok) return { ok: true, res: d as Testresultat };
    const detail = (d as { detail?: unknown }).detail;
    const text = typeof detail === 'string' ? detail : (detail as { meddelande?: string })?.meddelande;
    return { ok: false, error: text || `Servern svarade ${res.status}.` };
  } catch {
    return { ok: false, error: natfel() };
  }
}

export async function hamtaForbindelse(): Promise<{ text: string; version: string } | null> {
  try {
    const res = await fetch(`${API_BASE}/utbildning-api/forbindelse`, { headers: authHeaders() });
    return res.ok ? ((await res.json()) as { text: string; version: string }) : null;
  } catch {
    return null;
  }
}

export async function godkannForbindelse(version: string): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await fetch(`${API_BASE}/utbildning-api/forbindelse`, {
      method: 'POST', headers: authHeaders(), body: JSON.stringify({ version }),
    });
    if (res.ok) return { ok: true };
    const d = (await res.json().catch(() => ({}))) as { detail?: string };
    return { ok: false, error: d.detail || `Servern svarade ${res.status}.` };
  } catch {
    return { ok: false, error: natfel() };
  }
}

// Bekräftelsen av samtalet med chefen, ordagrant ur utvecklarpaketet (avsnitt 6). Ändras
// texten ska versionen höjas: loggen visar vilken text användaren kryssade i.
export const CHEFSBEKRAFTELSE_TEXT =
  'Jag och min chef har pratat om vad jag ska bygga och varför, och är överens om att det är rimligt att lägga tid på inom mitt uppdrag.';
export const CHEFSBEKRAFTELSE_VERSION = '1';

export interface Chefsbekraftelse { tid: string; version: string }

/** Logga bekräftelsen för en ny app (användare, app, tid och textens version). */
export async function loggaChefsbekraftelse(projectId: string, b: Chefsbekraftelse): Promise<void> {
  try {
    await fetch(`${API_BASE}/apps/${encodeURIComponent(projectId)}/chefsbekraftelse`, {
      method: 'POST', headers: authHeaders(), body: JSON.stringify({ bekraftad: b.tid, version: b.version }),
    });
  } catch (e) {
    reportError('chefsbekraftelse', e, { app_id: projectId });
  }
}

/** Diktering: ljudet blir text på organisationens egen server. Inget sparas. */
export async function diktera(ljud: Blob): Promise<{ ok: true; text: string } | { ok: false; error: string }> {
  const form = new FormData();
  form.append('file', ljud, 'diktering.webm');
  const headers = authHeaders();
  delete headers['Content-Type'];
  try {
    const res = await fetch(`${API_BASE}/diktera`, { method: 'POST', headers, body: form });
    const d = (await res.json().catch(() => ({}))) as { text?: string; detail?: string };
    return res.ok ? { ok: true, text: d.text || '' } : { ok: false, error: d.detail || `Servern svarade ${res.status}.` };
  } catch {
    return { ok: false, error: natfel() };
  }
}

// ---- Admin: Utbildade och förbindelser (2026-11-11) ---------------------------------
// Tre listor som förut bara fanns som rådata: vilka som klarat utbildningen (och godkänt
// förbindelsen), vilka som godkände den tidigare villkorssidan, och intygandena om chefssamtal.

export interface UtbildadRad {
  user: string; spar: string; version: string; klar: string | null; ratt: number | null;
  antal: number | null; forbindelse_tid: string | null; forbindelse_version: string | null; giltig: boolean;
}
export interface VillkorRad { user: string; version: string; accepted_at: string }
export interface ChefsRad {
  app_id: string; user: string; tid: string; version: string; app_titel: string | null; app_finns: boolean;
}

async function hamtaJson<T>(url: string): Promise<{ ok: true; data: T } | { ok: false; error: string }> {
  try {
    const res = await fetch(`${API_BASE}${url}`, { headers: authHeaders() });
    if (!res.ok || !(res.headers.get('content-type') || '').includes('json')) {
      return { ok: false, error: res.status === 403 ? 'Kräver admin.' : `Servern svarade ${res.status}.` };
    }
    return { ok: true, data: (await res.json()) as T };
  } catch {
    return { ok: false, error: natfel() };
  }
}

export const hamtaUtbildade = () =>
  hamtaJson<{ rader: UtbildadRad[]; giltig_dagar: number; forbindelse_version: string }>('/utbildning-api/utbildade');
export const hamtaVillkorsgodkannanden = () => hamtaJson<{ consents: VillkorRad[] }>('/consents');
export const hamtaChefsbekraftelser = () => hamtaJson<{ rader: ChefsRad[] }>('/apps/_chefsbekraftelser');

// ---- Behörighet per post (steg 2, 2026-11-20) -----------------------------------------
// Fliken Behörighet i Mina appar. Servern (app-sandbox routers/behorighet.py) kräver att
// den inloggade är appens ägare eller admin; låsen verkställs i data-proxyn.
export interface BehorighetRoll { email: string; roll: string; se_alla: boolean; hantera: boolean }
export interface BehorighetSamling { samling: string; antal: number; regel: string }
export interface Behorighet {
  regler: Record<string, string>;
  roller: BehorighetRoll[];
  mojliga_regler: string[];
  samlingar: BehorighetSamling[];
  /** Datamodellen från bygget (del C5): fält per samling. Bara läsning. */
  datamodell?: Record<string, { falt: Record<string, { typ: string; krav?: boolean; min?: number; max?: number; val?: unknown[]; standard?: unknown }>; unik?: string[] }>;
  /** Bygg-AI:ns förslag (steg 3) ur formai-behorighet.json. Aktiverar inget — ägaren bekräftar. */
  forslag?: {
    forslag: { samling: string; regel: string; varfor: string }[];
    roller: { roll: string; se_alla: boolean; hantera: boolean }[];
  };
}

type Svar<T> = { ok: true; data: T } | { ok: false; error: string };

async function behorighetAnrop<T>(url: string, method: string, body?: unknown): Promise<Svar<T>> {
  try {
    const res = await fetch(`${API_BASE}${url}`, {
      method, headers: authHeaders(), body: body === undefined ? undefined : JSON.stringify(body),
    });
    const d = (await res.json().catch(() => ({}))) as T & { detail?: string };
    if (!res.ok) {
      const fel = typeof d?.detail === 'string' ? d.detail
        : res.status === 403 ? 'Bara appens ägare kan ändra behörigheten.' : `Servern svarade ${res.status}.`;
      return { ok: false, error: fel };
    }
    return { ok: true, data: d };
  } catch {
    return { ok: false, error: natfel() };
  }
}

const bUrl = (pid: string) => `/apps/${encodeURIComponent(pid)}/behorighet`;

export const hamtaBehorighet = (pid: string) => behorighetAnrop<Behorighet>(bUrl(pid), 'GET');
export const sattSamlingsregel = (pid: string, samling: string, regel: string) =>
  behorighetAnrop<{ regler: Record<string, string> }>(
    `${bUrl(pid)}/samlingar/${encodeURIComponent(samling)}`, 'PUT', { regel });
export const sattAppRoll = (pid: string, email: string, roll: string, se_alla: boolean, hantera: boolean) =>
  behorighetAnrop<{ roller: BehorighetRoll[] }>(
    `${bUrl(pid)}/roller/${encodeURIComponent(email.trim())}`, 'PUT', { roll, se_alla, hantera });
export const taBortAppRoll = (pid: string, email: string) =>
  behorighetAnrop<{ roller: BehorighetRoll[] }>(`${bUrl(pid)}/roller/${encodeURIComponent(email)}`, 'DELETE');

// ---- CSV-import till ./data (2026-11-23, app-sandbox routers/dataimport.py) --------------
export interface DataimportKolumn {
  rubrik: string; falt: string; typ: string; kalla: 'datamodell' | 'gissad';
  med: boolean; plattformsfalt: boolean; exempel: string[];
}
export interface Dataimport {
  samling: string; klass: string | null; antal: number; kolumner: DataimportKolumn[];
  exempel: Record<string, unknown>[]; fel: string[]; stopp: string[]; varningar: string[];
  har_datamodell: boolean; kan_lasas_in: boolean; inlasta: number; avbruten?: string;
}
export const dataimport = (pid: string, body: { samling: string; csv: string; kolumner?: string[]; las_in?: boolean }) =>
  behorighetAnrop<Dataimport>(`/apps/${encodeURIComponent(pid)}/dataimport`, 'POST', body);

// ---- GitHub-repo som källa för importen (2026-11-23, app-sandbox routers/github.py) ------
export interface GithubZip { zip: ArrayBuffer; repo: string; ref: string; undermapp: string }
export async function hamtaGithub(adress: string): Promise<Svar<GithubZip>> {
  try {
    const res = await fetch(`${API_BASE}/apps/_import/github`, {
      method: 'POST', headers: authHeaders(), body: JSON.stringify({ adress }),
    });
    if (!res.ok) {
      const d = (await res.json().catch(() => ({}))) as { detail?: string };
      return { ok: false, error: typeof d?.detail === 'string' ? d.detail : `Servern svarade ${res.status}.` };
    }
    return { ok: true, data: {
      zip: await res.arrayBuffer(),
      repo: res.headers.get('X-Forma-Repo') || '',
      ref: res.headers.get('X-Forma-Ref') || '',
      undermapp: res.headers.get('X-Forma-Undermapp') || '',
    } };
  } catch {
    return { ok: false, error: natfel() };
  }
}

// ---- Externa datakällor (./extern, steg 5, 2026-11-20) — adminlistan -------------------
export interface ExternKalla {
  id: string; namn: string; beskrivning: string; exempel: string; licens: string;
  agare: string; aktiv: boolean; har_nyckel: boolean; per_app_per_min: number; max_kb: number;
  cache_sek: number; sokvagar: string[];
}
export interface ExternAdmin {
  pa: boolean;
  katalogfel: string[];
  kallor: ExternKalla[];
  statistik: { dag: string; kalla: string; anrop: number; fel: number; stoppade: number; cache: number }[];
}
export const hamtaExternaKallor = () => hamtaJson<ExternAdmin>('/apps/_extern');
