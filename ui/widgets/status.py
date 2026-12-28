"""Các thành phần trạng thái & thông báo: StatusPill, AlertBanner, WrappedCheckBox và DriverAlertBanner."""

from __future__ import annotations

from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.i18n import I18nManager
from ui.icons import svg_pixmap
from ui.theme import TOKENS as T
from ui.widgets.theme_helpers import (
    escape_btn_text,
    set_dynamic_prop,
    set_themed_icon,
    set_themed_pixmap,
)


class StatusPill(QFrame):
    """Nhãn trạng thái nhỏ gọn kết hợp icon SVG + chữ dễ đọc (không bao giờ chỉ dùng màu đơn thuần)."""

    @staticmethod
    def _variant_palette(variant: str) -> Tuple[str, str, str]:
        palettes = {
            "neutral": (T.well_bg, T.border, T.text_secondary),
            "success": (T.success_bg, T.success_border, T.success_fg),
            "info": (T.info_bg, T.info_border, T.info_fg),
            "warning": (T.warning_bg, T.warning_border, T.warning_fg),
            "danger": (T.danger_bg, T.danger_border, T.danger_fg),
            "accent": (T.accent_soft_bg, T.accent_soft_border, T.accent_soft_fg),
        }
        return palettes.get(variant, palettes["neutral"])

    def __init__(
        self,
        text: str = "",
        variant: str = "neutral",
        icon_name: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._text = text
        self._variant = variant
        self._icon_name = icon_name

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 11, 5)
        layout.setSpacing(6)

        self._icon_label = QLabel()
        self._icon_label.setFixedSize(14, 14)
        self._text_label = QLabel(text)
        self._text_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)

        layout.addWidget(self._icon_label)
        layout.addWidget(self._text_label)
        self.set_state(text, variant, icon_name)

    def set_state(
        self,
        text: str,
        variant: str = "neutral",
        icon_name: Optional[str] = None,
    ) -> None:
        self._text = text
        self._variant = variant
        self._icon_name = icon_name
        bg_color, border_color, fg_color = self._variant_palette(variant)
        self.setStyleSheet(
            f"QFrame {{ background-color: {bg_color}; border: 1px solid {border_color}; border-radius: 10px; }}"
            f"QLabel {{ background: transparent; border: none; color: {fg_color}; font-size: 12px; font-weight: 600; }}"
        )
        self._text_label.setText(text)
        if icon_name:
            self._icon_label.setPixmap(svg_pixmap(icon_name, fg_color, size=14))
            self._icon_label.setVisible(True)
        else:
            self._icon_label.setVisible(False)

    def apply_theme(self) -> None:
        self.set_state(self._text, self._variant, self._icon_name)


class AlertBanner(QFrame):
    """Banner cảnh báo viền đầy đủ 1px kèm nền phủ màu và icon SVG dẫn đầu."""

    @staticmethod
    def _variant_color_icon(variant: str) -> Tuple[str, str]:
        mapping = {
            "warning": (T.warning_fg, "alert_triangle"),
            "danger": (T.danger_fg, "x_circle"),
            "success": (T.success_fg, "check_circle"),
            "info": (T.info_fg, "info"),
        }
        return mapping.get(variant, mapping["info"])

    def __init__(
        self,
        variant: str = "warning",
        title: str = "",
        body: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._variant = variant
        self._title = title
        self._body = body
        self.setProperty("banner", variant)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 11)
        layout.setSpacing(10)

        self._icon_label = QLabel()
        self._icon_label.setFixedSize(18, 18)
        self._icon_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(2)

        self._title_label = QLabel(title)
        self._title_label.setWordWrap(True)
        self._body_label = QLabel(body)
        self._body_label.setWordWrap(True)

        text_column.addWidget(self._title_label)
        text_column.addWidget(self._body_label)

        layout.addWidget(self._icon_label, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(text_column, 1)

        self.set_content(variant, title, body)

    def set_content(self, variant: str, title: str, body: str) -> None:
        self._variant = variant
        self._title = title
        self._body = body
        set_dynamic_prop(self, "banner", variant)
        fg_color, icon_name = self._variant_color_icon(variant)
        self._icon_label.setPixmap(svg_pixmap(icon_name, fg_color, size=18))
        self._title_label.setText(title)
        self._title_label.setVisible(bool(title))
        self._title_label.setStyleSheet(
            f"background: transparent; border: none; color: {fg_color}; font-size: 13px; font-weight: 600;"
        )
        self._body_label.setText(body)
        self._body_label.setVisible(bool(body))
        self._body_label.setStyleSheet(
            f"background: transparent; border: none; color: {T.text_primary}; font-size: 12px;"
        )

    def apply_theme(self) -> None:
        self.set_content(self._variant, self._title, self._body)


class WrappedCheckBox(QWidget):
    """Checkbox có nhãn tự xuống dòng (word-wrap) để chuỗi tiếng Việt/Anh dài không bị cắt xén."""

    toggled = Signal(bool)

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._custom_css: Optional[str] = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(8)

        self._box = QCheckBox()
        self._box.setCursor(Qt.CursorShape.PointingHandCursor)
        self._box.toggled.connect(self.toggled.emit)

        self._label = QLabel(text)
        self._label.setWordWrap(True)
        self._label.setCursor(Qt.CursorShape.PointingHandCursor)
        self._label.setStyleSheet(f"color: {T.text_primary}; font-size: 13px; background: transparent;")
        self._label.mousePressEvent = lambda _event: self._box.toggle()

        layout.addWidget(self._box, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._label, 1)

    def setText(self, text: str) -> None:
        self._label.setText(text)

    def setChecked(self, checked: bool) -> None:
        self._box.setChecked(checked)

    def isChecked(self) -> bool:
        return self._box.isChecked()

    def setStyleSheetLabel(self, css: str) -> None:
        self._custom_css = css
        self._label.setStyleSheet(css)

    def apply_theme(self) -> None:
        if self._custom_css is None:
            self._label.setStyleSheet(f"color: {T.text_primary}; font-size: 13px; background: transparent;")


class DriverAlertBanner(QFrame):
    """Thanh thông báo có thể ẩn khi phát hiện máy thiếu driver USB Qualcomm / MediaTek."""

    install_clicked = Signal()
    update_link_clicked = Signal()
    dismiss_clicked = Signal()

    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.setProperty("banner", "warning")
        self._missing_list: List[str] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 12, 10)
        layout.setSpacing(10)

        icon_label = QLabel()
        icon_label.setFixedSize(18, 18)
        set_themed_pixmap(icon_label, "usb", "warning_fg", size=18)

        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(1)
        self._title_lbl = QLabel()
        self._title_lbl.setProperty("role", "warning")
        self._body_lbl = QLabel()
        self._body_lbl.setWordWrap(True)
        self._body_lbl.setStyleSheet(
            f"background: transparent; border: none; color: {T.text_primary}; font-size: 12px;"
        )
        text_column.addWidget(self._title_lbl)
        text_column.addWidget(self._body_lbl)

        self._install_btn = QPushButton()
        self._install_btn.setProperty("variant", "primary")
        self._install_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._install_btn, "download", "accent_on", size=13)
        self._install_btn.clicked.connect(self.install_clicked.emit)

        self._update_btn = QPushButton()
        self._update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._update_btn, "external_link", "text_primary", size=13)
        self._update_btn.clicked.connect(self.update_link_clicked.emit)

        self._dismiss_btn = QPushButton()
        self._dismiss_btn.setProperty("variant", "subtle")
        self._dismiss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._dismiss_btn, "x", "text_secondary", size=13)
        self._dismiss_btn.clicked.connect(self.dismiss_clicked.emit)

        layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(text_column, 1)
        layout.addWidget(self._install_btn)
        layout.addWidget(self._update_btn)
        layout.addWidget(self._dismiss_btn)

        self.retranslate()

    def apply_theme(self) -> None:
        self._body_lbl.setStyleSheet(
            f"background: transparent; border: none; color: {T.text_primary}; font-size: 12px;"
        )

    def set_missing_drivers(self, missing: List[str]) -> None:
        self._missing_list = list(missing)
        self.retranslate()

    def set_busy(self, busy: bool) -> None:
        self._install_btn.setEnabled(not busy)

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._title_lbl.setText(translate("drivers.banner_title"))
        missing_text = ", ".join(self._missing_list) if self._missing_list else "Qualcomm / MediaTek"
        self._body_lbl.setText(translate("drivers.banner_body", missing=missing_text))
        self._install_btn.setText(escape_btn_text(translate("drivers.install_btn")))
        self._update_btn.setText(escape_btn_text(translate("drivers.update_btn")))
        self._dismiss_btn.setText(translate("drivers.dismiss_btn"))
