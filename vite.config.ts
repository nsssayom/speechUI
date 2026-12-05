import { defineConfig } from 'vitest/config';
import { svelte } from '@sveltejs/vite-plugin-svelte';

export default defineConfig({
  plugins: [svelte()],
  server: {
    port: 5174,
    // `pnpm dev` talks to the local speechUI server when it runs on :8891
    proxy: { '/api': 'http://127.0.0.1:8891', '/proxy': 'http://127.0.0.1:8891', '/auth': 'http://127.0.0.1:8891' },
  },
  build: { target: 'es2022', sourcemap: false },
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
});
