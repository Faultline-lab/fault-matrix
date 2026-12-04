import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { test, expect, openDashboard, getFixturePath } from "./fixtures";
import { gotoView, apiGet } from "./helpers";
import { FM_REPO, PYTHON_ENV, TEMP_DIR, getRankSpawnArgs } from "./env";

test.describe("What-if on g16-plain (acceptance 9)", () => {
  test.use({ resultsFile: getFixturePath("g16-plain.json") });

  test("swap preferences, re-rank, and compare with POST /api/rank", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/what-if");

    const results = await apiGet(page, "/api/results");

    // Move second preference up to first
    const moveUpBtn = page.getByRole("button", { name: "Move up preference 2" });
    await expect(moveUpBtn).toBeVisible();
    await moveUpBtn.click();

    // Click Re-rank
    await page.getByRole("button", { name: "Re-rank" }).click();

    // Prepare expected response from direct POST /api/rank
    const storedDemand = JSON.parse(JSON.stringify(results.demand));
    expect(Array.isArray(storedDemand.prefer)).toBe(true);
    expect(storedDemand.prefer.length).toBeGreaterThanOrEqual(2);
    const temp = storedDemand.prefer[0];
    storedDemand.prefer[0] = storedDemand.prefer[1];
    storedDemand.prefer[1] = temp;

    const postRes = await page.request.post(`${served.origin}/api/rank`, {
      data: storedDemand,
      headers: {
        Origin: served.origin,
        "Content-Type": "application/json",
      },
    });
    expect(postRes.ok()).toBe(true);
    const rankData = await postRes.json();

    // The g16 fixture re-ranks to UNDECIDED: it names no candidate, and the page
    // must say so (unknown) instead of inventing a winner.
    expect(rankData.outcome).toBe("UNDECIDED");
    expect(rankData.candidate).toBeNull();
    const topStackHeading = page.getByRole("heading", { name: "New top stack" });
    await expect(topStackHeading).toBeVisible();
    const topStack = topStackHeading.locator("xpath=..");
    await expect(topStack.getByText("unknown")).toBeVisible();
    await expect(page.getByText("UNDECIDED")).toBeVisible();

    // The response's empty "Configurations to race again" list matches an absent list.
    expect(rankData.race_again).toEqual([]);
    await expect(page.getByText("Configurations to race again")).toHaveCount(0);
  });

  test("Volume per month = 0 shows error and aria-invalid", async ({ page, served }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/what-if");

    const volumeInput = page.locator("#volume_per_month");
    await volumeInput.fill("0");
    await page.getByRole("button", { name: "Re-rank" }).click();

    await expect(volumeInput).toHaveAttribute("aria-invalid", "true");
    const describedBy = await volumeInput.getAttribute("aria-describedby");
    expect(describedBy).toBeTruthy();

    const descElem = page.locator(`#${describedBy}`);
    await expect(descElem).toBeVisible();
    const errorText = await descElem.innerText();
    expect(errorText.trim().length).toBeGreaterThan(0);
  });

  test("Cancel keeps previous result and displays cancelled line", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/what-if");

    // First do a successful re-rank so there is a previous result
    await page.getByRole("button", { name: "Re-rank" }).click();
    await expect(page.getByText("search estimate (optimistic)", { exact: false })).toBeVisible();

    // Now hold the next /api/rank request
    let releaseRoute: () => void = () => {};
    const holdPromise = new Promise<void>((resolve) => {
      releaseRoute = resolve;
    });

    await page.route("**/api/rank", async (route) => {
      await holdPromise;
      try {
        await route.abort();
      } catch {
        // The page aborted the fetch when Cancel was pressed: the route is already handled.
      }
    });

    await page.getByRole("button", { name: "Re-rank" }).click();

    const cancelBtn = page.getByRole("button", { name: "Cancel" });
    await expect(cancelBtn).toBeVisible();
    await cancelBtn.click();

    await expect(
      page.getByText("Cancelled. Showing the previous result.")
    ).toBeVisible();

    // Previous result remains visible
    await expect(page.getByText("search estimate (optimistic)", { exact: false })).toBeVisible();

    releaseRoute();
    await page.unroute("**/api/rank");
  });

  test("Download demand.json and execute CLI rank", async ({ page, served }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/what-if");

    fs.mkdirSync(TEMP_DIR, { recursive: true });
    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download demand.json" }).click();
    const download = await downloadPromise;

    const savedDemandFile = path.resolve(
      TEMP_DIR,
      `downloaded-demand-${Date.now()}.json`
    );
    await download.saveAs(savedDemandFile);

    expect(fs.existsSync(savedDemandFile)).toBe(true);

    // Run CLI rank command
    const [cmd, args] = getRankSpawnArgs(served.resultsPath, savedDemandFile);
    const cliRes = spawnSync(cmd, args, {
      cwd: FM_REPO,
      env: PYTHON_ENV,
      encoding: "utf-8",
    });

    fs.rmSync(savedDemandFile, { force: true });

    expect(
      cliRes.status,
      `CLI rank command failed with status ${cliRes.status}:\n${cliRes.stderr}\n${cliRes.stdout}`
    ).toBe(0);
  });
});

test.describe("What-if on toy fixture @chromium-only", () => {
  test.use({ resultsFile: getFixturePath("toy.json") });

  test(
    "re-rank with swapped preferences on toy fixture @chromium-only",
    { tag: "@chromium-only" },
    async ({ page, served }) => {
      test.setTimeout(120_000);

      await openDashboard(page, served);
      await gotoView(page, served.origin, "/what-if");

      const results = await apiGet(page, "/api/results");

      // Swap preference if possible
      const moveUpBtn = page.getByRole("button", { name: "Move up preference 2" });
      await expect(moveUpBtn).toBeVisible();
      await moveUpBtn.click();

      await page.getByRole("button", { name: "Re-rank" }).click();

      // Post direct request to /api/rank to compute expected outcome
      const storedDemand = JSON.parse(JSON.stringify(results.demand));
      expect(Array.isArray(storedDemand.prefer)).toBe(true);
      expect(storedDemand.prefer.length).toBeGreaterThanOrEqual(2);
      const temp = storedDemand.prefer[0];
      storedDemand.prefer[0] = storedDemand.prefer[1];
      storedDemand.prefer[1] = temp;

      const postRes = await page.request.post(`${served.origin}/api/rank`, {
        data: storedDemand,
        headers: {
          Origin: served.origin,
          "Content-Type": "application/json",
        },
      });
      expect(postRes.ok()).toBe(true);
      const rankData = await postRes.json();

      // The toy fixture still recommends a stack for the swapped demand.
      expect(rankData.outcome).toBe("RECOMMEND");
      expect(rankData.candidate).not.toBeNull();
      const topStackHeading = page
        .getByRole("heading", { name: "New top stack" })
        .locator("xpath=..");
      await expect(topStackHeading).toBeVisible({ timeout: 60_000 });
      await expect(
        topStackHeading.getByRole("link", { name: rankData.candidate })
      ).toBeVisible();

      expect(rankData.race_again).toEqual([]);
      await expect(page.getByText("Configurations to race again")).toHaveCount(0);
    }
  );
});
