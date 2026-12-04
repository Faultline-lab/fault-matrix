import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const distDir = path.resolve(__dirname, '../../src/fault_matrix/web/dist');

if (!fs.existsSync(distDir)) {
  console.error(`Dist directory does not exist: ${distDir}`);
  process.exit(1);
}

function getAllFiles(dirPath, arrayOfFiles = []) {
  const entries = fs.readdirSync(dirPath, { withFileTypes: true });

  for (const entry of entries) {
    const fullPath = path.join(dirPath, entry.name);
    if (entry.isDirectory()) {
      getAllFiles(fullPath, arrayOfFiles);
    } else if (entry.isFile()) {
      arrayOfFiles.push(fullPath);
    }
  }

  return arrayOfFiles;
}

const files = getAllFiles(distDir);

if (files.length === 0) {
  console.error(`Dist directory is empty: ${distDir}`);
  process.exit(1);
}

const lines = [];

for (const filePath of files) {
  const relativePath = path.relative(distDir, filePath).replace(/\\/g, '/');
  const fileBytes = fs.readFileSync(filePath);
  const fileHash = crypto.createHash('sha256').update(fileBytes).digest('hex');
  lines.push(`${relativePath} ${fileHash}`);
}

lines.sort();

const manifestContent = lines.join('\n') + '\n';
const treeHash = crypto.createHash('sha256').update(manifestContent).digest('hex');

console.log(treeHash);
