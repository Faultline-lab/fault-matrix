import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import React from "react";
import { SegmentedControl } from "./SegmentedControl";

describe("SegmentedControl", () => {
  it("renders options with pressed state on active value and switches on click", () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        label="Cost view"
        value="trace"
        onChange={onChange}
        options={[
          { value: "trace", label: "Per run" },
          { value: "month", label: "Monthly" },
        ]}
      />
    );

    const traceBtn = screen.getByRole("button", { name: "Per run" });
    const monthBtn = screen.getByRole("button", { name: "Monthly" });

    expect(traceBtn.getAttribute("aria-pressed")).toBe("true");
    expect(monthBtn.getAttribute("aria-pressed")).toBe("false");

    fireEvent.click(monthBtn);
    expect(onChange).toHaveBeenCalledWith("month");
  });

  it("supports sm size and disables interaction on disabled options", () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        label="Size test"
        size="sm"
        value="a"
        onChange={onChange}
        options={[
          { value: "a", label: "Option A" },
          { value: "b", label: "Option B", disabled: true },
        ]}
      />
    );

    const btnB = screen.getByRole("button", { name: "Option B" });
    expect(btnB.hasAttribute("disabled")).toBe(true);
    fireEvent.click(btnB);
    expect(onChange).not.toHaveBeenCalled();
  });
});
