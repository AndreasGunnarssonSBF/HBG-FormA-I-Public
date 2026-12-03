// B6 del 3: framer-motion-features lazy-laddade via dynamisk import.
// LazyMotion (i App.tsx) drar in detta i en EGEN chunk efter mount → den initiala
// bundlen hålls liten (B6 del 1 optimerade den till ~51 kB gzip; full `motion` skulle
// annars blåsa upp den till ~94 kB). Komponenter använder `m.*` i strict-läge.
export { domAnimation as default } from 'framer-motion';
