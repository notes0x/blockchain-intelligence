# design-sync notes — Blockchain Intelligence UI

Project: `6de497d0-2eff-4d2c-8573-71ee8d84abca` → https://claude.ai/design/p/6de497d0-2eff-4d2c-8573-71ee8d84abca
Run from `dashboard/frontend/`.

## This is a Vite app, not a component library
- No library build / no `dist` entry / no `.d.ts`. Components are **default
  exports** in `src/components/*.jsx`.
- A synth `export *` entry would silently drop those default exports, so we
  feed the converter a hand-written **named-export barrel**
  `.design-sync/ds-entry.jsx` via `--entry`. Keep it in sync when the scoped
  component set changes.
- Props are hand-written in `cfg.dtsPropsFor` (no types to extract). The
  `[DTS_REACT]` warning (`@types/react` not in repo node_modules) is harmless
  because every prop body is supplied via config.

## Scope (first sync)
- Synced 8 reusable/presentational components: AlertCard, ScoreCard,
  ScoreBadge, TokenBadge, CopyAddress, LabelButton, LabelModal, WatchButton.
- **Excluded** (data/context-bound, would render poorly in isolation):
  ControlTab, InvestigateTab, MonitorTab, SignalsTab, TraceTab, TriageTab,
  TraceGraph, LiveStream, and the individual `Icons.jsx` exports. Add later
  if wanted (each needs an authored preview + realistic data).

## CSS — Tailwind must be recompiled before each build
- `cfg.cssEntry` = `.design-sync/compiled.css`, produced by `cfg.buildCmd`:
  `node_modules/.bin/tailwindcss -i src/index.css -o .design-sync/compiled.css --minify`.
- Tailwind purges by content (`src/**`), so **re-run buildCmd whenever
  src changes** or utility classes used by components will be missing.
- Author previews with inline styles / token vars, NOT new Tailwind classes
  (a class not present in `src` won't be in compiled.css).

## Fonts (user decision: load from Google Fonts)
- The app declares JetBrains Mono / Fira Code / Inter but never ships or loads
  them (no @font-face, no <link>) — it silently falls back to system fonts.
- We fetch Google's @font-face CSS (remote gstatic woff2 URLs) into
  `.design-sync/fonts.css` and wire it via `cfg.extraFonts`. Re-fetch if the
  family/weight set changes (Chrome UA, css2 API).

## Render check / capture (Playwright)
- No playwright in repo node_modules; installed the `playwright` pkg into
  `.ds-sync/` with `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`.
- Chromium is cached. Export before validate/capture:
  `export DS_CHROMIUM_PATH="$HOME/.cache/ms-playwright/chromium-1228/chrome-linux64/chrome"`

## Preview gotchas (already handled in .design-sync/previews/)
- **WatchButton** calls `fetch('/api/watchlist/check/:addr')` on mount; no
  backend in the sandbox → it would show its red error state. The preview
  stubs `window.fetch` to return `{watched:false}` (resting state).
- **LabelModal** is a `position:fixed; inset:0` overlay (out of document
  flow, can't be screenshotted). The preview wraps it in a `transform`ed box
  (becomes the containing block + gives real layout height) and uses
  `cfg.overrides.LabelModal` cardMode `single`, viewport `560x780`.
- AlertCard / ScoreCard use `cardMode: "column"` (full-width rows).

## Re-sync risks (what can silently go stale)
- `.design-sync/compiled.css` is GENERATED — stale if `src/index.css` or
  component classes change and buildCmd isn't re-run. (When in doubt rebuild.)
- `.design-sync/fonts.css` points at remote gstatic URLs — depends on
  network/CDN at render time; family list is frozen at fetch time.
- The named-export barrel and `cfg.componentSrcMap` / `cfg.dtsPropsFor` must
  be updated together when components are added/removed/renamed.
- WatchButton's resting-state fidelity depends on the fetch stub; if its data
  contract changes upstream, update the stub.
