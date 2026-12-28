"""Quy tắc QSS cho bảng dữ liệu, thanh tiến độ, nhật ký (LogConsole), thanh cuộn, splitter, menu và tab."""

from __future__ import annotations

from ui.theme import TOKENS as T


def build_data_views_qss(check_svg: str) -> str:
    """Sinh QSS phần hiển thị dữ liệu, thanh cuộn và tab từ token chủ đề hiện hành."""
    return f"""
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
