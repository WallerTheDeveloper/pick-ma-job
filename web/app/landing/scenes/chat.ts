import type { Scene } from "@/landing/engine"
import { cl, io, lerp } from "@/landing/math"

/** The panel has its full size at this progress. */
const PANEL_END = 0.14
/** How much progress an item takes to appear. */
const ITEM_FADE = 0.05

/**
 * A chat reply that appears item by item, and scrolls inside its panel once it's too long for it.
 * Works on the elements that `ChatChapter` renders inside `chapter`.
 */
export function createChatScene(chapter: HTMLElement): Scene {
  const motion = document.documentElement.classList.contains("motion")
  const panel = chapter.querySelector<HTMLElement>(".chat")!
  const content = panel.querySelector<HTMLElement>(".cin")!
  const items = [...content.querySelectorAll<HTMLElement>("[data-at]")].map((element) => ({
    element,
    at: Number(element.dataset.at),
    /** Where the item ends in the content. Stays 0 for a label, which is inside another item. */
    bottom: 0,
  }))

  /** The panel's height without its padding. */
  let innerHeight = 0

  function measure() {
    const { paddingTop, paddingBottom } = getComputedStyle(panel)
    innerHeight = panel.clientHeight - parseFloat(paddingTop) - parseFloat(paddingBottom)
    for (const item of items) {
      const { element } = item
      if (element.parentElement === content) item.bottom = element.offsetTop + element.offsetHeight
    }
  }

  function render(p: number) {
    /** Where the last item that shows ends. */
    let bottom = 0
    for (const item of items) {
      const shown = cl((p - item.at) / ITEM_FADE)
      item.element.style.opacity = shown.toFixed(3)
      item.element.style.transform = shown < 1 ? `translateY(${((1 - shown) * 10).toFixed(1)}px)` : ""
      if (shown > 0) bottom = Math.max(bottom, item.bottom)
    }

    // Without motion, the panel is as tall as its content.
    if (!motion) return
    const grown = io(cl(p / PANEL_END))
    panel.style.transform = `translateY(${((1 - grown) * 50).toFixed(1)}px) scale(${lerp(0.55, 1, grown).toFixed(3)})`
    panel.style.opacity = lerp(0.15, 1, grown).toFixed(3)
    content.style.transform = `translateY(${(-Math.max(0, bottom - innerHeight)).toFixed(1)}px)`
  }

  return { measure, render }
}
