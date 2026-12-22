import type { Scene } from "@/landing/engine"
import { cl, io, sm } from "@/landing/math"

/** One speck of the dust that the profile turns into. */
interface Speck {
  x: number
  y: number
  /** How late it leaves, from 0 at the profile's left edge to 1 at its right edge. */
  delay: number
  /** How far it flies. */
  dx: number
  dy: number
  lime: boolean
}

/** The profile has one speck for this many square pixels. */
const AREA_PER_SPECK = 90
const SPECK_SIZE = 2

/**
 * A profile that turns to dust, and the three tiles that appear after it. Works on the elements that
 * `PrivacyChapter` renders inside `chapter`.
 */
export function createPrivacyScene(chapter: HTMLElement): Scene {
  const canvas = chapter.querySelector<HTMLCanvasElement>(".dust")!
  const profile = chapter.querySelector<HTMLElement>(".prof")!
  const nothingKept = profile.querySelector<HTMLElement>(".gl")!
  const tiles = [...chapter.querySelectorAll<HTMLElement>(".pvs li")]
  const ctx = canvas.getContext("2d")

  let width = 0
  let height = 0
  let dpr = 1
  let specks: Speck[] = []

  function measure() {
    const canvasRect = canvas.getBoundingClientRect()
    const profileRect = profile.getBoundingClientRect()
    width = canvasRect.width
    height = canvasRect.height
    dpr = Math.min(2, window.devicePixelRatio || 1)
    canvas.width = Math.round(width * dpr)
    canvas.height = Math.round(height * dpr)

    // The seed is fixed, so everyone sees the same dust.
    let seed = 777
    const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647
    const count = Math.round((profileRect.width * profileRect.height) / AREA_PER_SPECK)
    specks = Array.from({ length: count }, () => {
      const across = random()
      const down = random()
      return {
        x: profileRect.left - canvasRect.left + across * profileRect.width,
        y: profileRect.top - canvasRect.top + down * profileRect.height,
        delay: across,
        dx: 20 + random() * 90,
        dy: -30 - random() * 110,
        lime: random() < 0.3,
      }
    })
  }

  /** `gone` is how much of the profile has turned to dust. */
  function draw(x: CanvasRenderingContext2D, gone: number) {
    x.setTransform(dpr, 0, 0, dpr, 0, 0)
    x.clearRect(0, 0, width, height)
    if (gone <= 0 || gone >= 1) return
    for (const speck of specks) {
      const u = cl(gone * 1.7 - speck.delay * 0.7)
      if (u <= 0 || u >= 1) continue
      x.globalAlpha = (1 - u) * 0.85
      x.fillStyle = speck.lime ? "#C8F542" : "#EDEFF2"
      x.fillRect(speck.x + speck.dx * io(u), speck.y + speck.dy * io(u), SPECK_SIZE, SPECK_SIZE)
    }
    x.globalAlpha = 1
  }

  function render(p: number) {
    const gone = cl((p - 0.2) / 0.42)
    if (ctx) draw(ctx, gone)

    // The CSS fades the profile's text by `--u`.
    profile.style.setProperty("--u", gone.toFixed(3))
    profile.classList.toggle("gone", gone > 0.85)
    nothingKept.style.opacity = sm(0.6, 0.7, p).toFixed(2)
    tiles.forEach((tile, i) => {
      const shown = cl((p - 0.62 - i * 0.08) / 0.06)
      tile.style.opacity = shown.toFixed(3)
      tile.style.transform = shown < 1 ? `translateY(${((1 - shown) * 12).toFixed(1)}px)` : ""
    })
  }

  return { measure, render }
}
