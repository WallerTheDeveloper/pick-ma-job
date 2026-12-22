import { createElement } from "react"

import { render } from "@testing-library/react"

import { PrivacyChapter } from "@/landing/chapters/privacy"
import { createPrivacyScene } from "@/landing/scenes/privacy"

function setUp() {
  const { container } = render(createElement(PrivacyChapter, { headingId: "title" }))
  const profile = container.querySelector<HTMLElement>(".prof")!
  const canvas = container.querySelector("canvas")!
  // happy-dom has no layout.
  canvas.getBoundingClientRect = () => new DOMRect(0, 0, 720, 480)
  profile.getBoundingClientRect = () => new DOMRect(150, 40, 420, 200)

  const scene = createPrivacyScene(container)
  return {
    profile,
    nothingKept: container.querySelector<HTMLElement>(".gl")!,
    tiles: () => [...container.querySelectorAll<HTMLElement>(".pvs li")].map((tile) => tile.style.opacity),
    show(p: number) {
      scene.measure()
      scene.render(p)
    },
  }
}

/** Gives the canvas a 2D context that does nothing, and returns its `fillRect`, which draws a speck. */
function stubContext() {
  const fillRect = vi.fn()
  const context = { fillRect, setTransform() {}, clearRect() {} }
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context as unknown as null)
  return fillRect
}

afterEach(() => {
  vi.restoreAllMocks()
})

test("starts with the profile and no tiles", () => {
  const fillRect = stubContext()
  const { show, profile, nothingKept, tiles } = setUp()
  show(0)
  expect(profile.style.getPropertyValue("--u")).toBe("0.000")
  expect(profile).not.toHaveClass("gone")
  expect(nothingKept.style.opacity).toBe("0.00")
  expect(tiles()).toEqual(["0.000", "0.000", "0.000"])
  expect(fillRect).not.toHaveBeenCalled()
})

test("turns the profile to dust", () => {
  const fillRect = stubContext()
  const { show, profile, tiles } = setUp()
  show(0.4)
  expect(fillRect.mock.calls.length).toBeGreaterThan(100)
  expect(Number(profile.style.getPropertyValue("--u"))).toBeCloseTo(0.476)
  expect(tiles()).toEqual(["0.000", "0.000", "0.000"])
})

test("ends with nothing kept and the three tiles", () => {
  const fillRect = stubContext()
  const { show, profile, nothingKept, tiles } = setUp()
  show(1)
  expect(profile.style.getPropertyValue("--u")).toBe("1.000")
  expect(profile).toHaveClass("gone")
  expect(nothingKept.style.opacity).toBe("1.00")
  expect(tiles()).toEqual(["1.000", "1.000", "1.000"])
  expect(fillRect).not.toHaveBeenCalled()
})

test("still updates the profile and the tiles without a 2D context", () => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null)
  const { show, profile, tiles } = setUp()
  show(0.4)
  show(1)
  expect(profile).toHaveClass("gone")
  expect(tiles()).toEqual(["1.000", "1.000", "1.000"])
})
