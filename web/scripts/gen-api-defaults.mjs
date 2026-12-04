// Writes src/api/defaults.ts from the committed OpenAPI contract (Node built-ins only).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, '..');
const openapiJsonPath = path.resolve(webRoot, '../src/fault_matrix/web/openapi.json');
const outPath = path.resolve(webRoot, 'src/api/defaults.ts');

const contract = JSON.parse(fs.readFileSync(openapiJsonPath, 'utf8'));
const params = contract.paths['/api/tradeoff'].get.parameters;
const def = (name) => {
  const p = params.find((p) => p.name === name);
  const value = p?.schema?.default;
  if (typeof value !== 'string') {
    throw new Error(`No string default for parameter "${name}" in GET /api/tradeoff`);
  }
  return value;
};

const content = `export const TRADEOFF_DEFAULTS = { x: "${def('x')}", y: "${def('y')}" } as const;\n`;
fs.writeFileSync(outPath, content, 'utf8');
console.log(`Wrote ${path.relative(webRoot, outPath)}`);
