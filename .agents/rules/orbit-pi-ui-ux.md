# OrbitPi UI/UX Design System Rules

- **Design Skill:** Always activate `ui-ux-pro-max` before creating, redesigning, or reviewing any web UI in OrbitPi (`04-remote`, `06-pos`, `08-agv-apps`, `03-adblock/extension`).
- **Source of Truth:** Follow `design-system/orbitpi/MASTER.md` and semantic tokens in `design-system/orbitpi/tokens.css` (and check `design-system/orbitpi/pages/<page>.md` if present).
- **Visual Direction (Dark Command Center):**
  - Background `#0F172A` | Surface Card `#1B2336` | Elevated/Muted `#272F42` | Accent `#22C55E` | Destructive `#EF4444` | Border `#475569` (with subtle alpha for hairline dividers).
  - Typography: `"Fira Code"` for telemetry/tickers/KPIs/headings + `"IBM Plex Sans Thai"` / `"Fira Sans"` for Thai & English body text (`tabular-nums` for all live metrics and prices).
- **UX & Accessibility (Non-Negotiable):**
  - Use crisp inline SVG icons (Lucide/Heroicons style) — never use raw emojis as UI icons.
  - Minimum `44x44px` touch target for interactive buttons/controls on mobile & tablet (especially POS and Remote Panel).
  - Maintain WCAG AA contrast (`>= 4.5:1`), visible `:focus-visible` rings, clear loading/empty/error states, and `prefers-reduced-motion` support.
  - Zero heavy JS frameworks on Pi 4 static UIs — prefer lightweight semantic HTML + TailwindCSS + CSS custom properties from `tokens.css`.
