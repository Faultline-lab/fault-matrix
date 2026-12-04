import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { LeaderboardForest } from "./LeaderboardForest";
import type { LeaderboardItem } from "../../api/leaderboardQueries";
import type { components } from "../../api/schema";
import { at } from "../../test-utils";

let lastOption: any = null;
vi.mock("../chart/EChart", () => ({
  EChart: (props: any) => {
    lastOption = props.option;
    return (
      <div data-testid="mock-echart" aria-label={props.ariaLabel} />
    );
  },
}));

type MetricInfo = components["schemas"]["MetricInfo"];

const info: MetricInfo = {
  name: "net_value_per_month",
  unit: "USD",
  kind: "money",
  direction: "higher",
  default_tie: 0.01,
  default_tie_relative: false,
};

function item(
  rank: number,
  config_id: string,
  overrides?: Partial<LeaderboardItem>
): LeaderboardItem {
  return {
    rank,
    config_id,
    tie_group: rank,
    all_met: true,
    options: { harness: "own", model: "m-local-b", prompt: "p2", rules: "v4" },
    metrics: {
      net_value_per_month: {
        value: 49937.7,
        interval: [49936.78, 49938.62],
        interval_kind: "estimate",
        scope: null,
        scope_label: null,
      },
    },
    musts: [],
    distribution: { latency_s: null, cost_usd: null },
    ...overrides,
  };
}

const items = [item(1, "cfg-1"), item(2, "cfg-2"), item(3, "cfg-3")];
const factors = ["harness", "model", "prompt", "rules"];

function renderForest(
  props: Partial<React.ComponentProps<typeof LeaderboardForest>> = {}
) {
  return render(
    <LeaderboardForest
      items={items}
      metric="net_value_per_month"
      info={info}
      factors={factors}
      onSelect={() => {}}
      {...props}
    />
  );
}

beforeEach(() => {
  lastOption = null;
});

describe("LeaderboardForest marker words (CTO 52L N1/N2)", () => {
  it("keeps the rank 1 / recommended / incumbent words outside the truncating stack (N1)", () => {
    renderForest();

    const rows = screen.getAllByRole("button");
    const row = at(rows, 0);
    const label = row.querySelector("[data-forest-label]");
    expect(label).not.toBeNull();

    const truncated = label!.querySelector(".truncate");
    expect(truncated).not.toBeNull();
    expect(truncated!.textContent).toContain("harness=own");
    expect(truncated!.textContent).not.toContain("rank 1");

    const words = label!.querySelector("[data-marker-words]");
    expect(words).not.toBeNull();
    expect(words!.textContent).toBe("rank 1");
    expect(words!.className).toContain("shrink-0");

    // ECharts forest plot option has custom interval bars and scatter markers
    expect(screen.getByTestId("mock-echart")).toBeDefined();
    expect(lastOption.series.some((s: any) => s.type === "custom" && s.id === "intervals")).toBe(true);
    expect(lastOption.series.some((s: any) => s.id === "leader" && s.symbol === "rect")).toBe(true);
  });

  it("reads both identities when the recommended configuration is the incumbent, and the legend lists only the markers drawn (N2)", () => {
    renderForest({ recommendedConfigId: "cfg-2", incumbentConfigId: "cfg-2" });

    const rows = screen.getAllByRole("button");
    const combinedRow = at(rows, 1);
    expect(within(combinedRow).getByText("recommended, incumbent")).toBeTruthy();

    // ECharts scatter series has recommended triangle and no incumbent diamond series
    expect(lastOption.series.some((s: any) => s.id === "recommended" && s.symbol === "triangle")).toBe(true);
    expect(lastOption.series.some((s: any) => s.id === "incumbent")).toBe(false);

    const legend = document.querySelector("[data-forest-legend]") as HTMLElement;
    expect(legend).not.toBeNull();
    expect(legend.textContent).toContain("recommended, incumbent");
    expect(within(legend).queryByText("incumbent")).toBeNull();
  });

  it("lists recommended and incumbent separately when they are different rows", () => {
    renderForest({ recommendedConfigId: "cfg-1", incumbentConfigId: "cfg-2" });

    const rows = screen.getAllByRole("button");
    expect(within(at(rows, 0)).getByText("recommended, rank 1")).toBeTruthy();
    expect(within(at(rows, 1)).getByText("incumbent")).toBeTruthy();
    expect(lastOption.series.some((s: any) => s.id === "incumbent" && s.symbol === "diamond")).toBe(true);

    const legend = document.querySelector("[data-forest-legend]") as HTMLElement;
    expect(within(legend).getByText("recommended")).toBeTruthy();
    expect(within(legend).getByText("incumbent")).toBeTruthy();
  });
});
