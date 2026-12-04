import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { init } from 'license-checker-rseidelsohn';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, '..');
const bundlePackagesPath = path.resolve(webRoot, '.bundle-packages.json');
const distDir = path.resolve(webRoot, '../src/fault_matrix/web/dist');
const outputPath = path.resolve(distDir, 'THIRD_PARTY_LICENSES.txt');

// 1. Read web/.bundle-packages.json
if (!fs.existsSync(bundlePackagesPath)) {
  console.error('Error: web/.bundle-packages.json is missing - run npm run build first');
  process.exit(1);
}

let bundledPackageNames;
try {
  bundledPackageNames = JSON.parse(fs.readFileSync(bundlePackagesPath, 'utf8'));
  if (!Array.isArray(bundledPackageNames)) {
    throw new Error('Expected an array of package names in .bundle-packages.json');
  }
} catch (err) {
  console.error(`Error reading ${bundlePackagesPath}:`, err.message);
  process.exit(1);
}

// 2. Read optional extra fixture
let fixtureData = null;
if (process.env.LICENCES_EXTRA_FIXTURE) {
  const fixturePath = path.resolve(process.cwd(), process.env.LICENCES_EXTRA_FIXTURE);
  if (fs.existsSync(fixturePath)) {
    try {
      fixtureData = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
      for (const key of Object.keys(fixtureData)) {
        const lastAt = key.lastIndexOf('@');
        const pkgName = lastAt > 0 ? key.slice(0, lastAt) : key;
        if (!bundledPackageNames.includes(pkgName)) {
          bundledPackageNames.push(pkgName);
        }
      }
    } catch (err) {
      console.error(`Error reading fixture at ${fixturePath}:`, err.message);
      process.exit(1);
    }
  }
}

// 3. Run license-checker-rseidelsohn on web/ with production: true
const rawModuleInfos = await new Promise((resolve, reject) => {
  init(
    {
      // license-checker does not traverse a symlinked node_modules in production mode.
      start: path.dirname(fs.realpathSync(path.join(webRoot, 'node_modules'))),
      production: true,
      customFormat: {
        licenseText: true,
      },
    },
    (err, ret) => {
      if (err) return reject(err);
      resolve(ret ?? {});
    }
  );
});

if (fixtureData) {
  Object.assign(rawModuleInfos, fixtureData);
}

// 4. Map and filter by bundled package names
const matchedPackages = [];
const foundPackageNames = new Set();

for (const [key, info] of Object.entries(rawModuleInfos)) {
  const lastAt = key.lastIndexOf('@');
  const name = lastAt > 0 ? key.slice(0, lastAt) : (info.name ?? key);
  const version = lastAt > 0 ? key.slice(lastAt + 1) : (info.version ?? '');

  if (bundledPackageNames.includes(name)) {
    foundPackageNames.add(name);
    matchedPackages.push({
      key,
      name,
      version,
      info,
    });
  }
}

// Check that every bundled package was found in production dependencies
for (const bundledName of bundledPackageNames) {
  if (!foundPackageNames.has(bundledName)) {
    console.error(
      `Error: Bundled package "${bundledName}" is missing from production dependencies output! (Is it missing from dependencies?)`
    );
    process.exit(1);
  }
}

// 5. Validate licences
const FORBIDDEN_LICENCE_PATTERN = /\b(AGPL|LGPL|GPL|MPL|SSPL|ELv2|Elastic)([-_.\w]*)/i;

for (const pkg of matchedPackages) {
  const rawLicences = pkg.info.licenses;
  const licence = Array.isArray(rawLicences)
    ? rawLicences.join(' OR ')
    : (typeof rawLicences === 'string' ? rawLicences : '');

  pkg.licence = licence.trim();

  if (!pkg.licence) {
    console.error(`Error: Package "${pkg.name}" has a missing licence!`);
    process.exit(1);
  }

  if (/\bUNKNOWN\b/i.test(pkg.licence)) {
    console.error(`Error: Package "${pkg.name}" has UNKNOWN licence!`);
    process.exit(1);
  }

  if (/\bUNLICENSED\b/i.test(pkg.licence)) {
    console.error(`Error: Package "${pkg.name}" has UNLICENSED status!`);
    process.exit(1);
  }

  if (/\bCUSTOM\b/i.test(pkg.licence) || /SEE\s+LICENSE\s+IN/i.test(pkg.licence)) {
    console.error(`Error: Package "${pkg.name}" has non-standard licence: "${pkg.licence}"!`);
    process.exit(1);
  }

  if (FORBIDDEN_LICENCE_PATTERN.test(pkg.licence)) {
    console.error(`Error: Package "${pkg.name}" has forbidden licence: "${pkg.licence}"!`);
    process.exit(1);
  }
}

// Sort packages by name, then version
matchedPackages.sort((a, b) => {
  const cmp = a.name.localeCompare(b.name);
  if (cmp !== 0) return cmp;
  return a.version.localeCompare(b.version);
});

// 6. Ensure licence files exist and extract text
for (const pkg of matchedPackages) {
  let text = pkg.info.licenseText;
  if (!text && pkg.info.licenseFile && fs.existsSync(pkg.info.licenseFile)) {
    text = fs.readFileSync(pkg.info.licenseFile, 'utf8');
  }

  if (!text || !text.trim()) {
    console.error(`Error: Package "${pkg.name}@${pkg.version}" has no licence file!`);
    process.exit(1);
  }

  pkg.licenseText = text.replace(/\r\n/g, '\n').trim();

  // For Apache-2.0 packages, find NOTICE file if present
  pkg.noticeText = null;
  const isApache = /Apache[- ]2\.0/i.test(pkg.licence);
  if (isApache) {
    let noticePath = pkg.info.noticeFile;
    if ((!noticePath || !fs.existsSync(noticePath)) && pkg.info.path && fs.existsSync(pkg.info.path)) {
      for (const candidate of ['NOTICE', 'NOTICE.txt', 'NOTICE.md']) {
        const full = path.join(pkg.info.path, candidate);
        if (fs.existsSync(full)) {
          noticePath = full;
          break;
        }
      }
    }
    if (noticePath && fs.existsSync(noticePath)) {
      pkg.noticeText = fs.readFileSync(noticePath, 'utf8').replace(/\r\n/g, '\n').trim();
    }
  }
}

// 7. Write ../src/fault_matrix/web/dist/THIRD_PARTY_LICENSES.txt
const header = [
  'Fault-Matrix Dashboard Third-Party Software Notices and Licences',
  '================================================================',
  '',
  'This file lists the third-party open-source dependencies bundled in the',
  'Fault-Matrix web dashboard build, along with their respective licence notices.',
  '',
].join('\n');

const packageBlocks = matchedPackages.map((pkg) => {
  const parts = [
    '--------------------------------------------------------------------------------',
    `Package: ${pkg.name}`,
    `Version: ${pkg.version}`,
    `Licence: ${pkg.licence}`,
    '--------------------------------------------------------------------------------',
    '',
    pkg.licenseText,
  ];

  if (pkg.noticeText) {
    parts.push('', '--- NOTICE ---', '', pkg.noticeText);
  }

  return parts.join('\n');
});

const outputContent = (header + packageBlocks.join('\n\n') + '\n').replace(/\r\n/g, '\n');

if (!fs.existsSync(distDir)) {
  fs.mkdirSync(distDir, { recursive: true });
}
fs.writeFileSync(outputPath, outputContent, 'utf8');

// 8. Print table of name, version, licence to stdout
console.log('\nBundled Third-Party Licences:');
console.log('='.repeat(70));
console.log(`${'Package'.padEnd(35)} ${'Version'.padEnd(12)} Licence`);
console.log('-'.repeat(70));
for (const pkg of matchedPackages) {
  console.log(`${pkg.name.padEnd(35)} ${pkg.version.padEnd(12)} ${pkg.licence}`);
}
console.log('='.repeat(70));
console.log(`Total bundled packages: ${matchedPackages.length}\n`);
