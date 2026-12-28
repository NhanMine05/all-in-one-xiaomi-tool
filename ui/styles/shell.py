"""Quy tắc QSS cho khung ứng dụng: nền tổng thể, thanh điều hướng nổi (NavRail), thanh trên cùng, Quick Search và Bento card."""

from __future__ import annotations

from ui.theme import TOKENS as T


def build_shell_qss() -> str:
    """Sinh QSS phần khung ứng dụng Cobalt Bento từ các token chủ đề hiện hành."""
    tooltip_bg = T.rail_active_bg if not T.is_dark else T.panel_bg
    tooltip_fg = T.rail_active_fg if not T.is_dark else T.text_primary
    return f"""
/* ==== Global Base ==== */
QWidget {{
    color: {T.text_primary};
    font-family: {T.font_ui};
    font-size: 13px;
    selection-background-color: {T.accent_soft_bg};
    selection-color: {T.text_primary};
}}

QMainWindow, QDialog {{
    background-color: {T.canvas_bg};
}}

QScrollArea {{
    background: transparent;
    border: none;
}}

QScrollArea > QWidget > QWidget {{
    background: transparent;
}}

QToolTip {{
    background-color: {tooltip_bg};
    color: {tooltip_fg};
    border: 1px solid {T.border_strong};
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 500;
}}

/* ==== Detached Brand Tile & Floating Navigation Rail ==== */
QFrame#BrandTile {{
    background-color: {T.brand_bg};
    border: none;
    border-radius: 14px;
}}

QFrame#NavRail {{
    background-color: {T.rail_bg};
    border: 1px solid {T.border};
    border-radius: {T.radius_rail}px;
}}

QLabel#BrandTitle {{
    color: {T.text_primary};
    font-size: 14px;
    font-weight: 700;
}}

QLabel#BrandSubtitle {{
    color: {T.text_muted};
    font-size: 11px;
    font-weight: 500;
}}

QPushButton[navItem="true"] {{
    background-color: transparent;
    color: {T.text_secondary};
    border: 1px solid transparent;
    border-radius: 12px;
    padding: 9px 10px;
    text-align: left;
    font-size: 13px;
    font-weight: 500;
    min-height: 22px;
}}

QPushButton[navItem="true"][compact="true"] {{
    padding: 0px;
    text-align: center;
    min-width: 38px;
    max-width: 38px;
    min-height: 38px;
    max-height: 38px;
    border-radius: 12px;
}}

QPushButton[navItem="true"]:hover {{
    background-color: {T.hover_bg};
    color: {T.text_primary};
}}

QPushButton[navItem="true"][active="true"] {{
    background-color: {T.rail_active_bg};
    color: {T.rail_active_fg};
    border: 1px solid {T.rail_active_bg};
    font-weight: 600;
}}

QPushButton[navItem="true"][active="true"]:hover {{
    background-color: {T.rail_active_bg};
    color: {T.rail_active_fg};
}}

QPushButton[navItem="true"]:focus {{
    outline: none;
    border: 1px solid {T.focus_ring};
}}

QPushButton#RailToggleBtn {{
    background-color: transparent;
    color: {T.text_secondary};
    border: 1px solid transparent;
    border-radius: 11px;
    padding: 0px;
    min-width: 38px;
    min-height: 36px;
}}

QPushButton#RailToggleBtn:hover {{
    background-color: {T.hover_bg};
    color: {T.text_primary};
}}

QFrame#SafetyRailCard {{
    background-color: {T.success_bg};
    border: 1px solid {T.success_border};
    border-radius: {T.radius_md}px;
}}

/* ==== Borderless Floating Top Header ==== */
QFrame#TopBar {{
    background-color: transparent;
    border: none;
}}

QLabel#PageTitle {{
    color: {T.text_primary};
    font-size: 21px;
    font-weight: 700;
}}

QLabel#PageSubtitle {{
    color: {T.text_secondary};
    font-size: 12px;
    font-weight: 400;
}}

/* Quick Jump Search Pill */
QFrame#QuickSearchBox {{
    background-color: {T.panel_bg};
    border: 1px solid {T.border};
    border-radius: 13px;
}}

QFrame#QuickSearchBox[focused="true"] {{
    border: 1px solid {T.focus_ring};
}}

QLineEdit#QuickSearchInput {{
    background-color: transparent;
    border: none;
    color: {T.text_primary};
    padding: 4px 6px 4px 12px;
    font-size: 13px;
    min-height: 28px;
}}

QLineEdit#QuickSearchInput:focus {{
    border: none;
}}

QPushButton#QuickSearchBtn {{
    background-color: {T.rail_active_bg};
    color: {T.rail_active_fg};
    border: none;
    border-radius: 10px;
    min-width: 32px;
    max-width: 32px;
    min-height: 32px;
    max-height: 32px;
    padding: 0px;
}}

QPushButton#QuickSearchBtn:hover {{
    background-color: {T.accent};
}}

/* Live Quick Jump Autocomplete Dropdown */
QFrame#QuickSearchPopup {{
    background-color: {T.panel_bg};
    border: 1px solid {T.border_strong};
    border-radius: 14px;
}}

QFrame[quickSearchRow="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
}}

QFrame[quickSearchRow="true"]:hover {{
    background-color: {T.hover_bg};
    border: 1px solid {T.border};
}}

QFrame[quickSearchRow="true"][highlighted="true"] {{
    background-color: {T.accent_soft_bg};
    border: 1px solid {T.accent_soft_border};
}}

QLabel[quickSearchIcon="true"] {{
    background-color: {T.well_bg};
    border: 1px solid {T.border};
    border-radius: 9px;
}}

QLabel[quickSearchIcon="true"][highlighted="true"] {{
    background-color: {T.accent};
    border: 1px solid {T.accent};
    border-radius: 9px;
}}

QLabel[quickSearchTitle="true"] {{
    color: {T.text_primary};
    font-size: 13px;
    font-weight: 600;
    background: transparent;
    border: none;
}}

QLabel[quickSearchTitle="true"][highlighted="true"] {{
    color: {T.accent_soft_fg};
}}

QLabel[quickSearchSub="true"] {{
    color: {T.text_muted};
    font-size: 11px;
    font-weight: 400;
    background: transparent;
    border: none;
}}

QLabel[quickSearchSub="true"][highlighted="true"] {{
    color: {T.text_secondary};
}}

QFrame#QuickSearchEmpty {{
    background-color: transparent;
    border: none;
}}

QLabel#QuickSearchEmptyIcon {{
    background-color: {T.well_bg};
    border: 1px solid {T.border};
    border-radius: 10px;
}}

QLabel#QuickSearchEmptyText {{
    color: {T.text_muted};
    font-size: 12px;
    font-weight: 500;
    background: transparent;
    border: none;
}}

QPushButton[topIconBtn="true"] {{
    background-color: {T.panel_bg};
    color: {T.text_primary};
    border: 1px solid {T.border};
    border-radius: 13px;
    min-width: 38px;
    max-width: 38px;
    min-height: 38px;
    max-height: 38px;
    padding: 0px;
}}

QPushButton[topIconBtn="true"]:hover {{
    background-color: {T.hover_bg};
    border-color: {T.border_strong};
}}

QPushButton[topIconBtn="true"]:focus {{
    border: 1px solid {T.focus_ring};
}}

QPushButton[topIconBtn="true"]:disabled {{
    background-color: {T.btn_disabled_bg};
    border-color: {T.btn_disabled_border};
}}

/* ==== Language Segmented Pill Switcher ==== */
QFrame#LangSwitch {{
    background-color: {T.panel_bg};
    border: 1px solid {T.border};
    border-radius: 13px;
}}

QPushButton[langBtn="true"] {{
    background-color: transparent;
    color: {T.text_secondary};
    border: none;
    border-radius: 9px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 700;
    min-width: 28px;
    min-height: 22px;
}}

QPushButton[langBtn="true"]:hover {{
    color: {T.text_primary};
    background-color: {T.hover_bg};
}}

QPushButton[langBtn="true"][active="true"] {{
    background-color: {T.accent};
    color: {T.accent_on};
}}

/* ==== Bento Cards & Panels ==== */
QFrame[panel="true"] {{
    background-color: {T.panel_bg};
    border: 1px solid {T.border};
    border-radius: {T.radius_lg}px;
}}

QFrame[panel="true"][clickable="true"]:hover {{
    border-color: {T.border_strong};
}}

QFrame[panel="true"][dragOver="true"] {{
    background-color: {T.accent_soft_bg};
    border: 2px dashed {T.accent};
}}

QFrame[heroCard="true"] {{
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 {T.hero_start},
        stop: 1 {T.hero_end}
    );
    border: 1px solid {T.hero_end};
    border-radius: {T.radius_lg}px;
}}

QFrame[recessed="true"] {{
    background-color: {T.well_bg};
    border: 1px solid {T.border};
    border-radius: {T.radius_md}px;
}}

QFrame#DropZone {{
    background-color: {T.panel_bg};
    border: 2px dashed {T.border_strong};
    border-radius: {T.radius_lg}px;
}}

QFrame#DropZone[dragOver="true"] {{
    background-color: {T.accent_soft_bg};
    border: 2px dashed {T.accent};
}}

QFrame#DropZone[loaded="true"] {{
    background-color: {T.panel_bg};
    border: 1px solid {T.border};
}}
"""
