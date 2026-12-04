import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import { ScoreBar } from "./ScoreBar";

describe("ScoreBar", () => {
  it("renders a 10-segment meter with correct ARIA attributes", () => {
    render(<ScoreBar value={0.8} label="80% correctness" />);
    const meter = screen.getByRole("meter");
    expect(meter.getAttribute("aria-valuenow")).toBe("80");
    expect(meter.getAttribute("aria-valuemin")).toBe("0");
    expect(meter.getAttribute("aria-valuemax")).toBe("100");
    expect(meter.getAttribute("aria-label")).toBe("80% correctness");
  });

  it("renders optional text value readout", () => {
    render(<ScoreBar value={100} showValue formatValue={(v) => `${v}%`} />);
    expect(screen.getByText("100%")).toBeDefined();
  });

  it("clamps negative values and supports custom segments and height", () => {
    const { container } = render(
      <ScoreBar value={-5} segments={5} height={12} label="negative test" />
    );
    const meter = screen.getByRole("meter");
    expect(meter.getAttribute("aria-valuenow")).toBe("0");
    const track = container.querySelector('[style*="height: 12px"]');
    expect(track).not.toBeNull();
    expect(track?.children.length).toBe(5);
  });
});
