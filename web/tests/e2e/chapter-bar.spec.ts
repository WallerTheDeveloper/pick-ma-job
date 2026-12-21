import { expect, test, type Locator } from "@playwright/test"

async function boxOf(locator: Locator) {
  const box = await locator.boundingBox()
  if (!box) throw new Error(`${locator} is not visible`)
  return { ...box, right: box.x + box.width, bottom: box.y + box.height }
}

/** The boxes of the element's lines of text, without its padding. */
function textLines(locator: Locator) {
  return locator.evaluate((element) => {
    const range = document.createRange()
    range.selectNodeContents(element)
    return Array.from(range.getClientRects(), ({ top }) => ({ top }))
  })
}

for (const width of [320, 360, 390, 768, 1280, 1440]) {
  test.describe(`at ${width} px`, () => {
    test.use({ viewport: { width, height: 800 } })

    test("the chapter links are at least 24 px and the header fits", async ({ page }) => {
      await page.goto("/")
      await page.evaluate(() => document.fonts.ready)
      const header = page.getByRole("banner")
      const links = header.getByRole("navigation", { name: "Chapters" }).getByRole("link")
      await expect(links).toHaveCount(7)

      const boxes = await Promise.all((await links.all()).map(boxOf))
      for (const box of boxes) {
        expect(box.width).toBeGreaterThanOrEqual(24)
        expect(box.height).toBeGreaterThanOrEqual(24)
      }
      boxes.slice(1).forEach((box, i) => expect(box.x).toBeGreaterThanOrEqual(boxes[i].right))

      const logo = await boxOf(header.getByRole("link", { name: "Pick Ma Job home" }))
      const buttonLink = header.getByRole("link", { name: "Add to Claude" })
      const button = await boxOf(buttonLink)
      expect(logo.x).toBeGreaterThanOrEqual(0)
      expect(button.right).toBeLessThanOrEqual(width)
      expect(await textLines(buttonLink)).toHaveLength(1)
      if (width < 360) {
        expect(logo.right).toBeLessThanOrEqual(button.x)
        expect(boxes[0].y).toBeGreaterThanOrEqual(Math.max(logo.bottom, button.bottom))
      } else {
        expect(logo.right).toBeLessThanOrEqual(boxes[0].x)
        expect(boxes[6].right).toBeLessThanOrEqual(button.x)
        expect(boxes[0].y).toBeLessThan(button.bottom)
        expect(boxes[0].bottom).toBeGreaterThan(button.y)
      }

      const [headingLine] = await textLines(page.getByRole("heading", { level: 1 }))
      expect(headingLine.top).toBeGreaterThanOrEqual((await boxOf(header)).bottom)
      // The body clips sideways overflow, so also check what would stick out of it.
      const widths = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth])
      expect(Math.max(...widths)).toBeLessThanOrEqual(width)
    })

    test("the fill covers the line in step with --f", async ({ page }) => {
      await page.goto("/")
      const link = page.getByRole("navigation", { name: "Chapters" }).getByRole("link").first()
      const shares = await link.evaluate((element) => {
        const widthOf = (pseudo: string) => parseFloat(getComputedStyle(element, pseudo).width)
        return ["0", "0.5", "1"].map((f) => {
          element.style.setProperty("--f", f)
          return widthOf("::after") / widthOf("::before")
        })
      })
      expect(shares).toEqual([0, 0.5, 1])
    })
  })
}
