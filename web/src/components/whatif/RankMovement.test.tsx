import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import type { RankResponse } from "../../api/whatIfQueries";
import { CHART_COLORS } from "../../lib/tokens";
import { ALL_RANK_MOVE_SERIES_VISIBLE, buildRankMovementOption, RankMovementSection } from "./RankMovement";

vi.mock("../chart/EChart", () => ({
  EChart: (props: any) => (
    <div
      data-testid="mock-echart"
      aria-label={props.ariaLabel}
      data-option={JSON.stringify(props.option)}
    />
  ),
}));

const rows = [
  { config_id: "cfg-a", rank: 1 },
  { config_id: "cfg-b", rank: 2 },
  { config_id: "cfg-c", rank: 3 },
] as unknown as RankResponse["leaderboard"];

const storedRanks = new Map([
  ["cfg-a", 3],
  ["cfg-b", 2],
]);

const option = (visible = ALL_RANK_MOVE_SERIES_VISIBLE) =>
  buildRankMovementOption({
    rows,
    storedRanks,
    scheme: "light",
    colors: CHART_COLORS.light,
    visible,
  });

const series = (id: string, visible = ALL_RANK_MOVE_SERIES_VISIBLE) =>
  (option(visible).series as any[]).find((item) => item.id === id);

describe("rank movement chart", () => {
  it("plots every row in both lists at its API ranks and nothing else", () => {
    // cfg-c is not in the stored leaderboard, so it cannot be placed.
    expect(series("moved").data.map((point: any) => point.value)).toEqual([
      [3, 1],
    ]);
    expect(series("unchanged").data.map((point: any) => point.value)).toEqual([
      [2, 2],
    ]);
    // Each point carries its own row for the tooltip.
    expect(series("moved").data[0].item).toEqual({
      config_id: "cfg-a",
      stored: 3,
      rank: 1,
    });
  });

  it("draws the no-change line across the plotted rank range", () => {
    expect(series("reference").data).toEqual([
      [1, 1],
      [3, 3],
    ]);
  });

  it("hides only the named series when its legend key is off", () => {
    const hidden = { ...ALL_RANK_MOVE_SERIES_VISIBLE, moved: false };
    expect(series("moved", hidden).data).toEqual([]);
    expect(series("unchanged", hidden).data.length).toBe(1);
    expect(series("reference", hidden).data.length).toBe(2);
  });

  it("never animates, so a reduced-motion screenshot is stable", () => {
    expect(option().animation).toBe(false);
  });

  it("names both axes and both ranks in the tooltip", () => {
    const chart = option() as any;
    expect(chart.xAxis.name).toBe("Stored rank");
    expect(chart.yAxis.name).toBe("New rank");
    expect(chart.yAxis.inverse).toBe(true);
  });

  it("A9: keeps the shared crosshair axis tooltip instead of an item trigger", () => {
    const chart = option() as any;
    expect(chart.tooltip.trigger).toBe("axis");
    expect(chart.tooltip.axisPointer.type).toBe("cross");

    // ECharts hands an axis trigger the points at that axis value as an array.
    const tip = chart.tooltip.formatter([
      { data: series("moved").data[0] },
      { data: series("unchanged").data[0] },
    ]) as HTMLElement[];
    const text = tip.map((node) => node.textContent).join(" ");
    expect(text).toContain("cfg-a");
    expect(text).toContain("cfg-b");
    expect(text).toContain("Stored rank");
    expect(text).toContain("New rank");
  });
});

describe("rank movement section", () => {
  it("says why nothing is plotted when the stored leaderboard did not load", () => {
    render(<RankMovementSection rows={rows} storedRanks={null} />);
    expect(
      screen.getByText(/stored leaderboard did not load/)
    ).toBeDefined();
    expect(screen.queryByTestId("mock-echart")).toBeNull();
  });

  it("says when no row is in both lists", () => {
    render(<RankMovementSection rows={rows} storedRanks={new Map()} />);
    expect(
      screen.getByText(/No re-ranked configuration appears in the stored leaderboard/)
    ).toBeDefined();
  });

  it("draws the chart and toggles a series from the legend", () => {
    render(<RankMovementSection rows={rows} storedRanks={storedRanks} />);

    const chart = screen.getByTestId("mock-echart");
    const before = JSON.parse(chart.getAttribute("data-option")!);
    expect(
      before.series.find((item: any) => item.id === "moved").data.length
    ).toBe(1);

    const toggle = screen.getByRole("button", { name: "Rank changed" });
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-pressed")).toBe("false");

    const after = JSON.parse(chart.getAttribute("data-option")!);
    expect(after.series.find((item: any) => item.id === "moved").data).toEqual(
      []
    );
  });

  it("states how many rows could be placed", () => {
    render(<RankMovementSection rows={rows} storedRanks={storedRanks} />);
    expect(
      screen.getByText(/2 of 3 re-ranked rows also appear in the stored leaderboard/)
    ).toBeDefined();
  });
});
