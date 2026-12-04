import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent, act } from "@testing-library/react";
import { ScrollRegion } from "./scroll-region";

function setGeometry(el: HTMLElement, scrollWidth: number, clientWidth: number) {
  Object.defineProperty(el, "scrollWidth", { configurable: true, value: scrollWidth });
  Object.defineProperty(el, "clientWidth", { configurable: true, value: clientWidth });
}

/** Let the rAF-throttled scroll handler run once. */
async function nextFrame() {
  await act(async () => {
    await new Promise((resolve) => requestAnimationFrame(resolve));
  });
}

describe("ScrollRegion (CTO F5)", () => {
  it("is a focusable region with an accessible name", () => {
    render(
      <ScrollRegion label="Confirmation scorecard table">
        <table>
          <tbody>
            <tr>
              <td>row</td>
            </tr>
          </tbody>
        </table>
      </ScrollRegion>
    );
    const region = screen.getByRole("region", { name: "Confirmation scorecard table" });
    expect(region.getAttribute("tabindex")).toBe("0");
  });

  it("fades only the side that has more content to scroll", async () => {
    const { container } = render(
      <ScrollRegion label="Table region">
        <div style={{ width: 800 }}>wide</div>
      </ScrollRegion>
    );
    const region = screen.getByRole("region", { name: "Table region" });
    setGeometry(region, 800, 400);

    act(() => {
      fireEvent.scroll(region);
    });
    await nextFrame();
    const right = container.querySelector('[data-scroll-fade="right"]');
    expect(right).not.toBeNull();
    expect(right?.className).toContain("from-surface");
    expect(right?.className).toContain("bg-gradient-to-l");
    expect(container.querySelector('[data-scroll-fade="left"]')).toBeNull();

    // Part-way: content is hidden on both sides, both edges fade it.
    region.scrollLeft = 200;
    act(() => {
      fireEvent.scroll(region);
    });
    await nextFrame();
    expect(container.querySelector('[data-scroll-fade="right"]')).not.toBeNull();
    const left = container.querySelector('[data-scroll-fade="left"]');
    expect(left).not.toBeNull();
    expect(left?.className).toContain("from-surface");
    expect(left?.className).toContain("bg-gradient-to-r");

    // Far right: nothing more to the right, nothing faded on that side.
    region.scrollLeft = 400;
    act(() => {
      fireEvent.scroll(region);
    });
    await nextFrame();
    expect(container.querySelector('[data-scroll-fade="right"]')).toBeNull();
    expect(container.querySelector('[data-scroll-fade="left"]')).not.toBeNull();
  });

  it("shows no fade when the table fits", async () => {
    const { container } = render(
      <ScrollRegion label="Small table">
        <div>small</div>
      </ScrollRegion>
    );
    const region = screen.getByRole("region", { name: "Small table" });
    setGeometry(region, 400, 400);
    act(() => {
      fireEvent.scroll(region);
    });
    await nextFrame();
    expect(container.querySelector("[data-scroll-fade]")).toBeNull();
  });

  it("reads the scroll position and updates at most once per frame", async () => {
    let commits = 0;
    const { container } = render(
      <React.Profiler id="region" onRender={() => { commits += 1; }}>
        <ScrollRegion label="Coalesced">
          <div style={{ width: 800 }}>wide</div>
        </ScrollRegion>
      </React.Profiler>
    );
    const region = screen.getByRole("region", { name: "Coalesced" });
    setGeometry(region, 800, 400);
    const raf = vi.spyOn(window, "requestAnimationFrame");
    const mountedCommits = commits;

    // Five scroll events in one frame must cost one geometry read and one commit.
    act(() => {
      for (let i = 1; i <= 5; i++) {
        region.scrollLeft = i * 10;
        fireEvent.scroll(region);
      }
    });
    expect(raf).toHaveBeenCalledTimes(1);
    await nextFrame();
    expect(container.querySelector("[data-scroll-fade]")).not.toBeNull();
    expect(commits - mountedCommits).toBeLessThanOrEqual(1);
    // Scrolling where the answer cannot change must not re-render.
    const before = commits;
    act(() => {
      for (let i = 6; i <= 10; i++) {
        region.scrollLeft = i * 10;
        fireEvent.scroll(region);
      }
    });
    await nextFrame();
    expect(commits).toBe(before);
    raf.mockRestore();
  });
});
