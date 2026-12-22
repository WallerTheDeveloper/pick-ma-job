import type { Scene } from "@/landing/engine"
import { cl, io, lerp } from "@/landing/math"
import { CONNECTOR_URL } from "@/lib/config"

type Point = readonly [x: number, y: number]

interface Step {
  screen: string
  /** What the cursor clicks, and how far into the step it sets off for it. */
  targets: readonly (readonly [name: string, from: number])[]
}

/** One for each step in the list. Each one takes the same share of the progress. */
const STEPS: readonly Step[] = [
  { screen: "start", targets: [["connectors", 0]] },
  {
    screen: "add-menu",
    targets: [
      ["add", 0],
      ["custom", 0.45],
    ],
  },
  {
    screen: "url",
    targets: [
      ["url", 0],
      ["continue", 0.62],
    ],
  },
  { screen: "sign-in", targets: [["sign-in", 0]] },
  { screen: "confirm", targets: [["confirm", 0]] },
  {
    screen: "chat",
    targets: [
      ["plus", 0],
      ["chat-connectors", 0.32],
      ["switch", 0.62],
    ],
  },
]

const ADD_MENU_STEP = 1
const URL_STEP = 2
const CONFIRM_STEP = 4
const CHAT_STEP = 5

/** How much of a step the cursor takes to reach a target. */
const CURSOR_MOVE = 0.18

/**
 * A mock-up of the settings, where a cursor goes through the setup steps. Works on the elements that
 * `AddChapter` renders inside `chapter`.
 */
export function createSetupScene(chapter: HTMLElement): Scene {
  const motion = document.documentElement.classList.contains("motion")
  const mock = chapter.querySelector<HTMLElement>(".mock")!
  const cursor = mock.querySelector<HTMLElement>(".cur")!
  const url = mock.querySelector<HTMLElement>(".url")!
  const screens = [...mock.querySelectorAll<HTMLElement>(".scr")]
  const targets = [...mock.querySelectorAll<HTMLElement>("[data-t]")]
  const steps = [...chapter.querySelectorAll<HTMLElement>(".steps li")]

  /** The centre of each target, from the mock-up's top left corner. */
  const centres = new Map<string, Point>()
  /** Where the cursor starts. */
  let origin: Point = [0, 0]

  function measure() {
    // On a phone the full URL wraps, which moves the button below it.
    url.textContent = CONNECTOR_URL
    const mockRect = mock.getBoundingClientRect()
    origin = [mockRect.width * 0.75, mockRect.height * 0.85]
    for (const target of targets) {
      const rect = target.getBoundingClientRect()
      centres.set(target.dataset.t!, [
        rect.left - mockRect.left + rect.width / 2,
        rect.top - mockRect.top + rect.height / 2,
      ])
    }
  }

  function render(p: number) {
    // Just under the number of steps, so that the end belongs to the last one.
    const position = Math.min(p * STEPS.length, STEPS.length - 1e-6)
    const active = Math.floor(position)
    /** The progress through the active step. */
    const sub = position - active
    const step = STEPS[active]

    const screen = active === CONFIRM_STEP && sub > 0.6 ? "added" : step.screen
    for (const element of screens) element.classList.toggle("on", element.dataset.s === screen)
    mock.classList.toggle("side", active > 0 || sub > 0.3)
    mock.classList.toggle("m1", active === ADD_MENU_STEP && sub > 0.3)
    mock.classList.toggle("m2", active === CHAT_STEP && sub > 0.22)
    mock.classList.toggle("m3", active === CHAT_STEP && sub > 0.5)
    mock.classList.toggle("ton", active === CHAT_STEP && sub > 0.8)

    const typed = active > URL_STEP ? 1 : active < URL_STEP ? 0 : cl((sub - 0.12) / 0.4)
    url.textContent = CONNECTOR_URL.slice(0, Math.round(typed * CONNECTOR_URL.length))

    const targetIndex = step.targets.filter(([, from]) => sub >= from).length - 1
    const [name, from] = step.targets[targetIndex]
    const previous = step.targets[targetIndex - 1] ?? STEPS[active - 1]?.targets.at(-1)
    const start = previous ? centres.get(previous[0]) : origin
    const end = centres.get(name)
    const moved = cl((sub - from) / CURSOR_MOVE)
    if (start && end) {
      const x = lerp(start[0], end[0], io(moved))
      const y = lerp(start[1], end[1], io(moved))
      cursor.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`
    }
    cursor.classList.toggle("clk", sub - from > 0.2 && sub - from < 0.34)
    for (const target of targets) target.classList.toggle("tgt", target.dataset.t === name && moved >= 1)

    // Without motion, the CSS shows every step as done.
    if (!motion) return
    steps.forEach((element, i) => {
      element.classList.toggle("on", i === active)
      element.style.setProperty("--f", i < active ? "1" : i > active ? "0" : sub.toFixed(3))
    })
  }

  return { measure, render }
}
