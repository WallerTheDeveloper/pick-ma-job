import { useEffect, useRef, type CSSProperties } from "react"

import { SiteFooter } from "@/components/site-footer"
import { SiteHeader } from "@/components/site-header"
import { FilterChapter } from "@/landing/chapters/filter"
import { startLanding, type Scene } from "@/landing/engine"
import { createFilterScene } from "@/landing/scenes/filter"

/** `len` is how much scrolling the chapter takes while its block is pinned. */
const CHAPTERS = [
  { id: "story", len: "440vh", Block: FilterChapter, createScene: createFilterScene },
  { id: "chat", len: "300vh", title: "Up to 20 jobs. Best first." },
  { id: "add", len: "560vh", title: "Add it to Claude once." },
  { id: "ask", len: "300vh", title: "Tell Claude three things." },
  { id: "private", len: "300vh", title: "Used for one search. Then gone." },
  { id: "limits", len: "240vh", title: "What it covers today." },
]

// For the chapters that have nothing to draw yet.
const EMPTY_SCENE: Scene = { measure() {}, render() {} }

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
      CHAPTERS.map(({ createScene }, i) => createScene?.(chapters[i]) ?? EMPTY_SCENE),
    )
  }, [])

  return (
    <>
      <SiteHeader chaptersRef={chaptersRef} chapterNameRef={chapterNameRef} />
      <main id="main" tabIndex={-1}>
        {CHAPTERS.map(({ id, len, title, Block }, i) => (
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
            {Block ? (
              <Block headingId={`${id}-title`} />
            ) : (
              <div className="pin">
                <h2 id={`${id}-title`} className="px-4 pt-24">
                  {title}
                </h2>
              </div>
            )}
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
