import fs from "node:fs";
import path from "node:path";
import { test as base, type Page } from "@playwright/test";
import { FIXTURES_DIR, TEMP_DIR } from "./env";
import { startServer, type ServerInstance } from "./server";

export interface ServedInstance extends ServerInstance {
  readonly resultsPath: string;
}

export interface FixtureOptions {
  resultsFile: string;
}

export interface FixtureTypes {
  served: ServedInstance;
}

export function getFixturePath(name: string): string {
  return path.resolve(FIXTURES_DIR, name);
}

/**
 * Navigates to served.url ONCE (which sets the HttpOnly fm_session cookie and redirects to "/"),
 * then waits for the [data-ready] attribute on the view.
 */
export async function openDashboard(page: Page, served: { url: string }): Promise<void> {
  await page.goto(served.url);
  await page.waitForSelector("[data-ready]");
}

export const test = base.extend<FixtureOptions & FixtureTypes>({
  resultsFile: [path.resolve(FIXTURES_DIR, "toy.json"), { option: true }],

  served: async ({ resultsFile }, use) => {
    fs.mkdirSync(TEMP_DIR, { recursive: true });
    const tempFile = path.resolve(
      TEMP_DIR,
      `results-${Date.now()}-${Math.random().toString(36).slice(2, 8)}.json`
    );
    fs.copyFileSync(resultsFile, tempFile);

    const serverInstance = await startServer(tempFile);

    const served: ServedInstance = {
      get url() {
        return serverInstance.url;
      },
      get origin() {
        return serverInstance.origin;
      },
      get port() {
        return serverInstance.port;
      },
      get token() {
        return serverInstance.token;
      },
      get resultsPath() {
        return tempFile;
      },
      stop: () => serverInstance.stop(),
      restart: async () => {
        await serverInstance.restart();
        return served;
      },
    };

    try {
      await use(served);
    } finally {
      await serverInstance.stop();
      try {
        if (fs.existsSync(tempFile)) {
          fs.unlinkSync(tempFile);
        }
      } catch {}
    }
  },
});

export { expect } from "@playwright/test";
