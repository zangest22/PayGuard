import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: `npm run dev` on :5173, API calls go through /api to the PayGuard API on :8000 (no CORS needed).
// Build: `npm run build` writes dist/, which the API serves at http://127.0.0.1:8000/app/
export default defineConfig({
  plugins: [react()],
  base: '/app/',
  server: {
    host: '127.0.0.1',
    proxy: { '/api': { target: 'http://127.0.0.1:8000', rewrite: (p) => p.replace(/^\/api/, '') } },
  },
})
