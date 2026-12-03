import { expect, test } from "@playwright/test";

test.describe("ResearchPilot Full-Stack E2E Research Workflow", () => {
  test("completes home -> submit -> live workspace -> results -> report -> citation drawer -> history", async ({
    page,
  }) => {
    // 1. Open Research Home
    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: /Evidence-Backed Autonomous Research/i }),
    ).toBeVisible();

    // Verify Sun / Moon / Auto theme toggle + Hindi/English bilingual controls
    await page.getByRole("button", { name: "Moon (Dark)" }).click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    await page.getByRole("button", { name: "Sun (Light)" }).click();
    await expect(page.locator("html")).not.toHaveClass(/dark/);

    // Switch to Hindi and back to English
    await page.getByRole("button", { name: "भाषा हिन्दी में बदलें" }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "hi");
    await expect(page.getByRole("button", { name: "अनुसंधान प्रारंभ करें" })).toBeVisible();
    await page.getByRole("button", { name: "Switch language to English" }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");

    // 2. Enter valid research objective and submit
    const objective = "Compare Python AsyncIO and ThreadPool benchmarks under high concurrency";
    await page.getByLabel("Research Objective").fill(objective);
    await page.getByRole("button", { name: "Start Research" }).click();

    // 3. Observe live Workspace URL and wait until execution finishes
    await expect(page).toHaveURL(/\/research\/[a-zA-Z0-9-]+$/);
    await expect(page.getByText("Search benchmark studies")).toBeVisible();

    const openReportLink = page.getByRole("link", { name: "Open Report" });
    const generateReportBtn = page.getByRole("button", { name: "Generate Report" });
    await expect(openReportLink.or(generateReportBtn)).toBeVisible({ timeout: 25_000 });

    // 4. Open Results page
    await page.getByRole("link", { name: "View Results" }).click();
    await expect(page).toHaveURL(/\/research\/[^/]+\/results$/);
    await expect(page.getByText("Evidence Coverage")).toBeVisible();

    // 5. Generate report if not generated yet, then open Report Viewer
    if (await page.getByRole("button", { name: "Generate Report" }).isVisible()) {
      await page.getByRole("button", { name: "Generate Report" }).click();
      await expect(page.getByRole("link", { name: "Open Report" })).toBeVisible({
        timeout: 20_000,
      });
    }
    await page.getByRole("link", { name: "Open Report" }).click();

    // 6. Inspect structured Report Viewer & click interactive citation
    await expect(page).toHaveURL(/\/research\/[^/]+\/report$/);
    await expect(
      page.getByText("Python AsyncIO vs ThreadPool Latency Evidence Report"),
    ).toBeVisible();

    await page.getByRole("button", { name: "Citation [1]" }).first().click();
    await expect(page.getByText("Citation Provenance")).toBeVisible();
    await expect(page.getByText(/Python benchmark queue latency measured/i)).toBeVisible();

    // 7. Navigate to Research History and confirm execution persists
    await page.getByRole("link", { name: "Research History" }).click();
    await expect(page).toHaveURL(/\/history$/);
    await expect(page.getByText(objective)).toBeVisible();

    // 8. Reopen persisted report directly via History "Report" button
    await page.getByRole("link", { name: "Report", exact: true }).first().click();
    await expect(page).toHaveURL(/\/reports\/[a-zA-Z0-9-]+$/);
    await expect(
      page.getByText("Python AsyncIO vs ThreadPool Latency Evidence Report"),
    ).toBeVisible();
  });
});
