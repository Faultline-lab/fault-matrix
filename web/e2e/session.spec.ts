import { test, expect, openDashboard } from "./fixtures";

test.describe("Session Management (acceptance 10)", () => {
  test("server restart invalidates session and displays session ended message", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);

    // Restart server on the same port with a new token
    await served.restart();

    // Click a navigation link to trigger an API request or wait for status poll
    const leaderboardLink = page
      .getByRole("navigation", { name: "Views" })
      .getByRole("link", { name: "Leaderboard" })
      .first();
    await expect(leaderboardLink).toBeVisible();
    await leaderboardLink.click();

    // Verify session ended message is displayed
    const heading = page.getByRole("heading", { level: 1, name: "Session ended" });
    await expect(heading).toBeVisible({ timeout: 15_000 });

    const message = page.getByText(
      "This dashboard session has ended. Open the URL printed by fault-matrix serve again.",
      { exact: true }
    );
    await expect(message).toBeVisible();
  });
});
