"""Quy tắc QSS cho badge, banner cảnh báo, vai trò chữ (typography), nút bấm, ô nhập liệu và checkbox/radio."""

from __future__ import annotations

from ui.theme import TOKENS as T


def build_controls_qss(
    check_svg: str,
    minus_svg: str,
    chevron_svg: str,
    chevron_up_svg: str,
) -> str:
    """Sinh QSS phần điều khiển tương tác và vai trò chữ từ token chủ đề hiện hành."""
    return f"""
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
"""
