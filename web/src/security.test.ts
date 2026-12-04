// @vitest-environment node
import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

function getSourceFiles(dir: string): string[] {
  const results: string[] = [];
  const entries = fs.readdirSync(dir, { withFileTypes: true });

  for (const entry of entries) {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...getSourceFiles(fullPath));
    } else if (
      (entry.name.endsWith(".ts") || entry.name.endsWith(".tsx")) &&
      !entry.name.includes(".test.") &&
      fullPath !== __filename
    ) {
      results.push(fullPath);
    }
  }

  return results;
}

describe("Security audit", () => {
  const forbiddenPatterns = [
    "dangerouslySetInnerHTML",
    "innerHTML",
    "eval(",
    "new Function",
  ];

  const srcDir = __dirname;
  const files = getSourceFiles(srcDir);

  it("scans at least one source file", () => {
    expect(files.length).toBeGreaterThan(0);
  });

  it("ensures no source file under src contains forbidden patterns", () => {
    const violations: Array<{ file: string; pattern: string }> = [];

    for (const file of files) {
      const content = fs.readFileSync(file, "utf8");
      for (const pattern of forbiddenPatterns) {
        if (content.includes(pattern)) {
          violations.push({
            file: path.relative(srcDir, file).replace(/\\/g, "/"),
            pattern,
          });
        }
      }
    }

    expect(violations).toEqual([]);
  });
});
