import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import { KpiStrip, KpiTile } from "./KpiStrip";

describe("KpiStrip & KpiTile", () => {
  it("renders KpiTile with label, value, subline and visual slot", () => {
    render(
      <KpiTile
        label="Correctness"
        value="100.0%"
        subline="Observed on race tasks"
        visual={<div data-testid="kpi-visual">visual</div>}
      />
    );

    expect(screen.getByText("Correctness")).toBeDefined();
    expect(screen.getByText("100.0%")).toBeDefined();
    expect(screen.getByText("Observed on race tasks")).toBeDefined();
    expect(screen.getByTestId("kpi-visual")).toBeDefined();
  });

  it("renders KpiStrip with context, eyebrow, estimate and tiles", () => {
    render(
      <KpiStrip
        eyebrow="Leading so far"
        context="DeepSeek V4.1 Flash · p2-sop / r2-full"
        estimate="search estimate (optimistic)"
      >
        <KpiTile label="Latency" value="1.2 s" />
        <KpiTile label="Monthly cost" value="$36.86" />
      </KpiStrip>
    );

    expect(screen.getByText("Leading so far")).toBeDefined();
    expect(screen.getByText("DeepSeek V4.1 Flash · p2-sop / r2-full")).toBeDefined();
    expect(screen.getByText("search estimate (optimistic)")).toBeDefined();
    expect(screen.getByText("Latency")).toBeDefined();
    expect(screen.getByText("Monthly cost")).toBeDefined();
  });

  it("supports columns configuration and alternate subline props", () => {
    const { container } = render(
      <KpiStrip columns={3}>
        <KpiTile label="Metric A" value="10" caption="caption text" />
        <KpiTile label="Metric B" value="20" subLine="subLine text" />
      </KpiStrip>
    );

    const grid = container.querySelector(".lg\\:grid-cols-3");
    expect(grid).not.toBeNull();
    expect(screen.getByText("caption text")).toBeDefined();
    expect(screen.getByText("subLine text")).toBeDefined();
  });

  it("sits in the prototype surface card with a divider under the eyebrow row", () => {
    const { container } = render(
      <KpiStrip eyebrow="Leading so far" context="DeepSeek V4.1 Flash">
        <KpiTile label="Correctness" value="100.0%" />
      </KpiStrip>
    );

    const card = container.firstElementChild as HTMLElement;
    for (const className of [
      "rounded-[10px]",
      "border",
      "border-border-hairline",
      "bg-surface",
      "p-5",
      "shadow-xs",
    ]) {
      expect(card.className).toContain(className);
    }

    const header = card.firstElementChild as HTMLElement;
    expect(header.className).toContain("border-b");
    expect(header.className).toContain("border-border-hairline");
  });

  it("removes the left divider from the tile that starts each wrapped row", () => {
    render(
      <KpiStrip>
        <KpiTile label="Metric A" value="10" />
        <KpiTile label="Metric B" value="20" />
      </KpiStrip>
    );

    const tile = screen.getByText("Metric A").closest("div") as HTMLElement;
    // 2 columns below md, 3 at md, 5 at lg and up: no dangling left border.
    expect(tile.className).toContain("max-md:odd:border-l-0");
    expect(tile.className).toContain("max-md:odd:pl-0");
    expect(tile.className).toContain("md:max-lg:[&:nth-child(3n+1)]:border-l-0");
    expect(tile.className).toContain("lg:first:border-l-0");
    expect(tile.className).not.toMatch(/(^|\s)first:border-0/);
  });
});
