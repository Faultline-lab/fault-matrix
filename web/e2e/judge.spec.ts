import path from "node:path";
import { fileURLToPath } from "node:url";
import { AxeBuilder } from "@axe-core/playwright";
import { test, expect, openDashboard } from "./fixtures";
import { gotoView } from "./helpers";

/**
 * The judge row of Release Assurance (M5 Task 8c). judge.results.json is a real
 * version-3 file whose optional judge block a Python Judge wrote: one calibrated
 * judge below the SHIP gate, two judged rules, a vendor warning.
 */
const JUDGE_FIXTURE = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "judge.results.json"
);

test.describe("Release Assurance: the judge row", () => {
  test.use({ resultsFile: JUDGE_FIXTURE });

  test("shows the judge, its counts and rates, its cost beside the agent cost", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/release");

    const judge = page.getByRole("region", { name: "Judge", exact: true });
    await expect(judge).toBeVisible();

    await expect(judge.getByText("mistral-large-judge")).toBeVisible();
    await expect(judge.getByText("at api.mistral.ai")).toBeVisible();
    await expect(judge.getByText("3 repeats")).toBeVisible();

    const fact = (label: string) => judge.locator("dl > div", { hasText: label });
    await expect(fact("Judged answers")).toContainText("276");
    await expect(fact("Splits")).toContainText("10");
    await expect(fact("Splits")).toContainText("3.6%");
    await expect(fact("CANNOT_JUDGE")).toContainText("3");
    await expect(fact("CANNOT_JUDGE")).toContainText("1.1%");
    await expect(fact("Judge errors")).toContainText("2");
    await expect(fact("Judge errors")).toContainText("0.7%");
    await expect(fact("Judge cost")).toContainText("$1.20");
    await expect(fact("Agent cost")).toContainText("$0.00800");
    await expect(fact("Agreement")).toContainText("78.0%");
    await expect(fact("Kappa")).toContainText("0.42 [0.2, 0.6]");
  });

  test("shows the pass rate per judged rule, the cap reason, the warning and the honest limit", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/release");

    const judge = page.getByRole("region", { name: "Judge", exact: true });
    const rule = (id: string) => judge.locator("tbody tr", { hasText: id });

    await expect(rule("refuses-politely-and-asks-3f9a1c02")).toContainText("92.4%");
    await expect(rule("refuses-politely-and-asks-3f9a1c02")).toContainText("85");
    await expect(rule("explains-the-30-day-policy-4b1e77aa")).toContainText("95.7%");
    await expect(rule("explains-the-30-day-policy-4b1e77aa")).toContainText("88");

    await expect(
      judge.getByText(
        "SHIP is capped at REVIEW: judge agrees with 78% of 25 human grades (κ 0.42): " +
          "fix the rule text or choose another judge"
      )
    ).toBeVisible();
    await expect(judge.getByText("judge shares a vendor with option gpt-4.1")).toBeVisible();
    await expect(
      judge.getByText(
        "correctness bounds ignore judge error; judge agreement 78% (κ 0.42) on 25 human grades"
      )
    ).toBeVisible();
  });

  for (const colorScheme of ["light", "dark"] as const) {
    test(`passes an axe audit with the judge row in ${colorScheme} mode`, async ({
      page,
      served,
    }) => {
      await page.emulateMedia({ colorScheme });
      await openDashboard(page, served);
      await gotoView(page, served.origin, "/release");

      const results = await new AxeBuilder({ page }).analyze();
      const seriousOrCritical = results.violations.filter(
        (v) => v.impact === "serious" || v.impact === "critical"
      );

      expect(
        seriousOrCritical.map((v) => `${v.id} at ${v.nodes[0]?.target?.join(", ")}`)
      ).toEqual([]);
    });
  }
});

test.describe("Release Assurance: no judge configured", () => {
  test("shows no judge row at all", async ({ page, served }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/release");

    await expect(page.getByRole("heading", { level: 2, name: "Judge" })).toHaveCount(0);
    await expect(page.getByText("Judged answers")).toHaveCount(0);
    await expect(page.getByText(/SHIP is capped at REVIEW/)).toHaveCount(0);
  });
});
