import { expect, type Page } from "@playwright/test";

export interface ErrorTracker {
  pageErrors: string[];
  serverErrors: Array<{ url: string; status: number }>;
  assertClean: () => void;
}

/**
 * Bypass FirstLaunchGuard redirect to /onboarding in tests that target
 * workspace routes directly, even on an empty database.
 */
export async function skipOnboarding(page: Page): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem("scholar_onboarding_done", "1");
  });
}

/**
 * Record uncaught page errors and HTTP >= 500 API responses for the lifetime
 * of a test so regressions surface immediately.
 */
export function attachErrorTracker(page: Page): ErrorTracker {
  const pageErrors: string[] = [];
  const serverErrors: Array<{ url: string; status: number }> = [];

  page.on("pageerror", (err) => {
    pageErrors.push(err.message);
  });

  page.on("response", (res) => {
    if (res.url().includes("/api/") && res.status() >= 500) {
      serverErrors.push({ url: res.url(), status: res.status() });
    }
  });

  return {
    pageErrors,
    serverErrors,
    assertClean: () => {
      expect(pageErrors, `Uncaught page errors: ${pageErrors.join("; ")}`).toEqual([]);
      expect(
        serverErrors,
        `HTTP 5xx API responses: ${JSON.stringify(serverErrors)}`,
      ).toEqual([]);
    },
  };
}
