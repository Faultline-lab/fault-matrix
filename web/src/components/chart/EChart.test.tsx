import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, act } from "@testing-library/react";
import React from "react";
import { EChart } from "./EChart";
import { setColorScheme } from "../../lib/colorScheme";

const mockSetOption = vi.fn();
const mockResize = vi.fn();
const mockDispose = vi.fn();
const mockDispatchAction = vi.fn();
const handlers: Record<string, (params: any) => void> = {};
const mockOn = vi.fn((event: string, handler: (params: any) => void) => {
  handlers[event] = handler;
});
const mockInit = vi.fn((_el: HTMLElement, _theme?: string) => ({
  setOption: mockSetOption,
  resize: mockResize,
  dispose: mockDispose,
  dispatchAction: mockDispatchAction,
  on: mockOn,
}));

vi.mock("echarts/core", () => ({
  init: (el: HTMLElement, theme?: string) => mockInit(el, theme),
  use: vi.fn(),
  registerTheme: vi.fn(),
}));

let resizeObserverCallback: (() => void) | null = null;
const mockObserve = vi.fn();
const mockDisconnect = vi.fn();

class MockResizeObserver {
  constructor(cb: () => void) {
    resizeObserverCallback = cb;
  }
  observe = mockObserve;
  disconnect = mockDisconnect;
  unobserve = vi.fn();
}

beforeEach(() => {
  vi.clearAllMocks();
  resizeObserverCallback = null;
  for (const key of Object.keys(handlers)) delete handlers[key];
  globalThis.ResizeObserver = MockResizeObserver as any;
});

describe("EChart Component", () => {
  it("calls init, setOption, resize and dispose, and sets role and aria-label", () => {
    const initialOption = { animation: false, title: { text: "Initial" } };
    const { container, unmount } = render(
      <EChart option={initialOption} ariaLabel="Test chart" height={350} />
    );

    const div = container.querySelector('div[role="img"]');
    expect(div).not.toBeNull();
    expect(div?.getAttribute("aria-label")).toBe("Test chart");
    expect((div as HTMLElement | null)?.style.height).toBe("350px");

    // init called with the div and theme
    expect(mockInit).toHaveBeenCalledTimes(1);
    expect(mockInit).toHaveBeenCalledWith(div, expect.stringMatching(/^fm-(light|dark)$/));

    // setOption called with the initial option
    expect(mockSetOption).toHaveBeenCalledTimes(1);
    expect(mockSetOption).toHaveBeenCalledWith(initialOption, true);

    // observe called on container
    expect(mockObserve).toHaveBeenCalledWith(div);

    // Trigger resize
    expect(mockResize).not.toHaveBeenCalled();
    resizeObserverCallback?.();
    expect(mockResize).toHaveBeenCalledTimes(1);

    // Unmount calls dispose and disconnect
    unmount();
    expect(mockDispose).toHaveBeenCalledTimes(1);
    expect(mockDisconnect).toHaveBeenCalledTimes(1);
  });

  it("calls setOption when option prop changes", () => {
    const opt1 = { animation: false, series: [] };
    const opt2 = { animation: false, series: [{ type: "bar" }] };

    const { rerender } = render(<EChart option={opt1} ariaLabel="Chart" />);
    expect(mockSetOption).toHaveBeenCalledWith(opt1, true);

    rerender(<EChart option={opt2} ariaLabel="Chart" />);
    expect(mockSetOption).toHaveBeenCalledWith(opt2, true);
    expect(mockSetOption).toHaveBeenCalledTimes(2);
  });

  it("F2: merges the highlight overlay without replacing the chart option", () => {
    const option = { animation: false, series: [{ id: "other", type: "scatter", data: [] }] };
    const overlay = { id: "intervals-highlight", type: "line", data: [[1, 2]] };

    const { rerender } = render(<EChart option={option} ariaLabel="Chart" />);
    expect(mockSetOption).not.toHaveBeenCalledWith({ series: [overlay] });

    rerender(
      <EChart option={option} ariaLabel="Chart" overlaySeries={overlay} />
    );
    expect(mockSetOption).toHaveBeenCalledWith({ series: [overlay] });
  });

  it("F3: reports the hovered point and shows the tooltip for the focused point", () => {
    const onPointHover = vi.fn();
    const option = {
      animation: false,
      series: [
        { id: "other", type: "scatter", data: [] },
        {
          id: "recommended",
          type: "scatter",
          data: [{ value: [1, 2], item: { config_id: "cfg-1" } }],
        },
      ],
    };

    const { rerender } = render(
      <EChart option={option} ariaLabel="Chart" onPointHover={onPointHover} />
    );

    handlers.mouseover?.({ data: { item: { config_id: "cfg-1" } } });
    expect(onPointHover).toHaveBeenCalledWith("cfg-1");
    handlers.globalout?.({});
    expect(onPointHover).toHaveBeenCalledWith(null);

    rerender(
      <EChart
        option={option}
        ariaLabel="Chart"
        onPointHover={onPointHover}
        focusConfigId="cfg-1"
      />
    );
    expect(mockDispatchAction).toHaveBeenCalledWith({
      type: "showTip",
      seriesIndex: 1,
      dataIndex: 0,
    });
  });

  it("initialises with fm-light or fm-dark based on colorScheme, and re-initialises on theme change", () => {
    setColorScheme("light");
    const option = { animation: false, title: { text: "Test" } };
    render(<EChart option={option} ariaLabel="Theme test chart" />);

    expect(mockInit).toHaveBeenCalledWith(expect.anything(), "fm-light");

    act(() => {
      setColorScheme("dark");
    });

    expect(mockDispose).toHaveBeenCalled();
    expect(mockInit).toHaveBeenCalledWith(expect.anything(), "fm-dark");
  });
});
