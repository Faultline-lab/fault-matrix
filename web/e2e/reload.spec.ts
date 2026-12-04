import fs from "node:fs";
import { test, expect, openDashboard, getFixturePath } from "./fixtures";
import { gotoView, apiGet } from "./helpers";

test.describe("Live Reload (acceptance 11)", () => {
  test.use({ resultsFile: getFixturePath("toy-violation.json") });

  test("overwriting results file triggers live reload and updates view data", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/");

    // Read initial data: toy-violation has violations > 0, so the zero violations message is absent
    const initialResults = await apiGet(page, "/api/results");
    expect(initialResults.safety?.violations).not.toBe(0);
    await expect(
      page.getByText("Zero violations seen is not zero risk", { exact: true })
    ).toHaveCount(0);

    // Overwrite the temp results file by writing to a sibling temp file then renaming over it
    const zeroViolationContent = fs.readFileSync(getFixturePath("toy-zero-violation.json"));
    const siblingPath = `${served.resultsPath}.tmp-${Date.now()}`;
    fs.writeFileSync(siblingPath, zeroViolationContent);
    fs.renameSync(siblingPath, served.resultsPath);

    // Dispatch window focus and visibilitychange events to trigger refetch
    await page.evaluate(() => {
      window.dispatchEvent(new Event("focus"));
      document.dispatchEvent(new Event("visibilitychange"));
    });

    // Assert "Results updated" live region appears within 30 s
    await expect(page.getByText(/Results updated/i)).toBeVisible({ timeout: 30_000 });

    // Assert that the view reflects the new file's data
    const updatedResults = await apiGet(page, "/api/results");
    expect(updatedResults.safety?.violations).toBe(0);

    await expect(
      page.getByText("Zero violations seen is not zero risk", { exact: true })
    ).toBeVisible({ timeout: 10_000 });
  });
});
