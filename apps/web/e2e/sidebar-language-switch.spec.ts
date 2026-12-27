import { expect, test } from "@playwright/test"

// The ja/en switch (#729, #730). The locale is a cookie the root layout reads
// on the server, so these checks go through real reloads and real
// Accept-Language headers. Specs share one backend and run in file-name
// order; this one sets onboarded=true, so its name must sort after
// onboarding-and-run.spec.ts, whose first test needs a not-yet-onboarded home.
test.describe.configure({ mode: "serial" })

test.beforeEach(async ({ page }) => {
  expect((await page.request.put("/api/state", { data: { onboarded: true } })).ok()).toBe(true)
})

test("the language switch translates the chrome and survives a reload", async ({ page }) => {
  await page.goto("/portfolio")
  await expect(page.locator("html")).toHaveAttribute("lang", "en")
  await expect(page.getByTestId("nav-portfolio")).toHaveText("Portfolio")

  await page.getByTestId("config-toggle").click()
  await page.getByTestId("settings-nav-appearance").click()
  await page.getByTestId("locale-ja").click()

  // Switches in place, without a reload.
  await expect(page.getByTestId("nav-portfolio")).toHaveText("ポートフォリオ")
  await expect(page.getByTestId("settings-nav-appearance")).toHaveText("外観")
  await expect(page.locator("html")).toHaveAttribute("lang", "ja")

  // The server renders the saved choice on the next request.
  await page.reload()
  await expect(page.locator("html")).toHaveAttribute("lang", "ja")
  await expect(page.getByTestId("nav-portfolio")).toHaveText("ポートフォリオ")

  await page.getByTestId("config-toggle").click()
  await page.getByTestId("settings-nav-appearance").click()
  await page.getByTestId("locale-en").click()
  await expect(page.getByTestId("nav-portfolio")).toHaveText("Portfolio")
  await page.reload()
  await expect(page.locator("html")).toHaveAttribute("lang", "en")
})

test.describe("with a Japanese browser and no saved choice", () => {
  test.use({ locale: "ja-JP" })

  test("the first load follows Accept-Language", async ({ page }) => {
    await page.goto("/portfolio")
    await expect(page.locator("html")).toHaveAttribute("lang", "ja")
    await expect(page.getByTestId("nav-portfolio")).toHaveText("ポートフォリオ")
  })
})
