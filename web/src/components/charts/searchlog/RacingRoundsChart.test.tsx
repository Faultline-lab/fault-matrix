import { describe, it, expect, vi, beforeEach } from "vitest";
import { render } from "@testing-library/react";
import type { components } from "../../../api/schema";
import { RacingRoundsChart } from "./RacingRoundsChart";

let lastOption: any = null;
vi.mock("../../chart/EChart", () => ({
  EChart: (props: any) => {
    lastOption = props.option;
    return <div data-testid="mock-echart" aria-label={props.ariaLabel} />;
  },
}));

type RacingRound = components["schemas"]["RacingRound"];

/** The toy3 run: four rounds that eliminate nothing. */
const TOY_ROUNDS: RacingRound[] = [
  { round: 1, scenarios_so_far: 5, alive_before: 335, eliminated: {}, alive_after: 335 },
  { round: 2, scenarios_so_far: 10, alive_before: 335, eliminated: {}, alive_after: 335 },
  { round: 3, scenarios_so_far: 20, alive_before: 335, eliminated: {}, alive_after: 335 },
  { round: 4, scenarios_so_far: 28, alive_before: 335, eliminated: {}, alive_after: 335 },
];

/** One elimination round only (like refunds): ECharts chart still renders above the table. */
const ONE_ELIMINATION: RacingRound[] = [
  { round: 1, scenarios_so_far: 5, alive_before: 11, eliminated: { "failed must": 3 }, alive_after: 8 },
  { round: 2, scenarios_so_far: 10, alive_before: 8, eliminated: {}, alive_after: 8 },
  { round: 3, scenarios_so_far: 20, alive_before: 8, eliminated: {}, alive_after: 8 },
];

/** Two elimination rounds: stacked elimination bars + alive step line. */
const TWO_ELIMINATIONS: RacingRound[] = [
  {
    round: 1,
    scenarios_so_far: 5,
    alive_before: 350,
    eliminated: { "failed must": 15 },
    alive_after: 335,
  },
  {
    round: 2,
    scenarios_so_far: 10,
    alive_before: 335,
    eliminated: { "lost to leader": 2 },
    alive_after: 333,
  },
];

beforeEach(() => {
  lastOption = null;
});

describe("RacingRoundsChart", () => {
  it("renders an ECharts chart above the table even with zero or one elimination round", () => {
    for (const rounds of [TOY_ROUNDS, ONE_ELIMINATION]) {
      lastOption = null;
      const { container, unmount } = render(<RacingRoundsChart rounds={rounds} />);
      const chart = container.querySelector('[data-chart="racing-rounds"]')!;
      const echart = chart.querySelector('[data-testid="mock-echart"]')!;
      const table = chart.querySelector("table")!;
      expect(echart).not.toBeNull();
      expect(table).not.toBeNull();
      expect(
        echart.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
      expect(lastOption.series.some((s: any) => s.id === "alive-after" && s.step === "end")).toBe(true);
      expect(chart.textContent).toContain("Racing rounds.");
      unmount();
    }
  });

  it("marks eliminated reasons as stacked bars alongside the alive step line", () => {
    const { container } = render(<RacingRoundsChart rounds={TWO_ELIMINATIONS} />);
    expect(container.querySelector('[data-testid="mock-echart"]')).not.toBeNull();
    expect(lastOption.series.some((s: any) => s.id === "elim-failed must" && s.type === "bar")).toBe(true);
    expect(lastOption.series.some((s: any) => s.id === "elim-lost to leader" && s.type === "bar")).toBe(true);
    expect(lastOption.series.some((s: any) => s.id === "alive-after" && s.type === "line")).toBe(true);
  });
});
