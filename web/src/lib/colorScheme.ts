import { useSyncExternalStore } from "react";

export type ColorSchemeSetting = "light" | "dark" | "system";
export type ColorScheme = "light" | "dark";

const STORAGE_KEY = "fm-theme";
const QUERY = "(prefers-color-scheme: dark)";
const THEME_CHANGE_EVENT = "fm-theme-change";

// In-memory fallback when localStorage writes fail or are unavailable so the
// chosen theme stays applied for the session instead of reverting to "system".
let sessionSetting: ColorSchemeSetting | null = null;

export function getThemeSetting(): ColorSchemeSetting {
  if (typeof window === "undefined") return "system";
  if (sessionSetting !== null) return sessionSetting;
  try {
    const stored = window.localStorage?.getItem(STORAGE_KEY);
    if (stored === "light" || stored === "dark" || stored === "system") {
      return stored;
    }
  } catch {
    // Ignore storage errors
  }
  return "system";
}

export function applyThemeToDom(setting: ColorSchemeSetting): ColorScheme {
  if (typeof window === "undefined" || !document.documentElement) {
    return setting === "dark" ? "dark" : "light";
  }

  let effective: ColorScheme = "light";
  if (setting === "dark") {
    effective = "dark";
    document.documentElement.dataset.theme = "dark";
    document.documentElement.classList.add("dark");
  } else if (setting === "light") {
    effective = "light";
    document.documentElement.dataset.theme = "light";
    document.documentElement.classList.remove("dark");
  } else {
    // system
    document.documentElement.dataset.theme = "system";
    const osDark = typeof window.matchMedia === "function" && window.matchMedia(QUERY).matches;
    effective = osDark ? "dark" : "light";
    if (effective === "dark") {
      document.documentElement.classList.add("dark");
    } else {
      document.documentElement.classList.remove("dark");
    }
  }
  return effective;
}

export function getColorScheme(): ColorScheme {
  const setting = getThemeSetting();
  return applyThemeToDom(setting);
}

export function setColorScheme(scheme: ColorScheme | "system"): void {
  if (typeof window === "undefined") return;

  let persisted = false;
  try {
    if (window.localStorage) {
      window.localStorage.setItem(STORAGE_KEY, scheme);
      persisted = window.localStorage.getItem(STORAGE_KEY) === scheme;
    }
  } catch {
    // Ignore storage write failures
  }
  sessionSetting = persisted ? null : scheme;

  applyThemeToDom(scheme);
  window.dispatchEvent(new CustomEvent(THEME_CHANGE_EVENT, { detail: scheme }));
}

export function toggleColorScheme(): ColorScheme {
  const current = getColorScheme();
  const next: ColorScheme = current === "dark" ? "light" : "dark";
  setColorScheme(next);
  return next;
}

function subscribe(callback: () => void): () => void {
  if (typeof window === "undefined") {
    return () => {};
  }

  const handleCustom = () => callback();
  const handleStorage = (e: StorageEvent) => {
    if (e.key === STORAGE_KEY || e.key === null) {
      sessionSetting = null;
      callback();
    }
  };

  window.addEventListener(THEME_CHANGE_EVENT, handleCustom);
  window.addEventListener("storage", handleStorage);

  let media: MediaQueryList | null = null;
  const handleMedia = () => {
    const setting = getThemeSetting();
    if (setting === "system") {
      applyThemeToDom("system");
      callback();
    }
  };

  if (typeof window.matchMedia === "function") {
    media = window.matchMedia(QUERY);
    media.addEventListener("change", handleMedia);
  }

  return () => {
    window.removeEventListener(THEME_CHANGE_EVENT, handleCustom);
    window.removeEventListener("storage", handleStorage);
    media?.removeEventListener("change", handleMedia);
  };
}

// Restore on module import before paint
if (typeof window !== "undefined") {
  getColorScheme();
}

/** The active colour scheme, re-rendered when the setting changes. */
export function useColorScheme(): ColorScheme {
  return useSyncExternalStore(subscribe, getColorScheme, () => "light");
}

