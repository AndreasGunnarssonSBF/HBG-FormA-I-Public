import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, m, useReducedMotion } from 'framer-motion';
import { ChevronDown, Menu, Moon, Sun, X } from 'lucide-react';
import type { Identity } from '../lib/api';
import * as ADR from '../lib/adresser';
import { useProfil } from '../lib/profil';

interface Props {
  identity: Identity;
  // Alla vyer App kan sta i — 'import' saknades och gav ett typfel som legat och
  // skramlat i tsc sedan importvagen byggdes (2026-09-16).
  active: 'home' | 'workspace' | 'myapps' | 'admin' | 'komigang' | 'egress' | 'chatt'
    | 'floden' | 'import' | 'onboarding' | 'utbildade';
  onHome: () => void;
  onChat: () => void;
  onMyApps: () => void;
  onGuide: () => void;
  onAdmin: () => void;
  onEgress: () => void;
  onFloden: () => void;
  onUtbildade: () => void;
  // Nya onboardingen (utvecklarpaketet 2026-11-09): Hjälp leder till Välkommen, och Chatt
  // ligger i menyn eftersom lägesväljaren i skrivfältet är borta. Saknas = gamla flödet.
  onOnboarding?: () => void;
  // Inte utbildad än: bara utbildningen finns, så menyn visas inte.
  last?: boolean;
  // Skapa öppen lane: när man bygger i öppna lanen visas varumärket "Skapa" i stället
  // för "FormA(I)" (logga + fliktitel). Säkra lanen behåller FormA(I).
  openLane?: boolean;
  // Funktionsflaggor (/funktioner): id -> på. Saknat id = på, så en tom karta (t.ex.
  // innan svaret kommit) ger exakt dagens meny. Se policy/app/funktioner.py.
  funktioner?: Record<string, boolean>;
}

// Fristående sidor serveras av policy-tjänsten på forma (egna Traefik-routrar; överlevde
// B8-cutovern). Absoluta forma-URL:er + ny flik (samma mönster som Hjälp) → fungerar
// oavsett om man råkar vara på skapa- eller forma-värden.
const FORMA = ADR.FORMA;
// De här ska INTE synas förrän /funktioner uttryckligen säger på — "saknat id = på" gäller
// inte dem. behovsprocess speglar `default_pa: False` i policy/app/funktioner.py; övriga är
// funktionerna i policy/app/funktionsgrupper.py, som annars skulle blinka förbi innan svaret
// kommit, eller stå kvar för alla om policy inte går att nå.
const DEFAULT_AV = new Set(['behovsprocess', 'intranat', 'sharepoint', 'bevakning', 'bild',
  'transkribering', 'transkript', 'moten']);

interface NavItem {
  label: string;
  isActive?: boolean;
  onClick?: () => void;
  href?: string;
  hint?: string;
  // Funktionsflaggans id (policy/app/funktioner.py). Utan id filtreras posten aldrig.
  fid?: string;
}

// Namn + initialer ur e-post: 'anna.berg@exempelby.se' -> 'Anna Berg' / 'AB'.
function displayName(user: string | null): string {
  if (!user) return '';
  const local = user.split('@')[0];
  return local
    .split(/[._-]+/)
    .filter(Boolean)
    .map((p) => p.charAt(0).toUpperCase() + p.slice(1))
    .join(' ');
}

function initials(name: string): string {
  const parts = name.split(/\s+/).filter(Boolean);
  if (!parts.length) return '?';
  return (parts[0][0] + (parts[1]?.[0] ?? '')).toUpperCase();
}

// B6 del 2: tema-växlare. Initialvärdet sätts redan av no-FOUC-scriptet i index.html
// (html.dark-klassen); här speglar vi bara DOM och växlar + persisterar valet.
function ThemeToggle() {
  const [dark, setDark] = useState(() =>
    typeof document !== 'undefined' ? document.documentElement.classList.contains('dark') : false,
  );

  const toggle = () => {
    const next = !dark;
    const root = document.documentElement;
    root.classList.toggle('dark', next);
    root.style.colorScheme = next ? 'dark' : 'light';
    try {
      localStorage.setItem('formai-theme', next ? 'dark' : 'light');
    } catch {
      /* localStorage kan vara blockerad — temat gäller ändå för sessionen */
    }
    setDark(next);
  };

  return (
    <button
      type="button"
      onClick={toggle}
      className="flex h-9 w-9 items-center justify-center rounded-full text-white/85 transition-colors hover:bg-white/10 hover:text-white"
      aria-pressed={dark}
      aria-label={dark ? 'Byt till ljust läge' : 'Byt till mörkt läge'}
      title={dark ? 'Ljust läge' : 'Mörkt läge'}
    >
      {dark ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
    </button>
  );
}

// Toppmeny: färgband med kommunens logotyp och namn ur profilen (/profil).
// Identiteten (B5.1) från /admin/status; admin-meny endast för admins (B5.6).
export default function Header({ identity, active, onHome, onChat, onMyApps, onGuide, onAdmin, onEgress, onFloden, onUtbildade, onOnboarding, last, funktioner }: Props) {
  const name = displayName(identity.user);
  const profil = useProfil();
  // Samma namn överallt (användartest 2026-11-06). I öppna lägets byggvy stod det "Skapa ·
  // Öppen lane" — ett internt arbetsnamn och ett tekniskt ord som ingen användare har fått
  // förklarat, så det såg ut som att man hamnat i ett annat verktyg. Var appen byggs står i
  // statusraden i byggvyn, på svenska.
  const brand = 'FormA(I)';
  const brandSub = profil.namn;
  // B6 del 3: mobilmeny (navet är dolt < md). Esc + val stänger den.
  const [menuOpen, setMenuOpen] = useState(false);
  const [adminOpen, setAdminOpen] = useState(false);
  const [verktygOpen, setVerktygOpen] = useState(false);
  const [hjalpOpen, setHjalpOpen] = useState(false);
  const adminRef = useRef<HTMLDivElement>(null);
  const verktygRef = useRef<HTMLDivElement>(null);
  const hjalpRef = useRef<HTMLDivElement>(null);
  const reduce = useReducedMotion();

  useEffect(() => {
    if (!menuOpen && !adminOpen && !verktygOpen && !hjalpOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMenuOpen(false);
        setAdminOpen(false);
        setVerktygOpen(false);
        setHjalpOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [menuOpen, adminOpen, verktygOpen, hjalpOpen]);

  // Stäng dropdownarna vid klick utanför.
  useEffect(() => {
    if (!adminOpen && !verktygOpen && !hjalpOpen) return;
    const onDown = (e: MouseEvent) => {
      const mal = e.target as Node;
      if (adminRef.current && !adminRef.current.contains(mal)) setAdminOpen(false);
      if (verktygRef.current && !verktygRef.current.contains(mal)) setVerktygOpen(false);
      if (hjalpRef.current && !hjalpRef.current.contains(mal)) setHjalpOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [adminOpen, verktygOpen, hjalpOpen]);

  // Navet ligger på det mörka accent-bandet → ljusa tillstånd (gäller även mobilmeny
  // och admin-dropdown, som båda fått mörk botten).
  const navClass = (isActive?: boolean) =>
    `rounded-lg px-3 py-1.5 text-sm no-underline transition-colors ${
      isActive ? 'bg-white/15 font-medium text-white' : 'text-white/85 hover:bg-white/10 hover:text-white'
    }`;

  // Huvudnav (alla användare). Fristående policy-sidor öppnas i ny flik.
  // `fid` kopplar posten till sin funktionsflagga; avstängda poster filtreras bort
  // nedan. Detsamma sker i den ANDRA menyn — policy/app/welcome.py `_nav_html()` —
  // och båda läser samma /funktioner, så de kan inte gå isär.
  // Fyra poster i raden, resten under "Fler verktyg". Menyn hade tolv toppnivålänkar och
  // bandet var en vägg av text där bygget — det man faktiskt kom hit för — vägde lika
  // mycket som "Bakom kulisserna" (UX-anmärkning 2026-09-09). Ordningen speglar hur ofta
  // de används: bygga, se sina appar, få hjälp. Allt är kvar, bara ett klick bort.
  const allaItems: NavItem[] = [
    { label: 'Bygg', fid: 'bygg', isActive: active === 'home' || active === 'workspace', onClick: onHome },
    { label: 'Mina appar', fid: 'mina-appar', isActive: active === 'myapps', onClick: onMyApps },
    // Paketet §2: "Menyn har tre val: Bygg, Mina appar och Hjälp. Inget mer." Gäller alla
    // UTOM admins (beslut 2026-11-09, efter att ha sett listan) — en nyutbildad
    // person ska inte mötas av trettio ingångar, medan en admin behöver sina verktyg.
    //
    // Gruppverktygen under "Fler verktyg" sköter sig redan själva: `pa()` filtrerar bort
    // det man inte fått tilldelat, och menyn döljs när den blir tom. Det enda som stod
    // mellan dagens meny och paketets tre var alltså chatten — och den ligger kvar för
    // admins här, medan övriga når den från raden under skrivfältet (Landing.tsx). Att
    // bara ta bort posten hade gjort chatten OÅTKOMLIG, eftersom lägesväljaren som var
    // vägen dit är borta i nya flödet.
    ...(onOnboarding && identity.is_admin
      ? [{ label: 'Chatt', fid: 'chatt', isActive: active === 'chatt', onClick: onChat }]
      : []),
  ];
  // ALLT som är instruktion ligger under Hjälp (beställaren 2026-09-11). "Kom igång" låg
  // under "Fler verktyg", bredvid chatt och transkribering — alltså bland VERKTYG, inte
  // bland hjälp. Den som letade efter hur man gör hittade den inte där.
  const allaHjalp: NavItem[] = [
    // Paketet: "Hjälp i menyn leder till Välkommen, där hen kan läsa utbildningen igen."
    ...(onOnboarding ? [{ label: 'Välkommen och utbildning', isActive: active === 'onboarding', onClick: onOnboarding }] : []),
    { label: 'Kom igång', fid: 'kom-igang', isActive: active === 'komigang', onClick: onGuide,
      hint: 'Rundtur i gränssnittet' },
    // Behovsprocessen (2026-10-08) är det man gör INNAN man bygger — alltså instruktion och
    // process, inte ett verktyg. AV som standard (funktioner.py default_pa: False): saknas
    // flaggan i /funktioner visas den INTE, till skillnad från de andra posterna.
    { label: 'Behov och förankring', fid: 'behovsprocess', href: `${FORMA}/behov`,
      hint: 'Beskriv behovet och förankra hos chefen' },
    { label: 'Hjälp & vanliga frågor', fid: 'hjalp', href: `${FORMA}/welcome` },
    // Flyttad från "Fler verktyg" 2026-11-06: sidan förklarar hur plattformen
    // fungerar — det är hjälp, inte ett verktyg man använder.
    { label: 'Bakom kulisserna', fid: 'bakom-kulisserna', href: `${FORMA}/bakom-kulisserna` },
  ];
  // Under "Fler verktyg". Chatten finns inte här sedan 2026-11-06: den nås från
  // lägesväljaren i promptrutan på startsidan, som är den väg folk faktiskt tar. Vyn och
  // /chatt finns kvar, så gamla länkar fungerar.
  const allaVerktyg: NavItem[] = [
    { label: 'Fråga intranätet', fid: 'intranat', href: `${FORMA}/intranet` },
    { label: 'Fråga SharePoint', fid: 'sharepoint', href: `${FORMA}/sharepoint` },
    // Bor i den öppna delen — därför skapa-hosten, inte FORMA (beslut 2026-09-30).
    { label: 'Omvärldsbevakning', fid: 'bevakning', href: `${ADR.SKAPA}/bevakning`,
      hint: 'Egna bevakningar och snabbrapporter' },
    { label: 'Bildskapare', fid: 'bild', href: `${FORMA}/bild` },
    { label: 'Transkribering', fid: 'transkribering', href: `${FORMA}/transkribering` },
    { label: 'Transkript (spela in möte)', fid: 'transkript', href: `${FORMA}/transkript` },
    { label: 'Lyssna (mötesbot)', fid: 'moten', href: `${FORMA}/moten` },
  ];
  // Saknat id = på: en tom karta (svaret har inte kommit, eller policy är onåbar)
  // ger dagens meny i stället för en tom banner. Grinden sitter i endpointen.
  // Undantag: funktioner som är AV som standard visas bara vid ett uttryckligt true.
  const pa = (it: NavItem) =>
    !it.fid || (DEFAULT_AV.has(it.fid) ? funktioner?.[it.fid] === true : funktioner?.[it.fid] !== false);
  const items = allaItems.filter(pa);
  const verktyg = allaVerktyg.filter(pa);
  const hjalp = allaHjalp.filter(pa);
  // Aktiv vy som ligger under menyn → markera knappen, annars ser navet omarkerat ut.
  const verktygAktiv = verktyg.some((it) => it.isActive);
  const hjalpAktiv = hjalp.some((it) => it.isActive);

  // Admin-meny (endast LLM-/admins). Policy-sidorna gatas dessutom server-side
  // (klassningsord kräver DS-admin → sidan svarar 403 för icke-DS-admins).
  const adminItems: NavItem[] = [
    // Vyn hanterar BÅDE delningar och publiceringsbegäranden. Hette bara "Delningar",
    // så en admin med en väntande publicering letade förgäves på policy-sidans /admin
    // (som är klassningsgranskning) — rapporterat i drift 2026-09-09.
    { label: 'Delningar & publicering', isActive: active === 'admin', onClick: onAdmin },
    // Kon av onskade n8n-floden. Lag tidigare ingenstans: knappen lovade att nagon
    // skulle hora av sig, men det fanns ingen plats dar nagon kunde se bestallningen.
    { label: 'Flödesbeställningar', isActive: active === 'floden', onClick: onFloden,
      hint: 'Önskade n8n-flöden' },
    // Vilka som klarat utbildningen, godkänt förbindelsen och intygat chefssamtal (2026-11-11).
    { label: 'Utbildade och förbindelser', isActive: active === 'utbildade', onClick: onUtbildade },
    { label: 'Domäner (Skapa)', isActive: active === 'egress', onClick: onEgress, hint: 'Kräver dataskydds-admin' },
    { label: 'Granskning (appar)', href: `${FORMA}/admin` },
    { label: 'Alla appar', href: `${FORMA}/appar` },
    { label: 'Hantera admins', href: `${FORMA}/admin/users` },
    { label: 'Funktionsgrupper', href: `${FORMA}/admin/grupper`, hint: 'Vem ser vilka verktyg, utöver grunden' },
    { label: 'Slå av/på funktioner', href: `${FORMA}/admin/funktioner` },
    { label: 'Klassningsord', href: `${FORMA}/classification`, hint: 'Kräver dataskydds-admin' },
    { label: 'Gallring', href: `${FORMA}/gallring`, hint: 'Kräver dataskydds-admin' },
    { label: 'SharePoint-dokument', href: `${FORMA}/kunskap/sharepoint`, hint: 'Kräver dataskydds-admin' },
    { label: 'AI-register', href: `${FORMA}/register` },
    { label: 'AI-kostnad', href: `${FORMA}/kostnad` },
    { label: 'Integritetsvakt', href: `${FORMA}/integritet` },
    { label: 'API-nycklar', href: `${FORMA}/admin/api-nycklar` },
    { label: 'AI-felfixare', href: `${ADR.FIX}/` },
    // Automation ligger under Admin och inte under "Fler verktyg" med flit: n8n är den
    // enda delen av plattformen som når internet OCH kan skicka e-post. Det gör den
    // till rätt verktyg för schemalagd bevakning — och till fel verktyg att bjuda in
    // varje pilotanvändare till. Rapporterat 2026-09-10: den gick inte att hitta alls.
    { label: 'Automation (n8n)', href: `${ADR.N8N}/`,
      hint: 'Schemalagda flöden — egen inloggning' },
  ];

  const renderItem = (it: NavItem, onSelect?: () => void) =>
    it.href ? (
      <a
        key={it.label}
        href={it.href}
        target="_blank"
        rel="noreferrer"
        title={it.hint}
        onClick={onSelect}
        className={navClass(it.isActive)}
      >
        {it.label}
      </a>
    ) : (
      <button
        key={it.label}
        type="button"
        title={it.hint}
        onClick={() => {
          it.onClick?.();
          onSelect?.();
        }}
        className={`text-left ${navClass(it.isActive)}`}
      >
        {it.label}
      </button>
    );

  return (
    <header className="sticky top-0 z-20">
      <div className="flex items-center justify-between gap-4 bg-gradient-to-br from-band-dk via-band to-band-dk px-6 py-3">
        <button
          type="button"
          onClick={onHome}
          className="flex items-center gap-3 border-0 bg-transparent p-0"
          aria-label={`${brand} start`}
        >
          {/* Kommunens logotyp på en ruta i accentfärgen (utvecklarpaketet 2026-11-09). Ingen
              logotyp i profilen = ingen ruta. */}
          {profil.logotyp && (
            <span className="block h-10 w-10 shrink-0 overflow-hidden rounded-sm bg-accent ring-1 ring-white/25">
              <img src={profil.logotyp} alt={profil.namn} className="block h-10 w-10" />
            </span>
          )}
          <span className="flex flex-col items-start leading-none">
            <span className="text-lg font-semibold text-white">{brand}</span>
            {brandSub && <span className="text-[11px] font-medium text-white/70">{brandSub}</span>}
          </span>
        </button>

        {!last && <nav className="hidden items-center gap-1 md:flex">
          {items.map((it) => renderItem(it))}
          {verktyg.length > 0 && (
            <div className="relative" ref={verktygRef}>
              <button
                type="button"
                onClick={() => setVerktygOpen((o) => !o)}
                aria-expanded={verktygOpen}
                aria-haspopup="true"
                className={`flex items-center gap-1 ${navClass(verktygAktiv)}`}
              >
                Fler verktyg <ChevronDown size={15} aria-hidden="true" />
              </button>
              {verktygOpen && (
                <div className="absolute right-0 z-30 mt-1 flex min-w-[220px] flex-col gap-0.5 rounded-xl border border-white/15 bg-band-dk p-1.5 shadow-lg">
                  {verktyg.map((it) => renderItem(it, () => setVerktygOpen(false)))}
                </div>
              )}
            </div>
          )}
          {/* Hjälp är nu en meny och inte en ensam länk: rundturen ("Kom igång") hör
              hemma här, inte bland verktygen. Är bara en av posterna påslagen blir det
              en vanlig länk igen — en meny med ett val är bara ett extra klick. */}
          {hjalp.length === 1 && renderItem(hjalp[0])}
          {hjalp.length > 1 && (
            <div className="relative" ref={hjalpRef}>
              <button
                type="button"
                onClick={() => setHjalpOpen((o) => !o)}
                aria-expanded={hjalpOpen}
                aria-haspopup="true"
                className={`flex items-center gap-1 ${navClass(hjalpAktiv)}`}
              >
                Hjälp <ChevronDown size={15} aria-hidden="true" />
              </button>
              {hjalpOpen && (
                <div className="absolute right-0 z-30 mt-1 flex min-w-[220px] flex-col gap-0.5 rounded-xl border border-white/15 bg-band-dk p-1.5 shadow-lg">
                  {hjalp.map((it) => renderItem(it, () => setHjalpOpen(false)))}
                </div>
              )}
            </div>
          )}
          {identity.is_admin && (
            <div className="relative" ref={adminRef}>
              <button
                type="button"
                onClick={() => setAdminOpen((o) => !o)}
                aria-expanded={adminOpen}
                aria-haspopup="true"
                className={`flex items-center gap-1 ${navClass(active === 'admin')}`}
              >
                Admin <ChevronDown size={15} aria-hidden="true" />
              </button>
              {adminOpen && (
                <div className="absolute right-0 z-30 mt-1 flex min-w-[200px] flex-col gap-0.5 rounded-xl border border-white/15 bg-band-dk p-1.5 shadow-lg">
                  {adminItems.map((it) => renderItem(it, () => setAdminOpen(false)))}
                </div>
              )}
            </div>
          )}
        </nav>}

        <div className="flex items-center gap-3">
          <ThemeToggle />
          {name ? (
            <>
              <span className="hidden text-sm text-white/80 sm:inline">{name}</span>
              <span
                className="flex h-9 w-9 items-center justify-center rounded-full bg-white/15 text-sm font-medium text-white"
                aria-hidden="true"
              >
                {initials(name)}
              </span>
            </>
          ) : (
            <span className="hidden text-sm text-white/80 sm:inline" title="Identitet visas när SSO är på">
              Inloggad
            </span>
          )}
          {!last && <button
            type="button"
            onClick={() => setMenuOpen((o) => !o)}
            className="flex h-9 w-9 items-center justify-center rounded-full text-white/85 transition-colors hover:bg-white/10 hover:text-white md:hidden"
            aria-label={menuOpen ? 'Stäng meny' : 'Öppna meny'}
            aria-expanded={menuOpen}
            aria-controls="mobil-meny"
          >
            {menuOpen ? <X size={20} aria-hidden="true" /> : <Menu size={20} aria-hidden="true" />}
          </button>}
        </div>
      </div>

      <AnimatePresence initial={false}>
        {menuOpen && (
          <m.nav
            id="mobil-meny"
            className="overflow-hidden border-t border-white/15 bg-band-dk md:hidden"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: reduce ? 0 : 0.2, ease: 'easeOut' }}
          >
            <div className="flex flex-col gap-1 px-4 py-3">
              {items.map((it) => renderItem(it, () => setMenuOpen(false)))}
              {/* Mobilmenyn är redan hopfälld — där listas hjälp och verktyg platt, med
                  avdelare, i stället för menyer inuti en meny. */}
              {hjalp.length > 0 && <div className="my-1 border-t border-white/15" />}
              {hjalp.map((it) => renderItem(it, () => setMenuOpen(false)))}
              {verktyg.length > 0 && <div className="my-1 border-t border-white/15" />}
              {verktyg.map((it) => renderItem(it, () => setMenuOpen(false)))}
              {identity.is_admin && (
                <>
                  <span className="mt-2 px-3 text-xs font-semibold uppercase tracking-wide text-white/70">
                    Admin
                  </span>
                  {adminItems.map((it) => renderItem(it, () => setMenuOpen(false)))}
                </>
              )}
            </div>
          </m.nav>
        )}
      </AnimatePresence>

      <div className="h-1.5 w-full bg-line" aria-hidden="true" />
    </header>
  );
}
