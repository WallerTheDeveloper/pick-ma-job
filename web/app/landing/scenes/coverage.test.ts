import { createElement } from "react"

import { render } from "@testing-library/react"

import { LimitsChapter } from "@/landing/chapters/limits"
import { createCoverageScene } from "@/landing/scenes/coverage"

const TECH_POSTINGS = 9 * 9 * 6
const OTHER_POSTINGS = 70

function setUp() {
  const { container } = render(createElement(LimitsChapter, { headingId: "title" }))
  // happy-dom has no layout.
  container.querySelector("canvas")!.getBoundingClientRect = () => new DOMRect(0, 0, 660, 600)
  const tags = [...container.querySelectorAll<HTMLElement>(".tag")]
  for (const tag of tags) {
    Object.defineProperty(tag, "offsetWidth", { value: 150 })
    Object.defineProperty(tag, "offsetHeight", { value: 27 })
  }

  const scene = createCoverageScene(container)
  return {
    opacities: () => Object.fromEntries(tags.map((tag) => [tag.dataset.k, tag.style.opacity])),
    show(p: number) {
      scene.measure()
      scene.render(p)
    },
  }
}

/** Gives every canvas a 2D context that does nothing, and returns the methods that the tests check. */
function stubContext() {
  const drawImage = vi.fn()
  const setLineDash = vi.fn()
  const nothing = () => {}
  const context = {
    drawImage,
    setLineDash,
    createRadialGradient: () => ({ addColorStop: nothing }),
    ...Object.fromEntries(
      ["setTransform", "clearRect", "fillRect", "beginPath", "moveTo", "lineTo", "stroke"].map((method) => [
        method,
        nothing,
      ]),
    ),
  }
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context as unknown as null)
  return { drawImage, setLineDash }
}

afterEach(() => {
  vi.restoreAllMocks()
})

test("the tags show once their part of the scene does", () => {
  const { show, opacities } = setUp()
  show(0)
  expect(opacities()).toEqual({ tech: "0.00", other: "0.00" })
  show(0.42)
  expect(opacities()).toEqual({ tech: "1.00", other: "0.00" })
  show(1)
  expect(opacities()).toEqual({ tech: "1.00", other: "1.00" })
})

test("draws every posting, and the dashed box only later", () => {
  const { drawImage, setLineDash } = stubContext()
  const { show } = setUp()
  show(0)
  expect(drawImage).toHaveBeenCalledTimes(TECH_POSTINGS + OTHER_POSTINGS)
  expect(setLineDash).not.toHaveBeenCalled()
  show(1)
  expect(setLineDash.mock.calls).toEqual([[[5, 5]], [[]]])
})

test("still places the tags without a 2D context", () => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null)
  const { show, opacities } = setUp()
  show(1)
  expect(opacities()).toEqual({ tech: "1.00", other: "1.00" })
})
