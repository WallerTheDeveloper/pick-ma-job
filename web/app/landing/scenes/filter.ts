import { floor, placeTag, quad, sprite, type Box } from "@/landing/draw"
import type { Scene } from "@/landing/engine"
import { cam, cl, io, lerp, P, sm, type Camera, type Point3 } from "@/landing/math"

/** One job posting. */
interface Posting {
  x: number
  y: number
  z: number
  /** The gate that drops it, from 0 to 2, or `KEPT`. */
  gate: number
  /** Two random numbers, which scatter it on the ground when it drops. */
  a: number
  b: number
  /** Its row in the chat panel, when it's kept. */
  slot: number
}

const KEPT = 3

/** The `x` of each gate: language, work rights, fit. */
const GATES = [-16, -2, 12]

/** The chat panel's centre and size. It's turned to face the camera's final position. */
const PANEL_X = 30
const PANEL_Y = 6.2
const PANEL_W = 14
const PANEL_H = 11.4
const PANEL_ANGLE = (38 * Math.PI) / 180
/** The direction of the panel's width. */
const RX = Math.sin(PANEL_ANGLE)
const RZ = Math.cos(PANEL_ANGLE)
/** The panel's left edge, and the left end of its rows. */
const LEFT_X = PANEL_X - (RX * PANEL_W) / 2
const LEFT_Z = (-RZ * PANEL_W) / 2
const ROW_X = PANEL_X - RX * (PANEL_W / 2 - 0.9)
const ROW_Z = -RZ * (PANEL_W / 2 - 0.9)

/** How far the postings have moved when each step starts and ends. */
const STEP_RANGES = [
  [-1, 8],
  [8, 24],
  [24, 42],
  [42, 70],
  [70, 96],
]

const TAG_POINTS: Record<string, Point3> = {
  src: [-46, 7.4, -11],
  g0: [GATES[0], 8.6, -12.5],
  g1: [GATES[1], 8.6, -12.5],
  g2: [GATES[2], 8.6, -12.5],
  out: [LEFT_X, PANEL_Y + PANEL_H / 2 + 1.2, LEFT_Z],
}

/** The postings at the start. The seed is fixed, so everyone sees the same ones. */
function buildPostings(phone: boolean): Posting[] {
  let seed = 20261210
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647
  const lanes = phone ? 8 : 12
  const slots = phone ? 14 : 22
  const levels = phone ? 5 : 6
  const postings: Posting[] = []
  for (let lane = 0; lane < lanes; lane++) {
    for (let k = 0; k < slots; k++) {
      for (let level = 0; level < levels; level++) {
        const r = random()
        postings.push({
          x: -62 + (k * 34) / slots + (random() - 0.5) * 0.7,
          y: 0.5 + level * 0.95 + (random() - 0.5) * 0.3,
          z: (lane - (lanes - 1) / 2) * (21 / lanes) + (random() - 0.5) * 0.5,
          gate: r < 0.5 ? 0 : r < 0.75 ? 1 : 2,
          a: random(),
          b: random(),
          slot: 0,
        })
      }
    }
  }
  postings
    .filter((posting) => posting.gate === 2 && posting.x > -52)
    .sort((a, b) => a.a - b.a)
    .slice(0, 10)
    .sort((a, b) => b.x - a.x)
    .forEach((posting, i) => {
      posting.gate = KEPT
      posting.slot = i
    })
  return postings
}

/**
 * Job postings that move through three filter gates, and the few that pass, which line up in a chat
 * panel. Works on the elements that `FilterChapter` renders inside `chapter`.
 */
export function createFilterScene(chapter: HTMLElement): Scene {
  const motion = document.documentElement.classList.contains("motion")
  const stage = chapter.querySelector<HTMLElement>(".stage")!
  const canvas = stage.querySelector("canvas")!
  const hero = stage.querySelector<HTMLElement>(".hero")!
  const stepList = stage.querySelector<HTMLElement>(".steps")!
  const steps = [...stepList.querySelectorAll("li")]
  const tags = [...stage.querySelectorAll<HTMLElement>(".tag")]
  const hint = stage.querySelector<HTMLElement>(".hint")!
  const ctx = canvas.getContext("2d")
  const whiteDot = sprite(233, 237, 242)
  const limeDot = sprite(200, 245, 66)

  let width = 0
  let height = 0
  let dpr = 1
  let phone = false
  let postings: Posting[] = []
  let heroBox: Box | null = null
  let stepsTop = 0
  let cx = 0
  let cy = 0
  let foc = 1

  function measure() {
    const stageRect = stage.getBoundingClientRect()
    width = stageRect.width
    height = stageRect.height
    dpr = Math.min(2, window.devicePixelRatio || 1)
    canvas.width = Math.round(width * dpr)
    canvas.height = Math.round(height * dpr)

    const nextPhone = width < 900
    if (nextPhone !== phone || !postings.length) {
      phone = nextPhone
      postings = buildPostings(phone)
    }

    // The hero is wider than its content, so take the content's own box.
    const rects = [...hero.children].map((child) => child.getBoundingClientRect())
    const box = {
      l: Math.min(...rects.map((rect) => rect.left)) - stageRect.left - 12,
      t: Math.min(...rects.map((rect) => rect.top)) - stageRect.top - 12,
      r: Math.max(...rects.map((rect) => rect.right)) - stageRect.left + 12,
      b: Math.max(...rects.map((rect) => rect.bottom)) - stageRect.top + 12,
    }
    heroBox = box
    stepsTop = stepList.getBoundingClientRect().top - stageRect.top

    if (phone) {
      const gap = Math.max(240, stepsTop - box.b)
      cx = width / 2
      cy = box.b + gap * 0.56
      foc = Math.min(width * 2.5, gap * 3.6)
      stage.style.setProperty("--hb", `${Math.round(box.b - 8)}px`)
    } else {
      cx = box.r + (width - box.r) * 0.4
      cy = Math.max(height * 0.48, 80 + (stepsTop - 80) * 0.54)
      foc = Math.min(width * 1.02, height * 1.75)
    }
  }

  /** `moved` is how far the postings have moved, and `panel` is the chat panel's opacity. */
  function draw(x: CanvasRenderingContext2D, c: Camera, moved: number, panel: number) {
    x.setTransform(dpr, 0, 0, dpr, 0, 0)
    x.clearRect(0, 0, width, height)
    x.globalCompositeOperation = "source-over"
    x.globalAlpha = 1
    floor(x, c, -84, 52, -16, 16, 4)

    /** How many postings each gate is dropping now. */
    const dropping = [0, 0, 0]
    const live: Point3[] = []
    const dropped: { at: Point3; u: number }[] = []
    const kept: { at: Point3; row: number }[] = []
    for (const { x: startX, y, z, gate, a, b, slot } of postings) {
      const nowX = startX + moved
      if (gate < KEPT) {
        const gateX = GATES[gate] - 0.4
        const distance = gateX - startX
        if (moved < distance) {
          live.push([nowX, y, z])
          continue
        }
        if (moved - distance < 5) dropping[gate]++
        const u = io(cl((moved - distance) / 7))
        dropped.push({ at: [gateX - (0.3 + a * 4.5) * u, lerp(y, 0.1, u), z + (b - 0.5) * 2.6 * u], u })
      } else {
        if (nowX < GATES[2] + 0.4) {
          live.push([nowX, y, z])
          continue
        }
        const u = io(cl((nowX - GATES[2]) / 18))
        const rowY = PANEL_Y + PANEL_H / 2 - 2.5 - slot * 0.86
        kept.push({
          at: [lerp(GATES[2] + 0.4, ROW_X, u), lerp(y, rowY, u), lerp(z, ROW_Z, u)],
          row: cl((nowX - GATES[2] - 18) / 9),
        })
      }
    }

    for (const { at, u } of dropped) {
      const s = P(c, ...at)
      if (!s) continue
      if (u < 1) {
        x.globalAlpha = (1 - u) * 0.8
        const size = Math.max(3, 0.8 * s[2])
        x.drawImage(whiteDot, s[0] - size / 2, s[1] - size / 2, size, size)
      }
      x.globalAlpha = 0.34 * u
      x.fillStyle = "#7E8794"
      const size = Math.max(1, 0.26 * s[2])
      x.fillRect(s[0] - size / 2, s[1] - size / 2, size, size)
    }
    x.globalAlpha = 1

    GATES.forEach((gateX, i) => {
      const glow = cl(dropping[i] / (phone ? 5 : 14))
      const corners = [
        [gateX, 0, -12.5],
        [gateX, 0, 12.5],
        [gateX, 7.4, 12.5],
        [gateX, 7.4, -12.5],
      ] as const
      if (!quad(x, c, corners)) return
      x.fillStyle = `rgba(200,245,66,${0.025 + 0.08 * glow})`
      x.fill()
      x.lineWidth = 1.25 + glow
      x.strokeStyle = `rgba(200,245,66,${0.3 + 0.6 * glow})`
      x.stroke()
      x.lineWidth = 1
      x.strokeStyle = "rgba(200,245,66,.14)"
      x.beginPath()
      for (const barY of [2.5, 5]) {
        const from = P(c, gateX, barY, -12.5)
        const to = P(c, gateX, barY, 12.5)
        if (from && to) {
          x.moveTo(from[0], from[1])
          x.lineTo(to[0], to[1])
        }
      }
      x.stroke()
    })

    x.globalCompositeOperation = "lighter"
    for (const at of live) {
      const s = P(c, ...at)
      if (!s) continue
      const passed = at[0] > GATES[2] - 0.4
      const size = Math.max(3, (passed ? 1.3 : 0.85) * s[2])
      x.globalAlpha = 0.9
      x.drawImage(passed ? limeDot : whiteDot, s[0] - size / 2, s[1] - size / 2, size, size)
    }
    x.globalAlpha = 1
    x.globalCompositeOperation = "source-over"

    /** A rectangle on the panel, `from` and `to` along its width. */
    const panelRect = (fromX: number, fromZ: number, from: number, to: number, bottom: number, top: number) =>
      quad(x, c, [
        [fromX + RX * from, bottom, fromZ + RZ * from],
        [fromX + RX * to, bottom, fromZ + RZ * to],
        [fromX + RX * to, top, fromZ + RZ * to],
        [fromX + RX * from, top, fromZ + RZ * from],
      ])

    if (panel > 0) {
      x.globalAlpha = panel
      if (panelRect(LEFT_X, LEFT_Z, 0, PANEL_W, PANEL_Y - PANEL_H / 2, PANEL_Y + PANEL_H / 2)) {
        x.fillStyle = "rgba(18,20,25,.94)"
        x.fill()
        x.lineWidth = 1.25
        x.strokeStyle = "rgba(237,239,242,.22)"
        x.stroke()
      }
      // The user's message, above the rows.
      const messageY = PANEL_Y + PANEL_H / 2 - 1.1
      if (panelRect(LEFT_X, LEFT_Z, PANEL_W - 0.9 - 5.6, PANEL_W - 0.9, messageY - 0.32, messageY + 0.32)) {
        x.fillStyle = "rgba(237,239,242,.18)"
        x.fill()
      }
      x.globalAlpha = 1
    }

    for (const { at, row } of kept) {
      if (row <= 0) continue
      if (panelRect(ROW_X, ROW_Z, 0, (PANEL_W - 1.8) * row, at[1] - 0.27, at[1] + 0.27)) {
        x.fillStyle = "rgba(200,245,66,.2)"
        x.fill()
        x.lineWidth = 1
        x.strokeStyle = "rgba(200,245,66,.75)"
        x.stroke()
      }
    }

    x.globalCompositeOperation = "lighter"
    for (const { at } of kept) {
      const s = P(c, ...at)
      if (!s) continue
      const size = Math.max(5, 1.5 * s[2])
      x.drawImage(limeDot, s[0] - size / 2, s[1] - size / 2, size, size)
    }
    x.globalCompositeOperation = "source-over"
  }

  function render(p: number) {
    const t = sm(0.03, 0.95, p)
    const c = cam(
      lerp(phone ? -44 : -42, phone ? 20 : 16, t),
      3,
      0,
      ((50 - 12 * t) * Math.PI) / 180,
      ((phone ? 34 : 30) * Math.PI) / 180,
      phone ? lerp(112, 96, t) : lerp(100, 84, t),
      foc,
      cx,
      cy,
    )
    const moved = 100 * sm(0.06, 0.9, p)
    const panel = sm(46, 66, moved)
    if (ctx) draw(ctx, c, moved, panel)

    const opacities: Record<string, number> = { src: 1 - sm(18, 34, moved), out: panel }
    for (const tag of tags) {
      const key = tag.dataset.k!
      placeTag(tag, P(c, ...TAG_POINTS[key]), opacities[key] ?? 1, width, heroBox, 70, stepsTop - 8)
    }

    // Without motion, the CSS shows every step as done.
    if (!motion) return
    const active = STEP_RANGES.filter(([from]) => moved >= from).length - 1
    steps.forEach((step, i) => {
      const [from, to] = STEP_RANGES[i]
      step.classList.toggle("on", i === active)
      step.style.setProperty("--f", cl((moved - from) / (to - from)).toFixed(3))
    })
    hint.style.opacity = p > 0.03 ? "0" : "1"
  }

  return { measure, render }
}
