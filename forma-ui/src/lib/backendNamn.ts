// Externa backends som appar från andra plattformar använder (byggstatusens backend_utanfor
// och planen för Flytta in backend). Delas av importen och arbetsytan.
const BACKEND_NAMN: Record<string, string> = {
  supabase: 'Supabase', firebase: 'Firebase', base44: 'Base44', gemini: 'Google Gemini',
  openai: 'OpenAI', anthropic: 'Anthropic', express: 'en egen server (till exempel Express i Replit)',
};

export function backendNamn(b: string[]): string {
  const n = b.map((x) => BACKEND_NAMN[x] || x);
  return n.length > 1 ? `${n.slice(0, -1).join(', ')} och ${n[n.length - 1]}` : n[0] || '';
}
