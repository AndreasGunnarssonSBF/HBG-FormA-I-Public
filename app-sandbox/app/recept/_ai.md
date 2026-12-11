# Byggrecept: AI-anrop (src/ai.js) – används av alla recept med ./ai/chat

Skapa EN fil src/ai.js och importera den där AI behövs. Svaret ligger i `choices[0].message.content` (OpenAI-format). max_tokens högst 2048.
```js
export async function askAI(system, text, max_tokens = 1500) {
  const r = await fetch('./ai/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages: [{ role: 'system', content: system }, { role: 'user', content: text }],
      temperature: 0.2, max_tokens, reasoning_effort: 'none' }) });
  if (!r.ok) throw new Error('AI-tjänsten svarade inte. Försök igen.');
  const json = await r.json();
  return { text: (json.choices?.[0]?.message?.content ?? '').trim(),
           truncated: json.choices?.[0]?.finish_reason === 'length' };
}

// När instruktionen ber om JSON: tål kodstaket och text runt omkring.
export function parseJson(s) {
  const m = s.replace(/```(json)?/g, '').match(/[\[{][\s\S]*[\]}]/);
  return JSON.parse(m ? m[0] : s);
}
```
- Skriv systeminstruktionen på svenska; avsluta med vad svaret ska innehålla ("Svara bara med …").
- `reasoning_effort: 'medium'` bara för beräkningar eller planering i flera steg.
- `truncated` = visa "Texten var för lång – dela upp den och försök igen."
- Visa laddningsläge ("Arbetar …") och inaktivera knappen medan anropet pågår. Fånga fel med try/catch och visa felets text.
- Skicka text i delar om högst ca 15 000 tecken; kör delarna i tur och ordning, inte hundratals parallellt.
