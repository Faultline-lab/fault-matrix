import { expect, type Page } from "@playwright/test";

export interface ViewRoute {
  name: string;
  path: string;
  h1: string;
}

/**
 * Navigate to a view, waiting for exactly one [data-ready] attribute.
 */
export async function gotoView(
  page: Page,
  origin: string,
  viewPath: string
): Promise<void> {
  const cleanOrigin = origin.replace(/\/+$/, "");
  const cleanPath = viewPath.startsWith("/") ? viewPath : `/${viewPath}`;
  await page.goto(`${cleanOrigin}${cleanPath}`);
  await page.waitForSelector("[data-ready]");
  await expect(page.locator("[data-ready]")).toHaveCount(1);
}

/**
 * Perform a GET request using the browser context's session cookie and return parsed JSON.
 */
export async function apiGet<T = any>(page: Page, targetPath: string): Promise<T> {
  let url = targetPath;
  if (!targetPath.startsWith("http://") && !targetPath.startsWith("https://")) {
    const origin = new URL(page.url()).origin;
    const cleanPath = targetPath.startsWith("/") ? targetPath : `/${targetPath}`;
    url = `${origin}${cleanPath}`;
  }
  const response = await page.request.get(url);
  if (!response.ok()) {
    throw new Error(`apiGet failed [${response.status()}]: ${await response.text()}`);
  }
  return (await response.json()) as T;
}

/**
 * The seven dashboard routes with their expected h1 headings.
 * Configuration detail resolves to the recommended config id from /api/results,
 * else the first leaderboard row.
 */
export async function getViews(page: Page): Promise<ViewRoute[]> {
  const results = await apiGet(page, "/api/results");
  let configId =
    results?.recommendation?.config_id || results?.incumbent?.config_id;
  if (!configId) {
    const lb = await apiGet(page, "/api/leaderboard?limit=1");
    configId = lb?.items?.[0]?.config_id ?? "unknown";
  }
  return VIEWS.resolve(configId);
}

export const VIEWS = Object.assign(
  (page: Page) => getViews(page),
  {
    resolve: (configId: string): ViewRoute[] => [
      { name: "Overview", path: "/", h1: "Overview" },
      { name: "Release Assurance", path: "/release", h1: "Release Assurance" },
      { name: "Leaderboard", path: "/leaderboard", h1: "Leaderboard" },
      { name: "Trade-offs", path: "/tradeoffs", h1: "Trade-offs" },
      { name: "Factor Effects", path: "/effects", h1: "Factor effects" },
      { name: "What-if Analysis", path: "/what-if", h1: "What-if Analysis" },
      { name: "Stress & Reliability", path: "/reliability", h1: "Stress & Reliability" },
      {
        name: "Failure Analysis",
        path: `/config/${encodeURIComponent(configId)}`,
        h1: "Failure Analysis",
      },
      { name: "Experiments", path: "/search-log", h1: "Experiments" },
    ],
  }
);

/**
 * Record every network request URL made while the page is active.
 */
export function recordRequests(page: Page): string[] {
  const urls: string[] = [];
  page.on("request", (req) => {
    urls.push(req.url());
  });
  return urls;
}
