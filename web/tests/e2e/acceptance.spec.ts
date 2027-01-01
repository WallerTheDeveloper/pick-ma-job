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

/**
 * Scrolls the window through a chapter and returns the texts of the elements that never show whole.
 * Playwright's own scrolling would also scroll a box that clips its content, which a visitor can't do.
 */
async function unreadable(page: Page, id: string, selector: string) {
  return page.evaluate(
    async ([id, selector]) => {
      const chapter = document.getElementById(id)!
      const left = new Set(chapter.querySelectorAll(selector))
      const top = window.scrollY + chapter.getBoundingClientRect().top
      for (let y = 0; y <= chapter.offsetHeight; y += 50) {
        window.scrollTo(0, top + y)
        await new Promise(requestAnimationFrame)
        for (const element of left) {
          const rect = element.getBoundingClientRect()
          const x = rect.left + rect.width / 2
          const ends = [rect.top + 2, rect.bottom - 2].map((y) => document.elementFromPoint(x, y))
          if (rect.height > 0 && ends.every((end) => element.contains(end))) left.delete(element)
        }
      }
      return [...left].map((element) => element.textContent)
    },
    [id, selector] as const,
  )
}

/** The sizes of the parts that change when the wait for the script is over. */
function waitingSizes(page: Page) {
  return page
    .locator("#story, #chat, #add, #story > .pin, #chat > .pin, #add > .pin, .hero, .chat, #add .mock, .steps")
    .evaluateAll((all) => all.map((element) => [element.className, element.clientHeight]))
}

for (const [width, height] of [
  [1280, 800],
  [768, 800],
  [390, 800],
  [340, 800],
  [568, 320],
]) {
  test.describe(`when the page script is missing, at ${width} x ${height} px`, () => {
    test.use({ viewport: { width, height } })

    test("the whole chat reply and every step can be read after the wait", async ({ page }) => {
      await page.route("**/*.js", (route) => route.abort())
      await page.goto("/#chat", { waitUntil: "commit" })
      await expect(page.locator("html")).toHaveClass(/\bmotion\b/)
      const shownSteps = (id: string) => page.locator(`#${id} .steps li`).filter({ visible: true })
      await expect(shownSteps("story")).toHaveCount(width < 900 ? 1 : 5)
      await expect(shownSteps("add")).toHaveCount(width < 900 ? 1 : 6)
      await expect(page.locator(".chat")).toBeVisible({ timeout: 10_000 })
      await expect(shownSteps("story")).toHaveCount(5)
      await expect(shownSteps("add")).toHaveCount(6)
      await expect(page.locator("#chat .cin > *")).toHaveCount(7)
      expect(await unreadable(page, "story", "h1, .lede, .sub, .steps li")).toEqual([])
      expect(await unreadable(page, "chat", ".cin > *")).toEqual([])
      expect(await unreadable(page, "add", "h2, .steps li")).toEqual([])
      await expectNoSidewaysScroll(page, width)
    })

    for (const fonts of ["loaded", "still loading"] as const) {
      test(`a script that starts after the wait runs the scenes as usual, with the fonts ${fonts}`, async ({ page }) => {
        /** The layout that the scenes leave at the end of the chapters. */
        const sceneEnds = async () => {
          const ends: unknown[] = []
          for (const id of ["story", "chat", "add"]) {
            await scrollThrough(page, id, 1)
            await settle(page)
            ends.push(
              await page.locator(`#${id}`).evaluate((chapter) =>
                [...chapter.querySelectorAll(".pin, .tag, .chat, .cin, .mock, .cur, .steps li")].map((element) => {
                  const { top, height } = element.getBoundingClientRect()
                  return [element.className, Math.round(top), Math.round(height)]
                }),
              ),
            )
          }
          return ends
        }
        // A page whose fonts never arrive doesn't get to `load`.
        if (fonts === "still loading") await page.route("**/*.woff2", () => {})
        const open = async () => {
          await page.goto("/", { waitUntil: "commit" })
          await expect(page.locator("#start")).toBeAttached()
          if (fonts === "loaded") await page.evaluate(() => document.fonts.ready)
        }
        await open()
        await expect(page.locator("html")).toHaveClass(/\blive\b/)
        const sizesAtStart = await waitingSizes(page)
        const inTime = await sceneEnds()

        let release = () => {}
        const released = new Promise<void>((resolve) => (release = resolve))
        await page.route("**/*.js", async (route) => {
          await released
          await route.continue()
        })
        // Otherwise this is a reload, which starts from the last scroll position.
        await page.goto("about:blank")
        await open()
        // So that nothing moves when the script starts in time.
        expect(await waitingSizes(page)).toEqual(sizesAtStart)
        await expect(page.locator(".chat")).toBeVisible({ timeout: 10_000 })
        await expect(page.locator("html")).not.toHaveClass(/\blive\b/)
        release()
        await expect(page.locator("html")).toHaveClass(/\blive\b/)
        expect(await sceneEnds()).toEqual(inTime)
        expect(await page.evaluate(() => document.fonts.status)).toBe(fonts === "loaded" ? "loaded" : "loading")
      })
    }
  })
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
