// @vitest-environment node
import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, '..');
const bundlePackagesPath = path.resolve(webRoot, '.bundle-packages.json');
const hasBundlePackages = fs.existsSync(bundlePackagesPath);

describe('licences script', () => {
  it.skipIf(!hasBundlePackages)('fails when a bundled package has a GPL licence', () => {
    const fixturePath = path.resolve(__dirname, '.fake-gpl-fixture.json');
    const fixtureData = {
      'bad-gpl-package@1.0.0': {
        name: 'bad-gpl-package',
        version: '1.0.0',
        licenses: 'GPL-3.0-only',
        licenseText: 'GNU General Public License version 3',
      },
    };
    fs.writeFileSync(fixturePath, JSON.stringify(fixtureData), 'utf8');

    try {
      const res = spawnSync(process.execPath, [path.resolve(webRoot, 'scripts/licences.mjs')], {
        cwd: webRoot,
        env: {
          ...process.env,
          LICENCES_EXTRA_FIXTURE: fixturePath,
        },
        encoding: 'utf8',
      });

      expect(res.status).not.toBe(0);
      expect(res.stderr).toContain('bad-gpl-package');
    } finally {
      if (fs.existsSync(fixturePath)) {
        try {
          fs.unlinkSync(fixturePath);
        } catch {
          // ignore cleanup error
        }
      }
    }
  }, 30_000);
});
