# Pick Ma Job logo: final set (2026-12-11)

These are the masters and exports for the final logo. The Figma source is page "00–02 Design system", section "Logo", in the frames "Logo · final" and "Logo · final · components" and the motion storyboard.

## What was decided

| Record | Decision |
|---|---|
| D-101 | The wordmark is "Pick Ma Job" in Geist Bold, outlined. |
| D-94 | Lime is used only on the picked dot. On light backgrounds the logo is one colour, because lime on white is only 1.2:1. |
| D-105 | The motion: the letters draw on stroke by stroke while grey job points stream into the i and become the lime dot. It plays in full on page load and on hover, takes 2 s, and stays still with reduced motion. |
| D-106 (proposed) | Wordmark B is the final wordmark: the dot is lifted one stem width above the i and is 1.6 times the stem width. |
| D-107 (proposed) | Favicon option 2 is the final app mark: "Pi" with the lifted lime dot on a dark tile. |

## Files

| Path | What it is |
|---|---|
| `svg/pickmajob-logo-primary.svg` | Ink letters `#EDEFF2` and a lime dot `#C8F542`, for dark backgrounds. 544.48 × 90.44. |
| `svg/pickmajob-logo-black.svg` | One colour `#0B0C0F`, for light backgrounds. |
| `svg/pickmajob-logo-white.svg` | One colour `#FFFFFF`, for images and colour fills. |
| `svg/pickmajob-favicon.svg` | The app mark on a 48 × 48 tile with 8/48 padding, for large sizes. |
| `png/pickmajob-logo-{primary,black,white}-{1000,2000}w.png` | The wordmark on a transparent background. |
| `favicon/favicon.svg` | The browser-tab icon, with tighter 5/48 padding so it reads at 16 and 32 px. |
| `favicon/favicon.ico` | 16, 32 and 48 px in one file. |
| `favicon/favicon-{16,32,48}.png` | The same sizes as single PNGs. |
| `favicon/apple-touch-icon.png` | 180 × 180, full bleed, because iOS rounds the corners itself. |
| `favicon/icon-{192,512}.png` | Web app manifest icons, rounded tile. |
| `social/og-image-1200x630.png` | Link preview image, exported from the Figma frame "Asset / OG image / 1200×630". |
| `social/pickmajob-logo-motion-1080.mp4` | 1080 × 1080, 60 fps, 3.5 s (0.3 s lead, 2 s motion, 1.2 s hold), H.264. |
| `web/pickmajob-logo.js` | The animated logo as an ES module with no dependencies. 15.6 KB, or 6.8 KB gzipped. |
| `web/demo.html` | A demo page: header size on dark and light, plus a large version. Open it through a local server, because browsers block module imports from `file://`. |

The project-files storage adds a provenance `<metadata>` block of about 8 KB to each SVG. Strip it before shipping, for example with SVGO's default preset.

The scripts and tests that built and checked these files are in `../source/` (see its README).

The Figma file has a saved version, "Logo final (D-101, D-105)", made on 2026-12-11.

## Using the animated logo

```tsx
import { useEffect, useRef } from 'react';
import { mountLogo } from './pickmajob-logo.js';

export function Logo({ tone = 'dark' }: { tone?: 'dark' | 'light' }) {
  const ref = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    const logo = mountLogo(ref.current!, { tone });
    return () => logo.destroy();
  }, [tone]);
  return <a ref={ref} href="/" aria-label="Pick Ma Job home" style={{ display: 'block', width: 169 }} />;
}
```

- `mountLogo(host, { tone })` draws the logo into `host` and plays it.
  - It plays again when the pointer enters `host` or `host` gets focus.
  - A hover during a run is ignored, so the animation never restarts halfway.
- `tone: 'light'` gives the one-colour version (D-94).
- With `prefers-reduced-motion: reduce`, the logo is always still.
- The SVG has `role="img"` and `aria-label="Pick Ma Job"`. Give the link its own label, such as "Pick Ma Job home".
- How the motion works: each letter is masked by thick centre-line strokes that animate `stroke-dashoffset`. The masks are on only while the letters draw. They are removed when the last stroke's `animationend` fires, never on a timer, so the resting logo is the plain glyphs and a run that starts late (hidden tab or frame, slow load, frame-by-frame capture) never shows the whole word early.

### Timing (2 s in total)

| Time | What happens |
|---|---|
| 0 to 1.4 s | The letters draw on stroke by stroke, left to right. Letters start 0.1 s apart, and strokes within a letter start 0.12 s apart. |
| 0.25 to 0.7 s | Twelve grey job points (`#737A86`) pop up across the word. |
| 0.75 to 1.5 s | The points stream to the i, and eleven fade out on the way. |
| 1.5 to 2 s | The last point lands, grows with a slight overshoot, turns lime and sends one ripple. |

## Usage rules

- **Clear space:** keep a margin of x on every side, where x is the height of the o. That is 53.75 units on the 544-unit master, about 10% of the width.
- **Minimum size:**
  - The wordmark is 96 px wide at the smallest. Below that, use the app mark.
  - Animate the wordmark only at 120 px wide or more.
  - The app mark is 16 px at the smallest.
- **Don't:**
  - put the lime dot on a light background
  - recolour the letters
  - stretch or squash the logo
  - move or resize the dot

## Checks run (Chromium, Playwright)

- **Masks:** at their end state the stroke masks cover 100% of every glyph. 0 pixels are uncovered at 4× scale.
- **Page errors:** none.
- **Masks off:** once the last stroke ends (1.42 s) no letter is masked.
- **Late start:** with the logo hidden for 0.3, 1 and 1.8 s after it mounts, no sample shows the letters unmasked before every stroke has ended. The old 1.6 s timer failed this test.
- **MP4:** every one of the 210 frames was checked. The letter pixel count only grows, and no frame before 1.1 s shows the whole word.
- **Hover:** hovering replays the full animation, and a second hover mid-run is ignored.
- **Reduced motion:** no animations run.
- **Phone:** the review page fits a 390 px screen.

## Cost

ESTIMATE: $0/month. The logo is static files on the existing host. Each page view adds about 6.8 KB gzipped of JS, served once and then cached.
