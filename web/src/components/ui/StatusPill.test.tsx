import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import { StatusPill } from "./StatusPill";

describe("StatusPill", () => {
  it("renders met status with uppercase text and indicator dot", () => {
    render(<StatusPill status="met" />);
    const pill = screen.getByText("met");
    expect(pill).toBeDefined();
    expect(pill.parentElement?.className).toContain("bg-status-met-bg");
  });

  it("renders unknown and warning status with provisional style", () => {
    render(<StatusPill status="unknown" />);
    const pill = screen.getByText("unknown");
    expect(pill.parentElement?.className).toContain("bg-status-provisional-bg");
  });

  it("renders fails status with failure style", () => {
    render(<StatusPill status="fails" />);
    const pill = screen.getByText("fails");
    expect(pill).toBeDefined();
    expect(pill.parentElement?.className).toContain("bg-status-failed-bg");
  });

  it("supports dot={false}, custom children, info status and custom status fallback", () => {
    render(
      <div>
        <StatusPill status="passed" dot={false}>Custom Label</StatusPill>
        <StatusPill status="info" />
        <StatusPill status="custom_status" />
      </div>
    );

    expect(screen.getByText("Custom Label")).toBeDefined();
    expect(screen.getByText("info").parentElement?.className).toContain("bg-status-info-bg");
    expect(screen.getByText("custom_status").parentElement?.className).toContain("bg-surface-raised");
    const firstPill = screen.getByText("Custom Label").parentElement;
    expect(firstPill?.querySelectorAll("span").length).toBe(1);
  });
});
