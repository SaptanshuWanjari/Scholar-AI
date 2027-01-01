import { test, expect } from "@playwright/test";
import { attachErrorTracker, skipOnboarding } from "./helpers";

test.describe("Health and workspace navigation", () => {
  test("backend /api/health responds with ok status", async ({ request }) => {
    const res = await request.get("/api/health");
    expect(res.ok()).toBeTruthy();
    const body = await res.json();
    expect(typeof body.status).toBe("string");
  });

  test("primary workspace routes render without uncaught errors or 5xx", async ({ page }) => {
    await skipOnboarding(page);
    const tracker = attachErrorTracker(page);

    const routes = [
      "/",
      "/documents",
      "/courses",
      "/knowledge",
      "/exam-analysis",
      "/search",
      "/settings",
      "/trace",
      "/bin",
      "/guide",
    ];

    for (const route of routes) {
      await page.goto(route);
      await expect(page.locator("body")).toBeVisible();
      // Ensure lazy route chunk resolved and rendered non-empty content.
      await expect(page.locator("#root")).not.toBeEmpty();
    }

    tracker.assertClean();
  });

  test("unknown route renders NotFound page", async ({ page }) => {
    await skipOnboarding(page);
    const tracker = attachErrorTracker(page);

    await page.goto("/route-that-does-not-exist");
    await expect(page.locator("#root")).not.toBeEmpty();

    tracker.assertClean();
  });
});
