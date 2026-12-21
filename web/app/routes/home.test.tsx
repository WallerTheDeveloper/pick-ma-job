import { render, screen } from "@testing-library/react"

import Home from "@/routes/home"

test("renders the page heading", () => {
  render(<Home />)
  expect(screen.getByRole("heading", { level: 1, name: "Pick Ma Job" })).toBeInTheDocument()
})
