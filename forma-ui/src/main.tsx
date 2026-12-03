import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
// Roboto från egen server (inte Google Fonts): integritet + strikt CSP (F-SAK-08).
import '@fontsource/roboto/400.css';
import '@fontsource/roboto/500.css';
import '@fontsource/roboto/700.css';
import './index.css';

// Stale-chunk-skydd: efter en deploy byter de hashade chunk-filerna namn. En redan öppen
// flik har kvar gammal index.html och får "Failed to fetch dynamically imported module" när
// en lazy-route laddas → vyn kraschar (det som hände en användare). Vite avfyrar då 'vite:preloadError';
// vi laddar om sidan EN gång (tidsstämpel i sessionStorage skyddar mot reload-loop) så det nya
// skalet + nya chunkarna hämtas. Funkar tillsammans med nginx no-store på index.html.
window.addEventListener('vite:preloadError', () => {
  const last = Number(sessionStorage.getItem('preload-reload-at') || 0);
  if (Date.now() - last < 10000) return; // nyss omladdad → undvik loop
  sessionStorage.setItem('preload-reload-at', String(Date.now()));
  window.location.reload();
});

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
