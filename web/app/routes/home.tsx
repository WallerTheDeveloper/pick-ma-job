import { useEffect, useRef, type CSSProperties } from "react"

import { SiteFooter } from "@/components/site-footer"
import { SiteHeader } from "@/components/site-header"
import { AddChapter } from "@/landing/chapters/add"
import { AskChapter } from "@/landing/chapters/ask"
import { ChatChapter } from "@/landing/chapters/chat"
import { FilterChapter } from "@/landing/chapters/filter"
import { LimitsChapter } from "@/landing/chapters/limits"
import { PrivacyChapter } from "@/landing/chapters/privacy"
import { startLanding } from "@/landing/engine"
import { createChatScene } from "@/landing/scenes/chat"
import { createCoverageScene } from "@/landing/scenes/coverage"
import { createFilterScene } from "@/landing/scenes/filter"
import { createMessageScene } from "@/landing/scenes/message"
import { createPrivacyScene } from "@/landing/scenes/privacy"
import { createSetupScene } from "@/landing/scenes/setup"

/** `len` is how much scrolling the chapter takes while its block is pinned. */
const CHAPTERS = [
  { id: "story", len: "440vh", Block: FilterChapter, createScene: createFilterScene },
  { id: "chat", len: "300vh", Block: ChatChapter, createScene: createChatScene },
  { id: "add", len: "560vh", Block: AddChapter, createScene: createSetupScene },
  { id: "ask", len: "300vh", Block: AskChapter, createScene: createMessageScene },
  { id: "private", len: "300vh", Block: PrivacyChapter, createScene: createPrivacyScene },
  { id: "limits", len: "240vh", Block: LimitsChapter, createScene: createCoverageScene },
]

export default function Home() {
  const chaptersRef = useRef<HTMLElement>(null)
  const chapterNameRef = useRef<HTMLSpanElement>(null)
  const sectionsRef = useRef<(HTMLElement | null)[]>([])
  const startRef = useRef<HTMLElement>(null)

  useEffect(() => {
    const chapters = sectionsRef.current.filter((section) => section !== null)
    return startLanding(
      {
        chapters,
        start: startRef.current!,
        links: [...chaptersRef.current!.querySelectorAll("a")],
        chapterName: chapterNameRef.current!,
      },
      CHAPTERS.map(({ createScene }, i) => createScene(chapters[i])),
    )
  }, [])

  return (
    <>
      <SiteHeader chaptersRef={chaptersRef} chapterNameRef={chapterNameRef} />
      <main id="main" tabIndex={-1}>
        {CHAPTERS.map(({ id, len, Block }, i) => (
          <section
            key={id}
            ref={(section) => {
              sectionsRef.current[i] = section
            }}
            className="ch"
            id={id}
            style={{ "--len": len } as CSSProperties}
            aria-labelledby={`${id}-title`}
          >
            <Block headingId={`${id}-title`} />
          </section>
        ))}
        <section ref={startRef} id="start" aria-labelledby="start-title">
          <div className="min-h-svh">
            <h2 id="start-title" className="px-4 pt-24">
              Only the jobs you'd actually take.
            </h2>
          </div>
        </section>
      </main>
      <SiteFooter />
    </>
  )
}
