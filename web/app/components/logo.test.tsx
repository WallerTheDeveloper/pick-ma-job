import { fireEvent, render, screen } from "@testing-library/react"

import { Logo } from "@/components/logo"
import { mountLogo } from "@/lib/logo/pickmajob-logo.js"

// The real one measures SVG paths, which happy-dom can't do.
vi.mock("@/lib/logo/pickmajob-logo.js", () => ({ mountLogo: vi.fn() }))

const play = vi.fn()
const destroy = vi.fn()

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(mountLogo).mockImplementation((host) => ({ el: host.querySelector("svg")!, play, destroy }))
})

test("links home and holds the static wordmark until the animation replaces it", () => {
  render(<Logo />)
  const link = screen.getByRole("link", { name: "Pick Ma Job home" })
  expect(link).toHaveAttribute("href", "#story")
  expect(link.querySelector("svg")).toBeInTheDocument()
})

test("mounts the animation inside the link, once, and destroys it on unmount", () => {
  const { rerender, unmount } = render(<Logo />)
  rerender(<Logo />)
  expect(mountLogo).toHaveBeenCalledTimes(1)
  expect(screen.getByRole("link")).toContainElement(vi.mocked(mountLogo).mock.calls[0][0])

  expect(destroy).not.toHaveBeenCalled()
  unmount()
  expect(destroy).toHaveBeenCalledTimes(1)
})

test("plays when the link gets focus", () => {
  render(<Logo />)
  expect(play).not.toHaveBeenCalled()
  fireEvent.focus(screen.getByRole("link"))
  expect(play).toHaveBeenCalledTimes(1)
})
