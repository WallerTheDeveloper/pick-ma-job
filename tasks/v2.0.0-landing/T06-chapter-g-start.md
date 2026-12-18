# Task 06 — Chapter G: Start, and the footer

**Size:** S  
**Status:** todo  
**Priority:** MEDIUM  
**Depends on:** T02

## Goal

Build the centred Start section as decided in D-89, with the owner's follow-up changes from 2026-12-11: a white line and equal gaps. The footer goes below it.

## Problem

Start is the last call to action. Its sizes and gaps were tuned by hand in the prototype, so they need to carry over exactly.

## Design

Everything is centred:
- **Headline:** "Only the jobs you'd actually take." Size `clamp(44px, 7.4vw, 104px)`, max width 8.8em.
- **Label:** "Connector URL", above the field.
- **Field:** a `wide` CopyField, as wide as the headline:
  - 64 px tall;
  - the URL at 20 px, centred;
  - Copy on the right.
- **Button:** "See the six steps", Button size `xl`, linking to `#add`.
- **Line:** "No account. Nothing stored. Free while it's a prototype." It is 20 px, #EDEFF2, on one line on desktop.
- **Gaps:**
  - The gap from the field to the button equals the gap from the headline to the label: 32 px on desktop and tablet, 24 px on phones.
  - The "Copied" message shows inside that gap and doesn't push the button down.
- **Glow:** a lime glow centred behind the text.

On phones:
- The field is full width, with the URL at 16 px, or 15 px below 380 px wide.
- Copy sits inline.
- The line may wrap, at 17 px.

The footer (T02) closes the section.

## Acceptance criteria

- [ ] The section matches the prototype in screenshots at 1280, 768, 390 and 360 px.
- [ ] The URL stays on one line at 360 px.
- [ ] The two gaps measure the same in the browser.
