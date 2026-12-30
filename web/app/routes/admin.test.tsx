import { StrictMode } from "react"

import { act, fireEvent, render, screen, within } from "@testing-library/react"

import type { Run, Stats } from "@/admin/stats"
import Admin, { meta } from "@/routes/admin"

function run(id: number, changes: Partial<Run> = {}): Run {
  return {
    id,
    kind: "manual",
    status: "done",
    started_at: "2026-01-10T12:00:00Z",
    finished_at: "2026-01-10T12:01:30Z",
    duration_seconds: 90,
    counts: {},
    error: null,
    ...changes,
  }
}

const QUEUED = run(7, { status: "queued", started_at: null, finished_at: null, duration_seconds: null })
const RUNNING = run(7, { status: "running", finished_at: null, duration_seconds: 3 })

function stats(changes: Partial<Stats> = {}): Stats {
  return {
    corpus: {
      total: 12345,
      cap: 200000,
      by_language: { en: 12000, de: 345 },
      by_work_mode: { onsite: 12345, hybrid: 0, remote: 0 },
      by_ats: { greenhouse: 12345, ashby: 0 },
    },
    boards: { active: 31, unverified: 4, rejected: 5 },
    current_run: null,
    runs: [],
    ...changes,
  }
}

const active = (current: Run) => stats({ current_run: current, runs: [current] })

type Answer = Response | Error | Promise<Response>
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

let answers: Answer[]
let requests: { method: string; path: string; signal: AbortSignal }[]

beforeEach(() => {
  vi.useFakeTimers()
  answers = []
  requests = []
  vi.stubGlobal("fetch", (path: string, init: RequestInit) => {
    requests.push({ method: init.method ?? "GET", path, signal: init.signal! })
    const answer = answers.shift()
    if (!answer) throw new Error("unexpected request")
    return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer)
  })
})

afterEach(() => {
  // So that no test hides an unexpected request, which the page only reports as a failed one.
  expect(answers).toEqual([])
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const button = () => screen.getByRole("button", { name: /^(Run pipeline|Run in progress|Starting…)$/ })

async function open(...next: Answer[]) {
  answers.push(...next)
  const page = render(<Admin />)
  await pass(0)
  return page
}

async function press(...next: Answer[]) {
  answers.push(...next)
  fireEvent.click(button())
  await pass(0)
}

async function setHidden(hidden: boolean) {
  vi.spyOn(document, "hidden", "get").mockReturnValue(hidden)
  fireEvent(document, new Event("visibilitychange"))
  await pass(0)
}

test("has its own title and stays out of search engines", () => {
  expect(meta()).toEqual([{ title: "Admin: Pick Ma Job" }, { name: "robots", content: "noindex" }])
})

test("shows the counts, and doesn't poll without an active run", async () => {
  await open(json(stats()))
  const main = screen.getByRole("main")
  expect(main).toHaveAttribute("id", "main")
  expect(main).toHaveTextContent("12,345 of at most 200,000")
  expect(main).toHaveTextContent("English12,000German345")
  expect(main).toHaveTextContent("On-site12,345Hybrid0Remote0")
  expect(main).toHaveTextContent("Greenhouse12,345Ashby0")
  expect(main).toHaveTextContent("Active31Unverified4Rejected5")
  expect(main).toHaveTextContent("No runs yet")
  expect(button()).toBeEnabled()
  await pass(60_000)
  expect(requests).toHaveLength(1)
})

test("shows runs of both kinds with every count, also one it doesn't know", async () => {
  const counts = { new_thing: 8, seconds: { fetch: 60.5, store: 5 }, removed: { over_cap: 1200, dead: 3 }, boards_ok: 2 }
  await open(
    json(
      stats({
        runs: [
          run(3, { status: "failed", error: "RuntimeError: boom", counts }),
          run(2, { kind: "cleanup", counts: { seconds: 3700, removed: {} } }),
          run(1, { status: "queued", started_at: null, finished_at: null, duration_seconds: null }),
        ],
      }),
    ),
  )
  const [failed, cleanup, queued] = within(screen.getByRole("list")).getAllByRole("listitem")
  expect(failed).toHaveTextContent("Run 3: manualFailed")
  expect(failed).toHaveTextContent("1 min 30 s")
  expect(failed).toHaveTextContent("RuntimeError: boom")
  expect(failed).toHaveTextContent(
    "Boards fetched2Removed1,203over cap 1,200, dead 3Time1 min 6 sfetch 1 min 1 s, store 5 sNew thing8",
  )
  expect(failed.querySelector("time")).toHaveAttribute("datetime", "2026-01-10T12:00:00Z")
  expect(cleanup).toHaveTextContent("Run 2: cleanupDone")
  expect(cleanup).toHaveTextContent("Removed0Time1 h 1 min")
  expect(queued).toHaveTextContent("QueuedNot started")
  expect(screen.getByRole("status")).toHaveTextContent("Run 3 failed.")
})

test("follows a run from the press to its end", async () => {
  await open(json(stats()))
  await press(json(QUEUED, 202), json(active(QUEUED)))
  expect(requests.map(({ method, path }) => `${method} ${path}`)).toEqual([
    "GET /api/admin/stats",
    "POST /api/admin/run",
    "GET /api/admin/stats",
  ])
  expect(button()).toBeDisabled()
  expect(button()).toHaveTextContent("Run in progress")
  expect(screen.getByRole("status")).toHaveTextContent("Run 7 is queued.")

  answers.push(json(active(RUNNING)))
  await pass(2_000)
  expect(screen.getByRole("status")).toHaveTextContent("Run 7 is running.")

  await pass(9_999)
  expect(requests).toHaveLength(4)
  answers.push(json(stats({ runs: [run(7)] })))
  await pass(1)
  expect(screen.getByRole("status")).toHaveTextContent("Run 7 is done.")
  expect(button()).toBeEnabled()
  expect(button()).toHaveTextContent("Run pipeline")
  await pass(60_000)
  expect(requests).toHaveLength(5)
})

test("a second press while the first is under way does nothing", async () => {
  let respond!: (response: Response) => void
  await open(json(stats()))
  await press(new Promise((resolve) => (respond = resolve)))
  expect(button()).toBeDisabled()
  fireEvent.click(button())
  await setHidden(false)
  expect(requests).toHaveLength(2)
  answers.push(json(active(QUEUED)))
  respond(json(QUEUED, 202))
  await pass(0)
  expect(requests).toHaveLength(3)
})

test("keeps polling for the started run if the request after the press fails", async () => {
  await open(json(stats()))
  await press(json(QUEUED, 202), new TypeError("offline"))
  expect(button()).toHaveTextContent("Run in progress")
  answers.push(json(active(RUNNING)))
  await pass(2_000)
  expect(screen.queryByRole("alert")).toBeNull()
  expect(screen.getByRole("status")).toHaveTextContent("Run 7 is running.")
})

test("shows the active run if one was started elsewhere", async () => {
  await open(json(stats()))
  await press(json({}, 409), json(active(RUNNING)))
  expect(screen.getByRole("alert")).toHaveTextContent("A run was already in progress")
  expect(screen.getByRole("status")).toHaveTextContent("Run 7 is running.")
  expect(button()).toBeDisabled()
  answers.push(json(active(RUNNING)))
  await pass(10_000)
  expect(screen.queryByRole("alert")).toBeNull()
})

test("says that a run couldn't be started, and lets the user press again", async () => {
  await open(json(stats()))
  await press(json({}, 500), json(stats({ runs: [run(7, { status: "failed", error: "OSError" })] })))
  expect(screen.getByRole("alert")).toHaveTextContent("The run couldn't be started (HTTP 500).")
  expect(screen.getByRole("list")).toHaveTextContent("OSError")
  expect(button()).toBeEnabled()
})

test.each([
  ["a network error", () => new TypeError("offline")],
  ["an error status", () => json({}, 502)],
  ["something other than JSON", () => new Response("<html>")],
])("keeps the last numbers after %s, and recovers with the next poll", async (_, failure) => {
  await open(json(active(RUNNING)))
  answers.push(failure())
  await pass(10_000)
  expect(screen.getByRole("alert")).toHaveTextContent("The numbers couldn't be loaded")
  expect(screen.getByRole("main")).toHaveTextContent("12,345 of at most")
  answers.push(json(active(RUNNING)))
  await pass(10_000)
  expect(screen.queryByRole("alert")).toBeNull()
})

test("recovers from a failed first request with Try again", async () => {
  await open(json({}, 502))
  expect(screen.getByRole("alert")).toHaveTextContent("The numbers couldn't be loaded (HTTP 502).")
  expect(button()).toBeDisabled()
  answers.push(json(stats()))
  fireEvent.click(screen.getByRole("button", { name: "Try again" }))
  await pass(0)
  expect(screen.queryByRole("alert")).toBeNull()
  expect(button()).toBeEnabled()
})

test("polls only while the tab is visible, and refreshes when it becomes visible", async () => {
  await open(json(active(RUNNING)))
  await setHidden(true)
  await pass(60_000)
  expect(requests).toHaveLength(1)
  answers.push(json(stats()))
  await setHidden(false)
  expect(requests).toHaveLength(2)
  expect(button()).toBeEnabled()
})

test("never overlaps requests, and gives up on one that doesn't end", async () => {
  await open(json(active(RUNNING)))
  answers.push(new Promise(() => {}))
  await pass(10_000)
  await setHidden(false)
  await pass(29_999)
  expect(requests).toHaveLength(2)
  expect(requests[1].signal.aborted).toBe(false)
  await pass(1)
  expect(requests[1].signal.aborted).toBe(true)
})

test("aborts its request on unmount and stops for good, also after StrictMode's double mount", async () => {
  answers.push(new Promise(() => {}), new Promise(() => {}))
  const { unmount } = render(
    <StrictMode>
      <Admin />
    </StrictMode>,
  )
  expect(requests.map(({ signal }) => signal.aborted)).toEqual([true, false])
  unmount()
  expect(requests[1].signal.aborted).toBe(true)
  await setHidden(false)
  await pass(60_000)
  expect(requests).toHaveLength(2)
})
