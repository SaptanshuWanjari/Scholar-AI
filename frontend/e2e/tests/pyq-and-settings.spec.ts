import { test, expect } from "@playwright/test";
import { attachErrorTracker, skipOnboarding } from "./helpers";

test.describe("Settings and PYQ analysis integration", () => {
  test("settings page loads /api/settings and /api/embedding/status", async ({ page }) => {
    await skipOnboarding(page);
    const tracker = attachErrorTracker(page);

    const settingsResPromise = page.waitForResponse(
      (res) => res.url().includes("/api/settings") && res.request().method() === "GET",
    );
    const embedResPromise = page.waitForResponse((res) =>
      res.url().includes("/api/embedding/status"),
    );

    await page.goto("/settings");

    const [settingsRes, embedRes] = await Promise.all([settingsResPromise, embedResPromise]);
    expect(settingsRes.ok()).toBeTruthy();
    expect(embedRes.ok()).toBeTruthy();

    tracker.assertClean();
  });

  test("PYQ analysis page loads courses and handles analysis endpoints cleanly", async ({
    page,
  }) => {
    await skipOnboarding(page);
    const tracker = attachErrorTracker(page);

    await page.goto("/exam-analysis");
    await expect(page.locator("#root")).not.toBeEmpty();

    const papersRes = await page.request.get("/api/pyq/papers");
    expect(papersRes.ok()).toBeTruthy();
    expect(Array.isArray(await papersRes.json())).toBeTruthy();

    tracker.assertClean();
  });
});
