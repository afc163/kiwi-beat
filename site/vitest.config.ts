import svgr from 'vite-plugin-svgr';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  plugins: [svgr()],
  resolve: { dedupe: ['react'] },
  test: {
    include: ['tests/**/*.test.ts'],
    environment: 'node',
  },
});
