import { statSync } from "node:fs"

import { expect, test } from "@playwright/test"

import { PATHS } from "./paths"

// The editor on the Portfolio screen writes investment_policy.json through
// /api/investment-policy (#702). The API runs with INVESTMENT_POLICY_PATH
// pointed at the throwaway HOME, so the developer's real file is never read.
// Specs share one backend and run in file-name order; this one sets
// onboarded=true, so its name must sort after onboarding-and-run.spec.ts,
// whose first test needs a fresh, not-yet-onboarded home.
test.describe.configure({ mode: "serial" })

const config = {
  portfolio: { tickers: ["ACME", "BETA"], themes: ["AI"] },
  watch_sectors: [{ sector: "Tech", tickers: ["ACME"], notes: null }],
  geopolitical: { conflicts: [] },
  watch_events: [],
}

test.beforeEach(async ({ page }) => {
  expect((await page.request.put("/api/state", { data: { onboarded: true } })).ok()).toBe(true)
  expect((await page.request.put("/api/config", { data: config })).ok()).toBe(true)
  expect((await page.request.delete("/api/investment-policy")).ok()).toBe(true)
})

test("a policy can be created, flagged, rejected with the field named, and cleared", async ({ page }) => {
  await page.goto("/portfolio")
  const editor = page.getByTestId("investment-policy")
  await expect(editor).toBeVisible()

  // Create: one held name with an overdue review date, one name not held.
  await page.getByTestId("policy-add-holding").click()
  await page.getByTestId("policy-ticker-0").fill(" acme ")
  await page.getByTestId("policy-thesis-0").fill("Contract growth continues")
  // Leaving the field normalizes the ticker the same way the save payload does.
  await expect(page.getByTestId("policy-ticker-0")).toHaveValue("ACME")
  await page.getByTestId("policy-sell-when-0").fill("Growth stalls for 2 quarters\nMargin collapses")
  await page.getByTestId("policy-review-by-0").fill("2020-01-31")
  await page.getByTestId("policy-add-holding").click()
  await page.getByTestId("policy-ticker-1").fill("GONE")
  await page.getByTestId("policy-thesis-1").fill("Old idea")
  await page.getByTestId("policy-sell-when-1").fill("Anything")
  await expect(page.getByTestId("policy-overdue-0")).toBeVisible()
  await expect(page.getByTestId("policy-not-held-1")).toBeVisible()
  await expect(page.getByTestId("policy-not-held-0")).toHaveCount(0)

  await page.getByTestId("policy-fx-symbol").fill("JPY=X")
  await page.getByTestId("policy-fx-intervention_watch").fill("160")
  await page.getByTestId("policy-fx-usd_add_on_below").fill("150")
  await page.getByTestId("policy-save").click()
  await expect(editor.getByTestId("save-status")).toHaveText("Saved")

  const saved = await (await page.request.get("/api/investment-policy")).json()
  expect(saved.holdings[0]).toMatchObject({
    ticker: "ACME",
    sell_when: ["Growth stalls for 2 quarters", "Margin collapses"],
    review_by: "2020-01-31",
  })
  expect(saved.fx).toMatchObject({ symbol: "JPY=X", intervention_watch: 160, usd_add_on_below: 150 })
  expect(statSync(PATHS.TMP_POLICY_FILE).mode & 0o777).toBe(0o600)

  // Reload shows what was saved.
  await page.reload()
  await expect(page.getByTestId("policy-sell-when-0")).toHaveValue(
    "Growth stalls for 2 quarters\nMargin collapses",
  )

  // Invalid: add-on level not below the watch level, and an emptied sell list.
  await page.getByTestId("policy-fx-usd_add_on_below").fill("170")
  await page.getByTestId("policy-sell-when-1").fill("   ")
  await page.getByTestId("policy-save").click()
  await expect(page.getByTestId("policy-fx-error")).toContainText("usd_add_on_below")
  await expect(page.getByTestId("policy-sell-when-error-1")).toBeVisible()
  await expect(editor.getByTestId("save-status")).toHaveText("Save failed")
  // The file on disk is unchanged.
  expect(await (await page.request.get("/api/investment-policy")).json()).toEqual(saved)

  // Clear needs a confirming second click, then the file is gone.
  await page.getByTestId("policy-clear").click()
  await page.getByTestId("policy-clear").click()
  await expect(page.getByTestId("policy-ticker-0")).toHaveCount(0)
  expect(() => statSync(PATHS.TMP_POLICY_FILE)).toThrow()
})
