import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  retries: 0,
  timeout: 45_000,
  expect: {
    timeout: 15_000,
  },
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "on-first-retry",
    viewport: { width: 1280, height: 840 },
    // Use installed Google Chrome on Windows when Playwright's managed browser binary isn't cached
    channel: process.env.PW_CHANNEL || "chrome",
  },
});
