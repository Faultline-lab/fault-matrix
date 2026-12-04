import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import openapiTS, { astToString, COMMENT_HEADER } from 'openapi-typescript';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, '..');
const schemaPath = path.resolve(webRoot, 'src/api/schema.d.ts');
const tempPath = path.resolve(webRoot, '.schema.check.d.ts');
const openapiJsonPath = path.resolve(webRoot, '../src/fault_matrix/web/openapi.json');

if (!fs.existsSync(schemaPath)) {
  console.error(`Error: ${schemaPath} does not exist. Run "npm run gen:api" first.`);
  process.exit(1);
}

if (!fs.existsSync(openapiJsonPath)) {
  console.error(`Error: OpenAPI specification not found at ${openapiJsonPath}`);
  process.exit(1);
}

try {
  const ast = await openapiTS(pathToFileURL(openapiJsonPath));
  const generated = `${COMMENT_HEADER}${astToString(ast)}`;
  fs.writeFileSync(tempPath, generated, 'utf8');

  const currentContent = fs.readFileSync(schemaPath, 'utf8').replace(/\r\n/g, '\n');
  const tempContent = fs.readFileSync(tempPath, 'utf8').replace(/\r\n/g, '\n');

  if (currentContent !== tempContent) {
    console.error(
      `Error: Generated API types differ from current schema in ${path.relative(webRoot, schemaPath)}. Run "npm run gen:api" to update.`
    );
    process.exit(1);
  }

  const contract = JSON.parse(fs.readFileSync(openapiJsonPath, 'utf8'));
  const params = contract.paths['/api/tradeoff'].get.parameters;
  const def = (name) => params.find((p) => p.name === name)?.schema?.default;
  const expectedDefaults = `export const TRADEOFF_DEFAULTS = { x: "${def('x')}", y: "${def('y')}" } as const;\n`;
  const defaultsPath = path.resolve(webRoot, 'src/api/defaults.ts');
  const currentDefaults = fs.existsSync(defaultsPath)
    ? fs.readFileSync(defaultsPath, 'utf8').replace(/\r\n/g, '\n')
    : '';
  if (currentDefaults !== expectedDefaults) {
    console.error(
      `Error: ${path.relative(webRoot, defaultsPath)} differs from the contract trade-off defaults. Run "npm run gen:api" to update.`
    );
    process.exit(1);
  }

  console.log('API types are up to date');
  process.exit(0);
} finally {
  if (fs.existsSync(tempPath)) {
    try {
      fs.unlinkSync(tempPath);
    } catch {
      // ignore cleanup error
    }
  }
}
