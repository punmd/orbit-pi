# OrbitPi UI/UX Design System Rules (Claude × Apple Liquid Glass)

- **Design Skill:** Always activate `ui-ux-pro-max` before creating, redesigning, or reviewing any web UI in OrbitPi (`04-remote`, `06-pos`, `08-agv-apps`, `03-adblock/extension`).
- **Approved Visual Direction (Claude Web × Apple Liquid Glass):**
  - **Warm Light Glass (Default):** Base `#F4F1EA` + soft ambient mesh orbs (Terracotta, Amber, Sky, Sage), frosted translucent glass surfaces (`backdrop-filter: blur(28px) saturate(185%)`), top-edge specular rim highlight (`inset 0 1.5px 0 rgba(255,255,255,0.92)`), Terracotta Accent `#D97757`, Primary Ink `#141413`.
  - **Warm Dark Glass (1-Click Toggle, persisted in `localStorage`):** Base `#1A1918`, dark translucent glass (`rgba(255,255,255,0.12)` -> `0.04`), Terracotta `#E08263`, Primary Ink `#F5F3EE`.
  - **Typography:** Editorial Serif (`Newsreader` + `Noto Serif Thai`) for greetings/headlines + `IBM Plex Sans Thai` / `Inter` for body + `JetBrains Mono` (`tabular-nums`) for live telemetry, ports, and tickers.
- **UX & Accessibility (Non-Negotiable):**
  - Crisp inline SVG icons only — never use raw emojis as UI icons.
  - Minimum `40–44px` touch targets, visible `:focus-visible` rings, WCAG AA contrast (`>= 4.5:1`), and `prefers-reduced-motion` support.
  - Reference preview & tokens live in `design-system/orbitpi/`.
