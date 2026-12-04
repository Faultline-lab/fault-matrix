import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useColorScheme, getColorScheme, setColorScheme, toggleColorScheme } from "./colorScheme";

type Listener = () => void;

function stubMatchMedia(initialMatches: boolean) {
  let matches = initialMatches;
  const listeners = new Set<Listener>();
  const media = {
    get matches() {
      return matches;
    },
    media: "(prefers-color-scheme: dark)",
    addEventListener: (_type: string, listener: Listener) => listeners.add(listener),
    removeEventListener: (_type: string, listener: Listener) => listeners.delete(listener),
    addListener: (listener: Listener) => listeners.add(listener),
    removeListener: (listener: Listener) => listeners.delete(listener),
    onchange: null,
    dispatchEvent: () => false,
  };
  vi.stubGlobal("matchMedia", () => media);
  return {
    change(next: boolean) {
      matches = next;
      listeners.forEach((listener) => listener());
    },
  };
}

describe("useColorScheme", () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.theme;
    document.documentElement.classList.remove("dark");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
    delete document.documentElement.dataset.theme;
    document.documentElement.classList.remove("dark");
  });

  it("follows prefers-color-scheme when localStorage is empty", () => {
    stubMatchMedia(true);
    const { result } = renderHook(() => useColorScheme());
    expect(result.current).toBe("dark");
  });

  it("re-renders when the OS colour scheme changes", () => {
    const media = stubMatchMedia(false);
    const { result } = renderHook(() => useColorScheme());
    expect(result.current).toBe("light");

    act(() => media.change(true));
    expect(result.current).toBe("dark");

    act(() => media.change(false));
    expect(result.current).toBe("light");
  });

  it("persists and updates when setColorScheme is called", () => {
    stubMatchMedia(false);
    const { result } = renderHook(() => useColorScheme());
    expect(result.current).toBe("light");

    act(() => {
      setColorScheme("dark");
    });

    expect(result.current).toBe("dark");
    expect(localStorage.getItem("fm-theme")).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);

    act(() => {
      toggleColorScheme();
    });

    expect(result.current).toBe("light");
    expect(localStorage.getItem("fm-theme")).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });

  it("dark-OS+Light applies light dataset theme and removes dark class when OS is dark", () => {
    stubMatchMedia(true); // Dark OS
    setColorScheme("light");

    expect(getColorScheme()).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });

  it("light-OS+Dark-after-reload reapplies dark dataset attribute and class on reload before paint", () => {
    stubMatchMedia(false); // Light OS
    localStorage.setItem("fm-theme", "dark");
    // Document starts clean as on a fresh HTML load before script runs
    delete document.documentElement.dataset.theme;
    document.documentElement.classList.remove("dark");

    // Reload initialization / getColorScheme
    const scheme = getColorScheme();

    expect(scheme).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("keeps the chosen theme for the session when localStorage writes throw", () => {
    const media = stubMatchMedia(false); // Light OS
    const setItemSpy = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(() => {
        throw new Error("QuotaExceededError");
      });

    try {
      const { result } = renderHook(() => useColorScheme());
      expect(result.current).toBe("light");

      act(() => {
        setColorScheme("dark");
      });

      expect(result.current).toBe("dark");
      expect(getColorScheme()).toBe("dark");
      expect(document.documentElement.dataset.theme).toBe("dark");
      expect(document.documentElement.classList.contains("dark")).toBe(true);

      // OS change must not override the explicit session choice
      act(() => media.change(false));
      expect(result.current).toBe("dark");
      expect(document.documentElement.dataset.theme).toBe("dark");
    } finally {
      setItemSpy.mockRestore();
      setColorScheme("system");
    }
  });

  it("defines the explicit :root[data-theme=\"dark\"] token block once without duplication", () => {
    const css = readFileSync(join(process.cwd(), "src", "index.css"), "utf8");
    const explicitDarkBlocks = css.match(/^:root\[data-theme="dark"\],/gm) ?? [];
    expect(explicitDarkBlocks).toHaveLength(1);
  });
});
