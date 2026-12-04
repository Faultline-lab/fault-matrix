export const INR_PER_USD = 88;

const MODEL_NAMES: Record<string, string> = {
  "deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
  "gemini-3.8-flash": "Gemini 3.8 Flash",
  "deepseek-r1-0528": "DeepSeek R1-0528",
};

/** Full currency with thousands separators, never abbreviated. */
export function formatCurrencyValue(
  value: number,
  currency: "USD" | "INR",
  digits = 2
): string {
  const symbol = currency === "INR" ? "₹" : "$";
  const locale = currency === "INR" ? "en-IN" : "en-US";
  const sign = value < 0 ? "-" : "";
  return `${sign}${symbol}${Math.abs(value).toLocaleString(locale, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;
}

/** Exact to the cent for the data tables: never abbreviated, never rounded away. */
export function formatExactCurrency(
  value: number,
  currency: "USD" | "INR"
): string {
  return formatCurrencyValue(value, currency, 2);
}

/** Compact currency label for ECharts value axes ($0, $3K, $18K). */
export function formatCompactAxisMoney(
  value: number,
  currency: "USD" | "INR"
): string {
  const symbol = currency === "INR" ? "₹" : "$";
  const sign = value < 0 ? "-" : "";
  const formatted = new Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(Math.abs(value));
  return `${sign}${symbol}${formatted}`;
}

export function formatPct(fraction: number | null | undefined, digits = 1): string {
  if (fraction == null || !Number.isFinite(fraction)) return "unknown";
  return `${(fraction * 100).toFixed(digits)}%`;
}

export function formatModelName(
  options: Record<string, string> | undefined,
  configId: string
): string {
  const raw = options?.model;
  if (!raw) return configId;
  return MODEL_NAMES[raw] ?? raw;
}

export function formatSetupOptions(
  options: Record<string, string> | undefined,
  configId: string
): string {
  if (!options) return configId;
  const entries = Object.entries(options).filter(([key]) => key !== "model");
  if (entries.length === 0) return configId;
  if (options.prompt && options.rules && entries.length === 2) {
    return `${options.prompt} / ${options.rules}`;
  }
  return entries.map(([key, value]) => `${key}=${value}`).join(" · ");
}

export function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}
