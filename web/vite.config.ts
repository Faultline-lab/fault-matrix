import { defineConfig } from 'vitest/config';
import type { Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

function bundlePackages(): Plugin {
  return {
    name: 'bundle-packages',
    generateBundle(_options, bundle) {
      const packages = new Set<string>();

      for (const item of Object.values(bundle)) {
        if (item.type !== 'chunk') continue;

        const moduleIds = item.moduleIds ?? Object.keys(item.modules ?? {});
        for (const rawId of moduleIds) {
          const id = rawId.replace(/\\/g, '/');
          const lastIdx = id.lastIndexOf('node_modules/');
          if (lastIdx === -1) continue;

          const sub = id.slice(lastIdx + 'node_modules/'.length);
          const parts = sub.split('/');
          if (parts.length === 0 || !parts[0]) continue;

          let pkgName: string;
          if (parts[0].startsWith('@')) {
            if (parts.length >= 2 && parts[1]) {
              pkgName = `${parts[0]}/${parts[1]}`;
            } else {
              pkgName = parts[0];
            }
          } else {
            pkgName = parts[0];
          }

          pkgName = pkgName.split('?')[0]!.trim();
          if (pkgName) {
            packages.add(pkgName);
          }
        }
      }

      const sorted = Array.from(packages).sort();
      const outputPath = path.resolve(__dirname, '.bundle-packages.json');
      fs.writeFileSync(outputPath, JSON.stringify(sorted, null, 2) + '\n', 'utf8');
    },
  };
}

export default defineConfig({
  base: '/',
  plugins: [react(), tailwindcss(), bundlePackages()],
  build: {
    outDir: '../src/fault_matrix/web/dist',
    emptyOutDir: true,
    sourcemap: false,
    modulePreload: {
      polyfill: false,
    },
    assetsInlineLimit: 0,
    cssCodeSplit: true,
    reportCompressedSize: false,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['src/test-setup.ts'],
    include: ['src/**/*.test.{ts,tsx}', 'scripts-tests/**/*.test.{ts,tsx}'],
  },
});
