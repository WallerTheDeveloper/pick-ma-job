import AxeBuilder from "@axe-core/playwright"
import { expect, test, type Page } from "@playwright/test"

const COUNTS = {
  boards_ok: 1204,
  boards_failed: 12,
  fetched: 123456,
  added: 3456,
  updated: 789,
  unchanged: 118000,
  skipped: 11,
  embedded: 4245,
  rejected: { duplicate: 700, language_not_detected: 500 },
  removed: { dead: 12, stale: 34, over_cap: 0, rejected: 5 },
  seconds: { fetch: 5400.5, store: 60.1, embed: 1200, remove_dead: 0.5, remove_stale: 0.4, cap: 0.1 },
}

function run(id: number, changes: object = {}) {
  return {
    id,
    kind: "manual",
    status: "done",
    started_at: "2026-01-10T12:00:00Z",
    finished_at: "2026-01-10T13:51:01Z",
    duration_seconds: 6661,
    counts: COUNTS,
    error: null,
    ...changes,
  }
}

const OLD_RUNS = [
  run(6, { status: "failed", error: `RuntimeError: https://example.com/${"long".repeat(40)}` }),
  run(5, { kind: "cleanup", counts: { boards_ok: 1204, boards_failed: 2, removed: { dead: 3, stale: 4 }, seconds: 90.5 } }),
]
const NEW_RUN = { finished_at: null, counts: {} }
const QUEUED = run(7, { ...NEW_RUN, status: "queued", started_at: null, duration_seconds: null })
const RUNNING = run(7, { ...NEW_RUN, status: "running", duration_seconds: 2 })

/** Answers for the API; what it returns sets the state of run 7. */
async function mockApi(page: Page) {
  let current: object | null = null
  let runs = OLD_RUNS
  await page.route("**/api/admin/stats", (route) =>
    route.fulfill({
      json: {
        corpus: {
          total: 123456,
          cap: 200000,
          by_language: { en: 100000, de: 23000, nb: 456 },
          by_work_mode: { onsite: 100000, hybrid: 20000, remote: 3456 },
          by_ats: { greenhouse: 120000, ashby: 3456 },
        },
        boards: { active: 1216, unverified: 40, rejected: 90 },
        current_run: current,
        runs,
      },
    }),
  )
  await page.route("**/api/admin/run", (route) => {
    setRun(QUEUED, true)
    return route.fulfill({ status: 202, json: QUEUED })
  })
  function setRun(state: ReturnType<typeof run>, isActive: boolean) {
    current = isActive ? state : null
    runs = [state, ...OLD_RUNS]
  }
  return setRun
}

test("the page follows a run without a reload, and requests nothing from another host", async ({ page, baseURL }) => {
  const origin = new URL(baseURL!).origin
  const foreign: string[] = []
  const errors: string[] = []
  page.on("request", (request) => {
    const url = new URL(request.url())
    if (url.protocol.startsWith("http") && url.origin !== origin) foreign.push(request.url())
  })
  page.on("pageerror", (error) => errors.push(error.message))
  const setRun = await mockApi(page)
  await page.clock.install()

  await page.goto("/admin", { waitUntil: "networkidle" })
  await expect(page).toHaveTitle("Admin: Pick Ma Job")
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", "noindex")
  await page.getByRole("button", { name: "Run pipeline" }).click()
  await expect(page.getByRole("status")).toHaveText("Run 7 is queued.")
  await expect(page.getByRole("button", { name: "Run in progress" })).toBeDisabled()

  setRun(RUNNING, true)
  await page.clock.runFor(2_000)
  await expect(page.getByRole("status")).toHaveText("Run 7 is running.")

  setRun(run(7), false)
  await page.clock.runFor(10_000)
  await expect(page.getByRole("status")).toHaveText("Run 7 is done.")
  await expect(page.getByRole("button", { name: "Run pipeline" })).toBeEnabled()
  expect(foreign).toEqual([])
  expect(errors).toEqual([])
})

for (const width of [360, 1280]) {
  test(`has no axe violation and doesn't scroll sideways at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    const setRun = await mockApi(page)
    setRun(RUNNING, true)
    await page.goto("/admin")
    await expect(page.getByRole("heading", { name: "Run 5: cleanup" })).toBeVisible()
    // The body clips what is too wide, so the page itself never scrolls: measure the content.
    const tooWide = await page.evaluate(() =>
      [...document.querySelectorAll("body *")]
        .filter((element) => element.getBoundingClientRect().right > document.documentElement.clientWidth)
        .map((element) => element.outerHTML.slice(0, 100)),
    )
    expect(tooWide).toEqual([])
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  })
}
