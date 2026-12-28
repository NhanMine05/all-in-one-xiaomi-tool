"""Các tiện ích giao diện dùng chung: chặn lăn chuột nhầm trên ô nhập, gán icon theo token và làm mới theme cây widget."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QGraphicsDropShadowEffect,
    QHeaderView,
    QLabel,
    QScrollArea,
    QWidget,
)

from ui.icons import svg_icon, svg_pixmap
from ui.theme import TOKENS as T


class BlockWheelOnInputsFilter(QObject):
    """Chặn sự kiện lăn chuột làm thay đổi nhầm QSpinBox/QComboBox và chuyển tiếp cuộn lên QScrollArea cha."""

    def eventFilter(self, watched_obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel and isinstance(watched_obj, (QAbstractSpinBox, QComboBox)):
            parent = watched_obj.parentWidget()
            while parent is not None:
                if isinstance(parent, QScrollArea):
                    QApplication.sendEvent(parent.viewport(), event)
                    break
                parent = parent.parentWidget()
            event.ignore()
            return True
        return False


def escape_btn_text(text: str) -> str:
    """Chuyển ký tự '&' thành '&&' để QPushButton của Qt không hiểu nhầm thành phím tắt Alt."""
    return text.replace("&", "&&")


def set_dynamic_prop(widget: QWidget, name: str, value) -> None:
    """Cập nhật dynamic property của Qt rồi unpolish/polish lại để QSS ăn ngay lập tức."""
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def set_themed_icon(
    button: QAbstractButton,
    icon_name: str,
    color_token: str = "text_primary",
    size: int = 14,
) -> None:
    """Gắn icon SVG theo tên token màu để tự động đổi màu khi người dùng chuyển Sáng/Tối."""
    button.setProperty("_themed_icon", (icon_name, color_token, size))
    button.setIcon(svg_icon(icon_name, getattr(T, color_token), size=size))


def set_themed_pixmap(
    label: QLabel,
    icon_name: str,
    color_token: str = "accent",
    size: int = 16,
) -> None:
    """Gắn pixmap SVG theo tên token màu để tự động đổi màu khi chuyển Sáng/Tối."""
    label.setProperty("_themed_pixmap", (icon_name, color_token, size))
    label.setPixmap(svg_pixmap(icon_name, getattr(T, color_token), size=size))


def refresh_widget_tree_theme(root: QWidget) -> None:
    """Duyệt toàn bộ cây widget con để tô lại icon, pixmap, bóng đổ card và các widget tự vẽ sau khi đổi theme."""
    all_widgets = [root] + root.findChildren(QWidget)
    for widget in all_widgets:
        if isinstance(widget, QAbstractButton):
            spec = widget.property("_themed_icon")
            if isinstance(spec, tuple) and len(spec) == 3:
                icon_name, token_name, size = spec
                widget.setIcon(svg_icon(icon_name, getattr(T, token_name), size=size))
        elif isinstance(widget, QLabel):
            spec = widget.property("_themed_pixmap")
            if isinstance(spec, tuple) and len(spec) == 3:
                icon_name, token_name, size = spec
                widget.setPixmap(svg_pixmap(icon_name, getattr(T, token_name), size=size))

        effect = widget.graphicsEffect()
        if isinstance(effect, QGraphicsDropShadowEffect):
            red, green, blue, alpha = T.shadow_rgba
            effect.setColor(QColor(red, green, blue, alpha))

        # Gọi hook apply_theme() tùy chỉnh trên trang/widget con (bỏ qua root để tránh đệ quy vô hạn)
        if widget is not root and hasattr(widget, "apply_theme") and callable(widget.apply_theme):
            widget.apply_theme()

        # Vẽ lại các biểu đồ tùy chỉnh và header bảng có checkbox
        if getattr(widget, "_NEEDS_THEME_REPAINT", False):
            widget.update()
        elif isinstance(widget, QHeaderView):
            widget.viewport().update()
