import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { CHART_COLORS } from "./tokens";

const SRC_DIR = join(process.cwd(), "src");
const INDEX_CSS = readFileSync(join(SRC_DIR, "index.css"), "utf8");

function hexTokens(block: string): Record<string, string> {
  const tokens: Record<string, string> = {};
  for (const match of block.matchAll(/--(color-[a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) {
    tokens[match[1]!] = match[2]!.toLowerCase();
  }
  return tokens;
}

const themeBlock = INDEX_CSS.match(/@theme\s*\{([\s\S]*?)\n\}/);
const darkBlock = INDEX_CSS.match(
  /@media \(prefers-color-scheme: dark\)\s*\{\s*:root\s*\{([\s\S]*?)\n  \}/
);

const light = hexTokens(themeBlock?.[1] ?? "");
const dark = hexTokens(darkBlock?.[1] ?? "");

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const linear = channels.map((c) =>
    c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  );
  return 0.2126 * linear[0]! + 0.7152 * linear[1]! + 0.0722 * linear[2]!;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
}

const TEXT_ROLES = ["text-primary", "text-secondary", "text-muted"];
const SURFACES = ["canvas", "surface", "surface-raised"];
const BORDER_ROLES = ["border-default", "border-strong", "focus-ring"];
const STATUS_ROLES = [
  "status-met",
  "status-failed",
  "status-provisional",
  "status-unknown",
  "status-info",
  "status-warning",
  "identity-recommended",
  "identity-incumbent",
];
const MARK_ROLES = [
  "chart-recommended",
  "chart-incumbent",
  "chart-other",
  "chart-grid",
  "chart-text",
  "chart-bar",
];

describe.each([
  ["light", light],
  ["dark", dark],
] as const)("%s theme tokens", (scheme, tokens) => {
  it("defines every required colour role with a plain hex value", () => {
    const required = [
      ...SURFACES,
      "text-primary",
      "text-secondary",
      "text-muted",
      "on-accent",
      "accent",
      "accent-solid",
      "accent-subtle",
      "focus-ring",
      "border-hairline",
      "border-default",
      "border-strong",
      ...TEXT_ROLES,
      ...STATUS_ROLES.flatMap((role) => [`${role}-text`, `${role}-bg`, `${role}-border`]),
      ...MARK_ROLES,
    ];
    for (const name of required) {
      expect(tokens[`color-${name}`], `${scheme} ${name}`).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it("text on every surface reaches WCAG AA (4.5:1)", () => {
    for (const text of TEXT_ROLES) {
      for (const surface of SURFACES) {
        const ratio = contrast(tokens[`color-${text}`]!, tokens[`color-${surface}`]!);
        expect(ratio, `${scheme} ${text} on ${surface} (${ratio.toFixed(2)}:1)`).toBeGreaterThanOrEqual(4.5);
      }
    }
    expect(
      contrast(tokens["color-on-accent"]!, tokens["color-accent-solid"]!),
      `${scheme} on-accent on accent-solid`
    ).toBeGreaterThanOrEqual(4.5);
    for (const surface of ["canvas", "surface", "surface-raised"]) {
      expect(
        contrast(tokens["color-accent"]!, tokens[`color-${surface}`]!),
        `${scheme} accent on ${surface}`
      ).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("every status badge text reaches 4.5:1 on its own background", () => {
    for (const role of STATUS_ROLES) {
      const ratio = contrast(tokens[`color-${role}-text`]!, tokens[`color-${role}-bg`]!);
      expect(ratio, `${scheme} ${role} (${ratio.toFixed(2)}:1)`).toBeGreaterThanOrEqual(4.5);
      // The same text can appear on a raised surface (tables, notices).
      expect(
        contrast(tokens[`color-${role}-text`]!, tokens["color-surface-raised"]!),
        `${scheme} ${role} text on surface-raised`
      ).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("boundary and mark roles reach 3:1 on the surfaces they are drawn on", () => {
    for (const role of BORDER_ROLES) {
      for (const surface of SURFACES) {
        const ratio = contrast(tokens[`color-${role}`]!, tokens[`color-${surface}`]!);
        expect(ratio, `${scheme} ${role} on ${surface} (${ratio.toFixed(2)}:1)`).toBeGreaterThanOrEqual(3);
      }
    }
    for (const role of STATUS_ROLES) {
      expect(
        contrast(tokens[`color-${role}-border`]!, tokens["color-surface"]!),
        `${scheme} ${role} border on surface`
      ).toBeGreaterThanOrEqual(3);
      expect(
        contrast(tokens[`color-${role}-border`]!, tokens[`color-${role}-bg`]!),
        `${scheme} ${role} border on its background`
      ).toBeGreaterThanOrEqual(3);
    }
    for (const role of MARK_ROLES) {
      for (const surface of ["canvas", "surface"]) {
        const ratio = contrast(tokens[`color-${role}`]!, tokens[`color-${surface}`]!);
        expect(ratio, `${scheme} ${role} on ${surface} (${ratio.toFixed(2)}:1)`).toBeGreaterThanOrEqual(3);
      }
    }
  });
});

describe("chart token mirror", () => {
  it.each([
    ["light", light],
    ["dark", dark],
  ] as const)("%s static chart colours equal the CSS tokens", (scheme, tokens) => {
    const colors = CHART_COLORS[scheme];
    expect(colors.text).toBe(tokens["color-chart-text"]);
    expect(colors.line).toBe(tokens["color-chart-grid"]);
    expect(colors.grid).toBe(tokens["color-chart-grid"]);
    expect(colors.points.color).toBe(tokens["color-chart-other"]);
    expect(colors.recommended).toBe(tokens["color-chart-recommended"]);
    expect(colors.incumbent).toBe(tokens["color-chart-incumbent"]);
    expect(colors.other).toBe(tokens["color-chart-other"]);
    expect(colors.bar).toBe(tokens["color-chart-bar"]);
    expect(colors.tooltipBg).toBe(tokens["color-surface-overlay"]);
    expect(colors.tooltipBorder).toBe(tokens["color-border-default"]);
    expect(colors.tooltipText).toBe(tokens["color-text-primary"]);
  });
});

describe("no component uses raw palette colours or hex values", () => {
  const PALETTE =
    /(?:^|[\s"'`])(?:[a-z-]+:)*(?:bg|text|border|ring|from|to|via|fill|stroke|divide|outline|shadow|placeholder|decoration|accent|caret)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|white|black)(?:-\d{2,3})?(?=[\s"'`]|$)/;

  function tsxFiles(dir: string): string[] {
    return readdirSync(dir).flatMap((name) => {
      const full = join(dir, name);
      if (statSync(full).isDirectory()) return tsxFiles(full);
      return full.endsWith(".tsx") ? [full] : [];
    });
  }

  it("src/**/*.tsx contains only token-based colour utilities", () => {
    const offences: string[] = [];
    for (const file of tsxFiles(SRC_DIR)) {
      const text = readFileSync(file, "utf8");
      for (const [index, line] of text.split(/\r?\n/).entries()) {
        if (/#[0-9a-fA-F]{3,8}\b/.test(line)) {
          offences.push(`${file.slice(SRC_DIR.length)}:${index + 1} hex colour: ${line.trim()}`);
        }
        if (PALETTE.test(line)) {
          offences.push(`${file.slice(SRC_DIR.length)}:${index + 1} palette class: ${line.trim()}`);
        }
      }
    }
    expect(offences, offences.join("\n")).toEqual([]);
  });
});
