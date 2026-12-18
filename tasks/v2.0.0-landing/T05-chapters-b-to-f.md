# Task 05 — Chapters B to F

**Size:** L  
**Status:** todo  
**Priority:** HIGH  
**Depends on:** T03

## Goal

Rebuild these chapters as they are in the prototype:
- B, Your chat
- C, Add it
- D, First message
- E, Privacy
- F, Limits

They use the D-87 styling: 72 px headers and 20 px lime subtext, with the text and the visual centred as a pair. On phones the subtext stays hidden (owner's answer to question 7 under D-87).

## Problem

Each chapter has its own visual and its own scene: `rB` to `rF` and `mC`, `mE` and `mF` in the prototype. Every one of them also needs a readable state with JS off.

## Design

Each chapter is one component in `landing/chapters/` plus one scene in `landing/scenes/`. The copy is the prototype's, word for word.

**B — Your chat (`chat`)**
- Heading: "Up to 20 jobs. Best first."
- Subtext: "Example reply. The companies are made up."
- The example reply: the user's message, an intro line, four jobs and a closing line.
- Scores are plain text, such as "9/10 ·" (D-86).
- Lime tags label three parts of the first job: "fit out of 10", "why it fits" and "employer's own page".
- The scene grows the panel, reveals items at their `data-at` points and scrolls the content up.

**C — Add it (`setup`)**
- Heading: "Add it to Claude once."
- A CopyField with the URL.
- The note "Free plan: one custom connector." with a link to Claude's help article.
- A generic, unbranded settings mock-up (D-80) with a cursor that moves through the six steps.
- The six steps, worded as in the prototype. They were checked against Claude's help article on 2026-12-11 (PLAN, facts).
- Without JS, the mock-up shows its last screen.

**D — First message (`message`)**
- Heading: "Tell Claude three things."
- Subtext: "Then add your role and experience for sharper scores."
- The message types itself. As each required part finishes, it is underlined in lime and its chip lights up.
- The three required chips are languages, work countries and country of residence. The optional chip, role and experience, is dashed.
- A "Copy message" button (CopyField `text` prop). The send button lights up at the end.

**E — Privacy (`privacy`)**
- Heading: "Used for one search. Then gone." It has no subtext.
- The profile card dissolves into dust on a canvas, and "Nothing kept" appears.
- Three tiles follow: No account, Nothing stored, You apply on the employer's site.

**F — Limits (`coverage`)**
- Heading: "What it covers today."
- Three lime bullets: "Companies' public job boards only.", "Mostly tech and startup companies.", "More sources are coming."
- A 3D coverage view with two tags: "Tech and startups" and "Other sectors: more coming". The ": more coming" part is hidden at 600 px wide or less.

## Acceptance criteria

- [ ] Each chapter matches the prototype in screenshots at 1280, 768 and 360 px, at its start, middle and end.
- [ ] With JS off:
  - [ ] the setup mock-up shows its last screen;
  - [ ] the message shows in full, with its chips lit;
  - [ ] the profile and the three tiles are visible;
  - [ ] all the text is readable.
- [ ] Only the prototype's made-up companies appear. There are no salaries, no logos and no competitor names (brief 10.1).
