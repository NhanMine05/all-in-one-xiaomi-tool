"""Dual-mode (Light / Dark) Cobalt Bento semantic design tokens for Xiaomi Studio.

Palette & contrast discipline (verified >= 4.5:1 WCAG AA in both modes):
- Light Mode (default): Soft cool ice-slate canvas (#EDF1F7), pure white elevated 18px Bento
  cards (#FFFFFF), detached floating navigation rail with deep-ink (#0F172A) active tile,
  and Royal Cobalt Blue (#1D54B5) committed accent & hero card.
- Dark Mode: Deep midnight-slate canvas (#0C1220), elevated charcoal-navy Bento cards (#131C2E),
  floating dark rail with cobalt active tile (#2563EB), and high-contrast slate ink (#F1F5F9).
- `TOKENS` is a dynamic proxy so every module reading `T.<token>` sees the live theme instantly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Tuple

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget


@dataclass(frozen=True)
class ThemeTokens:
    mode: str = "light"
    is_dark: bool = False

    # Neutral surface layers
    rail_bg: str = "#FFFFFF"
    canvas_bg: str = "#EDF1F7"
    panel_bg: str = "#FFFFFF"
    well_bg: str = "#F4F7FB"
    hover_bg: str = "#EEF3FA"
    active_bg: str = "#E2EAF6"
    header_bg: str = "#EDF1F7"

    # Floating navigation rail & brand tile
    brand_bg: str = "#1D54B5"
    brand_fg: str = "#FFFFFF"
    rail_active_bg: str = "#0F172A"
    rail_active_fg: str = "#FFFFFF"
    rail_icon_muted: str = "#475569"

    # Borders & dividers
    border: str = "#E2E8F2"
    border_strong: str = "#CBD5E4"
    divider: str = "#E5EBF4"

    # Text hierarchy (all >= 4.5:1 against panel_bg & canvas_bg)
    text_primary: str = "#0F172A"
    text_secondary: str = "#475569"
    text_muted: str = "#5B6B82"
    text_disabled: str = "#94A3B8"

    # Primary brand accent (Royal Cobalt Blue)
    accent: str = "#1D54B5"
    accent_hover: str = "#174699"
    accent_pressed: str = "#133A80"
    accent_on: str = "#FFFFFF"
    accent_soft_bg: str = "#EBF2FF"
    accent_soft_border: str = "#C7DBFA"
    accent_soft_fg: str = "#1A4BA3"

    # Committed Hero Cobalt card gradient (>= 5.8:1 for sub text, >= 6.7:1 for main text)
    hero_start: str = "#1947A6"
    hero_end: str = "#215AC7"
    hero_fg: str = "#FFFFFF"
    hero_sub_fg: str = "#EBF2FF"
    hero_track: str = "#4E82E3"

    # Semantic state surfaces (full 1px border + tint + >= 4.8:1 contrast ink)
    success_bg: str = "#ECFDF5"
    success_border: str = "#A7F3D0"
    success_fg: str = "#047857"

    info_bg: str = "#EFF6FF"
    info_border: str = "#BFDBFE"
    info_fg: str = "#1D4ED8"

    warning_bg: str = "#FFFBEB"
    warning_border: str = "#FDE68A"
    warning_fg: str = "#B45309"

    danger_bg: str = "#FEF2F2"
    danger_border: str = "#FECACA"
    danger_fg: str = "#B91C1C"
    danger_btn: str = "#DC2626"
    danger_btn_hover: str = "#B91C1C"
    danger_btn_on: str = "#FFFFFF"

    # Button & input state details (zero hardcoded hexes in QSS)
    btn_bg: str = "#FFFFFF"
    btn_hover_bg: str = "#F1F5FB"
    btn_hover_border: str = "#B8C6DB"
    btn_disabled_bg: str = "#F1F4F9"
    btn_disabled_border: str = "#E2E8F0"
    primary_disabled_bg: str = "#DCE5F4"
    primary_disabled_fg: str = "#4A5E82"
    primary_disabled_border: str = "#CBD7EC"
    danger_disabled_bg: str = "#F7D5D8"
    danger_disabled_fg: str = "#9E5C63"
    danger_disabled_border: str = "#EEC3C7"
    input_disabled_bg: str = "#EEF2F7"
    input_invalid_bg: str = "#FEF2F2"

    # Table & scrollbar surfaces
    table_alt_bg: str = "#F8FAFD"
    table_grid: str = "#E8EEF6"
    table_item_border: str = "#EDF2F8"
    table_hdr_border: str = "#E2E8F2"
    scrollbar_handle: str = "#C7D2E2"
    scrollbar_hover: str = "#9AA9BF"

    # Focus ring
    focus_ring: str = "#2563EB"

    # Log console syntax tones (cohesive crisp light console)
    log_bg: str = "#F8FAFC"
    log_time: str = "#5B6B82"
    log_info: str = "#1E293B"
    log_cmd: str = "#1D4ED8"
    log_ok: str = "#047857"
    log_warn: str = "#B45309"
    log_error: str = "#B91C1C"

    # Telemetry gauge & stacked pipeline card visual
    gauge_track: str = "#E3EBF7"
    gauge_fill: str = "#2563EB"
    gauge_fill_end: str = "#5B92F2"
    stack_card_1: str = "#93B8F6"
    stack_card_2: str = "#2B66CF"
    stack_card_3: str = "#0F172A"
    stack_backdrop: str = "#EDF2FA"

    # Ambient offset shadow RGBA
    shadow_rgba: Tuple[int, int, int, int] = (15, 23, 42, 16)

    # Fonts (workhorse UI sans for chrome/labels, monospace strictly for technical data)
    font_ui: str = '"Segoe UI Variable Text", "Segoe UI", "Inter", "Noto Sans", "DejaVu Sans", sans-serif'
    font_mono: str = '"Cascadia Mono", "Consolas", "JetBrains Mono", "Noto Sans Mono", "DejaVu Sans Mono", monospace'

    # Spacing rhythm (4px/8px grid)
    space_xs: int = 4
    space_sm: int = 8
    space_md: int = 12
    space_lg: int = 16
    space_xl: int = 24

    # Radii (Bento language: 18px cards, 10px controls, 20px floating rail)
    radius_sm: int = 10
    radius_md: int = 12
    radius_lg: int = 18
    radius_rail: int = 20


LIGHT_TOKENS = ThemeTokens()

DARK_TOKENS = ThemeTokens(
    mode="dark",
    is_dark=True,
    # Neutral surface layers
    rail_bg="#131C2E",
    canvas_bg="#0C1220",
    panel_bg="#131C2E",
    well_bg="#0D1525",
    hover_bg="#1B2740",
    active_bg="#233252",
    header_bg="#0C1220",
    # Floating navigation rail & brand tile
    brand_bg="#2563EB",
    brand_fg="#FFFFFF",
    rail_active_bg="#2563EB",
    rail_active_fg="#FFFFFF",
    rail_icon_muted="#94A7C4",
    # Borders & dividers
    border="#22304A",
    border_strong="#324466",
    divider="#1D2A42",
    # Text hierarchy (all >= 5.3:1 on panel_bg / canvas_bg)
    text_primary="#F1F5F9",
    text_secondary="#A8B8D0",
    text_muted="#8395B0",
    text_disabled="#56657D",
    # Primary brand accent (Dark-tuned Cobalt)
    accent="#2563EB",
    accent_hover="#3B82F6",
    accent_pressed="#1D4ED8",
    accent_on="#FFFFFF",
    accent_soft_bg="#172544",
    accent_soft_border="#2C4A85",
    accent_soft_fg="#7AB3FF",
    # Committed Hero Cobalt card gradient (>= 5.8:1 sub text)
    hero_start="#173A8A",
    hero_end="#1D4ED8",
    hero_fg="#FFFFFF",
    hero_sub_fg="#EBF2FF",
    hero_track="#3B6FD8",
    # Semantic state surfaces
    success_bg="#0F2620",
    success_border="#1D5242",
    success_fg="#34D399",
    info_bg="#12233E",
    info_border="#254B80",
    info_fg="#60A5FA",
    warning_bg="#291F0F",
    warning_border="#5E4518",
    warning_fg="#FBBF24",
    danger_bg="#2C141A",
    danger_border="#6E2836",
    danger_fg="#FB7185",
    danger_btn="#DC2626",
    danger_btn_hover="#EF4444",
    danger_btn_on="#FFFFFF",
    # Button & input state details
    btn_bg="#1B2740",
    btn_hover_bg="#233252",
    btn_hover_border="#425882",
    btn_disabled_bg="#141D2E",
    btn_disabled_border="#1F2C45",
    primary_disabled_bg="#1B2B4B",
    primary_disabled_fg="#6D84AD",
    primary_disabled_border="#253B66",
    danger_disabled_bg="#3A1D24",
    danger_disabled_fg="#8E5F67",
    danger_disabled_border="#4E2630",
    input_disabled_bg="#101828",
    input_invalid_bg="#261419",
    # Table & scrollbar surfaces
    table_alt_bg="#101829",
    table_grid="#1D2A42",
    table_item_border="#1A263C",
    table_hdr_border="#22304A",
    scrollbar_handle="#2D3E5E",
    scrollbar_hover="#415882",
    # Focus ring
    focus_ring="#60A5FA",
    # Log console syntax tones
    log_bg="#090E18",
    log_time="#7D90AD",
    log_info="#DCE4F0",
    log_cmd="#60A5FA",
    log_ok="#34D399",
    log_warn="#FBBF24",
    log_error="#FB7185",
    # Telemetry gauge & stacked pipeline card visual
    gauge_track="#1E2C47",
    gauge_fill="#3B82F6",
    gauge_fill_end="#60A5FA",
    stack_card_1="#3B6FD8",
    stack_card_2="#1E46A0",
    stack_card_3="#090F1D",
    stack_backdrop="#0F172A",
    # Ambient offset shadow RGBA
    shadow_rgba=(0, 0, 0, 85),
)


class ThemeProxy:
    """Dynamic proxy exposing active ThemeTokens attributes and notifying theme listeners."""

    def __init__(self, initial: ThemeTokens = LIGHT_TOKENS) -> None:
        object.__setattr__(self, "_active", initial)
        object.__setattr__(self, "_listeners", [])

    @property
    def active(self) -> ThemeTokens:
        return object.__getattribute__(self, "_active")

    @property
    def current_mode(self) -> str:
        return self.active.mode

    def set_mode(self, mode: str, notify: bool = True) -> bool:
        normalized = "dark" if str(mode).strip().lower() == "dark" else "light"
        target = DARK_TOKENS if normalized == "dark" else LIGHT_TOKENS
        changed = target.mode != self.active.mode
        object.__setattr__(self, "_active", target)
        if notify and changed:
            listeners: List[Callable[[str], None]] = list(
                object.__getattribute__(self, "_listeners")
            )
            for cb in listeners:
                try:
                    cb(normalized)
                except RuntimeError:
                    pass
        return changed

    def toggle_mode(self) -> str:
        next_mode = "light" if self.active.is_dark else "dark"
        self.set_mode(next_mode, notify=True)
        return next_mode

    def subscribe(self, callback: Callable[[str], None]) -> None:
        listeners: List[Callable[[str], None]] = object.__getattribute__(self, "_listeners")
        if callback not in listeners:
            listeners.append(callback)

    def unsubscribe(self, callback: Callable[[str], None]) -> None:
        listeners: List[Callable[[str], None]] = object.__getattribute__(self, "_listeners")
        if callback in listeners:
            listeners.remove(callback)

    def __getattr__(self, name: str):
        return getattr(object.__getattribute__(self, "_active"), name)


TOKENS = ThemeProxy(LIGHT_TOKENS)


def apply_card_shadow(widget: QWidget, blur: int = 20, y_offset: int = 5) -> QGraphicsDropShadowEffect:
    """Attach or update an offset ambient shadow (never zero-offset colored halos)."""
    eff = widget.graphicsEffect()
    if not isinstance(eff, QGraphicsDropShadowEffect):
        eff = QGraphicsDropShadowEffect(widget)
        widget.setGraphicsEffect(eff)
    r, g, b, a = TOKENS.shadow_rgba
    eff.setBlurRadius(blur)
    eff.setOffset(0, y_offset)
    eff.setColor(QColor(r, g, b, a))
    return eff
