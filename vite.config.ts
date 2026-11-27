import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

const backend = process.env.VITE_BACKEND_URL ?? 'http://127.0.0.1:8000'

// What the production pages may load: only themselves, plus the two Google Fonts hosts the stylesheet uses. The same line belongs on the web server that serves dist/ (see docs/09-setup.md);
// `npm run preview` sends it so it can be tried. No inline scripts, no outside connections, no framing, no plug-ins.
const pageHeaders = {
  'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'no-referrer',
  'Permissions-Policy': 'camera=(), microphone=(), payment=()',
}

// The built index.html carries the policy itself, so the pages are covered even on a web server that was not told to send the header (frame-ancestors only works as a
// header, so the server should still send the full line). Build only: the development server needs inline scripts for hot reload.
const cspMeta = (): Plugin => ({
  name: 'inoviohcm-csp-meta',
  apply: 'build',
  transformIndexHtml: () => [{ tag: 'meta', attrs: { 'http-equiv': 'Content-Security-Policy', content: pageHeaders['Content-Security-Policy'].replace("; frame-ancestors 'none'", '') }, injectTo: 'head-prepend' }],
})

export default defineConfig({
  plugins: [react(), cspMeta()],
  build: { sourcemap: false },  // the TypeScript sources are never shipped with the production pages
  server: {
    host: true, // listen on every network address, so other computers can open http://<this PC's IP>:5173
    port: 5173,
    // changeOrigin stays off: the backend must see the address the browser asked for (Host), because a save is only accepted when its Origin is that same address.
    proxy: {
      '/api': { target: backend, changeOrigin: false },
      '/health': { target: backend, changeOrigin: false },
    },
  },
  preview: {
    port: 4173,
    headers: pageHeaders,
    proxy: {
      '/api': { target: backend, changeOrigin: false },
      '/health': { target: backend, changeOrigin: false },
    },
  },
})
