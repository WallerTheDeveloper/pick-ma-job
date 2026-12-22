import { createElement } from "react"

import { render } from "@testing-library/react"

import { FilterChapter } from "@/landing/chapters/filter"
import { createFilterScene } from "@/landing/scenes/filter"

const root = document.documentElement
const STAGE_HEIGHT = 800
const WIDE = 1280
const PHONE = 360

interface Layout {
  width: number
  hero: DOMRect
  stepsTop: number
  tagWidth: number
}

/** The chapter's elements at the given sizes: happy-dom has no layout. Change `layout` to resize. */
function setUp(initial: Partial<Layout> = {}) {
  const layout: Layout = { width: WIDE, hero: new DOMRect(64, 104, 300, 300), stepsTop: 700, tagWidth: 100, ...initial }
  const { container } = render(createElement(FilterChapter, { headingId: "title" }))
  const all = <T extends HTMLElement>(selector: string) => [...container.querySelectorAll<T>(selector)]
  const [stage] = all(".stage")
  const [stepList] = all(".steps")
  stage.getBoundingClientRect = () => new DOMRect(0, 0, layout.width, STAGE_HEIGHT)
  stepList.getBoundingClientRect = () => new DOMRect(0, layout.stepsTop, layout.width, STAGE_HEIGHT - layout.stepsTop)
  for (const child of all(".hero > *")) child.getBoundingClientRect = () => layout.hero
  const tags = all(".tag")
  for (const tag of tags) {
    Object.defineProperty(tag, "offsetWidth", { get: () => layout.tagWidth })
    Object.defineProperty(tag, "offsetHeight", { value: 27 })
  }

  const scene = createFilterScene(container)
  return {
    layout,
    scene,
    steps: all(".steps li"),
    hint: all(".hint")[0],
    opacities: () => Object.fromEntries(tags.map((tag) => [tag.dataset.k, tag.style.opacity])),
    show(p: number) {
      scene.measure()
      scene.render(p)
    },
  }
}

/** Gives every canvas a 2D context that does nothing, and returns its `drawImage`. */
function stubContext() {
  const drawImage = vi.fn()
  const nothing = () => {}
  const context = {
    drawImage,
    createRadialGradient: () => ({ addColorStop: nothing }),
    ...Object.fromEntries(
      ["setTransform", "clearRect", "fillRect", "beginPath", "closePath", "moveTo", "lineTo", "fill", "stroke"].map(
        (method) => [method, nothing],
      ),
    ),
  }
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context as unknown as null)
  return drawImage
}

beforeEach(() => {
  root.className = "js motion"
})

afterEach(() => {
  vi.restoreAllMocks()
  root.className = ""
})

describe("the steps", () => {
  test.each([
    [0, "Job boards"],
    [0.5, "Fit"],
    [1, "Your chat"],
  ])("at progress %s the active step is %s", (p, name) => {
    const { show, steps } = setUp()
    show(p)
    expect(steps.filter((step) => step.classList.contains("on")).map((step) => step.querySelector("b")!.textContent)).toEqual([
      name,
    ])
  })

  test("fill up one after the other", () => {
    const { show, steps } = setUp()
    const fills = () => steps.map((step) => Number(step.style.getPropertyValue("--f")))
    show(0)
    expect(fills()).toEqual([0.111, 0, 0, 0, 0])
    show(0.5)
    expect(fills().slice(0, 3)).toEqual([1, 1, 1])
    expect(fills()[3]).toBeGreaterThan(0)
    expect(fills()[3]).toBeLessThan(1)
    expect(fills()[4]).toBe(0)
    show(1)
    expect(fills()).toEqual([1, 1, 1, 1, 1])
  })

  test("are left to the CSS with reduced motion", () => {
    root.className = "js still"
    const { show, steps } = setUp()
    show(1)
    expect(steps.map((step) => step.style.getPropertyValue("--f"))).toEqual(["", "", "", "", ""])
  })
})

test("the hint goes once the page scrolls", () => {
  const { show, hint } = setUp()
  show(0)
  expect(hint.style.opacity).toBe("1")
  show(0.1)
  expect(hint.style.opacity).toBe("0")
})

describe("the tags", () => {
  const HIDDEN = { src: "0.00", g0: "0.00", g1: "0.00", g2: "0.00", out: "0.00" }

  test("follow the postings from the job boards to the chat", () => {
    const { show, opacities } = setUp()
    show(0)
    expect(opacities()).toMatchObject({ g0: "1.00", out: "0.00" })
    show(1)
    expect(opacities()).toMatchObject({ src: "0.00", g2: "1.00", out: "1.00" })
  })

  test("hide where they would cover the hero", () => {
    // On a wide stage only the hero's right edge moves the scene, so its height changes nothing else.
    const { layout, show, opacities } = setUp({ hero: new DOMRect(64, 104, 600, 1) })
    show(1)
    expect(opacities()).toMatchObject({ g0: "1.00", g2: "1.00" })
    layout.hero = new DOMRect(64, 104, 600, 500)
    show(1)
    expect(opacities()).toMatchObject({ g0: "0.00", g2: "1.00" })
  })

  test("hide where they would cover the steps", () => {
    const { layout, show, opacities } = setUp()
    show(1)
    expect(opacities().g2).toBe("1.00")
    layout.stepsTop = 80
    show(1)
    expect(opacities()).toEqual(HIDDEN)
  })

  test("hide where they would leave the stage", () => {
    const { layout, show, opacities } = setUp()
    layout.tagWidth = WIDE
    show(1)
    expect(opacities()).toEqual(HIDDEN)
  })
})

test("rebuilds the postings when the width crosses 900 px", () => {
  const drawImage = stubContext()
  const { layout, show } = setUp()
  // At the start every posting is still moving, so each one is a dot.
  const dots = () => {
    drawImage.mockClear()
    show(0)
    return drawImage.mock.calls.length
  }
  expect(dots()).toBe(12 * 22 * 6)
  layout.width = PHONE
  expect(dots()).toBe(8 * 14 * 5)
  layout.width = 899
  expect(dots()).toBe(8 * 14 * 5)
  layout.width = 900
  expect(dots()).toBe(12 * 22 * 6)
})

test("still updates the steps and the tags without a 2D context", () => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null)
  const { show, steps, opacities } = setUp()
  show(1)
  expect(steps[4]).toHaveClass("on")
  expect(opacities().out).toBe("1.00")
})
