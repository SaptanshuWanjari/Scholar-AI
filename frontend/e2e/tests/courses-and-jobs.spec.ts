import { test, expect } from "@playwright/test";
import { attachErrorTracker, skipOnboarding } from "./helpers";

test.describe("Courses CRUD and job idempotency", () => {
  test("creates, persists across reload, and deletes a course via UI", async ({ page }) => {
    await skipOnboarding(page);
    const tracker = attachErrorTracker(page);
    const courseName = `E2E Course ${Date.now()}`;

    await page.goto("/courses");

    await page.getByRole("button", { name: /new course/i }).click();
    const nameInput = page.getByPlaceholder("Course name");
    await expect(nameInput).toBeVisible();
    await nameInput.fill(courseName);

    const createResPromise = page.waitForResponse(
      (res) => res.url().includes("/api/courses") && res.request().method() === "POST",
    );
    await page.getByRole("button", { name: "Create", exact: true }).click();
    const createRes = await createResPromise;
    expect(createRes.ok()).toBeTruthy();
    const created = await createRes.json();

    await expect(page.getByText(courseName).first()).toBeVisible();

    await page.reload();
    await expect(page.getByText(courseName).first()).toBeVisible();

    // Clean up via API so test leaves no leftover course data.
    const delRes = await page.request.delete(`/api/courses/${created.id}`);
    expect(delRes.ok()).toBeTruthy();

    tracker.assertClean();
  });

  test("jobs and DLQ endpoints respond cleanly and support idempotent reindex", async ({
    request,
  }) => {
    const jobsRes = await request.get("/api/jobs");
    expect(jobsRes.ok()).toBeTruthy();
    expect(Array.isArray(await jobsRes.json())).toBeTruthy();

    const dlqRes = await request.get("/api/jobs/dlq");
    expect(dlqRes.ok()).toBeTruthy();
    expect(Array.isArray(await dlqRes.json())).toBeTruthy();

    const idemKey = `e2e-reindex-${Date.now()}`;
    const first = await request.post("/api/documents/reindex-all", {
      headers: { "Idempotency-Key": idemKey },
    });
    expect(first.ok()).toBeTruthy();
    const firstBody = await first.json();

    const second = await request.post("/api/documents/reindex-all", {
      headers: { "Idempotency-Key": idemKey },
    });
    expect(second.ok()).toBeTruthy();
    const secondBody = await second.json();

    expect(secondBody.id).toBe(firstBody.id);
  });
});
