import { normalizeBase } from '@galacean/docs-site';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import svgr from 'vite-plugin-svgr';

export default defineConfig(() => ({
  plugins: [react(), svgr()],
  base: normalizeBase(process.env.SITE_BASE_PATH ?? '/'),
  resolve: { dedupe: ['react', 'react-dom', 'highlight.js'] },
  server: {
    host: true,
    port: 8081,
  },
  build: {
    outDir: 'dist', emptyOutDir: true, assetsInlineLimit: 0,
    target: ['chrome110', 'edge110', 'firefox110', 'safari16.4'],
  },
}));
