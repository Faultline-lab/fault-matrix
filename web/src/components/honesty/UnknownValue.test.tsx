import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { UnknownValue } from "./UnknownValue";

describe("UnknownValue", () => {
  it("renders the exact text 'unknown'", () => {
    render(<UnknownValue />);
    const el = screen.getByText("unknown");
    expect(el).toBeDefined();
    expect(el.textContent).toBe("unknown");
  });

  it("never renders '0', '-', blank, or '$0.00' (enforces Product Rule c)", () => {
    const { container } = render(<UnknownValue />);
    const text = container.textContent ?? "";
    expect(text).not.toBe("0");
    expect(text).not.toBe("-");
    expect(text).not.toBe("");
    expect(text).not.toBe("$0.00");
    expect(text).toContain("unknown");
  });

  it("provides an accessible description and keyboard focus when reason is passed", () => {
    render(<UnknownValue reason="Not evaluated on held-out runs" />);
    const el = screen.getByText("unknown");
    expect(el).toBeDefined();
    expect(el.getAttribute("aria-description")).toBe("Not evaluated on held-out runs");
    expect(el.getAttribute("tabIndex")).toBe("0");
  });
});
