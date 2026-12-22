import { expect, test, type Locator } from "@playwright/test"

const SIZES = [
  { width: 1280, height: 800, gap: 32, urlSize: "20px", lineSize: "20px" },
  { width: 768, height: 1024, gap: 32, urlSize: "20px", lineSize: "20px" },
  { width: 390, height: 844, gap: 24, urlSize: "16px", lineSize: "17px" },
  { width: 360, height: 740, gap: 24, urlSize: "15px", lineSize: "17px" },
]

async function boxOf(element: Locator) {
  const { x, y, width, height } = (await element.boundingBox())!
  return { left: x, top: y, width, height, right: x + width, bottom: y + height }
}

/** How many lines the element's text takes. */
function lineCount(element: Locator) {
  return element.evaluate((node) => {
    const range = document.createRange()
    range.selectNodeContents(node)
    return new Set([...range.getClientRects()].map(({ top }) => Math.round(top))).size
  })
}

/** Where the element's text ends, which can be outside its box. */
function textRight(element: Locator) {
  return element.evaluate((node) => {
    const range = document.createRange()
    range.selectNodeContents(node)
    return range.getBoundingClientRect().right
  })
}

for (const { width, height, gap, urlSize, lineSize } of SIZES) {
  test.describe(`at ${width} px`, () => {
    test.use({ viewport: { width, height } })

    test("the start section is centred, with equal gaps around the field", async ({ page }) => {
      await page.goto("/")
      await page.evaluate(() => document.fonts.ready)
      const start = page.locator("#start")
      await start.scrollIntoViewIfNeeded()
      const url = start.locator("code")
      const line = start.getByText("No account. Nothing stored. Free while it's a prototype.")
      const parts = [
        start.getByRole("heading", { level: 2, name: "Only the jobs you'd actually take." }),
        start.getByText("Connector URL"),
        start.locator(".copy-row"),
        start.getByRole("link", { name: "See the six steps" }),
        line,
      ]
      const [heading, label, field, button, lineBox] = await Promise.all(parts.map(boxOf))

      for (const box of [heading, label, field, button, lineBox]) {
        expect((box.left + box.right) / 2).toBeCloseTo(width / 2, 0)
      }
      expect(label.top - heading.bottom).toBeCloseTo(gap, 0)
      expect(button.top - field.bottom).toBeCloseTo(gap, 0)
      expect(field.width).toBeCloseTo(heading.width, 0)
      expect(field.height).toBeCloseTo(64, 0)
      expect(button.height).toBeCloseTo(52, 0)

      await expect(url).toHaveCSS("font-size", urlSize)
      expect(await lineCount(url)).toBe(1)
      await expect(line).toHaveCSS("font-size", lineSize)
      await expect(line).toHaveCSS("color", "rgb(237, 239, 242)")
      if (width > 600) expect(await lineCount(line)).toBe(1)
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
    })

    test("the copied message fits between the field and the button, and moves neither", async ({ page, context }) => {
      await context.grantPermissions(["clipboard-read", "clipboard-write"])
      await page.goto("/")
      const start = page.locator("#start")
      const button = start.getByRole("link", { name: "See the six steps" })
      const copy = start.getByRole("button")
      await copy.scrollIntoViewIfNeeded()
      const offset = async () => (await boxOf(button)).top - (await boxOf(start)).top
      const before = await offset()

      await copy.click()
      const status = start.getByRole("status")
      await expect(status).toHaveText("Copied to your clipboard.")
      const [message, field, link] = await Promise.all([status, start.locator(".copy-row"), button].map(boxOf))
      expect(message.top).toBeGreaterThanOrEqual(field.bottom)
      expect(message.bottom).toBeLessThanOrEqual(link.top)
      expect(await offset()).toBeCloseTo(before, 1)
      await expect(copy).toHaveText("Copied")
      const url = start.locator("code")
      expect(await lineCount(url)).toBe(1)
      const [urlRight, copyBox] = await Promise.all([textRight(url), boxOf(copy)])
      expect(urlRight).toBeLessThan(copyBox.left)
      expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("https://pickmajob.cc/mcp")
    })
  })
}

// The section's CSS holds the footer's height for one, two and three rows of items.
test("the start section and the footer fill one screen, however the footer wraps", async ({ page }) => {
  await page.goto("/")
  const footer = page.getByRole("contentinfo")
  const heights = new Set<number>()
  for (const width of [1280, 768, 640, 550, 460, 390, 360]) {
    await page.setViewportSize({ width, height: 900 })
    const [section, footerBox] = await Promise.all([boxOf(page.locator("#start")), boxOf(footer)])
    expect(footerBox.top, `${width}`).toBeCloseTo(section.bottom, 0)
    expect(Math.abs(footerBox.bottom - section.top - 900), `${width}`).toBeLessThanOrEqual(1)
    heights.add(Math.round(footerBox.height))
  }
  expect(heights.size).toBe(3)
})

test("the button leads to the setup steps", async ({ page }) => {
  await page.goto("/")
  await page.locator("#start").getByRole("link", { name: "See the six steps" }).click()
  await expect(page).toHaveURL(/#add$/)
  await expect(page.getByRole("heading", { name: "Add it to Claude once." })).toBeInViewport()
})
