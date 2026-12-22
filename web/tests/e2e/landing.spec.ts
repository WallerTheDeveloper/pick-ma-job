import { expect, test, type Page } from "@playwright/test"

const CHAPTERS = [
  { id: "story", name: "Filter" },
  { id: "chat", name: "Your chat" },
  { id: "add", name: "Add it" },
  { id: "ask", name: "First message" },
  { id: "private", name: "Privacy" },
  { id: "limits", name: "Limits" },
]
const SECTION_IDS = [...CHAPTERS.map(({ id }) => id), "start"]

/** Scrolls to a share of the chapter's own scroll distance. */
function scrollInto(page: Page, id: string, share: number) {
  return page.evaluate(
    ([id, share]) => {
      const { top, height } = document.getElementById(id)!.getBoundingClientRect()
      window.scrollTo(0, window.scrollY + top + (height - window.innerHeight) * share)
    },
    [id, share] as const,
  )
}

/** The drawn width of each chapter link's fill, as a share of its line. */
function barFills(page: Page) {
  return page
    .getByRole("navigation", { name: "Chapters" })
    .getByRole("link")
    .evaluateAll((links) =>
      links.map((link) => {
        const widthOf = (pseudo: string) => parseFloat(getComputedStyle(link, pseudo).width)
        return widthOf("::after") / widthOf("::before")
      }),
    )
}

/** Each section's place on the page, and its block's height and position. */
function sectionLayout(page: Page) {
  return page.locator("main > section").evaluateAll((sections) =>
    sections.map((section) => {
      const { top, bottom, height } = section.getBoundingClientRect()
      const block = section.firstElementChild!
      return {
        id: section.id,
        top: top + window.scrollY,
        bottom: bottom + window.scrollY,
        height,
        blockHeight: block.getBoundingClientRect().height,
        blockPosition: getComputedStyle(block).position,
      }
    }),
  )
}

async function expectStacked(page: Page) {
  const sections = await sectionLayout(page)
  expect(sections.map(({ id }) => id)).toEqual(SECTION_IDS)
  for (const { height, blockHeight, blockPosition } of sections) {
    expect(height).toBeCloseTo(blockHeight, 0)
    expect(["static", "relative"]).toContain(blockPosition)
  }
  sections.slice(1).forEach(({ top }, i) => expect(top).toBeCloseTo(sections[i].bottom, 0))
}

for (const width of [320, 1280]) {
  test.describe(`at ${width} px`, () => {
    test.use({ viewport: { width, height: 800 } })

    test("the header follows the scroll position", async ({ page }) => {
      await page.goto("/")
      for (const [index, { id, name }] of CHAPTERS.entries()) {
        await scrollInto(page, id, 0.5)
        await expect(page.locator(".chn")).toHaveText(name)
        await expect(page.locator(".chap a.on")).toHaveAttribute("href", `#${id}`)
        await expect
          .poll(async () => (await barFills(page)).map((fill) => Math.round(fill * 20) / 20))
          .toEqual(SECTION_IDS.map((_, i) => (i < index ? 1 : i === index ? 0.5 : 0)))
      }

      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
      await expect(page.locator(".chn")).toHaveText("Start")
      expect(await barFills(page)).toEqual(SECTION_IDS.map(() => 1))
    })

    test("a chapter's block stays in place while the chapter scrolls", async ({ page }) => {
      await page.goto("/")
      for (const { id } of CHAPTERS) {
        for (const share of [0.01, 0.5, 0.99]) {
          await scrollInto(page, id, share)
          const top = await page.locator(`#${id} > .pin`).evaluate((pin) => pin.getBoundingClientRect().top)
          expect(top, `${id} at ${share}`).toBeCloseTo(width < 360 ? 32 : 0, 0)
        }
      }
    })

    for (const reducedMotion of ["no-preference", "reduce"] as const) {
      test(`the header's links show their chapter's heading, with reduced motion: ${reducedMotion}`, async ({ page }) => {
        await page.emulateMedia({ reducedMotion })
        await page.goto("/")
        const header = page.getByRole("banner")
        for (const id of SECTION_IDS) {
          await header.locator(`.chap a[href="#${id}"]`).click()
          await expect(header.locator(".chap a.on")).toHaveAttribute("href", `#${id}`)
          const heading = page.locator(`#${id}`).getByRole("heading")
          await expect(heading).toBeInViewport({ ratio: 1 })
          const [headerBox, textTop] = await Promise.all([
            header.boundingBox(),
            heading.evaluate((element) => {
              const range = document.createRange()
              range.selectNodeContents(element)
              return range.getBoundingClientRect().top
            }),
          ])
          expect(textTop, id).toBeGreaterThanOrEqual(headerBox!.y + headerBox!.height)
        }
      })
    }

    test("with reduced motion the chapters stack and the current segment is full", async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "reduce" })
      await page.goto("/")
      await expectStacked(page)
      for (const [index, id] of SECTION_IDS.entries()) {
        await page.evaluate((id) => document.getElementById(id)!.scrollIntoView(), id)
        await expect(page.locator(".chap a.on")).toHaveAttribute("href", `#${id}`)
        expect(await barFills(page)).toEqual(SECTION_IDS.map((_, i) => (i <= index ? 1 : 0)))
      }
    })

    test.describe("without JavaScript", () => {
      test.use({ javaScriptEnabled: false })

      test("the chapters stack and show their headings", async ({ page }) => {
        await page.goto("/")
        await expectStacked(page)
        const headings = page.getByRole("main").getByRole("heading")
        await expect(headings).toHaveCount(SECTION_IDS.length)
        for (const heading of await headings.all()) await expect(heading).toBeVisible()
      })
    })
  })
}
