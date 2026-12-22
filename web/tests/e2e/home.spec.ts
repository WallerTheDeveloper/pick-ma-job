import { expect, test } from "@playwright/test"

test("the built page renders and requests nothing from another host", async ({ page, baseURL }) => {
  const origin = new URL(baseURL!).origin
  const foreign: string[] = []
  const errors: string[] = []
  page.on("request", (request) => {
    const url = new URL(request.url())
    if (url.protocol.startsWith("http") && url.origin !== origin) foreign.push(request.url())
  })
  page.on("pageerror", (error) => errors.push(error.message))

  await page.goto("/", { waitUntil: "networkidle" })

  await expect(page.getByRole("heading", { level: 1, name: "Only the jobs you'd actually take." })).toBeVisible()
  expect(foreign).toEqual([])
  expect(errors).toEqual([])
})

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false })

  test("the prerendered HTML shows the page", async ({ page }) => {
    await page.goto("/")
    await expect(page.getByRole("heading", { level: 1, name: "Only the jobs you'd actually take." })).toBeVisible()
  })
})
