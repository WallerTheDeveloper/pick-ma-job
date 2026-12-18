# Task 04 — Chapter A: the filter story

**Size:** M  
**Status:** todo  
**Priority:** HIGH  
**Depends on:** T03

## Goal

Rebuild chapter A from the prototype: the hero, the 3D filter canvas, the tags, the five steps and the scroll hint. The owner said the block stays as it is (D-76). The intro text uses the 20 px lime style (D-88).

## Problem

Chapter A is the first screen, and the only one with the `h1`. Its scene is the largest piece of code in the prototype (`build`, `mA` and `rA`).

## Design

**Markup**, copied from the prototype's `#story` section:
- The `h1`: "Only the jobs you'd actually take."
- The lede paragraph.
- A CopyField with the connector URL.
- The "How to add it" link (to `#add`) and the line "No account. Nothing stored."
- The five steps: Job boards, Language, Work rights, Fit, Your chat.
- The hint "Scroll to follow one search ↓".
- The five tags, which are `aria-hidden`.

**Scene (`scenes/filter.ts`)**
- Port of `build`, `mA` and `rA`.
- The random generator is seeded with 20261210.
- Below 900 px wide it uses the phone layout, with fewer points.
- Tags are hidden where they would cover the hero text or the steps.

**Steps**
- With motion: only the active step is shown on phones, and its fill follows `--f`.
- With reduced motion or no JS: all steps are shown and fully filled.

## Acceptance criteria

- [ ] Screenshots at 1280, 768 and 360 px, at progress 0, 0.5 and 1, show the same scene as the prototype.
- [ ] The page has exactly one `h1`.
- [ ] With JS off, the hero, the URL and the five steps are readable. The canvas and tags are decorative (`aria-hidden`).
