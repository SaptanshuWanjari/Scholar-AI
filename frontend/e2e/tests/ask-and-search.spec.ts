import { test, expect } from "@playwright/test";
import { attachErrorTracker, skipOnboarding } from "./helpers";

test.describe("Search and Ask AI integration", () => {
  test("semantic search submits query to /api/search and renders results", async ({ page }) => {
    await skipOnboarding(page);
    const tracker = attachErrorTracker(page);

    await page.route("**/api/search?**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            id: "hit-1",
            group: "documents",
            title: "networking-notes.md",
            snippet: "TCP congestion control uses slow start and AIMD.",
            course: "CS301",
          },
        ]),
      });
    });

    await page.goto("/search");

    const searchInput = page.getByPlaceholder("Semantic search across all your knowledge…");
    await expect(searchInput).toBeVisible();

    const searchResPromise = page.waitForResponse((res) => res.url().includes("/api/search"));
    await searchInput.fill("TCP congestion control");
    await searchInput.press("Enter");

    const searchRes = await searchResPromise;
    expect(searchRes.ok()).toBeTruthy();
    await expect(page.getByText(/networking-notes\.md/i).first()).toBeVisible();

    tracker.assertClean();
  });

  test("Ask AI renders streamed SSE answer and sources deterministically", async ({ page }) => {
    await skipOnboarding(page);
    const tracker = attachErrorTracker(page);

    const sseBody = [
      `data: ${JSON.stringify({
        type: "token",
        value: "TCP slow start doubles the congestion window each RTT until ssthresh.",
      })}\n\n`,
      `data: ${JSON.stringify({
        type: "done",
        grounded: true,
        confidence: 0.94,
        route: "vector",
        sources: [
          {
            id: "src-1",
            title: "networking-notes.md",
            snippet: "Slow start begins with cwnd = 1 MSS and grows exponentially.",
            score: 0.94,
          },
        ],
      })}\n\n`,
    ].join("");

    await page.route("**/api/ask/stream", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: sseBody,
      });
    });

    await page.goto("/ask");

    const input = page.getByPlaceholder("Ask anything about your materials…");
    await expect(input).toBeVisible();
    await input.fill("What is TCP slow start?");
    await input.press("Enter");

    await expect(page.getByText(/congestion window/i)).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(/networking-notes\.md/i).first()).toBeVisible();

    tracker.assertClean();
  });
});
