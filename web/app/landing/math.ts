/** A point in the scene. `y` is up. */
export type Point3 = readonly [x: number, y: number, z: number]

/** A point on the canvas, and how many pixels one scene unit takes at its depth. */
export type Projected = [x: number, y: number, scale: number]

/** The eye position, the forward, right and up unit vectors, and the projection. Right has no `y`. */
export interface Camera {
  ex: number
  ey: number
  ez: number
  fx: number
  fy: number
  fz: number
  rx: number
  rz: number
  ux: number
  uy: number
  uz: number
  foc: number
  cx: number
  cy: number
}

/** Clamps `v` to `a`..`b`. */
export const cl = (v: number, a = 0, b = 1): number => (v < a ? a : v > b ? b : v)

/** Smoothstep: 0 up to `a`, 1 from `b`. */
export const sm = (a: number, b: number, v: number): number => {
  const t = cl((v - a) / (b - a))
  return t * t * (3 - 2 * t)
}

export const lerp = (a: number, b: number, t: number): number => a + (b - a) * t

/** Quadratic ease in and out. */
export const io = (t: number): number => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2)

/**
 * A camera that looks at `tx, ty, tz` from `dist` away, turned by `az` and raised by `el` (radians).
 * The target lands on `cx, cy`, at a scale of `foc / dist`.
 */
export function cam(
  tx: number,
  ty: number,
  tz: number,
  az: number,
  el: number,
  dist: number,
  foc: number,
  cx: number,
  cy: number,
): Camera {
  const ex = tx - dist * Math.cos(el) * Math.cos(az)
  const ey = ty + dist * Math.sin(el)
  const ez = tz + dist * Math.cos(el) * Math.sin(az)
  let fx = tx - ex
  let fy = ty - ey
  let fz = tz - ez
  const fl = Math.hypot(fx, fy, fz)
  fx /= fl
  fy /= fl
  fz /= fl
  let rx = -fz
  let rz = fx
  const rl = Math.hypot(rx, rz)
  rx /= rl
  rz /= rl
  return { ex, ey, ez, fx, fy, fz, rx, rz, ux: -rz * fy, uy: rz * fx - rx * fz, uz: rx * fy, foc, cx, cy }
}

/** Projects a point, or returns null when it is behind the camera or too close to it. */
export function P(c: Camera, x: number, y: number, z: number): Projected | null {
  const dx = x - c.ex
  const dy = y - c.ey
  const dz = z - c.ez
  const d = dx * c.fx + dy * c.fy + dz * c.fz
  if (d < 2) return null
  const k = c.foc / d
  return [c.cx + (dx * c.rx + dz * c.rz) * k, c.cy - (dx * c.ux + dy * c.uy + dz * c.uz) * k, k]
}
