import { expect, test, type Locator, type Page } from "@playwright/test"

const HEADINGS = {
  chat: "Up to 20 jobs. Best first.",
  add: "Add it to Claude once.",
  ask: "Tell Claude three things.",
  private: "Used for one search. Then gone.",
  limits: "What it covers today.",
}
const IDS = Object.keys(HEADINGS) as (keyof typeof HEADINGS)[]
const URL = "https://pickmajob.cc/mcp"
const MESSAGE =
  "Find me jobs. I speak English and German, I can work in Germany and the EU, and I live in Germany. I'm a backend engineer with 5 years of Python."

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

async function expectOpacity(elements: Locator, count: number, opacity: string) {
  await expect(elements).toHaveCount(count)
  for (const element of await elements.all()) await expect(element).toHaveCSS("opacity", opacity)
}

/** Checks that the element's box is inside the container's. */
async function expectInside(element: Locator, container: Locator) {
  // The scenes ease to their place, so it can take a moment.
  await expect(async () => {
    const [inner, outer] = await Promise.all([element.boundingBox(), container.boundingBox()])
    expect(inner!.y).toBeGreaterThanOrEqual(outer!.y - 1)
    expect(inner!.y + inner!.height).toBeLessThanOrEqual(outer!.y + outer!.height + 1)
  }).toPass({ timeout: 5000 })
}

/** Checks that the chapters' blocks and the chat panel, which hide what overflows them, fit their content. */
async function expectNothingClipped(page: Page) {
  for (const block of [...IDS.map((id) => page.locator(`#${id} > .pin`)), page.locator(".chat")]) {
    const hidden = await block.evaluate((element) => element.scrollHeight - element.clientHeight)
    expect(hidden, `${block}`).toBeLessThanOrEqual(1)
  }
}

/** Holds back the site's scripts, except the inline ones, until the returned function is called. */
async function holdScripts(page: Page) {
  let release = () => {}
  const released = new Promise<void>((resolve) => (release = resolve))
  await page.route("**/*.js", async (route) => {
    await released
    await route.continue()
  })
  return release
}

/** Opens the page at a chapter while its scripts are missing, so its load event may never come. */
async function openChapter(page: Page, id: string) {
  await page.goto(`/#${id}`, { waitUntil: "commit" })
  await expect(page.locator(`#${id} h2`)).toBeInViewport()
}

async function expectSetupDone(page: Page) {
  const add = page.locator("#add")
  await expectOpacity(add.locator('.scr[data-s="chat"]'), 1, "1")
  await expectOpacity(add.locator('.scr:not([data-s="chat"])'), 6, "0")
  await expectOpacity(add.locator(".menu.a2, .menu.a3"), 2, "1")
  await expect(add.locator(".tog")).toHaveCSS("background-color", "rgb(200, 245, 66)")
}

async function expectMessageDone(page: Page) {
  const ask = page.locator("#ask")
  await expect(ask.locator(".typed")).toHaveText(MESSAGE)
  await expect(ask.locator(".typed .rest").filter({ hasText: /\S/ })).toHaveCount(0)
  const parts = ask.locator(".typed [data-k]")
  await expect(parts).toHaveCount(4)
  for (const part of await parts.all()) await expect(part).toHaveCSS("text-decoration-line", "underline")
  const chips = ask.locator(".req li")
  await expect(chips).toHaveCount(4)
  for (const chip of await chips.all()) {
    const optional = (await chip.getAttribute("data-k")) === "opt"
    await expect(chip).toHaveCSS("color", optional ? "rgb(237, 239, 242)" : "rgb(200, 245, 66)")
  }
  await expect(ask.locator(".send")).toHaveCSS("background-color", "rgb(200, 245, 66)")
}

async function expectCoverageDone(page: Page, phone: boolean) {
  await expectOpacity(page.locator('#limits .tag[data-k="other"]'), 1, "1")
  // On the phone this tag would leave the drawing.
  await expectOpacity(page.locator('#limits .tag[data-k="tech"]'), 1, phone ? "0" : "1")
}

test("each chapter has one heading, an h2", async ({ page }) => {
  await page.goto("/")
  for (const id of IDS) {
    const heading = page.locator(`#${id}`).getByRole("heading")
    await expect(heading).toHaveCount(1)
    await expect(heading).toHaveText(HEADINGS[id])
    expect(await heading.evaluate((element) => [element.tagName, element.id])).toEqual(["H2", `${id}-title`])
  }
})

test("copies the message", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"])
  await page.goto("/")
  await scrollInto(page, "ask", 1)
  await page.getByRole("button", { name: "Copy message" }).click()
  await expect(page.locator("#ask").getByRole("status")).toHaveText("Copied to your clipboard.")
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(MESSAGE)
})

for (const width of [1280, 360]) {
  const phone = width <= 600

  test.describe(`at ${width} px`, () => {
    test.use({ viewport: { width, height: 800 } })

    test("the chat fills up and scrolls to its last line", async ({ page }) => {
      await page.goto("/")
      const chat = page.locator("#chat")
      await scrollInto(page, "chat", 0)
      await expect(chat.locator(".chat")).toHaveCSS("opacity", "0.15")
      await expectOpacity(chat.locator(".job"), 4, "0")
      await scrollInto(page, "chat", 1)
      await expect(chat.locator(".chat")).toHaveCSS("opacity", "1")
      await expectOpacity(chat.locator("[data-at]"), 10, "1")
      await expectInside(chat.getByText("You apply on each employer's own site."), chat.locator(".chat"))
    })

    test("the setup goes from the first step to the last", async ({ page }) => {
      await page.goto("/")
      const add = page.locator("#add")
      const shownSteps = add.locator(".steps li").filter({ visible: true })
      await scrollInto(page, "add", 0)
      await expect(add.locator(".steps li.on b")).toHaveText("Step 1")
      await expect(shownSteps).toHaveCount(phone ? 1 : 6)
      await expectOpacity(add.locator('.scr[data-s="start"]'), 1, "1")
      await scrollInto(page, "add", 1)
      await expect(add.locator(".steps li.on b")).toHaveText("Step 6")
      await expect(shownSteps).toHaveCount(phone ? 1 : 6)
      await expectSetupDone(page)
      // All in one row.
      const tops = await shownSteps.evaluateAll((items) => items.map((item) => item.getBoundingClientRect().top))
      expect(new Set(tops).size).toBe(1)
    })

    test("the message types itself", async ({ page }) => {
      await page.goto("/")
      const ask = page.locator("#ask")
      await scrollInto(page, "ask", 0)
      await expect(ask.locator(".typed .rest").first()).toHaveText("Find me jobs.")
      const heightAtStart = (await ask.locator(".typed").boundingBox())!.height
      await expect(ask.locator(".typed .done")).toHaveCount(0)
      await expect(ask.locator(".req .on")).toHaveCount(0)
      await scrollInto(page, "ask", 1)
      await expectMessageDone(page)
      expect((await ask.locator(".typed").boundingBox())!.height).toBe(heightAtStart)
    })

    test("the profile goes and the tiles come", async ({ page }) => {
      await page.goto("/")
      const section = page.locator("#private")
      await scrollInto(page, "private", 0)
      await expectOpacity(section.locator(".prof .in"), 1, "1")
      await expectOpacity(section.locator(".pvs li"), 3, "0")
      await scrollInto(page, "private", 1)
      await expectOpacity(section.locator(".prof .in"), 1, "0")
      await expectOpacity(section.locator(".gl"), 1, "1")
      await expectOpacity(section.locator(".pvs li"), 3, "1")
    })

    test("the coverage tags appear", async ({ page }) => {
      await page.goto("/")
      const tags = page.locator("#limits .tag")
      await scrollInto(page, "limits", 0)
      await expectOpacity(tags, 2, "0")
      await scrollInto(page, "limits", 1)
      await expectCoverageDone(page, phone)
    })

    test("phones leave out the notes, the label and the end of a tag", async ({ page }) => {
      await page.goto("/")
      const extras = page.locator(".hd .note, .hd .copy-l, .tag .more")
      await expect(extras).toHaveCount(5)
      await expect(extras.filter({ visible: true })).toHaveCount(phone ? 0 : 5)
    })

    for (const [id, finished, count] of [
      ["chat", ".chat [data-at]", 10],
      ["ask", ".typed .part > :first-child", 8],
      ["private", ".pvs li", 3],
    ] as const) {
      test(`a direct link to #${id} doesn't show its end before the script starts`, async ({ page }) => {
        const release = await holdScripts(page)
        await openChapter(page, id)
        const parts = page.locator(`#${id} ${finished}`)
        await expect(parts).toHaveCount(count)
        await expect(parts.filter({ visible: true })).toHaveCount(0)
        release()
        await expect(page.locator("html")).toHaveClass(/\blive\b/)
        if (id === "ask") await expect(page.locator(".typed .rest").first()).toHaveText("Find me jobs.")
        else await expectOpacity(parts, count, "0")
        await expect(page.locator(id === "chat" ? ".chat" : `#${id} ${finished}`).last()).toHaveCSS("visibility", "visible")
      })
    }

    for (const [reducedMotion, screen] of [
      ["no-preference", "start"],
      ["reduce", "chat"],
    ] as const) {
      test(`the mock-up isn't blank before the script starts, with motion "${reducedMotion}"`, async ({ page }) => {
        await page.emulateMedia({ reducedMotion })
        const release = await holdScripts(page)
        await openChapter(page, "add")
        const shown = page.locator(`#add .scr[data-s="${screen}"]`)
        const others = page.locator(`#add .scr:not([data-s="${screen}"])`)
        await expectOpacity(shown, 1, "1")
        await expectOpacity(others, 6, "0")
        if (screen === "chat") await expectSetupDone(page)
        release()
        // The scene starts from the same screen.
        await expect(shown).toHaveClass(/\bon\b/)
        await expectOpacity(shown, 1, "1")
        await expectOpacity(others, 6, "0")
      })
    }

    test("the chapters show their content if the script never loads", async ({ page }) => {
      await page.route("**/*.js", (route) => route.abort())
      await openChapter(page, "chat")
      const content = page.locator(".chat [data-at], .typed .part > :first-child, .pvs li")
      await expect(content).toHaveCount(21)
      // It waits for the script for a few seconds first.
      await expect(content.filter({ visible: true })).toHaveCount(21, { timeout: 10_000 })
      await expectOpacity(content, 21, "1")
      await expect(page.locator(".typed")).toHaveText(MESSAGE)
      await expectOpacity(page.locator('#add .scr[data-s="start"]'), 1, "1")
    })

    test("with reduced motion every chapter is at its end", async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "reduce" })
      await page.goto("/")
      await expectOpacity(page.locator("#chat [data-at]"), 10, "1")
      await expect(page.locator(".chat")).toHaveCSS("transform", "none")
      await expect(page.locator("#add .steps li").filter({ visible: true })).toHaveCount(6)
      await expectSetupDone(page)
      await expectMessageDone(page)
      await expect(page.locator(".typed .cr")).toHaveCount(0)
      await expectOpacity(page.locator(".gl, .pvs li"), 4, "1")
      await expectCoverageDone(page, phone)
      await expectNothingClipped(page)
    })

    test.describe("without JavaScript", () => {
      test.use({ javaScriptEnabled: false })

      test("the chapters show their text and their last state", async ({ page }) => {
        await page.goto("/")
        for (const id of IDS) await expect(page.locator(`#${id} h2`)).toBeVisible()
        await expectOpacity(page.locator("#chat [data-at]"), 10, "1")
        await expect(page.locator("#add .copy-row")).toHaveText(URL + "Copy")
        await expect(page.locator("#add .steps li").filter({ visible: true })).toHaveCount(6)
        await expectSetupDone(page)
        await expectMessageDone(page)
        await expectOpacity(page.locator("#private .prof .in"), 1, "1")
        await expectOpacity(page.locator("#private .pvs li"), 3, "1")
        await expect(page.locator("#limits .lim li").filter({ visible: true })).toHaveCount(3)
        await expectNothingClipped(page)
      })
    })
  })
}
