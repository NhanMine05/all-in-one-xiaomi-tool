"""Token-driven PySide6 (Qt6) Light & Dark Cobalt Bento QSS stylesheet."""

from __future__ import annotations

from core.models import get_resource_path
from ui.theme import TOKENS as T


def build_stylesheet() -> str:
    """Build the complete application QSS exclusively from active semantic theme tokens."""
    check_svg = get_resource_path("ui", "assets", "check.svg").as_posix()
    minus_svg = get_resource_path("ui", "assets", "minus.svg").as_posix()
    chevron_file = "chevron_down_dark.svg" if T.is_dark else "chevron_down_light.svg"
    chevron_up_file = "chevron_up_dark.svg" if T.is_dark else "chevron_up_light.svg"
    chevron_svg = get_resource_path("ui", "assets", chevron_file).as_posix()
    chevron_up_svg = get_resource_path("ui", "assets", chevron_up_file).as_posix()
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
    background-color: {T.rail_active_bg if not T.is_dark else T.panel_bg};
    color: {T.rail_active_fg if not T.is_dark else T.text_primary};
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

/* ==== Semantic Icon Badge Tiles ==== */
QLabel[iconBadge="accent"] {{
    background-color: {T.accent_soft_bg};
    border: 1px solid {T.accent_soft_border};
    border-radius: 10px;
}}

QLabel[iconBadge="success"] {{
    background-color: {T.success_bg};
    border: 1px solid {T.success_border};
    border-radius: 10px;
}}

QLabel[iconBadge="info"] {{
    background-color: {T.info_bg};
    border: 1px solid {T.info_border};
    border-radius: 10px;
}}

QLabel[iconBadge="warning"] {{
    background-color: {T.warning_bg};
    border: 1px solid {T.warning_border};
    border-radius: 10px;
}}

QLabel[iconBadge="danger"] {{
    background-color: {T.danger_bg};
    border: 1px solid {T.danger_border};
    border-radius: 10px;
}}

QLabel[iconBadge="neutral"] {{
    background-color: {T.well_bg};
    border: 1px solid {T.border};
    border-radius: 10px;
}}

QLabel[avatarBadge="true"] {{
    background-color: {T.accent};
    color: {T.accent_on};
    border: none;
    border-radius: 28px;
    font-size: 20px;
    font-weight: 700;
}}

/* ==== Semantic Alert Banners (full 1px border + tinted surface, NEVER left-only bar) ==== */
QFrame[banner="warning"] {{
    background-color: {T.warning_bg};
    border: 1px solid {T.warning_border};
    border-radius: {T.radius_md}px;
}}

QFrame[banner="danger"] {{
    background-color: {T.danger_bg};
    border: 1px solid {T.danger_border};
    border-radius: {T.radius_md}px;
}}

QFrame[banner="success"] {{
    background-color: {T.success_bg};
    border: 1px solid {T.success_border};
    border-radius: {T.radius_md}px;
}}

QFrame[banner="info"] {{
    background-color: {T.info_bg};
    border: 1px solid {T.info_border};
    border-radius: {T.radius_md}px;
}}

/* ==== Typography Roles ==== */
QLabel[role="sectionTitle"] {{
    color: {T.text_primary};
    font-size: 15px;
    font-weight: 700;
    background: transparent;
}}

QLabel[role="cardTitle"] {{
    color: {T.text_primary};
    font-size: 15px;
    font-weight: 700;
    background: transparent;
}}

QLabel[role="kpiLabel"] {{
    color: {T.text_secondary};
    font-size: 12px;
    font-weight: 500;
    background: transparent;
}}

QLabel[role="kpiValue"] {{
    color: {T.text_primary};
    font-size: 20px;
    font-weight: 700;
    background: transparent;
}}

QLabel[role="kpiValueAccent"] {{
    color: {T.accent};
    font-size: 22px;
    font-weight: 700;
    background: transparent;
}}

QLabel[role="heroLabel"] {{
    color: {T.hero_sub_fg};
    font-size: 12px;
    font-weight: 500;
    background: transparent;
}}

QLabel[role="heroValue"] {{
    color: {T.hero_fg};
    font-size: 20px;
    font-weight: 700;
    background: transparent;
}}

QLabel[role="heroSub"] {{
    color: {T.hero_sub_fg};
    font-size: 11px;
    font-weight: 500;
    background: transparent;
}}

QLabel[role="secondary"] {{
    color: {T.text_secondary};
    font-size: 12px;
    background: transparent;
}}

QLabel[role="muted"] {{
    color: {T.text_muted};
    font-size: 12px;
    background: transparent;
}}

QLabel[role="mono"] {{
    font-family: {T.font_mono};
    font-size: 12px;
    color: {T.text_primary};
    background: transparent;
}}

QLabel[role="monoMuted"] {{
    font-family: {T.font_mono};
    font-size: 12px;
    color: {T.text_secondary};
    background: transparent;
}}

QLabel[role="metaKey"] {{
    color: {T.text_muted};
    font-size: 12px;
    font-weight: 500;
    background: transparent;
}}

QLabel[role="metaVal"] {{
    color: {T.text_primary};
    font-size: 13px;
    font-weight: 600;
    background: transparent;
}}

QLabel[role="accent"] {{
    color: {T.accent};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

QLabel[role="success"] {{
    color: {T.success_fg};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

QLabel[role="warning"] {{
    color: {T.warning_fg};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

QLabel[role="danger"] {{
    color: {T.danger_fg};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

QLabel[role="info"] {{
    color: {T.info_fg};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

/* ==== Buttons ==== */
QPushButton {{
    background-color: {T.btn_bg};
    color: {T.text_primary};
    border: 1px solid {T.border_strong};
    border-radius: {T.radius_sm}px;
    padding: 7px 14px;
    font-weight: 600;
    min-height: 20px;
}}

QPushButton:hover {{
    background-color: {T.btn_hover_bg};
    border-color: {T.btn_hover_border};
}}

QPushButton:pressed {{
    background-color: {T.active_bg};
}}

QPushButton:focus {{
    border: 1px solid {T.focus_ring};
}}

QPushButton:disabled {{
    background-color: {T.btn_disabled_bg};
    color: {T.text_disabled};
    border-color: {T.btn_disabled_border};
}}

QPushButton[variant="primary"] {{
    background-color: {T.accent};
    color: {T.accent_on};
    border: 1px solid {T.accent};
    font-weight: 700;
    padding: 9px 18px;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {T.accent_hover};
    border-color: {T.accent_hover};
}}

QPushButton[variant="primary"]:pressed {{
    background-color: {T.accent_pressed};
    border-color: {T.accent_pressed};
}}

QPushButton[variant="primary"]:disabled {{
    background-color: {T.primary_disabled_bg};
    color: {T.primary_disabled_fg};
    border-color: {T.primary_disabled_border};
}}

QPushButton[variant="danger"] {{
    background-color: {T.danger_btn};
    color: {T.danger_btn_on};
    border: 1px solid {T.danger_btn};
    font-weight: 600;
    padding: 8px 16px;
}}

QPushButton[variant="danger"]:hover {{
    background-color: {T.danger_btn_hover};
    border-color: {T.danger_btn_hover};
}}

QPushButton[variant="danger"]:disabled {{
    background-color: {T.danger_disabled_bg};
    color: {T.danger_disabled_fg};
    border-color: {T.danger_disabled_border};
}}

QPushButton[variant="subtle"] {{
    background-color: transparent;
    color: {T.text_secondary};
    border: 1px solid {T.border};
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 500;
}}

QPushButton[variant="subtle"]:hover {{
    background-color: {T.hover_bg};
    color: {T.text_primary};
}}

QPushButton[variant="link"] {{
    background-color: transparent;
    color: {T.accent};
    border: none;
    padding: 4px 6px;
    font-size: 12px;
    font-weight: 600;
    min-height: 16px;
}}

QPushButton[variant="link"]:hover {{
    color: {T.accent_hover};
    background-color: {T.accent_soft_bg};
    border-radius: 6px;
}}

QPushButton[chip="true"] {{
    background-color: {T.well_bg};
    color: {T.text_secondary};
    border: 1px solid {T.border};
    border-radius: {T.radius_sm}px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 500;
}}

QPushButton[chip="true"]:hover {{
    color: {T.text_primary};
    background-color: {T.hover_bg};
    border-color: {T.border_strong};
}}

QPushButton[chip="true"][active="true"] {{
    background-color: {T.accent_soft_bg};
    color: {T.accent_soft_fg};
    border-color: {T.accent_soft_border};
    font-weight: 600;
}}

QPushButton[quickRow="true"] {{
    background-color: transparent;
    color: {T.text_primary};
    border: 1px solid transparent;
    border-radius: 12px;
    padding: 8px 10px;
    text-align: left;
    font-weight: 600;
}}

QPushButton[quickRow="true"]:hover {{
    background-color: {T.hover_bg};
    border-color: {T.border};
}}

/* ==== Mode Selectable Rows ==== */
QFrame[modeOption="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {T.radius_sm}px;
}}

QFrame[modeOption="true"]:hover {{
    background-color: {T.hover_bg};
}}

QFrame[modeOption="true"][selected="true"] {{
    background-color: {T.accent_soft_bg};
    border: 1px solid {T.accent_soft_border};
}}

QFrame[modeOption="danger"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {T.radius_sm}px;
}}

QFrame[modeOption="danger"]:hover {{
    background-color: {T.hover_bg};
}}

QFrame[modeOption="danger"][selected="true"] {{
    background-color: {T.danger_bg};
    border: 1px solid {T.danger_border};
}}

QFrame[divider="horizontal"] {{
    background-color: {T.divider};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}

/* ==== Inputs, Combos, SpinBoxes ==== */
QLineEdit, QComboBox, QSpinBox {{
    background-color: {T.well_bg};
    color: {T.text_primary};
    border: 1px solid {T.border};
    border-radius: {T.radius_sm}px;
    padding: 6px 10px;
    min-height: 20px;
}}

QLineEdit:hover, QComboBox:hover, QSpinBox:hover {{
    border-color: {T.border_strong};
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border-color: {T.focus_ring};
    background-color: {T.panel_bg};
}}

QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
    color: {T.text_disabled};
    background-color: {T.input_disabled_bg};
}}

QLineEdit[mono="true"] {{
    font-family: {T.font_mono};
    font-size: 12px;
}}

QLineEdit[invalid="true"] {{
    border: 1px solid {T.danger_fg};
    background-color: {T.input_invalid_bg};
}}

QLineEdit[invalid="true"]:hover, QLineEdit[invalid="true"]:focus {{
    border: 1px solid {T.danger_fg};
}}

QComboBox::drop-down {{
    border: none;
    width: 26px;
}}

QComboBox::down-arrow {{
    image: url("{chevron_svg}");
    width: 12px;
    height: 12px;
}}

QSpinBox {{
    padding-right: 26px;
}}

QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    width: 22px;
    border: none;
    border-left: 1px solid {T.border};
    background-color: {T.panel_bg};
}}

QSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: {T.radius_sm}px;
    border-bottom: 1px solid {T.border};
}}

QSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: {T.radius_sm}px;
}}

QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background-color: {T.hover_bg};
}}

QSpinBox::up-arrow {{
    image: url("{chevron_up_svg}");
    width: 10px;
    height: 10px;
}}

QSpinBox::down-arrow {{
    image: url("{chevron_svg}");
    width: 10px;
    height: 10px;
}}

QComboBox QAbstractItemView {{
    background-color: {T.panel_bg};
    color: {T.text_primary};
    border: 1px solid {T.border_strong};
    border-radius: 8px;
    selection-background-color: {T.accent_soft_bg};
    selection-color: {T.accent_soft_fg};
    outline: 0;
    padding: 4px;
}}

/* ==== Checkboxes & Radios ==== */
QCheckBox, QRadioButton {{
    spacing: 8px;
    color: {T.text_primary};
    background: transparent;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1px solid {T.border_strong};
    background-color: {T.well_bg};
}}

QCheckBox::indicator:hover {{
    border-color: {T.accent};
}}

QCheckBox::indicator:checked {{
    background-color: {T.accent};
    border-color: {T.accent};
    image: url("{check_svg}");
}}

QCheckBox::indicator:indeterminate {{
    background-color: {T.accent};
    border-color: {T.accent};
    image: url("{minus_svg}");
}}

QRadioButton::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 8px;
    border: 2px solid {T.border_strong};
    background-color: {T.well_bg};
}}

QRadioButton::indicator:hover {{
    border-color: {T.accent};
}}

QRadioButton::indicator:checked {{
    width: 8px;
    height: 8px;
    border-radius: 8px;
    border: 5px solid {T.accent};
    background-color: {T.panel_bg};
}}

/* ==== Data Table (Partitions & Lists) ==== */
QTableWidget {{
    background-color: {T.panel_bg};
    alternate-background-color: {T.table_alt_bg};
    color: {T.text_primary};
    border: 1px solid {T.border};
    border-radius: {T.radius_md}px;
    gridline-color: {T.table_grid};
    outline: 0;
}}

QTableWidget::item {{
    padding: 6px 8px;
    border-bottom: 1px solid {T.table_item_border};
}}

QTableWidget::item:selected {{
    background-color: {T.accent_soft_bg};
    color: {T.text_primary};
}}

QTableWidget::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1px solid {T.border_strong};
    background-color: {T.well_bg};
}}

QTableWidget::indicator:hover {{
    border-color: {T.accent};
}}

QTableWidget::indicator:checked {{
    background-color: {T.accent};
    border-color: {T.accent};
    image: url("{check_svg}");
}}

QHeaderView::section {{
    background-color: {T.well_bg};
    color: {T.text_secondary};
    font-size: 12px;
    font-weight: 600;
    padding: 8px 8px;
    border: none;
    border-bottom: 1px solid {T.border};
    border-right: 1px solid {T.table_hdr_border};
}}

/* ==== Progress Bar ==== */
QProgressBar {{
    background-color: {T.well_bg};
    border: 1px solid {T.border};
    border-radius: 5px;
    min-height: 10px;
    max-height: 10px;
    text-align: center;
    color: transparent;
}}

QProgressBar::chunk {{
    background-color: {T.accent};
    border-radius: 4px;
}}

QProgressBar[state="success"]::chunk {{
    background-color: {T.success_fg};
}}

QProgressBar[state="danger"]::chunk {{
    background-color: {T.danger_fg};
}}

/* ==== Log Console ==== */
QPlainTextEdit#LogConsole {{
    background-color: {T.log_bg};
    color: {T.log_info};
    border: 1px solid {T.border};
    border-radius: {T.radius_md}px;
    font-family: {T.font_mono};
    font-size: 12px;
    padding: 8px;
}}

/* ==== Scrollbars ==== */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {T.scrollbar_handle};
    border-radius: 5px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {T.scrollbar_hover};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background: {T.scrollbar_handle};
    border-radius: 5px;
    min-width: 28px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {T.scrollbar_hover};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* ==== Splitter ==== */
QSplitter::handle {{
    background-color: transparent;
    width: 12px;
    height: 12px;
}}

/* ==== Quick Jump Popup Menu ==== */
QMenu {{
    background-color: {T.panel_bg};
    color: {T.text_primary};
    border: 1px solid {T.border_strong};
    border-radius: 12px;
    padding: 6px;
}}

QMenu::item {{
    padding: 8px 14px;
    border-radius: 8px;
}}

QMenu::item:selected {{
    background-color: {T.accent_soft_bg};
    color: {T.accent_soft_fg};
}}

/* ==== Tabs (ToolkitPage) ==== */
QTabWidget::pane {{
    background-color: {T.panel_bg};
    border: 1px solid {T.border};
    border-radius: {T.radius_md}px;
    top: -1px;
}}

QTabBar::tab {{
    background-color: {T.well_bg};
    color: {T.text_secondary};
    border: 1px solid {T.border};
    border-bottom: none;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    padding: 8px 14px;
    margin-right: 4px;
    font-weight: 600;
    font-size: 12px;
}}

QTabBar::tab:hover {{
    background-color: {T.hover_bg};
    color: {T.text_primary};
}}

QTabBar::tab:selected {{
    background-color: {T.panel_bg};
    color: {T.accent};
    border-color: {T.border};
    border-bottom: 2px solid {T.accent};
}}
"""
