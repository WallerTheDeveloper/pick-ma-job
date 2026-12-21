import { render, screen } from "@testing-library/react"

import { SiteFooter } from "@/components/site-footer"

import { version } from "../../package.json"

test("links home and credits the location data", () => {
  render(<SiteFooter />)
  expect(screen.getByRole("link", { name: "Pick Ma Job home" })).toHaveAttribute("href", "#story")
  expect(screen.getByRole("link", { name: "GeoNames" })).toHaveAttribute("href", "https://www.geonames.org/")
  expect(screen.getByRole("link", { name: "CC BY 4.0" })).toHaveAttribute(
    "href",
    "https://creativecommons.org/licenses/by/4.0/",
  )
})

test("shows the version of the package and no prototype note", () => {
  render(<SiteFooter />)
  expect(screen.getByText(`Version ${version}`)).toBeInTheDocument()
  expect(screen.queryByText(/design prototype/i)).not.toBeInTheDocument()
})
