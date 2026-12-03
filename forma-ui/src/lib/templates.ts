// Förbyggda mallar (speglar FormA(I):s mallar i config/mallar/index.yaml).
// I B5 hämtas dessa från backend/templates-API:t i stället för hårdkodning.
export interface Template {
  id: string;
  label: string;
  prompt: string;
}

export const TEMPLATES: Template[] = [
  { id: 'dokument-qa', label: 'Dokument-Q&A', prompt: 'Bygg en app för dokument-Q&A (RAG) med PDF-uppladdning.' },
  { id: 'klarsprak', label: 'Klarspråk', prompt: 'Bygg en klarspråks-app som skriver om byråkratisk text till enkel svenska.' },
  { id: 'dashboard', label: 'Dashboard', prompt: 'Bygg en dashboard med nyckeltal som kort och diagram baserat på testdata.' },
  { id: 'enkat', label: 'Enkät', prompt: 'Bygg en enkät med flerval och fritext samt en sammanställning av svaren.' },
  { id: 'riskmatris', label: 'Riskmatris', prompt: 'Bygg en 5×5 riskmatris med sannolikhet × konsekvens.' },
  { id: 'avvikelse', label: 'Avvikelserapport', prompt: 'Bygg en app för avvikelse-/tillbudsrapportering med lista och filter.' },
  { id: 'beslutslogg', label: 'Beslutslogg', prompt: 'Bygg en beslutslogg med datum, beskrivning, ansvarig och status.' },
  { id: 'resursbokning', label: 'Resursbokning', prompt: 'Bygg en app för resursbokning i en veckovy med krockvarning.' },
];
