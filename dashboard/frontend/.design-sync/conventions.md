# Blockchain Intelligence UI — how to build with this system

A dark, terminal-styled design system for on-chain forensics dashboards.
Components are imported from `window.BlockchainUI.*` and render with no
provider wrapper — they self-style with inline styles plus the CSS custom
properties (design tokens) defined in `styles.css`.

## Setup — no provider, but a dark canvas + tokens are required

There is **no** ThemeProvider or context to wrap. Two things must be true for
components to look right:

1. `styles.css` is loaded (it defines all `--*` tokens and the few utility
   classes the components reference). Without it, tokens fall back to nothing
   and components render unstyled.
2. The surface is **dark**. This system is designed for a near-black page.
   Put content on `var(--bg-page)` (`#0D0F17`); cards sit on
   `var(--bg-card)` / `var(--bg-elevated)`. On a white background the
   secondary/dim text colors wash out.

```jsx
<div style={{ background: "var(--bg-page)", minHeight: "100vh",
              fontFamily: "var(--font-ui)", padding: 24 }}>
  <AlertCard alert={alert} onInvestigate={fn} onLabelAddress={fn} />
</div>
```

## Styling idiom — CSS variables (tokens), not a class framework

Style with the token variables below via inline styles. Do **not** invent
class names — this system has no utility-class vocabulary of its own (the one
exception: `ScoreCard` internally uses a Tailwind `navy`/`alert`/`priority`
palette, but you compose around it, not inside it).

Surfaces & borders: `--bg-page`, `--bg-card`, `--bg-elevated`, `--bg-input`,
`--border-dim`, `--border-normal`, `--border-bright`.

Text: `--text-primary`, `--text-secondary`, `--text-dim`.

Accents (status + interaction): `--accent-amber` (primary CTA / labels),
`--accent-blue`, `--accent-cyan` (addresses & links), `--accent-green`
(safe / positive), `--accent-red` (danger), `--accent-purple`.

Risk score bands: `--score-critical`, `--score-high`, `--score-medium`,
`--score-low` (also drive `ScoreBadge` and `ScoreCard`).

Token colors: `--token-usdc-bg`, `--token-usdt-bg`, `--token-eth-bg`
(used by `TokenBadge`).

Type: `--font-mono` (addresses, hashes, numbers, badges — almost everything
data-like is monospace) and `--font-ui` (prose, labels). Monospace is the
house voice; prefer it for any on-chain value.

## Components

`AlertCard`, `ScoreCard`, `ScoreBadge`, `TokenBadge`, `CopyAddress`,
`LabelButton`, `LabelModal`, `WatchButton`. Read each component's
`<Name>.prompt.md` for its prop contract and `<Name>.d.ts` for types. The
authoritative token list and the utility classes (`watch-btn`,
`alert-border-*`, `score-badge-critical`) live in `styles.css` — read it
before styling anything custom.

## Idiom example

```jsx
// A status row, the system's way: dark surface, mono values, accent by meaning
<div style={{ background: "var(--bg-card)", border: "1px solid var(--border-normal)",
              borderRadius: 2, padding: "12px 14px" }}>
  <CopyAddress address="0x28C6c06298d514Db089934071355E5743bf21d60" />
  <span style={{ fontFamily: "var(--font-mono)", color: "var(--accent-green)" }}>
    +3.53 ETH
  </span>
  <TokenBadge symbol="USDC" />
</div>
```
