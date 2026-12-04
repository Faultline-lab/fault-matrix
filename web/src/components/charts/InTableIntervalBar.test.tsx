import React from "react";
import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";
import { InTableIntervalBar } from "./InTableIntervalBar";

describe("InTableIntervalBar (V-m3)", () => {
  it("draws its track in the visible boundary colour, not the hairline", () => {
    const { container } = render(
      <InTableIntervalBar
        value={50000}
        interval={[49990, 50010]}
        domain={[49900, 50100]}
      />
    );

    const track = container.querySelector("[data-interval-bar]")!;
    expect(track.className).toContain("bg-border-default");
    // Six pixels high: it shares the row with the value line.
    expect(track.className).toContain("h-1.5");
    // The interval itself is still painted inside the track.
    expect(container.querySelector("[data-interval-span]")).not.toBeNull();
    expect(container.querySelector("[data-interval-point]")).not.toBeNull();
  });

  it("is hidden from assistive tech: the cell text carries the numbers", () => {
    const { container } = render(
      <InTableIntervalBar value={0.8} interval={[0.7, 0.9]} domain={[0, 1]} />
    );
    expect(
      container.querySelector("[data-interval-bar]")!.getAttribute("aria-hidden")
    ).toBe("true");
  });
});
