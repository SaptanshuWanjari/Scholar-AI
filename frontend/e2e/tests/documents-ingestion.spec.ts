import { test, expect } from "@playwright/test";
import path from "path";
import { fileURLToPath } from "url";
import { attachErrorTracker, skipOnboarding } from "./helpers";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test.describe("Documents ingestion and management", () => {
  test("uploads markdown fixture, lists it, filters it, and cleans up", async ({ page }) => {
    await skipOnboarding(page);
    const tracker = attachErrorTracker(page);

    await page.goto("/documents");

    const filePath = path.resolve(__dirname, "../../../tests/fixtures/sample.md");
    const uploadPromise = page.waitForResponse(
      (res) => res.url().includes("/api/documents/upload") && res.request().method() === "POST",
    );

    const input = page.locator('input[type="file"]');
    await input.setInputFiles(filePath);

    const uploadRes = await uploadPromise;
    expect(uploadRes.ok()).toBeTruthy();
    const uploaded = await uploadRes.json();

    await expect(page.getByText(/sample\.md/i).first()).toBeVisible({ timeout: 30000 });

    const searchInput = page.locator('input[placeholder*="Search" i]:not([readonly])').first();
    if (await searchInput.isVisible()) {
      await searchInput.fill("sample.md");
      await expect(page.getByText(/sample\.md/i).first()).toBeVisible();
    }

    if (uploaded?.id) {
      const delRes = await page.request.delete(`/api/documents/${uploaded.id}`);
      expect(delRes.ok()).toBeTruthy();
    }

    tracker.assertClean();
  });
});
