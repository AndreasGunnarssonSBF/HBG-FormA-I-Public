import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Relativ bas krävs: appen serveras under /app/<id>/ i FormA(I).
export default defineConfig({ base: './', plugins: [react()] });
