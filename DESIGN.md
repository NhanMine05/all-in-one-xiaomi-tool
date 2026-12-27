# Design System — Xiaomi Recovery-to-Fastboot Studio

> Dual-mode **Cobalt Bento Operate Workbench** for PySide6 (Qt6) Windows Desktop.
> Source of truth in code: `ui/theme.py`, `ui/styles.py`, `ui/widgets.py`, `ui/icons.py`.

## Mode & Visual World

- **Mode:** Operate (high-trust desktop flashing & ROM workbench).
- **Default Theme:** Light (`#EDF1F7` ice-slate canvas + `#FFFFFF` elevated `18px` Bento cards + `#1D54B5` Royal Cobalt accent + `#0F172A` active navigation ink).
- **Dark Theme:** Midnight Cobalt (`#0C1220` canvas + `#131C2E` elevated Bento cards + `#2563EB` Cobalt accent + `#F1F5F9` ink).
- **Theme Switching:** Real-time live switch via top-bar Sun/Moon button and Settings dropdown, persisted in `config.json` (`theme: "light" | "dark"`, `sidebar_expanded: bool`).

## Shell Architecture

- **Detached Brand Tile:** `44×44px` Royal Cobalt tile (`radius 14px`) pinned top-left above the floating navigation rail; returns to Overview on click.
- **Floating Collapsible Icon Rail (`QFrame#NavRail`):** Detached `20px`-rounded capsule floating `14px` off the canvas with ambient offset shadow. Compact icon-only (`62px` wide, full tooltips, deep-ink `#0F172A` active square in Light / `#2563EB` in Dark) with 1-click expand toggle (`228px` wide) revealing all 12 Vietnamese/English labels.
- **Borderless Top Header:** Transparent header over canvas containing page title & 1-line subtitle on the left, and live Device Status pill, Quick-Jump tool search pill, Refresh Device icon button, Light/Dark toggle icon button, and VI/EN pill switcher on the right.

## Verified Contrast Tokens (WCAG AA >= 4.5:1)

| Role | Light Mode | Dark Mode | Usage |
|------|------------|-----------|-------|
| `canvas_bg` | `#EDF1F7` | `#0C1220` | Window canvas |
| `panel_bg` | `#FFFFFF` | `#131C2E` | Elevated Bento cards (`radius 18px`) |
| `well_bg` | `#F4F7FB` | `#0D1525` | Recessed stat wells, inputs, table headers |
| `text_primary` | `#0F172A` | `#F1F5F9` | Headings, values, primary copy |
| `text_secondary` | `#475569` | `#A8B8D0` | Subtitles, secondary labels |
| `text_muted` | `#5B6B82` | `#8395B0` | Metadata keys, helper copy (>= 4.79:1) |
| `accent` / `accent_on` | `#1D54B5` / `#FFFFFF` | `#2563EB` / `#FFFFFF` | Primary CTAs, active controls |
| `hero_start` → `hero_end` | `#1947A6` → `#215AC7` | `#173A8A` → `#1D4ED8` | Single committed Hero card (`#FFFFFF` / `#EBF2FF` ink) |
| `success_fg` / `success_bg` | `#047857` / `#ECFDF5` | `#34D399` / `#0F2620` | Ready, unlocked, anti-brick guard |
| `warning_fg` / `warning_bg` | `#B45309` / `#FFFBEB` | `#FBBF24` / `#291F0F` | Missing tools/drivers, caution |
| `danger_fg` / `danger_bg` | `#B91C1C` / `#FEF2F2` | `#FB7185` / `#2C141A` | Locked BL, destructive clean flash |
| `log_bg` / `log_info` | `#F8FAFC` / `#1E293B` | `#090E18` / `#DCE4F0` | Live log console & terminal |

## Craft & Anti-Slop Rules

- **Real telemetry only:** Overview Bento cards render live `DeviceStateStore`, `ToolManager` (`N/4` arc gauge), `DriverCheckResult`, and real `shutil.disk_usage` capacity — never decorative fake sparklines.
- **No one-sided accent bars:** Semantic alerts and status badges use full `1px` borders, tinted surfaces, and crisp 2px-stroke Lucide SVG icons from `ui/icons.py`.
- **No emoji icons:** Every icon renders from `ui/icons.py` via `set_themed_icon` / `set_themed_pixmap` so theme toggles re-tint every icon instantaneously.
- **Ambient offset shadows only:** Cards lift with soft offset blur (`0, 4px, blur 18px`), never zero-offset colored glows.
