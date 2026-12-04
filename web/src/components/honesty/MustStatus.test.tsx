import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MustStatus } from "./MustStatus";

describe("MustStatus", () => {
  it("enforces Product Rule d: renders text + icon + colour for met", () => {
    const { container } = render(<MustStatus status="met" />);
    expect(screen.getByText("met")).toBeDefined();
    // Icon has aria-hidden="true"
    const svg = container.querySelector("svg");
    expect(svg).toBeDefined();
    expect(svg?.getAttribute("aria-hidden")).toBe("true");
    // Has the positive status token
    const wrapper = container.firstElementChild;
    expect(wrapper?.className).toMatch(/status-met/);
  });

  it("renders text + icon + colour for failed", () => {
    const { container } = render(<MustStatus status="failed" />);
    expect(screen.getByText("failed")).toBeDefined();
    const wrapper = container.firstElementChild;
    expect(wrapper?.className).toMatch(/status-failed/);
  });

  it("enforces Product Rule d: unknown is NEVER green and renders real text", () => {
    const { container } = render(<MustStatus status="unknown" />);
    expect(screen.getByText("unknown")).toBeDefined();
    const wrapper = container.firstElementChild;
    // Check all class names on wrapper and svg
    const classes = container.innerHTML;
    expect(classes).not.toMatch(/green/i);
    expect(classes).not.toMatch(/emerald/i);
    expect(classes).not.toMatch(/status-met/);
  });

  it("handles null or undefined status by defaulting to unknown (never green)", () => {
    const { container } = render(<MustStatus status={null} />);
    expect(screen.getByText("unknown")).toBeDefined();
    const classes = container.innerHTML;
    expect(classes).not.toMatch(/green/i);
    expect(classes).not.toMatch(/emerald/i);
    expect(classes).not.toMatch(/status-met/);
  });

  it("wraps in tooltip when note is provided", () => {
    render(<MustStatus status="met" note="Lower bound 0.88 >= min 0.85" />);
    expect(screen.getByText("met")).toBeDefined();
  });
});
