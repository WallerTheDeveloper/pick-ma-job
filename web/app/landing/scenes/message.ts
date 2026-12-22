import type { Scene } from "@/landing/engine"
import { cl } from "@/landing/math"

interface MessagePart {
  text: string
  /** The chip that this part lights. The text between those parts has none. */
  key?: "lang" | "work" | "live" | "opt"
}

/** The example message, in the order it's typed. */
export const MESSAGE_PARTS: readonly MessagePart[] = [
  { text: "Find me jobs. " },
  { text: "I speak English and German", key: "lang" },
  { text: ", " },
  { text: "I can work in Germany and the EU", key: "work" },
  { text: ", and " },
  { text: "I live in Germany", key: "live" },
  { text: ". " },
  { text: "I'm a backend engineer with 5 years of Python.", key: "opt" },
]

export const MESSAGE = MESSAGE_PARTS.map(({ text }) => text).join("")

/** The progress at which typing starts, and how much of it typing takes. */
const TYPING_START = 0.04
const TYPING_LENGTH = 0.62
/** The send button lights after this progress. */
const SEND_AT = 0.72

/**
 * A message that types itself. Works on the elements that `AskChapter` renders inside `chapter`.
 */
export function createMessageScene(chapter: HTMLElement): Scene {
  const motion = document.documentElement.classList.contains("motion")
  const parts = [...chapter.querySelectorAll<HTMLElement>(".part")]
  const chips = [...chapter.querySelectorAll<HTMLElement>(".req li")]
  const send = chapter.querySelector<HTMLElement>(".send")!

  function render(p: number) {
    const count = Math.round(cl((p - TYPING_START) / TYPING_LENGTH) * MESSAGE.length)
    const done = new Set<string>()
    /** Where the part starts in the message. */
    let start = 0
    MESSAGE_PARTS.forEach(({ text, key }, i) => {
      const [typed, rest] = parts[i].children
      const typedCount = cl(count - start, 0, text.length)
      start += text.length
      typed.textContent = text.slice(0, typedCount)
      rest.textContent = text.slice(typedCount)
      // The caret follows the last typed character, until the message is complete.
      const last = typedCount > 0 && count <= start
      typed.classList.toggle("cr", motion && last && count < MESSAGE.length)
      if (!key) return
      if (count >= start) done.add(key)
      parts[i].classList.toggle("done", done.has(key))
    })
    for (const chip of chips) chip.classList.toggle("on", done.has(chip.dataset.k!))
    send.classList.toggle("on", p > SEND_AT)
  }

  // Nothing here depends on the layout.
  return { measure() {}, render }
}
