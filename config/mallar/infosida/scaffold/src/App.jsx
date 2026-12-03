import React from 'react';

// Informationssida (dataklass: öppen). Endast publik info — inga personuppgifter.
// SLOT: byt ut rubrik, text, sektioner och kontaktuppgifter mot ditt innehåll.
export default function App() {
  return (
    <div className="wrap">
      {/* SLOT: rubrik + ingress */}
      <h1>Rubrik för sidan</h1>
      <p className="sub">Kort beskrivande ingress om tjänsten, projektet eller händelsen.</p>

      {/* SLOT: innehållssektioner — lägg till fler kort vid behov */}
      <section className="card">
        <h2>Om</h2>
        <p>Beskrivande text här.</p>
      </section>

      {/* SLOT: bildsektion. Använd en lokal bild i /public eller en CSS-bakgrund —
          INGA externa CDN/URL:er (byggda appar saknar internet). */}
      <section className="card">
        <h2>Bilder</h2>
        <p className="muted">Lägg lokala bilder i public/ och referera /bildnamn.jpg.</p>
      </section>

      {/* SLOT: kontaktinformation */}
      <section className="card">
        <h2>Kontakt</h2>
        <p>Namn · e-post · telefon</p>
      </section>
    </div>
  );
}
