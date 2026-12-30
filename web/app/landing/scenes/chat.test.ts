import { createElement } from "react"

import { render } from "@testing-library/react"

import { ChatChapter } from "@/landing/chapters/chat"
import { createChatScene } from "@/landing/scenes/chat"

const root = document.documentElement
const PANEL_HEIGHT = 400
const PADDING = 20
/** Each item of the reply is this tall, one right below the other. */
const ITEM_HEIGHT = 100

/** The chapter's elements at fixed sizes: happy-dom has no layout. */
function setUp() {
  const { container } = render(createElement(ChatChapter, { headingId: "title" }))
  const panel = container.querySelector<HTMLElement>(".chat")!
  const content = container.querySelector<HTMLElement>(".cin")!
  panel.style.padding = `${PADDING}px`
  Object.defineProperty(panel, "clientHeight", { value: PANEL_HEIGHT })
  const items = [...content.children] as HTMLElement[]
  items.forEach((item, i) => {
    Object.defineProperty(item, "offsetTop", { value: i * ITEM_HEIGHT })
    Object.defineProperty(item, "offsetHeight", { value: ITEM_HEIGHT })
  })

  const scene = createChatScene(container)
  const opacities = (selector: string) =>
    [...container.querySelectorAll<HTMLElement>(selector)].map((element) => Number(element.style.opacity))
  return {
    panel,
    content,
    items,
    jobs: () => opacities(".job"),
    labels: () => opacities(".tg"),
    all: () => opacities("[data-at]"),
    show(p: number) {
      scene.measure()
      scene.render(p)
    },
  }
}

beforeEach(() => {
  root.className = "js motion"
})

afterEach(() => {
  root.className = ""
})

test("starts with a small, faint, empty panel", () => {
  const { show, panel, content, all } = setUp()
  show(0)
  expect(panel.style.transform).toBe("translateY(50.0px) scale(0.550)")
  expect(panel.style.opacity).toBe("0.150")
  expect(content.style.transform).toBe("translateY(0.0px)")
  expect(new Set(all())).toEqual(new Set([0]))
})

test("shows the first job and its labels before the others", () => {
  const { show, panel, jobs, labels } = setUp()
  show(0.5)
  expect(panel.style.transform).toBe("translateY(0.0px) scale(1.000)")
  expect(jobs()).toEqual([1, 0, 0, 0])
  expect(labels()).toEqual([1, 1, 1])
})

test("shows an item in full as soon as its point is reached, and hides it again before that", () => {
  const { show, labels } = setUp()
  show(0.479)
  expect(labels()).toEqual([1, 1, 0])
  show(0.48)
  expect(labels()).toEqual([1, 1, 1])
  show(0.479)
  expect(labels()).toEqual([1, 1, 0])
})

test("ends with everything on show, scrolled to the closing line", () => {
  const { show, content, items, all } = setUp()
  show(1)
  expect(new Set(all())).toEqual(new Set([1]))
  const hidden = items.length * ITEM_HEIGHT - (PANEL_HEIGHT - 2 * PADDING)
  expect(content.style.transform).toBe(`translateY(-${hidden}.0px)`)
})

test("leaves the panel to the CSS with reduced motion", () => {
  root.className = "js still"
  const { show, panel, content, all } = setUp()
  show(1)
  expect(new Set(all())).toEqual(new Set([1]))
  expect([panel.style.transform, panel.style.opacity, content.style.transform]).toEqual(["", "", ""])
})
