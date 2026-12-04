import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 4,
  retries: 0,
  timeout: 60_000,
  reporter: "list",
  outputDir: "test-results",
  globalSetup: "./e2e/global-setup.ts",
  use: {
    viewport: { width: 1280, height: 800 },
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1280, height: 800 },
      },
    },
    {
      name: "msedge",
      use: {
        ...devices["Desktop Edge"],
        channel: "msedge",
        viewport: { width: 1280, height: 800 },
      },
      grepInvert: /@chromium-only/,
    },
  ],
});
