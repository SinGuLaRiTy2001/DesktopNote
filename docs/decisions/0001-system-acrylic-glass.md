# 0001. Notes use the system acrylic under a painted tint

- Status: Accepted
- Date: 2026-12-13

## Context

Notes are frosted glass. The glass must not flicker, lag behind the cursor or lose its blur
while a note moves, resizes or loses focus, and it must read well over any wallpaper.

## Decision

Each note asks DWM for the system acrylic and paints the theme's tint over it (`glass.py`,
`win_effects.py`). The window keeps a native frame, so it is not a layered window;
`WM_NCCALCSIZE` removes the frame again, and `WM_NCACTIVATE` keeps the acrylic active when the
note loses focus. Where the acrylic is unavailable, the note paints an opaque background.

## Alternatives considered

- A layered, translucent Qt window with its own blur: layered windows flicker on resize, and the
  acrylic lags behind the cursor.
- Blurring a screenshot of the desktop: it goes stale as soon as anything behind the note changes.
  It is used only briefly, as a stand-in while a window fades in (`motion.BackdropFade`).

## Consequences

The glass is Windows-only, and the full look needs Windows 11 22H2 or later. Transitions that
change a window's opacity hand over between a stand-in and the live acrylic.
