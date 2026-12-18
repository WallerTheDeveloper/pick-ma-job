# Task 03 — Scroll engine and display modes

**Size:** M  
**Status:** todo  
**Priority:** HIGH  
**Depends on:** T02

## Goal

Port the prototype's scroll engine. Chapters pin while you scroll and report progress from 0 to 1, and the engine drives the header bar. Build the reduced-motion and no-JS modes alongside it.

## Problem

In the prototype, the engine is one inline script that queries the DOM by selector. The app needs it as typed modules that start once from React and clean up after themselves, so they're safe under StrictMode's double mount.

## Design

**Helpers**
- Port `cl`, `sm`, `lerp`, `io`, `cam`, `P`, `quad`, `floor`, `placeTag` and `sprite` into `landing/math.ts` (pure functions) and `landing/draw.ts` (canvas), with types.
- The numbers stay the same as in the prototype.

**Scene contract**
- `interface Scene { measure(): void; render(p: number): void }`.
- One scene per pinned chapter, A to F.

**Engine (`landing/engine.ts`)**
- `startLanding(els, scenes): () => void` returns a cleanup function.
- Per chapter:
  - the target progress comes from the scroll position (`progOf`);
  - the current value eases towards it by 0.14 per frame;
  - `render(p)` runs only when the value changes.
- `nav()` works as in the prototype:
  - the active chapter is the last one whose top is at or above half the viewport height;
  - each bar segment gets its `--f` fill;
  - the header shows the active chapter's name.
- Listeners:
  - `scroll` (passive) schedules a frame;
  - `resize` and `document.fonts.ready` both trigger a measure.
- Cleanup removes the listeners and cancels the pending frame.

**Modes**
- **`motion`:**
  - each chapter section gets its length from `--len`: 440, 300, 560, 300, 300 and 240 `vh`;
  - its inner block is `position: sticky`.
- **`still` (reduced motion):**
  - nothing is pinned;
  - every scene renders once at `p = 1`;
  - it renders again on resize.
- **No JS:**
  - the stacked static layout uses the prototype's `html:not(.js)` rules;
  - every fact stays readable.

## Acceptance criteria

- [ ] Scrolling drives the chapter bar and the chapter name as in the prototype.
- [ ] With reduced motion, no section is pinned and every scene shows its end state.
- [ ] Mounting, unmounting and mounting again in development leaves exactly one set of listeners.
- [ ] Unit tests cover the pure helpers in `math.ts`.
