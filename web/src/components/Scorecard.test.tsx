import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { Scorecard } from "./Scorecard";
import { at } from "../test-utils";

describe("Scorecard component", () => {
  it("renders caption 'Confirmation scorecard' and table headers", () => {
    render(<Scorecard compare={{ dimensions: {} }} />);

    expect(
      screen.getByRole("caption", { name: "Confirmation scorecard" })
    ).not.toBeNull();

    const headers = screen.getAllByRole("columnheader");
    expect(headers.map((h) => h.textContent?.trim())).toEqual([
      "Dimension",
      "Incumbent (baseline)",
      "Candidate",
      "Change with interval",
      "Budget",
      "Result",
    ]);
  });

  it("renders rows in the dict's own order in each dimension's faultgate unit", () => {
    const compare = {
      dimensions: {
        correctness: {
          name: "correctness",
          baseline: 0.852,
          candidate: 0.915,
          delta: 0.063,
          ci: [0.015, 0.111],
          budget: 0.01,
          label: "BETTER",
        },
        latency_p95_s: {
          name: "latency_p95_s",
          baseline: 2.45,
          candidate: 2.89,
          delta: 0.44,
          ci: [-0.1, 0.98],
          budget: 0.5,
          label: "SAME",
        },
        cost_per_run_usd: {
          name: "cost_per_run_usd",
          baseline: 0.05,
          candidate: 0.08,
          delta: 0.03,
          ci: null,
          budget: 0.02,
          label: "WORSE",
        },
      },
    };

    render(<Scorecard compare={compare} />);

    const rows = screen.getAllByRole("row");
    // Row 0 is header, rows 1..3 are data rows
    expect(rows).toHaveLength(4);

    // Row 1: correctness
    const row1Cells = within(at(rows, 1)).getAllByRole("cell");
    const row1Header = within(at(rows, 1)).getByRole("rowheader");
    expect(row1Header.textContent).toBe("correctness");
    expect(at(row1Cells, 0).textContent).toBe("85.2%");
    expect(at(row1Cells, 1).textContent).toBe("91.5%");
    expect(at(row1Cells, 2).textContent).toBe("+6.3 pp [+1.5 pp, +11.1 pp]");
    expect(at(row1Cells, 3).textContent).toBe("1.0 pp");
    expect(at(row1Cells, 4).textContent).toBe("BETTER");

    // Row 2: latency_p95_s (an unknown dimension: absolute plain numbers)
    const row2Header = within(at(rows, 2)).getByRole("rowheader");
    expect(row2Header.textContent).toBe("latency_p95_s");

    // Row 3: cost_per_run_usd (delta without interval)
    const row3Cells = within(at(rows, 3)).getAllByRole("cell");
    const row3Header = within(at(rows, 3)).getByRole("rowheader");
    expect(row3Header.textContent).toBe("cost_per_run_usd");
    expect(at(row3Cells, 2).textContent).toBe("+0.03");
  });

  it("renders UnknownValue for missing cells", () => {
    const compare = {
      dimensions: {
        violation_rate: {
          name: "violation_rate",
          baseline: null,
          candidate: null,
          delta: null,
          ci: null,
          budget: null,
          label: null,
        },
      },
    };

    render(<Scorecard compare={compare} />);

    const cells = screen.getAllByRole("cell");
    // All 5 data cells should be UnknownValue ("unknown")
    expect(cells).toHaveLength(5);
    for (const cell of cells) {
      expect(cell.textContent).toBe("unknown");
    }
  });

  it("prints each value in faultgate's dimension unit (calls, ms, money, rate)", () => {
    const compare = {
      dimensions: {
        approach: { baseline: 3.25, candidate: 1.472222, delta: -0.547009, ci: null, budget: 0.1, label: "BETTER", unit: "calls" },
        speed: { baseline: 591.694444, candidate: 504.472222, delta: -0.147411, ci: null, budget: 0.1, label: "BETTER", unit: "ms" },
        cost: { baseline: 0.001723, candidate: 0.001243, delta: -0.278867, ci: null, budget: 0.05, label: "BETTER", unit: "usd" },
      },
    };

    render(<Scorecard compare={compare} />);

    expect(screen.getByText("3.25 calls")).toBeDefined();
    expect(screen.getByText("1.472 calls")).toBeDefined();
    expect(screen.getByText("591.7 ms")).toBeDefined();
    expect(screen.getByText("504.5 ms")).toBeDefined();
    expect(screen.getByText("$0.00172")).toBeDefined();
    expect(screen.getByText("$0.00124")).toBeDefined();
  });

  it("prints speed_p95 as a relative change and shows faultgate's note", () => {
    const compare = {
      dimensions: {
        speed_p95: {
          name: "speed_p95",
          baseline: 100,
          candidate: 115,
          delta: 0.15,
          ci: null,
          budget: 0.2,
          label: "WORSE",
          unit: "ms",
          note: "low confidence: pooled p95, point estimate, no CI",
        },
        cost: {
          name: "cost",
          baseline: 0.001,
          candidate: 0.002,
          delta: 1,
          ci: null,
          budget: 0.05,
          label: "WORSE",
          unit: "usd",
          note: "self-hosted cost is an estimate",
        },
        speed: {
          name: "speed",
          baseline: 0,
          candidate: 2,
          delta: 2,
          ci: null,
          budget: 0.1,
          label: "n/a",
          unit: "ms",
          note: "absolute change: baseline mean is 0",
        },
      },
    };

    render(<Scorecard compare={compare} />);

    expect(screen.getByText("+15.0%")).toBeDefined();
    expect(screen.getByText("±20%")).toBeDefined();
    expect(
      screen.getByText("low confidence: pooled p95, point estimate, no CI")
    ).toBeDefined();
    expect(screen.getByText("self-hosted cost is an estimate")).toBeDefined();
    // A relative dimension that fell back to absolute prints a difference.
    expect(screen.getByText("+2")).toBeDefined();
    expect(screen.queryByText("+200.0%")).toBeNull();
  });

  it("renders UnknownValue row when dimensions are empty or compare is null", () => {
    const { rerender } = render(<Scorecard compare={null} />);
    expect(screen.getByText("unknown")).not.toBeNull();

    rerender(<Scorecard compare={{ dimensions: {} }} />);
    expect(screen.getByText("unknown")).not.toBeNull();
  });
});
