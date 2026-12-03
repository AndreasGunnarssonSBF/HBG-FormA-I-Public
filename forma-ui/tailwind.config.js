// Standardpaletten (byt den i config/profil/palett.json), mappad till gränssnittets roller.
// Värdena bor som CSS-variabler i src/index.css (rgb-kanaler, så /opacity fungerar)
// och mörkt läge redefinierar samma variabler — ALLT flippar utan komponentändringar.
//
// Namnen här är ROLLER, inte kulörer: `accent` är den primära handlingen, inte
// "blå". Det var precis felet med de gamla namnen (`bordeaux`, `rose-soft`) — när
// paletten byttes 2026-09-09 pekade `bordeaux` på marinblått och namnet ljög.
//
// Grundregel ur organisationens identitet: max tre färger per enhet.
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        // Ytor
        paper: 'rgb(var(--paper) / <alpha-value>)',
        surface: 'rgb(var(--surface) / <alpha-value>)',
        'surface-2': 'rgb(var(--surface-2) / <alpha-value>)',

        // Text. `ink-3` klarar 4,4:1 och får INTE bära brödtext — den finns för
        // inaktiva tillstånd och dekor. Brödtext: ink eller ink-2.
        ink: {
          DEFAULT: 'rgb(var(--ink) / <alpha-value>)',
          2: 'rgb(var(--ink-2) / <alpha-value>)',
          3: 'rgb(var(--ink-3) / <alpha-value>)',
        },

        // Linjer
        line: {
          DEFAULT: 'rgb(var(--line) / <alpha-value>)',
          2: 'rgb(var(--line-2) / <alpha-value>)',
        },

        // Primär handling
        accent: {
          DEFAULT: 'rgb(var(--accent) / <alpha-value>)',
          dk: 'rgb(var(--accent-dk) / <alpha-value>)',
        },
        // Text PÅ accentytor (vit i ljust läge, mörk i mörkt) — använd aldrig text-white på bg-accent.
        'on-accent': 'rgb(var(--on-accent) / <alpha-value>)',
        // Det mörka bandet (huvudmeny, hjältar): mörkt i båda lägena, vit text.
        band: {
          DEFAULT: 'rgb(var(--band) / <alpha-value>)',
          dk: 'rgb(var(--band-dk) / <alpha-value>)',
        },
        bris: {
          DEFAULT: 'rgb(var(--bris) / <alpha-value>)',
          solid: 'rgb(var(--bris-solid) / <alpha-value>)',
        },

        // Status: pågår / klart / fel — samma tre roller som statusraden och
        // fil-listan använder, så en gul rad betyder samma sak överallt.
        sommar: {
          bg: 'rgb(var(--sommar-bg) / <alpha-value>)',
          dot: 'rgb(var(--sommar-dot) / <alpha-value>)',
          line: 'rgb(var(--sommar-line) / <alpha-value>)',
        },
        gran: {
          DEFAULT: 'rgb(var(--gran) / <alpha-value>)',
          bg: 'rgb(var(--gran-bg) / <alpha-value>)',
          line: 'rgb(var(--gran-line) / <alpha-value>)',
        },
        tegel: {
          DEFAULT: 'rgb(var(--tegel) / <alpha-value>)',
          bg: 'rgb(var(--tegel-bg) / <alpha-value>)',
          line: 'rgb(var(--tegel-line) / <alpha-value>)',
        },
        farled: 'rgb(var(--farled) / <alpha-value>)',

        // Markering i användarens egen text
        mark: {
          DEFAULT: 'rgb(var(--mark) / <alpha-value>)',
          stop: 'rgb(var(--mark-stop) / <alpha-value>)',
        },
      },
      fontFamily: {
        // Roboto för brödtext, ett eget rubriktypsnitt för rubriker (installerat på
        // organisationens datorer; faller tillbaka på Archivo/Roboto för andra).
        sans: ['Roboto', 'system-ui', '-apple-system', 'Segoe UI', 'Arial', 'sans-serif'],
        display: [ 'Archivo', 'Roboto', 'system-ui', 'sans-serif'],
      },
      // Organisationens form: 3 / 6 / 10 px. Mjukare än de 14/20 px vi hade.
      borderRadius: { sm: '3px', md: '6px', lg: '10px', xl: '10px', '2xl': '10px' },
      maxWidth: { prompt: '640px' },
    },
  },
  plugins: [],
};
