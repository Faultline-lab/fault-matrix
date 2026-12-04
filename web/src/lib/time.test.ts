import { describe, it, expect } from "vitest";
import { formatUtc } from "./time";

describe("formatUtc", () => {
  it("formats a valid ISO UTC date string", () => {
    const iso = "2026-11-16T08:21:05Z";
    const result = formatUtc(iso);
    expect(result).toContain("Nov 16, 2026");
    expect(result).toContain("8:21:05");
    expect(result.endsWith(" UTC")).toBe(true);
  });

  it("returns unknown for null or undefined", () => {
    expect(formatUtc(null)).toBe("unknown");
    expect(formatUtc(undefined)).toBe("unknown");
  });

  it("returns unknown for empty or invalid date string", () => {
    expect(formatUtc("")).toBe("unknown");
    expect(formatUtc("not-a-date")).toBe("unknown");
  });
});
