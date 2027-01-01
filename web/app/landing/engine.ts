import { cl } from "@/landing/math"

/** What one pinned chapter draws. */
export interface Scene {
  /** Reads the sizes that `render` needs. Runs at the start, on resize and once the fonts load. */
  measure(): void
  /** Draws the chapter at progress `p`, from 0 to 1. */
  render(p: number): void
}

export interface LandingElements {
  /** The pinned chapters, in page order. */
  chapters: readonly HTMLElement[]
  /** The unpinned section after them. */
  start: HTMLElement
  /** The header's links: one for each chapter, then one for the start section. */
  links: readonly HTMLElement[]
  chapterName: HTMLElement
}

/** The share of the remaining distance that a scene covers in each frame. */
const EASING = 0.14
/** A scene this close to its target jumps to it. */
const SNAP = 0.0004

/**
 * Drives the scenes (`scenes[i]` belongs to `els.chapters[i]`) and the header's chapter bar from the
 * scroll position. Returns the cleanup.
 *
 * The mode comes from the class that the head script put on `<html>`, so that it always matches the
 * CSS. Without `motion`, every scene stays at its end. The class `live`, added here, ends the CSS's stand-in
 * for the scenes.
 */
export function startLanding(els: LandingElements, scenes: readonly Scene[]): () => void {
  const { chapters, start, links, chapterName } = els
  const motion = document.documentElement.classList.contains("motion")
  const sections = [...chapters, start]
  let frame = 0
  let stopped = false

  function targetOf(chapter: HTMLElement): number {
    if (!motion) return 1
    const { top, height } = chapter.getBoundingClientRect()
    const span = height - window.innerHeight
    if (span > 0) return cl(-top / span)
    return top < window.innerHeight * 0.5 ? 1 : 0
  }

  const targets = chapters.map(targetOf)
  const current = [...targets]

  function updateHeader() {
    let active = 0
    sections.forEach((section, i) => {
      if (section.getBoundingClientRect().top <= window.innerHeight * 0.5) active = i
    })
    links.forEach((link, i) => {
      const fill = i < active ? 1 : i > active ? 0 : (targets[i] ?? 1)
      link.classList.toggle("on", i === active)
      link.style.setProperty("--f", String(fill))
    })
    chapterName.textContent = links[active]?.dataset.n ?? ""
  }

  function tick() {
    frame = 0
    let moving = false
    scenes.forEach((scene, i) => {
      const target = targets[i]
      if (current[i] === target) return
      const next = current[i] + (target - current[i]) * EASING
      current[i] = Math.abs(target - next) < SNAP ? target : next
      scene.render(current[i])
      if (current[i] !== target) moving = true
    })
    updateHeader()
    if (moving) frame = requestAnimationFrame(tick)
  }

  function onScroll() {
    chapters.forEach((chapter, i) => {
      targets[i] = targetOf(chapter)
    })
    if (!frame) frame = requestAnimationFrame(tick)
  }

  function measure() {
    if (stopped) return
    // A new size changes the progress even when the page doesn't scroll.
    onScroll()
    for (const scene of scenes) scene.measure()
    scenes.forEach((scene, i) => scene.render(current[i]))
    updateHeader()
  }

  window.addEventListener("scroll", onScroll, { passive: true })
  window.addEventListener("resize", measure)
  // Older browsers don't have it.
  void (document.fonts as FontFaceSet | undefined)?.ready?.then(measure)
  // The scenes draw before the stand-in ends, so that nothing fades from it to them. It can have other
  // sizes than the scenes, so they measure again after it.
  measure()
  document.documentElement.classList.add("live")
  measure()

  return () => {
    stopped = true
    window.removeEventListener("scroll", onScroll)
    window.removeEventListener("resize", measure)
    cancelAnimationFrame(frame)
  }
}
