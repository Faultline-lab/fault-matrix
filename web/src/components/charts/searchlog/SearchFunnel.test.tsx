import { describe, it, expect, vi, beforeEach } from "vitest";
import { render } from "@testing-library/react";
import type { components } from "../../../api/schema";
import { SearchFunnel } from "./SearchFunnel";

const capturedOptions: Record<string, any> = {};
vi.mock("../../chart/EChart", () => ({
  EChart: (props: any) => {
    capturedOptions[props.ariaLabel] = props.option;
    return <div data-testid="mock-echart" aria-label={props.ariaLabel} />;
  },
}));

type Counts = components["schemas"]["Counts"];

const TOY_COUNTS: Counts = {
  combinations: 625,
  configurations: 350,
  held_out_scenarios: 12,
  incompatible_smoke: 15,
  race_scenarios: 28,
  removed_by_exclude: 25,
  removed_by_fact_must: [{ count: 250, rule: "residency in [onprem, eu]" }],
  runs_cached: 0,
  runs_confirm: 72,
  runs_race: 18760,
  runs_started: 18847,
};

beforeEach(() => {
  for (const k of Object.keys(capturedOptions)) delete capturedOptions[k];
});

describe("SearchFunnel", () => {
  it("draws configurations in ECharts and the lone confirmation stage as its number (rule h)", () => {
    render(<SearchFunnel counts={TOY_COUNTS} racedConfigurationCount={335} />);

    const configCaption = document.querySelector<HTMLElement>('[data-scale-caption="configurations"]');
    expect(configCaption).not.toBeNull();
    expect(configCaption!.textContent).toContain("Counted in configurations on its own scale.");

    const runsCaption = document.querySelector<HTMLElement>('[data-scale-caption="runs"]');
    expect(runsCaption).not.toBeNull();
    expect(runsCaption!.textContent).toContain("Counted in runs, not configurations");
    expect(runsCaption!.textContent).toContain("single stage");

    const cfgChart = capturedOptions["Search funnel: Configurations"];
    expect(cfgChart).toBeDefined();
    expect(cfgChart.series[0].type).toBe("bar");
    expect(cfgChart.yAxis.type).toBe("category");
    expect(cfgChart.xAxis.type).toBe("value");

    // A lone stage draws no bar and no chart: its number is the whole story.
    expect(capturedOptions["Search funnel: Confirmation runs"]).toBeUndefined();
    const runsGroup = document.querySelector('[data-scale="runs"]')!;
    expect(runsGroup.querySelector('[role="img"]')).toBeNull();
    const lone = runsGroup.querySelector<HTMLElement>('[data-stage="confirm"]')!;
    expect(lone).not.toBeNull();
    expect(lone.getAttribute("data-value")).toBe(String(TOY_COUNTS.runs_confirm));
  });

  it("formats zero removal stages as '0', never '-0'", () => {
    const zeroCounts: Counts = {
      ...TOY_COUNTS,
      removed_by_exclude: 0,
      removed_by_fact_must: [{ count: 0, rule: "residency in [us, eu, global]" }],
      runs_confirm: 0,
    };
    render(<SearchFunnel counts={zeroCounts} racedConfigurationCount={335} />);

    const cfgChart = capturedOptions["Search funnel: Configurations"];
    const labelFormatter = cfgChart.series[0].label.formatter;
    const factStage = cfgChart.series[0].data[1];
    expect(labelFormatter({ data: factStage })).toBe("0 · residency in [us, eu, global]");
    expect(document.body.textContent).not.toContain("-0");
    expect(document.body.textContent).not.toContain("−0");
  });

  it("gives the stage table fixed proportional columns so the detail cell is not squashed (V7)", () => {
    render(<SearchFunnel counts={TOY_COUNTS} racedConfigurationCount={335} />);

    const table = document.querySelector("table")!;
    expect(table.getAttribute("class")).toContain("table-fixed");
    const detailHeader = Array.from(table.querySelectorAll("th")).find(
      (th) => th.textContent === "Detail"
    )!;
    expect(detailHeader.getAttribute("class")).toContain("w-[40%]");
  });
});
