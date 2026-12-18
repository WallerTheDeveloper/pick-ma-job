# Task 07 — Acceptance checks

**Size:** M  
**Status:** todo  
**Priority:** HIGH  
**Depends on:** T04, T05, T06

## Goal

Before the PR, show that the page meets T12's landing criteria, the brief's accessibility rules, and matches the prototype.

## Problem

The page has three modes (motion, reduced motion and no JS), five target widths and several canvases. Checking them by eye alone would miss regressions.

## Design

A Playwright suite in `web/tests/e2e/` runs against the built `build/client`, served statically. It checks:

1. **Third parties (T12):** while the page loads and is scrolled to the end, no request goes to any host except the page's own.
2. **No JS:**
   - every chapter heading and fact is in the page text;
   - the copy buttons are hidden;
   - there is no horizontal scroll at 360 px.
3. **Reduced motion:** no section is sticky, and every scene is at its end state.
4. **Accessibility:** axe-core with the tags `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` and `wcag22aa` finds 0 violations in all three modes.
5. **Keyboard:**
   - the tab order runs from the skip link, through the header, into the content;
   - every control shows a visible lime focus ring;
   - every target is at least 24 × 24 px.
6. **Errors:** there are no console errors and no page errors.
7. **Widths:**
   - at 1440, 1280, 768, 390 and 360 px there is no horizontal scroll;
   - screenshots of each chapter go in the PR, beside the prototype's at the same scroll position.
8. **Prerender:** the raw `index.html`, without JS, contains every heading.
9. **Size:** the PR records the gzipped size of the JS, CSS and fonts, against the PLAN's 300 KB estimate.

## Acceptance criteria

- [ ] All nine checks pass.
- [ ] The PR includes the screenshots and the size report.
- [ ] Lint, typecheck and unit tests pass.
