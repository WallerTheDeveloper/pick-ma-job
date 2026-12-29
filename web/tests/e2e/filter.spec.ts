import { expect, test, type Page } from "@playwright/test"

const STEPS = ["Job boards", "Language", "Work rights", "Fit", "Your chat"]

const story = (page: Page) => page.locator("#story")
const steps = (page: Page) => story(page).locator(".steps li")

function scrollTo(page: Page, share: number) {
  return page.evaluate((share) => {
    const { height } = document.getElementById("story")!.getBoundingClientRect()
    window.scrollTo(0, (height - window.innerHeight) * share)
  }, share)
}

/** The drawn width of each step's fill, as a share of its bar. */
function fills(page: Page) {
  return steps(page).evaluateAll((items) =>
    items.map((item) => {
      const widthOf = (pseudo: string) => parseFloat(getComputedStyle(item, pseudo).width)
      return widthOf("::after") / widthOf("::before")
    }),
  )
}

async function expectAllStepsDone(page: Page) {
  await expect(steps(page)).toHaveCount(STEPS.length)
  for (const step of await steps(page).all()) await expect(step).toBeVisible()
  expect(await fills(page)).toEqual(STEPS.map(() => 1))
}

test("has one h1, and hides the drawing from assistive technology", async ({ page }) => {
  await page.goto("/")
  await expect(page.locator("h1")).toHaveCount(1)
  await expect(page.locator("h1")).toHaveText("Only the jobs you'd actually take.")
  await expect(story(page).locator("canvas")).toHaveAttribute("aria-hidden", "true")
  await expect(story(page).locator(".tags")).toHaveAttribute("aria-hidden", "true")
  await expect(story(page).locator(".hint")).toHaveAttribute("aria-hidden", "true")
})

for (const [width, height] of [
  [360, 800],
  [390, 844],
]) {
  test.describe(`at ${width} x ${height}`, () => {
    test.use({ viewport: { width, height } })

    test("each step's text is fully inside the screen while it's active", async ({ page }) => {
      await page.goto("/")
      await page.evaluate(() => document.fonts.ready)
      // A scroll position within each step.
      for (const [i, share] of [0, 0.27, 0.38, 0.5, 1].entries()) {
        await scrollTo(page, share)
        const active = story(page).locator(".steps li.on")
        await expect(active.locator("b")).toHaveText(STEPS[i])
        await expect(active).toBeInViewport({ ratio: 1 })
      }
    })
  })
}

for (const [width, shown] of [
  [360, false],
  [899, false],
  [900, true],
] as const) {
  test(`the scroll hint is ${shown ? "shown" : "hidden"} at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    await page.goto("/")
    await expect(page.locator("html")).toHaveClass(/\bmotion\b/)
    await expect(story(page).locator(".hint")).toBeVisible({ visible: shown })
  })
}

for (const width of [1280, 360]) {
  test.describe(`at ${width} px`, () => {
    test.use({ viewport: { width, height: 800 } })

    test("the active step follows the scroll position", async ({ page }) => {
      await page.goto("/")
      for (const [share, active] of [
        [0, "Job boards"],
        [0.5, "Fit"],
        [1, "Your chat"],
      ] as const) {
        await scrollTo(page, share)
        await expect(story(page).locator(".steps li.on b")).toHaveText(active)
        const shown = width < 900 ? [active] : STEPS
        await expect(steps(page).filter({ visible: true }).locator("b")).toHaveText(shown)
      }
      // The scene eases to its end.
      await expect.poll(async () => (await fills(page)).at(-1)).toBe(1)
      await expect(story(page).locator(".hint")).toHaveCSS("opacity", "0")
      // On the phone this tag would cover the hero.
      await expect(story(page).locator('.tag[data-k="out"]')).toHaveCSS("opacity", width < 900 ? "0" : "1")
    })

    test("with reduced motion the scene is at its end", async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "reduce" })
      await page.goto("/")
      await expectAllStepsDone(page)
      await expect(story(page).locator(".hint")).toBeHidden()
      await expect(story(page).locator('.tag[data-k="out"]')).toHaveCSS("opacity", "1")
      await expect(story(page).locator('.tag[data-k="src"]')).toHaveCSS("opacity", "0")
    })

    test.describe("without JavaScript", () => {
      test.use({ javaScriptEnabled: false })

      test("the text is all there", async ({ page }) => {
        await page.goto("/")
        await expect(page.locator("h1")).toBeVisible()
        await expect(story(page).locator(".lede")).toBeVisible()
        await expect(story(page).getByText("https://pickmajob.cc/mcp")).toBeVisible()
        await expectAllStepsDone(page)
        await expect(story(page).locator(".hint")).toBeHidden()
        for (const tag of await story(page).locator(".tag").all()) await expect(tag).toBeHidden()
      })
    })
  })
}
