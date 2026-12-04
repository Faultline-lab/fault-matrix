import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { HeldOutNeeds } from "./HeldOutNeeds";
import type { ResultsResponse } from "../api/queries";

function resultsWith(
  need: Partial<ResultsResponse["holdout_needs"][number]>
): ResultsResponse {
  return {
    holdout_needs: [
      {
        metric: "correctness",
        limit: 0.15,
        alpha: 0.05,
        lower: 0.005,
        upper: 0.258,
        scope: "scenario_set",
        scope_label: "on your scenario set",
        status: "met",
        needed: null,
        unit: "runs",
        note: "power reached",
        ...need,
      },
    ],
  } as unknown as ResultsResponse;
}

describe("HeldOutNeeds", () => {
  it("names the deciding scope with the API's label and marks it deciding", () => {
    render(<HeldOutNeeds results={resultsWith({})} />);

    expect(screen.getByText("on your scenario set")).toBeDefined();
    expect(screen.getByText("deciding")).toBeDefined();
    expect(screen.queryByText("scenario_set")).toBeNull();
  });

  it("falls back to the API's scope wording, never the raw enum, when scope_label is null", () => {
    render(<HeldOutNeeds results={resultsWith({ scope_label: null })} />);

    expect(screen.getByText("on your scenario set")).toBeDefined();
    expect(screen.queryByText("scenario_set")).toBeNull();
  });

  it("prints an empty note as present, not as unknown", () => {
    render(<HeldOutNeeds results={resultsWith({ note: "" })} />);

    const row = screen.getByRole("row", { name: /Correctness/ });
    const noteCell = within(row).getAllByRole("cell").at(-1) as HTMLElement;
    expect(noteCell.textContent).toBe("");
  });

  it("shows unknown for a null note", () => {
    render(<HeldOutNeeds results={resultsWith({ note: null })} />);

    const row = screen.getByRole("row", { name: /Correctness/ });
    expect(row.textContent).toContain("unknown");
  });
});
