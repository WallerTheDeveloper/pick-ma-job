import { gzipSync } from "node:zlib"

import AxeBuilder from "@axe-core/playwright"
import { expect, test, type Page } from "@playwright/test"

const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
const LIME = "rgb(200, 245, 66)"
// Many of these tests wait for the scenes to settle.
test.describe.configure({ mode: "parallel" })

const SIZE_BUDGET = 300_000
const SECTION_IDS = ["story", "chat", "add", "ask", "private", "limits", "start"]
const HEADINGS = [
  "Only the jobs you'd actually take.",
  "Up to 20 jobs. Best first.",
  "Add it to Claude once.",
  "Tell Claude three things.",
  "Used for one search. Then gone.",
  "What it covers today.",
  "Only the jobs you'd actually take.",
]
const URL_FACT = "https://pickmajob.cc/mcp"
const FACTS: Record<string, string[]> = {
  story: [
    "Claude searches jobs written in languages you speak, in countries where you may work, scores each one out of 10 and shows only those at 7 or above.",
    URL_FACT,
    "No account. Nothing stored.",
    "Postings from companies' public job boards.",
    "Dropped if it isn't written in a language you speak.",
    "Dropped if you can't work there. Remote only if open to your country.",
    "Your Claude scores each job out of 10. Below 7 is dropped.",
    "Up to 20 jobs, best first. You apply on the employer's site.",
  ],
  chat: [
    "Example reply. The companies are made up.",
    "I found 4 jobs that scored 7/10 or more for you, best first.",
    "9/10 · Backend Engineer, Payments",
    "8/10 · Senior Python Developer",
    "8/10 · Platform Engineer",
    "7/10 · Backend Developer",
    "You apply on each employer's own site.",
  ],
  add: [
    URL_FACT,
    "Free plan: one custom connector.",
    "Customize → Connectors",
    "+ Add → Add custom connector",
    "Paste the URL → Continue",
    "Sign-in method: No sign-in",
    "Click Add",
    "In a chat: + → Connectors → turn on Pick Ma Job",
  ],
  ask: [
    "Then add your role and experience for sharper scores.",
    "I speak English and German",
    "Languages you speak",
    "Countries where you may work",
    "Country you live in",
    "Optional: role and experience",
  ],
  private: ["No account", "Nothing stored", "You apply on the employer's site"],
  limits: ["Companies' public job boards only.", "Mostly tech and startup companies.", "More sources are coming."],
  start: [URL_FACT, "No account. Nothing stored. Free while it's a prototype."],
}
/** Phones leave these out, as the prototype does. */
const NOTES = [
  "Example reply. The companies are made up.",
  "Free plan: one custom connector.",
  "Then add your role and experience for sharper scores.",
]

/** Waits until the scenes stop writing to the page and every fade is over. */
async function settle(page: Page) {
  await page.evaluate(async () => {
    let html = ""
    for (let still = 0; still < 15; still++) {
      await new Promise(requestAnimationFrame)
      const now = document.body.outerHTML
      if (now !== html) still = 0
      html = now
    }
  })
  await page.waitForFunction(() =>
    document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getComputedTiming().endTime === Infinity),
  )
}

/** Goes to the end of each section in turn and lets its scene settle there. */
async function visitSections(page: Page, atEnd: (id: string) => Promise<void> = async () => {}) {
  for (const id of SECTION_IDS) {
    await page.evaluate((id) => {
      const { top, height } = document.getElementById(id)!.getBoundingClientRect()
      window.scrollTo(0, window.scrollY + top + Math.max(0, height - window.innerHeight))
    }, id)
    await expect(page.locator(".chap a.on")).toHaveAttribute("href", `#${id}`)
    await settle(page)
    await atEnd(id)
  }
}

/** Scrolls to a share of the way through a chapter. */
async function scrollThrough(page: Page, id: string, share: number) {
  await page.evaluate(
    ([id, share]) => {
      const { top, height } = document.getElementById(id)!.getBoundingClientRect()
      window.scrollTo(0, window.scrollY + top + share * (height - window.innerHeight))
    },
    [id, share] as const,
  )
}

async function expectNoSidewaysScroll(page: Page, width: number) {
  // The body clips sideways overflow, so also check what would stick out of it.
  const widths = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth])
  expect(Math.max(...widths)).toBeLessThanOrEqual(width)
}

async function expectAccessible(page: Page, state: string) {
  // Text that is still fading in has too little contrast.
  await page.waitForLoadState("networkidle")
  await settle(page)
  const { violations } = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze()
  expect(violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target.join(" ")) })), state).toEqual([])
}

for (const reducedMotion of ["no-preference", "reduce"] as const) {
  test(`loads and scrolls without errors or other hosts, with reduced motion: ${reducedMotion}`, async ({ page, baseURL }) => {
    const foreign: string[] = []
    const errors: string[] = []
    page.on("request", (request) => {
      const { protocol, origin } = new URL(request.url())
      if (!["data:", "blob:"].includes(protocol) && origin !== baseURL) foreign.push(request.url())
    })
    page.on("pageerror", (error) => errors.push(error.message))
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text())
    })
    await page.emulateMedia({ reducedMotion })
    await page.goto("/", { waitUntil: "networkidle" })
    await visitSections(page)
    await page.waitForLoadState("networkidle")
    expect(foreign).toEqual([])
    expect(errors).toEqual([])
  })
}

for (const width of [1440, 1280, 768, 390, 360]) {
  test.describe(`at ${width} px`, () => {
    test.use({ viewport: { width, height: 800 } })

    test("with motion, every chapter is accessible at its end and nothing scrolls sideways", async ({ page }) => {
      await page.goto("/")
      await visitSections(page, async (id) => {
        await expectAccessible(page, id)
        await expectNoSidewaysScroll(page, width)
      })
    })

    for (const id of ["chat", "add"]) {
      test(`with motion, the ${id} chapter is accessible wherever scrolling stops`, async ({ page }) => {
        test.slow()
        await page.goto("/")
        for (let percent = 0; percent <= 100; percent += 10) {
          await scrollThrough(page, id, percent / 100)
          await expectAccessible(page, `${id} at ${percent}%`)
        }
      })
    }

    test("with reduced motion, the page is accessible and nothing is sticky or scrolls sideways", async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "reduce" })
      await page.goto("/")
      await expect(page.locator("html")).toHaveClass(/\bstill\b/)
      const positions = await page.locator("main, main *").evaluateAll((all) => all.map((el) => getComputedStyle(el).position))
      expect(positions).not.toContain("sticky")
      await expectAccessible(page, "reduced motion")
      await expectNoSidewaysScroll(page, width)
    })

    // axe needs scripts and never finishes with JavaScript off, so this takes the page's own scripts away instead.
    test("without the page's scripts, the page is accessible", async ({ page }) => {
      await page.route("/", async (route) => {
        const response = await route.fetch()
        const body = (await response.text()).replace(/<script\b[^>]*>.*?<\/script>/gs, "")
        await route.fulfill({ response, body })
      })
      await page.goto("/")
      await expect(page.locator("html")).not.toHaveClass(/\bjs\b/)
      await expectAccessible(page, "no scripts")
    })

    test("the keyboard reaches every control in order, with a lime ring and a 24 px target", async ({ page }) => {
      await page.goto("/")
      const controls = page.locator("a[href], button").filter({ visible: true })
      const count = await controls.count()
      const areas: string[] = []
      for (let i = 0; i < count; i++) {
        await page.keyboard.press("Tab")
        const focused = page.locator(":focus")
        const name = await focused.evaluate((el) => el.getAttribute("aria-label") ?? el.outerHTML)
        // In page order, with none skipped.
        expect(await focused.evaluate((el, all) => all.indexOf(el), await controls.elementHandles()), name).toBe(i)
        await expect(focused, name).toBeInViewport()
        await expect(focused, name).toHaveCSS("outline", `2px solid ${LIME}`)
        const { width, height } = (await focused.boundingBox())!
        expect.soft(Math.min(width, height), `target size of ${name}`).toBeGreaterThanOrEqual(24)
        areas.push(await focused.evaluate((el) => el.closest("header, main, footer")?.tagName ?? el.textContent!))
      }
      expect(areas.filter((area, i) => area !== areas[i - 1])).toEqual(["Skip to content", "HEADER", "MAIN", "FOOTER"])
    })

    test.describe("without JavaScript", () => {
      test.use({ javaScriptEnabled: false })

      test("every heading and fact shows, the copy buttons don't, and nothing scrolls sideways", async ({ page }) => {
        await page.goto("/")
        await expect(page.getByRole("main").getByRole("heading")).toHaveText(HEADINGS)
        for (const [id, facts] of Object.entries(FACTS)) {
          for (const fact of facts.filter((fact) => width > 600 || !NOTES.includes(fact))) {
            const element = page.locator(`#${id}`).getByText(fact).first()
            await expect(element, `${id}: ${fact}`).toBeVisible()
            // Playwright counts transparent text as visible.
            expect(await element.evaluate((el) => el.checkVisibility({ opacityProperty: true })), `${id}: ${fact}`).toBe(true)
          }
        }
        await expect(page.locator(".cbtn")).toHaveCount(4)
        await expect(page.locator(".cbtn").filter({ visible: true })).toHaveCount(0)
        await expectNoSidewaysScroll(page, width)
      })
    })
  })
}

test("the prerendered HTML holds every heading", async ({ request }) => {
  const html = await (await request.get("/")).text()
  const headings = [...html.matchAll(/<h([12])\b[^>]*>(.*?)<\/h\1>/gs)].map(([, , text]) => text.replaceAll("&#x27;", "'"))
  expect(headings).toEqual(HEADINGS)
})

test("the JS, CSS and fonts of a first visit fit the size budget", async ({ page }, testInfo) => {
  const sizes: Record<string, number> = { js: 0, css: 0, woff2: 0 }
  const bodies: Promise<void>[] = []
  page.on("response", (response) => {
    const type = new URL(response.url()).pathname.split(".").at(-1)!
    if (type in sizes) bodies.push(response.body().then((body) => void (sizes[type] += gzipSync(body).length)))
  })
  await page.goto("/", { waitUntil: "networkidle" })
  await visitSections(page)
  await Promise.all(bodies)
  const report = Object.entries(sizes).map(([type, size]) => `${type} ${(size / 1000).toFixed(1)} KB`)
  testInfo.annotations.push({ type: "gzipped size", description: report.join(", ") })
  for (const [type, size] of Object.entries(sizes)) expect(size, type).toBeGreaterThan(0)
  expect(sizes.js + sizes.css + sizes.woff2, report.join(", ")).toBeLessThanOrEqual(SIZE_BUDGET)
})
