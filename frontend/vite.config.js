import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';
import { resolveBrand } from './src/lib/brand-config.js';

const escapeHtml = (s) => s.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

/** Fills %APP_NAME%, %APP_TAGLINE% and %APP_DESCRIPTION% in index.html from VITE_APP_* env vars. */
function brandHtml(brand) {
  return {
    name: 'brand-html',
    transformIndexHtml(html) {
      return html
        .replaceAll('%APP_NAME%', escapeHtml(brand.name))
        .replaceAll('%APP_TAGLINE%', escapeHtml(brand.tagline))
        .replaceAll('%APP_DESCRIPTION%', escapeHtml(brand.description));
    },
  };
}

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const brand = resolveBrand({ ...loadEnv(mode, process.cwd(), 'VITE_'), ...process.env });
  return {
    plugins: [react(), brandHtml(brand)],
    build: { sourcemap: false, target: 'es2022' },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.js'],
      include: ['src/**/*.test.{js,jsx}'],
    },
  };
});
