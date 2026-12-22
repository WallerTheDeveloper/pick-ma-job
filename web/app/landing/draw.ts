import { P, type Camera, type Point3, type Projected } from "@/landing/math"

/** An area of the stage that tags must not cover, in CSS pixels. */
export interface Box {
  l: number
  t: number
  r: number
  b: number
}

/** A 64 px canvas with a soft glowing dot in the given colour. */
export function sprite(r: number, g: number, b: number): HTMLCanvasElement {
  const canvas = document.createElement("canvas")
  canvas.width = canvas.height = 64
  const x = canvas.getContext("2d")
  if (!x) return canvas
  const gradient = x.createRadialGradient(32, 32, 0, 32, 32, 32)
  gradient.addColorStop(0, `rgba(${r},${g},${b},1)`)
  gradient.addColorStop(0.16, `rgba(${r},${g},${b},.9)`)
  gradient.addColorStop(0.42, `rgba(${r},${g},${b},.16)`)
  gradient.addColorStop(1, `rgba(${r},${g},${b},0)`)
  x.fillStyle = gradient
  x.fillRect(0, 0, 64, 64)
  return canvas
}

/** Makes the four corners the current path. Returns false, with no path, if one can't be projected. */
export function quad(
  x: CanvasRenderingContext2D,
  c: Camera,
  corners: readonly [Point3, Point3, Point3, Point3],
): boolean {
  const points: Projected[] = []
  for (const corner of corners) {
    const point = P(c, ...corner)
    if (!point) return false
    points.push(point)
  }
  x.beginPath()
  x.moveTo(points[0][0], points[0][1])
  for (const [px, py] of points.slice(1)) x.lineTo(px, py)
  x.closePath()
  return true
}

/** Strokes a grid on the ground (`y` 0). */
export function floor(
  x: CanvasRenderingContext2D,
  c: Camera,
  x0: number,
  x1: number,
  z0: number,
  z1: number,
  step: number,
): void {
  x.lineWidth = 1
  x.strokeStyle = "rgba(160,172,190,.10)"
  x.beginPath()
  const line = (ax: number, az: number, bx: number, bz: number) => {
    const a = P(c, ax, 0, az)
    const b = P(c, bx, 0, bz)
    if (a && b) {
      x.moveTo(a[0], a[1])
      x.lineTo(b[0], b[1])
    }
  }
  for (let z = z0; z <= z1; z += step) line(x0, z, x1, z)
  for (let gx = x0; gx <= x1; gx += step) line(gx, z0, gx, z1)
  x.stroke()
}

/**
 * Puts a tag above the projected point `s`, at opacity `o`. The tag hides when there is no point,
 * when it would leave the stage (`width` wide, `minY` to `maxY` high), or when it would cover `box`.
 */
export function placeTag(
  tag: HTMLElement,
  s: Projected | null,
  o: number,
  width: number,
  box: Box | null,
  minY: number,
  maxY: number,
): void {
  if (!s) {
    tag.style.opacity = "0"
    return
  }
  const tw = tag.offsetWidth
  const th = tag.offsetHeight
  const x = s[0] - 12
  const y = s[1] - th
  if (x < 8 || x + tw > width - 8 || y < minY || y + th > maxY) o = 0
  if (box && x < box.r && x + tw > box.l && y < box.b && y + th > box.t) o = 0
  tag.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`
  tag.style.opacity = o.toFixed(2)
}
