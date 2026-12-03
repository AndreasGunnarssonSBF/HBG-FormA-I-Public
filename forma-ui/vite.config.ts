import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import tours from './src/tours.json';

// Rundturernas texter bor i src/tours.json och används av tre håll: React-komponenterna
// (import), inspelningsscriptet för rösten (Python läser filen) och transkript-sidan i
// policy-tjänsten (vanilla JS, hämtar /tours.json). Den här lilla pluginen publicerar
// samma fil som /tours.json — så att det aldrig blir två versioner av texten.
function toursJson(): Plugin {
  const body = JSON.stringify(tours);
  return {
    name: 'formai-tours-json',
    buildStart() {
      this.emitFile({ type: 'asset', fileName: 'tours.json', source: body });
    },
    configureServer(server) {
      server.middlewares.use('/tours.json', (_req, res) => {
        res.setHeader('content-type', 'application/json; charset=utf-8');
        res.end(body);
      });
    },
  };
}

// FormA(I) eget GUI. Serveras på roten av skapa.formai.example -> base '/'.
//
// `server.proxy` gäller BARA `npm run dev` och följer aldrig med i bygget: i drift är det
// nginx som skickar /utbildning-api/ till utbildningstjänsten (se nginx.conf). Den finns
// för att onboardingen ska gå att prova mot den RIKTIGA tjänsten lokalt i stället för mot
// en påhittad fetch — och identitetsheadern läggs på här, eftersom webbläsaren inte har
// någon SSO framför sig lokalt (i drift kommer den från oauth2-proxy).
//   cd training && py -3 -m uvicorn app.main:app --port 8000
//   DEV_USER=anna@kommun.example npm --prefix forma-ui run dev
const DEV_USER = process.env.DEV_USER || '';

export default defineConfig({
  plugins: [react(), toursJson()],
  server: {
    host: true,
    port: 5174,
    proxy: {
      '/utbildning-api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/utbildning-api/, '/api/onboarding'),
        headers: DEV_USER ? { 'X-Auth-Request-Email': DEV_USER } : undefined,
      },
    },
  },
});
