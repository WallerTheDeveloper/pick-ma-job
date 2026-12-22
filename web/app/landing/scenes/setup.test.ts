import { createElement } from "react"

import { render } from "@testing-library/react"

import { AddChapter } from "@/landing/chapters/add"
import { createSetupScene } from "@/landing/scenes/setup"
import { CONNECTOR_URL } from "@/lib/config"

const root = document.documentElement
const STEP_COUNT = 6

function setUp() {
  const { container } = render(createElement(AddChapter, { headingId: "title" }))
  const mock = container.querySelector<HTMLElement>(".mock")!
  const url = container.querySelector<HTMLElement>(".url")!
  const all = (selector: string) => [...container.querySelectorAll<HTMLElement>(selector)]
  const scene = createSetupScene(container)
  return {
    scene,
    mock,
    url,
    target: (name: string) => container.querySelector<HTMLElement>(`[data-t="${name}"]`)!,
    cursor: all(".cur")[0],
    activeSteps: () => all(".steps li.on b").map((name) => name.textContent),
    fills: () => all(".steps li").map((step) => step.style.getPropertyValue("--f")),
    screens: () => all(".scr.on").map((screen) => screen.dataset.s),
    outlined: () => all(".tgt").map((target) => target.dataset.t),
    /** Shows the step (from 0) at a share of its own progress. */
    show(step: number, share: number) {
      scene.measure()
      scene.render((step + share) / STEP_COUNT)
    },
  }
}

beforeEach(() => {
  root.className = "js motion"
})

afterEach(() => {
  root.className = ""
})

test.each([
  [0, "start"],
  [1, "add-menu"],
  [2, "url"],
  [3, "sign-in"],
  [4, "confirm"],
  [5, "chat"],
])("step %i is active in its own share of the progress, with the screen %s", (step, screen) => {
  const { show, activeSteps, fills, screens } = setUp()
  show(step, 0.5)
  expect(activeSteps()).toEqual([`Step ${step + 1}`])
  expect(fills()).toEqual(Array.from({ length: STEP_COUNT }, (_, i) => (i < step ? "1" : i > step ? "0" : "0.500")))
  expect(screens()).toEqual([screen])
})

test("the connector is in the list late in step 5", () => {
  const { show, screens } = setUp()
  show(4, 0.7)
  expect(screens()).toEqual(["added"])
})

test("ends with both menus open and the switch on", () => {
  const { show, mock, screens, outlined } = setUp()
  show(5, 1)
  expect(screens()).toEqual(["chat"])
  expect(mock).toHaveClass("m2", "m3", "ton")
  expect(mock).not.toHaveClass("m1")
  expect(outlined()).toEqual(["switch"])
})

test("types the URL in step 3", () => {
  const { show, url } = setUp()
  show(1, 0.9)
  expect(url.textContent).toBe("")
  show(2, 0.32)
  expect(url.textContent).toBe(CONNECTOR_URL.slice(0, CONNECTOR_URL.length / 2))
  show(2, 0.6)
  expect(url.textContent).toBe(CONNECTOR_URL)
  show(3, 0)
  expect(url.textContent).toBe(CONNECTOR_URL)
})

test("moves the cursor to the target's place beside the full URL", () => {
  const { show, mock, target, url, cursor, outlined } = setUp()
  mock.getBoundingClientRect = () => new DOMRect(100, 50, 600, 400)
  target("url").getBoundingClientRect = () => new DOMRect(300, 150, 200, 40)
  // The full URL takes a second line, which moves the button down.
  target("continue").getBoundingClientRect = () => new DOMRect(400, url.textContent === CONNECTOR_URL ? 220 : 200, 80, 30)
  show(0, 0)
  expect(cursor.style.transform).toBe("translate(450.0px,340.0px)")
  show(2, 0.3)
  expect(cursor.style.transform).toBe("translate(300.0px,120.0px)")
  expect(cursor).toHaveClass("clk")
  expect(outlined()).toEqual(["url"])
  show(2, 0.99)
  expect(cursor.style.transform).toBe("translate(340.0px,185.0px)")
  expect(cursor).not.toHaveClass("clk")
  expect(outlined()).toEqual(["continue"])
})

test("leaves the steps to the CSS with reduced motion", () => {
  root.className = "js still"
  const { show, screens, fills } = setUp()
  show(5, 1)
  expect(screens()).toEqual(["chat"])
  expect(new Set(fills())).toEqual(new Set([""]))
})
