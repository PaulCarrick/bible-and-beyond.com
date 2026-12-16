import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // The PDF.js worker (My forms) is an ES module.
  worker: { format: 'es' },
})
