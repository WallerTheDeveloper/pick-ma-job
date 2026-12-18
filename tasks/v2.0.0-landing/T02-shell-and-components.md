# Task 02 — Theme, page shell and shared components

**Size:** M  
**Status:** todo  
**Priority:** HIGH  
**Depends on:** T01

## Goal

Build the tokens, the document head, the header, the footer, the logo, the Button `xl` size and CopyField. After this, each chapter only adds its own content.

## Problem

All seven chapters share the header, the tokens, the buttons and the connector-URL field. The prototype has a logo placeholder, loads fonts from Google, and has no skip link.

## Design

**Tokens (`app/app.css`)**
- shadcn variable names under `:root`, with `@theme inline` mappings and `color-scheme: dark`. Values are in PLAN choice 5, taken from the prototype's `--bg`, `--s1`, `--s2`, `--line`, `--ink`, `--mut` and `--lime`.
- Fonts: `--font-sans` is Geist Variable and `--font-mono` is Geist Mono Variable.
- The focus ring is a 2 px lime outline with a 3 px offset, as in the prototype.

**Document (`app/root.tsx`)**
- `lang="en"`, the title, the meta description and the canonical `https://pickmajob.cc/`.
- Open Graph and Twitter tags using `/og-image-1200x630.png`.
- `theme-color` #0B0C0F.
- Icons: `favicon.ico`, `favicon.svg`, `apple-touch-icon.png`, and `site.webmanifest` with the 192 and 512 icons.
- The mode script (PLAN choice 6).
- A "Skip to content" link to `#main`.

**Assets**
- Copy them from `design/logo/final/` into `web/public/`.
- Remove the `<metadata>` block from every SVG, as the logo README asks.

**Logo (`components/logo.tsx`)**
- The prerendered HTML holds the static primary SVG.
- After hydration, `mountLogo(host, { tone: 'dark' })` from `app/lib/logo/pickmajob-logo.js` (copied, with a type declaration) animates it, and `destroy()` runs on unmount.
- The link label is "Pick Ma Job home".
- At 600 px wide or less, the app mark is shown instead (PLAN choice 7).

**Header (`components/site-header.tsx`)**
- As the prototype's `.top`: the logo, then the 7-segment chapter bar.
- Each segment links to its chapter's id, has its own aria-label, and fills with `--f`.
- After the bar: the current chapter's name (`aria-hidden`) and the "Add to Claude" button, linking to `#add`.
- It exposes refs for the engine (T03).

**Button (`components/ui/button.tsx`)**
- The shadcn button, styled as the prototype's `.btn`: pill shape, lime fill, ink text, 44 px tall.
- New size `xl`: 52 px tall with 18 px text (D-89).

**CopyField (`components/copy-field.tsx`, D-85)**
- A pill holding the value in Geist Mono, with the Copy button inside. It has a `label` and a `wide` variant for Start (T06).
- Without JS: the button is hidden and the value has `user-select: all`.
- With JS, on success: the button reads "Copied" and the status reads "Copied to your clipboard." Both revert after 2 s.
- With JS, on failure: the value is selected and the status reads "Couldn't copy. Select the text and press Ctrl+C or ⌘C."
- The status sits in `role="status"` with `aria-live="polite"`.
- A `text` prop copies a given text instead of the visible value. Chapter D's "Copy message" uses it.

**Footer (`components/site-footer.tsx`)**
- The static wordmark, then the GeoNames credit with links to geonames.org and CC BY 4.0, then "Version 2.0.0" (from `APP_VERSION`).
- No "Design prototype" line.

## Acceptance criteria

- [ ] Unit tests cover CopyField: success, failure, the 2 s reset, and the button hidden without the `js` class.
- [ ] The header and footer match the prototype at 1280, 768 and 360 px. Screenshots go in the PR.
- [ ] The logo animates on load and on hover, and stays still with reduced motion. With JS off, the static SVG shows.
- [ ] The skip link is the first focusable element, and it moves focus to `main`.
