import { P, cam, cl, io, lerp, sm } from "@/landing/math"

test("cl clamps to 0..1 by default, or to the given bounds", () => {
  expect([-0.5, 0, 0.3, 1, 1.5].map((v) => cl(v))).toEqual([0, 0, 0.3, 1, 1])
  expect([1, 5, 11].map((v) => cl(v, 2, 10))).toEqual([2, 5, 10])
})

test("sm eases from 0 at the first edge to 1 at the second", () => {
  expect([0, 2, 4, 6, 9].map((v) => sm(2, 6, v))).toEqual([0, 0, 0.5, 1, 1])
  // A quarter of the way: 3/16 - 2/64.
  expect(sm(2, 6, 3)).toBeCloseTo(0.15625, 12)
})

test("lerp goes straight from one value to the other", () => {
  expect([0, 0.25, 1].map((t) => lerp(10, 20, t))).toEqual([10, 12.5, 20])
})

test("io starts and ends slowly", () => {
  expect([0, 0.25, 0.5, 0.75, 1].map(io)).toEqual([0, 0.125, 0.5, 0.875, 1])
})

describe("the camera", () => {
  test("puts its target on the centre, at the scale of its distance", () => {
    const [x, y, scale] = P(cam(3, 4, 5, 0.7, 0.4, 20, 800, 320, 240), 3, 4, 5)!
    expect(x).toBeCloseTo(320, 9)
    expect(y).toBeCloseTo(240, 9)
    expect(scale).toBeCloseTo(40, 9)
  })

  // Level, at (-10, 0, 0), looking along x: z is to the right, and one unit is 10 px at the target.
  const level = cam(0, 0, 0, 0, 0, 10, 100, 50, 50)

  test("shows up as up and right as right", () => {
    expect(P(level, 0, 1, 0)).toEqual([50, 40, 10])
    expect(P(level, 0, 0, 1)).toEqual([60, 50, 10])
  })

  test("makes farther points smaller", () => {
    expect(P(level, 10, 2, 2)).toEqual([60, 40, 5])
  })

  test("looks down from above, so a point beyond the target is higher on screen", () => {
    // Raised 30 degrees at distance 10. One unit farther along the ground is cos 30 deeper and
    // sin 30 higher.
    const [x, y, scale] = P(cam(0, 0, 0, 0, Math.PI / 6, 10, 100, 50, 50), 1, 0, 0)!
    const depth = 10 + Math.sqrt(3) / 2
    expect(x).toBeCloseTo(50, 9)
    expect(y).toBeCloseTo(50 - (0.5 * 100) / depth, 9)
    expect(scale).toBeCloseTo(100 / depth, 9)
  })

  test("turns around its target", () => {
    // A quarter turn: at (0, 0, 10), looking along -z, so x is to the right.
    const [x, y] = P(cam(0, 0, 0, Math.PI / 2, 0, 10, 100, 50, 50), 1, 0, 0)!
    expect(x).toBeCloseTo(60, 9)
    expect(y).toBeCloseTo(50, 9)
  })

  test("projects nothing nearer than 2 units", () => {
    expect(P(level, -8, 0, 0)).toEqual([50, 50, 50])
    expect(P(level, -8.01, 0, 0)).toBeNull()
    expect(P(level, -20, 0, 0)).toBeNull()
  })
})
