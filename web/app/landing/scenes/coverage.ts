import { floor, placeTag, sprite } from "@/landing/draw"
import type { Scene } from "@/landing/engine"
import { cam, cl, io, P, sm, type Camera, type Point3 } from "@/landing/math"

/** One job posting. */
interface Posting {
  at: Point3
  /** Whether it's in the dense block of tech companies, or among the few others. */
  tech: boolean
}

/** The dashed box around the other sectors. */
const BOX_X = [3, 20] as const
const BOX_Z = [-8.5, 8.5] as const
const BOX_HEIGHT = 6.5

const TECH_TAG: Point3 = [-10.4, 6.6, -6]
const OTHER_TAG: Point3 = [3, 7.4, -8.5]

/** The seed is fixed, so everyone sees the same postings. */
function buildPostings(): Posting[] {
  let seed = 4242
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647
  const postings: Posting[] = []
  for (let column = 0; column < 9; column++) {
    for (let row = 0; row < 9; row++) {
      for (let level = 0; level < 6; level++) {
        const x = -16 + column * 1.4 + (random() - 0.5) * 0.4
        const z = -5.6 + row * 1.4 + (random() - 0.5) * 0.4
        postings.push({ at: [x, 0.5 + level * 0.9, z], tech: true })
      }
    }
  }
  for (let i = 0; i < 70; i++) {
    postings.push({ at: [4 + random() * 15, 0.4 + random() * 2.6, -7 + random() * 14], tech: false })
  }
  return postings
}

/** The edges of the dashed box: the bottom and top rings, and the uprights between them. */
function buildBoxEdges(): (readonly [Point3, Point3])[] {
  const corners = [
    [BOX_X[0], BOX_Z[0]],
    [BOX_X[1], BOX_Z[0]],
    [BOX_X[1], BOX_Z[1]],
    [BOX_X[0], BOX_Z[1]],
  ]
  return corners.flatMap(([x, z], i) => {
    const [nextX, nextZ] = corners[(i + 1) % corners.length]
    return [
      [[x, 0, z], [nextX, 0, nextZ]],
      [[x, BOX_HEIGHT, z], [nextX, BOX_HEIGHT, nextZ]],
      [[x, 0, z], [x, BOX_HEIGHT, z]],
    ] as const
  })
}

/**
 * The job postings as a dense block of tech companies, beside a nearly empty box for the other
 * sectors. Works on the elements that `LimitsChapter` renders inside `chapter`.
 */
export function createCoverageScene(chapter: HTMLElement): Scene {
  const canvas = chapter.querySelector<HTMLCanvasElement>(".scene")!
  const techTag = chapter.querySelector<HTMLElement>('.tag[data-k="tech"]')!
  const otherTag = chapter.querySelector<HTMLElement>('.tag[data-k="other"]')!
  const ctx = canvas.getContext("2d")
  const whiteDot = sprite(233, 237, 242)
  const postings = buildPostings()
  const boxEdges = buildBoxEdges()

  let width = 0
  let height = 0
  let dpr = 1

  function measure() {
    const rect = canvas.getBoundingClientRect()
    width = rect.width
    height = rect.height
    dpr = Math.min(2, window.devicePixelRatio || 1)
    canvas.width = Math.round(width * dpr)
    canvas.height = Math.round(height * dpr)
  }

  function draw(x: CanvasRenderingContext2D, c: Camera, p: number) {
    x.setTransform(dpr, 0, 0, dpr, 0, 0)
    x.clearRect(0, 0, width, height)
    floor(x, c, -28, 28, -12, 12, 4)

    const box = sm(0.35, 0.55, p)
    if (box > 0) {
      x.globalAlpha = box
      x.setLineDash([5, 5])
      x.lineWidth = 1.25
      x.strokeStyle = "rgba(200,245,66,.6)"
      x.beginPath()
      for (const [a, b] of boxEdges) {
        const from = P(c, ...a)
        const to = P(c, ...b)
        if (from && to) {
          x.moveTo(from[0], from[1])
          x.lineTo(to[0], to[1])
        }
      }
      x.stroke()
      x.setLineDash([])
      x.globalAlpha = 1
    }

    /** The postings rise from the ground. */
    const risen = io(cl(p / 0.38))
    x.globalCompositeOperation = "lighter"
    for (const { at, tech } of postings) {
      const s = P(c, at[0], at[1] * risen, at[2])
      if (!s) continue
      const size = Math.max(3, (tech ? 0.85 : 1.1) * s[2])
      x.globalAlpha = (tech ? 0.9 : 0.4) * risen
      x.drawImage(whiteDot, s[0] - size / 2, s[1] - size / 2, size, size)
    }
    x.globalAlpha = 1
    x.globalCompositeOperation = "source-over"
  }

  function render(p: number) {
    const narrow = width < 600
    const c = cam(
      narrow ? 3 : 1.5,
      2,
      0,
      ((58 - 18 * p) * Math.PI) / 180,
      (30 * Math.PI) / 180,
      64,
      narrow ? Math.min(width * 2.1, height * 2.2) : Math.min(width * 1.25, height * 1.9),
      width / 2,
      height * (narrow ? 0.56 : 0.6),
    )
    if (ctx) draw(ctx, c, p)
    placeTag(techTag, P(c, ...TECH_TAG), sm(0.25, 0.4, p), width, null, 0, height)
    placeTag(otherTag, P(c, ...OTHER_TAG), sm(0.45, 0.6, p), width, null, 0, height)
  }

  return { measure, render }
}
