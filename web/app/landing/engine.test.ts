import { startLanding, type Scene } from "@/landing/engine"

const VIEWPORT = 1000
const root = document.documentElement

/** The frames that the engine asked for and that haven't run. */
let frames: Map<number, FrameRequestCallback>
let stop: (() => void) | undefined

function runFrame() {
  const pending = [...frames.values()]
  frames.clear()
  pending.forEach((callback) => callback(0))
}

function runAllFrames() {
  for (let i = 0; frames.size > 0; i++) {
    if (i > 500) throw new Error("The engine never stops asking for frames")
    runFrame()
  }
}

function setFonts(ready: Promise<unknown> | undefined) {
  Object.defineProperty(document, "fonts", { configurable: true, value: ready && { ready } })
}

/** A page of chapters with the given heights and then a start section, scrolled to `scrollY`. */
function buildPage(heights: number[], scrollY = 0) {
  const page = { scrollY }
  const tops = [...heights, 0].map((_, i) => heights.slice(0, i).reduce((sum, height) => sum + height, 0))
  const sections = tops.map((top, i) => {
    const section = document.createElement("section")
    section.getBoundingClientRect = () => new DOMRect(0, top - page.scrollY, 100, heights[i] ?? VIEWPORT)
    return section
  })
  const links = sections.map((_, i) => {
    const link = document.createElement("a")
    link.dataset.n = `Name ${i}`
    return link
  })
  const chapterName = document.createElement("span")
  const log: string[] = []
  const scenes = heights.map((_, i) => ({
    measure: vi.fn<Scene["measure"]>(() => void log.push(`measure ${i}`)),
    render: vi.fn<Scene["render"]>(() => void log.push(`render ${i}`)),
  }))

  return {
    scenes,
    log,
    start() {
      stop = startLanding({ chapters: sections.slice(0, -1), start: sections.at(-1)!, links, chapterName }, scenes)
      return stop
    },
    scrollTo(y: number) {
      page.scrollY = y
      window.dispatchEvent(new Event("scroll"))
    },
    rendered: (i: number) => scenes[i].render.mock.calls.map(([p]) => p),
    clear() {
      log.length = 0
      scenes.forEach(({ measure, render }) => [measure, render].forEach((mock) => mock.mockClear()))
    },
    header: () => ({
      fills: links.map((link) => Number(link.style.getPropertyValue("--f"))),
      on: links.flatMap((link, i) => (link.classList.contains("on") ? [i] : [])),
      name: chapterName.textContent,
    }),
  }
}

beforeEach(() => {
  frames = new Map()
  let lastId = 0
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.set(++lastId, callback)
    return lastId
  })
  vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id))
  vi.stubGlobal("innerHeight", VIEWPORT)
  setFonts(undefined)
  root.className = "js motion"
})

afterEach(() => {
  stop?.()
  stop = undefined
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  Reflect.deleteProperty(document, "fonts")
  root.className = ""
})

describe("with motion", () => {
  test("starts by measuring every scene and rendering it at its own progress, before and after `live`", () => {
    const page = buildPage([3000, 3000, 3000], 4000)
    page.start()
    const round = ["measure 0", "measure 1", "measure 2", "render 0", "render 1", "render 2"]
    expect(page.log).toEqual([...round, ...round])
    expect([0, 1, 2].map(page.rendered)).toEqual([
      [1, 1],
      [0.5, 0.5],
      [0, 0],
    ])
    runAllFrames()
    expect(page.log).toHaveLength(12)
  })

  test("renders before the CSS's stand-in ends, and measures again after it", () => {
    const page = buildPage([3000])
    const log: string[] = []
    const logWith = (name: string) => () => void log.push(`${name}, ${root.classList.contains("live") ? "live" : "waiting"}`)
    page.scenes[0].measure.mockImplementation(logWith("measure"))
    page.scenes[0].render.mockImplementation(logWith("render"))
    page.start()
    expect(log).toEqual(["measure, waiting", "render, waiting", "measure, live", "render, live"])
  })

  test("eases to the target, ends exactly on it and then rests", () => {
    const page = buildPage([3000])
    page.start()
    page.clear()

    page.scrollTo(2000)
    expect(page.rendered(0)).toEqual([])
    runFrame()
    runFrame()
    runFrame()
    const [first, second, third] = page.rendered(0)
    expect(first).toBeCloseTo(0.14, 12)
    expect(second).toBeCloseTo(0.2604, 12)
    expect(third).toBeCloseTo(0.363944, 12)

    runAllFrames()
    const values = page.rendered(0)
    // 0.86^51 is the last gap above 0.0004, so the 52nd frame snaps.
    expect(values).toHaveLength(52)
    expect(values.at(-1)).toBe(1)
    expect(values.at(-2)).toBeCloseTo(1 - 0.86 ** 51, 12)
  })

  test("asks for one frame however many scroll events come before it", () => {
    const page = buildPage([3000])
    page.start()
    page.scrollTo(10)
    page.scrollTo(20)
    expect(frames.size).toBe(1)
  })

  test("doesn't render a chapter that didn't move", () => {
    const page = buildPage([3000, 3000, 3000])
    page.start()
    page.clear()
    page.scrollTo(1000)
    runAllFrames()
    expect(page.rendered(0).at(-1)).toBe(0.5)
    expect(page.rendered(1)).toEqual([])
    expect(page.rendered(2)).toEqual([])
  })

  test.each([
    { chapter: "taller, above", heights: [500, 3000], scrollY: 0, progress: 0 },
    { chapter: "taller, a quarter through", heights: [500, 3000], scrollY: 1000, progress: 0.25 },
    { chapter: "taller, past", heights: [500, 3000], scrollY: 3000, progress: 1 },
    { chapter: "as tall as the viewport, top at half", heights: [500, 1000], scrollY: 0, progress: 0 },
    { chapter: "as tall as the viewport, top above half", heights: [500, 1000], scrollY: 1, progress: 1 },
    { chapter: "shorter, top above half", heights: [500, 800], scrollY: 1, progress: 1 },
  ])("gives the progress of a chapter: $chapter", ({ heights, scrollY, progress }) => {
    const page = buildPage(heights, scrollY)
    page.start()
    expect(page.rendered(1)).toEqual([progress, progress])
  })

  test("shows the active chapter in the header, at its target progress", () => {
    const page = buildPage([3000, 3000, 3000])
    page.start()
    expect(page.header()).toEqual({ fills: [0, 0, 0, 0], on: [0], name: "Name 0" })

    // One frame: the scene is still easing, but the bar is already at the target.
    page.scrollTo(4000)
    runFrame()
    expect(page.header()).toEqual({ fills: [1, 0.5, 0, 0], on: [1], name: "Name 1" })
  })

  test("changes the active chapter when its top reaches half the viewport", () => {
    const page = buildPage([3000, 3000])
    page.start()
    page.scrollTo(2499)
    runFrame()
    expect(page.header().on).toEqual([0])
    page.scrollTo(2500)
    runFrame()
    expect(page.header()).toEqual({ fills: [1, 0, 0], on: [1], name: "Name 1" })
  })

  test("shows the start section as full", () => {
    const page = buildPage([3000, 3000], 6000)
    page.start()
    expect(page.header()).toEqual({ fills: [1, 1, 1], on: [2], name: "Name 2" })
  })

  test("measures and renders again on resize and once the fonts load", async () => {
    let loadFonts = () => {}
    setFonts(new Promise<void>((resolve) => (loadFonts = resolve)))
    const page = buildPage([3000], 1000)
    page.start()
    page.clear()

    window.dispatchEvent(new Event("resize"))
    expect(page.log).toEqual(["measure 0", "render 0"])
    expect(page.rendered(0)).toEqual([0.5])
    page.clear()

    loadFonts()
    await document.fonts.ready
    expect(page.log).toEqual(["measure 0", "render 0"])
    expect(page.rendered(0)).toEqual([0.5])
  })
})

test("follows a resize that doesn't scroll the page", () => {
  const page = buildPage([3000], 500)
  page.start()
  runAllFrames()
  expect(page.header().fills).toEqual([0.25, 0])
  page.clear()

  // 500 of the 1000 px that are left to scroll.
  vi.stubGlobal("innerHeight", 2000)
  window.dispatchEvent(new Event("resize"))
  expect(page.header().fills).toEqual([0.5, 0])
  expect(page.rendered(0)).toEqual([0.25])
  runFrame()
  expect(page.rendered(0)[1]).toBeCloseTo(0.285, 12)
  runAllFrames()
  expect(page.rendered(0).at(-1)).toBe(0.5)
})

test("with reduced motion, keeps every scene at its end and only updates the header", () => {
  root.className = "js still"
  const page = buildPage([1000, 1000, 1000])
  page.start()
  expect([0, 1, 2].map(page.rendered)).toEqual(Array(3).fill([1, 1]))
  expect(page.header()).toEqual({ fills: [1, 0, 0, 0], on: [0], name: "Name 0" })

  window.dispatchEvent(new Event("resize"))
  expect([0, 1, 2].map(page.rendered)).toEqual(Array(3).fill([1, 1, 1]))
  page.clear()

  page.scrollTo(1000)
  runAllFrames()
  expect(page.log).toEqual([])
  expect(page.header()).toEqual({ fills: [1, 1, 0, 0], on: [1], name: "Name 1" })
})

test("the cleanup stops everything", async () => {
  let loadFonts = () => {}
  setFonts(new Promise<void>((resolve) => (loadFonts = resolve)))
  const page = buildPage([3000])
  const cleanup = page.start()
  page.scrollTo(1000)
  expect(frames.size).toBe(1)
  page.clear()

  cleanup()
  expect(frames.size).toBe(0)
  page.scrollTo(2000)
  expect(frames.size).toBe(0)
  window.dispatchEvent(new Event("resize"))
  loadFonts()
  await document.fonts.ready
  expect(page.log).toEqual([])
})

test("listens to scrolling passively", () => {
  const add = vi.spyOn(window, "addEventListener")
  buildPage([3000]).start()
  expect(add).toHaveBeenCalledWith("scroll", expect.any(Function), { passive: true })
})

test("starts in a browser without document.fonts", () => {
  expect(document.fonts).toBeUndefined()
  const page = buildPage([3000], 1000)
  page.start()
  expect(page.rendered(0)).toEqual([0.5, 0.5])
})
