// Sätt tema FÖRE React mountar (ingen ljus blink i mörkt läge). Sparat val > systeminställning.
// Tyst fallback om localStorage saknas. Ligger i en egen fil (inte inline i index.html) eftersom
// CSP:n är skarp med script-src 'self' (F-SAK-08): inline-skript körs inte.
(function () {
  try {
    var t = localStorage.getItem('formai-theme');
    if (t !== 'dark' && t !== 'light') {
      t = window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }
    if (t === 'dark') document.documentElement.classList.add('dark');
    document.documentElement.style.colorScheme = t;
  } catch (e) {}
})();
