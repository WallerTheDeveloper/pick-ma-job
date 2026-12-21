import type { Ref } from "react"

import { Logo } from "@/components/logo"
import { buttonVariants } from "@/components/ui/button"

const CHAPTERS = [
  { id: "story", name: "Filter", label: "Chapter 1: the filter" },
  { id: "chat", name: "Your chat", label: "Chapter 2: your chat" },
  { id: "add", name: "Add it", label: "Chapter 3: add it to Claude" },
  { id: "ask", name: "First message", label: "Chapter 4: your first message" },
  { id: "private", name: "Privacy", label: "Chapter 5: privacy" },
  { id: "limits", name: "Limits", label: "Chapter 6: limits" },
  { id: "start", name: "Start", label: "Chapter 7: start" },
]

interface SiteHeaderProps {
  /**
   * The scroll engine writes each chapter link's `--f` (0 to 1) and `on` class, and the chapter
   * name, straight to these elements, so scrolling never renders React.
   */
  chaptersRef?: Ref<HTMLElement>
  chapterNameRef?: Ref<HTMLSpanElement>
}

export function SiteHeader({ chaptersRef, chapterNameRef }: SiteHeaderProps) {
  return (
    <header className="top">
      <Logo />
      <nav ref={chaptersRef} className="chap" aria-label="Chapters">
        {CHAPTERS.map(({ id, name, label }, index) => (
          <a key={id} href={`#${id}`} data-n={name} aria-label={label} className={index === 0 ? "on" : undefined} />
        ))}
      </nav>
      <span ref={chapterNameRef} className="chn" aria-hidden="true">
        {CHAPTERS[0].name}
      </span>
      <a
        href="#add"
        className={buttonVariants({
          className: "[@media(max-width:600px)]:px-2 [@media(max-width:600px)]:text-[14px]",
        })}
      >
        Add to Claude
      </a>
    </header>
  )
}
