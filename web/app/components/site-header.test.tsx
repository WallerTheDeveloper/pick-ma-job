import { createRef } from "react"

import { render, screen, within } from "@testing-library/react"

import { SiteHeader } from "@/components/site-header"

vi.mock("@/lib/logo/pickmajob-logo.js", () => ({
  mountLogo: () => ({ play: () => {}, destroy: () => {} }),
}))

test("links to the seven chapters in order, with the first one marked", () => {
  render(<SiteHeader />)
  const links = within(screen.getByRole("navigation", { name: "Chapters" })).getAllByRole("link")
  expect(links.map((link) => [link.getAttribute("href"), link.dataset.n, link.getAttribute("aria-label")])).toEqual([
    ["#story", "Filter", "Chapter 1: the filter"],
    ["#chat", "Your chat", "Chapter 2: your chat"],
    ["#add", "Add it", "Chapter 3: add it to Claude"],
    ["#ask", "First message", "Chapter 4: your first message"],
    ["#private", "Privacy", "Chapter 5: privacy"],
    ["#limits", "Limits", "Chapter 6: limits"],
    ["#start", "Start", "Chapter 7: start"],
  ])
  expect(links.filter((link) => link.classList.contains("on"))).toEqual([links[0]])
})

test("the call to action is a link to the setup chapter", () => {
  render(<SiteHeader />)
  expect(screen.getByRole("link", { name: "Add to Claude" })).toHaveAttribute("href", "#add")
})

test("exposes the chapter list and the chapter name", () => {
  const chaptersRef = createRef<HTMLElement>()
  const chapterNameRef = createRef<HTMLSpanElement>()
  render(<SiteHeader chaptersRef={chaptersRef} chapterNameRef={chapterNameRef} />)
  expect(chaptersRef.current).toBe(screen.getByRole("navigation", { name: "Chapters" }))
  expect(chapterNameRef.current).toHaveTextContent(/^Filter$/)
})
