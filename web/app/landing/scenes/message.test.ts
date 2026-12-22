import { createElement } from "react"

import { render } from "@testing-library/react"

import { AskChapter } from "@/landing/chapters/ask"
import { createMessageScene, MESSAGE } from "@/landing/scenes/message"

const root = document.documentElement
const ALL_KEYS = ["lang", "work", "live", "opt"]

function setUp() {
  const { container } = render(createElement(AskChapter, { headingId: "title" }))
  const all = (selector: string) => [...container.querySelectorAll<HTMLElement>(selector)]
  const textOf = (selector: string) => all(selector).map((element) => element.textContent).join("")
  const keysOf = (selector: string) => all(selector).map((element) => element.dataset.k)
  const scene = createMessageScene(container)
  return {
    show: scene.render,
    message: () => textOf(".typed"),
    typed: () => textOf(".part > :first-child"),
    underlined: () => keysOf(".part.done"),
    litChips: () => keysOf(".req li.on"),
    carets: () => all(".cr"),
    send: all(".send")[0],
  }
}

beforeEach(() => {
  root.className = "js motion"
})

afterEach(() => {
  root.className = ""
})

test("starts with nothing typed", () => {
  const { show, message, typed, underlined, litChips, carets, send } = setUp()
  show(0)
  expect(typed()).toBe("")
  // The text that isn't typed yet is there but transparent, so it keeps its place.
  expect(message()).toBe(MESSAGE)
  expect(underlined()).toEqual([])
  expect(litChips()).toEqual([])
  expect(carets()).toEqual([])
  expect(send).not.toHaveClass("on")
})

test("underlines the finished parts and lights their chips", () => {
  const { show, message, typed, underlined, litChips, carets, send } = setUp()
  show(0.38)
  expect(typed()).toBe(MESSAGE.slice(0, typed().length))
  expect(typed()).toContain("I can work in Germany and the EU")
  expect(typed()).not.toContain("I live in Germany")
  expect(message()).toBe(MESSAGE)
  expect(underlined()).toEqual(["lang", "work"])
  expect(litChips()).toEqual(["lang", "work"])
  expect(carets()).toHaveLength(1)
  expect(typed().endsWith(carets()[0].textContent)).toBe(true)
  expect(send).not.toHaveClass("on")
})

test("always has one caret while it types", () => {
  const { show, typed, carets } = setUp()
  for (let p = 0.05; p < 0.65; p += 0.002) {
    show(p)
    expect(carets(), `after "${typed()}"`).toHaveLength(1)
  }
})

test.each(["motion", "still"])("ends with the whole message and every chip lit (%s)", (mode) => {
  root.className = `js ${mode}`
  const { show, typed, underlined, litChips, carets, send } = setUp()
  show(1)
  expect(typed()).toBe(MESSAGE)
  expect(underlined()).toEqual(ALL_KEYS)
  expect(litChips()).toEqual(ALL_KEYS)
  expect(carets()).toEqual([])
  expect(send).toHaveClass("on")
})

test("has no caret with reduced motion", () => {
  root.className = "js still"
  const { show, carets } = setUp()
  show(0.38)
  expect(carets()).toEqual([])
})
