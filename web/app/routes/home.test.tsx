import { StrictMode } from "react"

import { render, screen } from "@testing-library/react"

import Home from "@/routes/home"

// The real one measures SVG paths, which happy-dom can't do.
vi.mock("@/lib/logo/pickmajob-logo.js", () => ({
  mountLogo: () => ({ play: () => {}, destroy: () => {} }),
}))

afterEach(() => {
  vi.restoreAllMocks()
})

test("puts the heading in the skip link's target, between the header and the footer", () => {
  render(<Home />)
  const main = screen.getByRole("main")
  expect(main).toHaveAttribute("id", "main")
  expect(main).toHaveAttribute("tabindex", "-1")
  expect(main).toContainElement(screen.getByRole("heading", { level: 1, name: "Only the jobs you'd actually take." }))
  expect(main.previousElementSibling).toBe(screen.getByRole("banner"))
  expect(main.nextElementSibling).toBe(screen.getByRole("contentinfo"))
})

test("leaves one scroll and one resize listener after StrictMode's double mount, and none after unmounting", () => {
  const listeners: Record<string, unknown[]> = { scroll: [], resize: [] }
  const added: string[] = []
  const add = window.addEventListener.bind(window)
  const remove = window.removeEventListener.bind(window)
  vi.spyOn(window, "addEventListener").mockImplementation(
    (type: string, listener: EventListenerOrEventListenerObject, options?: boolean | AddEventListenerOptions) => {
      listeners[type]?.push(listener)
      added.push(type)
      add(type, listener, options)
    },
  )
  vi.spyOn(window, "removeEventListener").mockImplementation(
    (type: string, listener: EventListenerOrEventListenerObject, options?: boolean | EventListenerOptions) => {
      if (listeners[type]) listeners[type] = listeners[type].filter((other) => other !== listener)
      remove(type, listener, options)
    },
  )

  const { unmount } = render(
    <StrictMode>
      <Home />
    </StrictMode>,
  )
  expect(added.filter((type) => type === "scroll")).toHaveLength(2)
  expect(listeners.scroll).toHaveLength(1)
  expect(listeners.resize).toHaveLength(1)

  unmount()
  expect(listeners).toEqual({ scroll: [], resize: [] })
})
