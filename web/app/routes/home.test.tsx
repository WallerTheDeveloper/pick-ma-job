import { render, screen } from "@testing-library/react"

import Home from "@/routes/home"

// The real one measures SVG paths, which happy-dom can't do.
vi.mock("@/lib/logo/pickmajob-logo.js", () => ({
  mountLogo: () => ({ play: () => {}, destroy: () => {} }),
}))

test("puts the heading in the skip link's target, between the header and the footer", () => {
  render(<Home />)
  const main = screen.getByRole("main")
  expect(main).toHaveAttribute("id", "main")
  expect(main).toHaveAttribute("tabindex", "-1")
  expect(main).toContainElement(screen.getByRole("heading", { level: 1, name: "Pick Ma Job" }))
  expect(main.previousElementSibling).toBe(screen.getByRole("banner"))
  expect(main.nextElementSibling).toBe(screen.getByRole("contentinfo"))
})
