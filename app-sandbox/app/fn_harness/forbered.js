// Serverfunktioner (app-sandbox/app/serverfn.py): körs FÖRE appens kod i varje körning.
//
// En serverfunktion skriver ingenting till loggen. Utskrifter kan innehålla användarens data,
// och plattformen loggar bara app, funktion, tid och status. console-metoderna blir därför
// tysta, också för kod som körs när appens modul laddas.
const tyst = () => {};
for (const k of [
  "log", "info", "warn", "error", "debug", "trace", "dir", "dirxml", "table", "group",
  "groupCollapsed", "groupEnd", "time", "timeEnd", "timeLog", "count", "countReset", "assert",
]) {
  try {
    console[k] = tyst;
  } catch {
    // en metod som inte går att skriva över gör ingen skada: stdout läses bara efter svarsmärket
  }
}
