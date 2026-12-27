"""Reusable custom PySide6 widgets for the Light & Dark Cobalt Bento Workbench."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.i18n import I18nManager
from core.log_sanitizer import process_log_line
from core.models import format_bytes
from ui.icons import svg_icon, svg_pixmap
from ui.theme import TOKENS as T, apply_card_shadow


class BlockWheelOnInputsFilter(QObject):
    """Block accidental mouse-wheel edits on QSpinBox/QComboBox and forward scroll to QScrollArea."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel and isinstance(obj, (QAbstractSpinBox, QComboBox)):
            parent = obj.parentWidget()
            while parent is not None:
                if isinstance(parent, QScrollArea):
                    QApplication.sendEvent(parent.viewport(), event)
                    break
                parent = parent.parentWidget()
            event.ignore()
            return True
        return False


def escape_btn_text(text: str) -> str:
    """Escape literal '&' as '&&' so Qt QPushButton does not turn it into an Alt mnemonic."""
    return text.replace("&", "&&")


def set_dynamic_prop(widget: QWidget, name: str, value) -> None:
    """Update a dynamic Qt property and re-polish widget styling cleanly."""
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
    """Assign a vector icon tied to a semantic token so theme switches re-tint it automatically."""
    button.setProperty("_themed_icon", (icon_name, color_token, size))
    button.setIcon(svg_icon(icon_name, getattr(T, color_token), size=size))


def set_themed_pixmap(
    label: QLabel,
    icon_name: str,
    color_token: str = "accent",
    size: int = 16,
) -> None:
    """Assign a vector pixmap tied to a semantic token so theme switches re-tint it automatically."""
    label.setProperty("_themed_pixmap", (icon_name, color_token, size))
    label.setPixmap(svg_pixmap(icon_name, getattr(T, color_token), size=size))


def refresh_widget_tree_theme(root: QWidget) -> None:
    """Walk widget hierarchy to refresh themed icons, pixmaps, shadows, and custom widgets."""
    all_widgets = [root] + root.findChildren(QWidget)
    for w in all_widgets:
        # Refresh auto-tracked button icons
        if isinstance(w, QAbstractButton):
            spec = w.property("_themed_icon")
            if isinstance(spec, tuple) and len(spec) == 3:
                icon_name, token_name, size = spec
                w.setIcon(svg_icon(icon_name, getattr(T, token_name), size=size))
        # Refresh auto-tracked label pixmaps
        elif isinstance(w, QLabel):
            spec = w.property("_themed_pixmap")
            if isinstance(spec, tuple) and len(spec) == 3:
                icon_name, token_name, size = spec
                w.setPixmap(svg_pixmap(icon_name, getattr(T, token_name), size=size))

        # Refresh card drop shadows
        eff = w.graphicsEffect()
        if isinstance(eff, QGraphicsDropShadowEffect):
            r, g, b, a = T.shadow_rgba
            eff.setColor(QColor(r, g, b, a))

        # Invoke custom apply_theme() hooks on pages/widgets (skip root to avoid recursion)
        if w is not root and hasattr(w, "apply_theme") and callable(w.apply_theme):
            w.apply_theme()

        # Trigger repaint on custom-painted views
        if isinstance(w, (PartitionStorageBar, SemiCircleGauge, PipelineStackGraphic, StorageCapacityBar)):
            w.update()
        elif isinstance(w, CheckableHeaderView):
            w.viewport().update()


class StatusPill(QFrame):
    """Compact semantic status badge with crisp SVG icon + readable text (never color-only)."""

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
        bg, border, fg = self._variant_palette(variant)
        self.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 10px; }}"
            f"QLabel {{ background: transparent; border: none; color: {fg}; font-size: 12px; font-weight: 600; }}"
        )
        self._text_label.setText(text)
        if icon_name:
            self._icon_label.setPixmap(svg_pixmap(icon_name, fg, size=14))
            self._icon_label.setVisible(True)
        else:
            self._icon_label.setVisible(False)

    def apply_theme(self) -> None:
        self.set_state(self._text, self._variant, self._icon_name)


class AlertBanner(QFrame):
    """Full-border semantic alert banner with leading SVG icon (no one-sided accent bar)."""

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

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        self._title_label = QLabel(title)
        self._title_label.setWordWrap(True)
        self._body_label = QLabel(body)
        self._body_label.setWordWrap(True)

        text_col.addWidget(self._title_label)
        text_col.addWidget(self._body_label)

        layout.addWidget(self._icon_label, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(text_col, 1)

        self.set_content(variant, title, body)

    def set_content(self, variant: str, title: str, body: str) -> None:
        self._variant = variant
        self._title = title
        self._body = body
        set_dynamic_prop(self, "banner", variant)
        fg, icon_name = self._variant_color_icon(variant)
        self._icon_label.setPixmap(svg_pixmap(icon_name, fg, size=18))
        self._title_label.setText(title)
        self._title_label.setVisible(bool(title))
        self._title_label.setStyleSheet(
            f"background: transparent; border: none; color: {fg}; font-size: 13px; font-weight: 600;"
        )
        self._body_label.setText(body)
        self._body_label.setVisible(bool(body))
        self._body_label.setStyleSheet(
            f"background: transparent; border: none; color: {T.text_primary}; font-size: 12px;"
        )

    def apply_theme(self) -> None:
        self.set_content(self._variant, self._title, self._body)


class RomDropZone(QFrame):
    """Drag-and-drop Recovery ROM (.zip) zone that collapses into a sleek bar once loaded."""

    file_selected = Signal(str)

    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self._loaded_path: Optional[Path] = None
        self._loaded_size: int = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(0)

        # Empty drop state
        self._empty_box = QWidget()
        empty_lay = QHBoxLayout(self._empty_box)
        empty_lay.setContentsMargins(0, 4, 0, 4)
        empty_lay.setSpacing(14)

        self._drop_icon = QLabel()
        self._drop_icon.setFixedSize(40, 40)
        self._drop_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_icon.setProperty("iconBadge", "accent")
        set_themed_pixmap(self._drop_icon, "upload", "accent", size=22)

        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        self._title_lbl = QLabel()
        self._title_lbl.setProperty("role", "sectionTitle")
        self._subtitle_lbl = QLabel()
        self._subtitle_lbl.setProperty("role", "secondary")
        self._subtitle_lbl.setWordWrap(True)
        text_box.addWidget(self._title_lbl)
        text_box.addWidget(self._subtitle_lbl)

        self._pick_btn = QPushButton()
        self._pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._pick_btn, "folder", "text_primary", size=15)
        self._pick_btn.clicked.connect(self._browse_rom)

        empty_lay.addWidget(self._drop_icon)
        empty_lay.addLayout(text_box, 1)
        empty_lay.addWidget(self._pick_btn)

        # Compact loaded state
        self._loaded_box = QWidget()
        self._loaded_box.setVisible(False)
        loaded_lay = QHBoxLayout(self._loaded_box)
        loaded_lay.setContentsMargins(0, 0, 0, 0)
        loaded_lay.setSpacing(12)

        self._file_icon = QLabel()
        self._file_icon.setFixedSize(38, 38)
        self._file_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._file_icon.setProperty("iconBadge", "success")
        set_themed_pixmap(self._file_icon, "file_archive", "success_fg", size=19)

        file_info = QVBoxLayout()
        file_info.setSpacing(2)
        self._file_name_lbl = QLabel()
        self._file_name_lbl.setWordWrap(True)
        self._file_name_lbl.setMinimumWidth(0)
        self._file_name_lbl.setProperty("role", "mono")
        self._file_path_lbl = QLabel()
        self._file_path_lbl.setMinimumWidth(0)
        self._file_path_lbl.setProperty("role", "muted")
        file_info.addWidget(self._file_name_lbl)
        file_info.addWidget(self._file_path_lbl)

        self._change_btn = QPushButton()
        self._change_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._change_btn, "folder", "text_primary", size=15)
        self._change_btn.clicked.connect(self._browse_rom)

        loaded_lay.addWidget(self._file_icon)
        loaded_lay.addLayout(file_info, 1)
        loaded_lay.addWidget(self._change_btn)

        root.addWidget(self._empty_box)
        root.addWidget(self._loaded_box)

        apply_card_shadow(self, blur=18, y_offset=4)
        self.retranslate()

    def retranslate(self) -> None:
        self._title_lbl.setText(self.i18n.t("convert.drop_title"))
        self._subtitle_lbl.setText(self.i18n.t("convert.drop_subtitle"))
        self._pick_btn.setText(self.i18n.t("convert.drop_button"))
        self._change_btn.setText(self.i18n.t("convert.change_rom"))

    def set_loaded_file(self, path: Optional[Path], size_bytes: int = 0) -> None:
        self._loaded_path = path
        self._loaded_size = size_bytes
        if path is None:
            self._empty_box.setVisible(True)
            self._loaded_box.setVisible(False)
            set_dynamic_prop(self, "loaded", False)
        else:
            self._empty_box.setVisible(False)
            self._loaded_box.setVisible(True)
            self._file_name_lbl.setText(path.name)
            self._file_path_lbl.setText(f"{path.parent}  ·  {format_bytes(size_bytes)}")
            set_dynamic_prop(self, "loaded", True)

    def _browse_rom(self) -> None:
        start_dir = str(self._loaded_path.parent) if self._loaded_path else ""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.i18n.t("convert.drop_button"),
            start_dir,
            "Xiaomi Recovery ROM (*.zip);;All Files (*.*)",
        )
        if file_path:
            self.file_selected.emit(file_path)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith(".zip"):
                    set_dynamic_prop(self, "dragOver", True)
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        set_dynamic_prop(self, "dragOver", False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        set_dynamic_prop(self, "dragOver", False)
        for url in event.mimeData().urls():
            if url.isLocalFile() and url.toLocalFile().lower().endswith(".zip"):
                self.file_selected.emit(url.toLocalFile())
                event.acceptProposedAction()
                return
        event.ignore()


class PartitionStorageBar(QWidget):
    """Precision hardware storage telemetry bar.

    Visualizes proportional Physical vs Logical partition allocation, and switches
    to super.img dynamic group budget tracking (with red overflow indicator) in MiFlash mode.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(14)
        self.setMaximumHeight(14)
        self._physical_bytes: int = 0
        self._logical_bytes: int = 0
        self._super_limit_bytes: int = 0

    def set_metrics(
        self,
        physical_bytes: int,
        logical_bytes: int,
        super_limit_bytes: int = 0,
    ) -> None:
        self._physical_bytes = max(0, physical_bytes)
        self._logical_bytes = max(0, logical_bytes)
        self._super_limit_bytes = max(0, super_limit_bytes)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.5, 1.5, max(1.0, self.width() - 1.0), self.height() - 3.0)
        radius = 5.0

        track_path = QPainterPath()
        track_path.addRoundedRect(rect, radius, radius)
        painter.fillPath(track_path, QColor(T.well_bg))
        painter.setClipPath(track_path)

        if self._super_limit_bytes > 0:
            ratio = self._logical_bytes / float(self._super_limit_bytes)
            fill_ratio = min(1.0, max(0.0, ratio))
            fill_w = rect.width() * fill_ratio
            if ratio > 1.0:
                fill_color = QColor(T.danger_fg)
            elif ratio > 0.90:
                fill_color = QColor(T.warning_fg)
            else:
                fill_color = QColor(T.info_fg)
            if fill_w > 0:
                painter.fillRect(QRectF(rect.x(), rect.y(), fill_w, rect.height()), fill_color)
        else:
            total = self._physical_bytes + self._logical_bytes
            if total > 0:
                phys_w = rect.width() * (self._physical_bytes / float(total))
                log_w = rect.width() - phys_w
                if phys_w > 0:
                    painter.fillRect(
                        QRectF(rect.x(), rect.y(), phys_w, rect.height()),
                        QColor(T.accent),
                    )
                if log_w > 0:
                    gap = 2.0 if phys_w > 0 else 0.0
                    painter.fillRect(
                        QRectF(rect.x() + phys_w + gap, rect.y(), max(0.0, log_w - gap), rect.height()),
                        QColor(T.info_fg),
                    )

        painter.setClipping(False)
        painter.setPen(QColor(T.border))
        painter.drawRoundedRect(rect, radius, radius)
        painter.end()


class StorageCapacityBar(QWidget):
    """Real drive storage capacity meter for Overview workbench and Hero card."""

    def __init__(self, on_hero: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ratio: float = 0.0
        self._on_hero = on_hero
        self.setMinimumHeight(8 if on_hero else 12)
        self.setMaximumHeight(8 if on_hero else 12)

    def set_ratio(self, used_ratio: float) -> None:
        self._ratio = max(0.0, min(1.0, float(used_ratio)))
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0), max(1.0, self.height() - 1.0))
        r = rect.height() / 2.0

        track_path = QPainterPath()
        track_path.addRoundedRect(rect, r, r)
        track_col = QColor(T.hero_track) if self._on_hero else QColor(T.gauge_track)
        painter.fillPath(track_path, track_col)
        painter.setClipPath(track_path)

        fill_w = rect.width() * self._ratio
        if fill_w > 1.0:
            if self._on_hero:
                fill_col = QColor(T.hero_fg)
            elif self._ratio >= 0.90:
                fill_col = QColor(T.danger_fg)
            elif self._ratio >= 0.75:
                fill_col = QColor(T.warning_fg)
            else:
                fill_col = QColor(T.accent)
            fill_rect = QRectF(rect.x(), rect.y(), fill_w, rect.height())
            fill_path = QPainterPath()
            fill_path.addRoundedRect(fill_rect, r, r)
            painter.fillPath(fill_path, fill_col)

        painter.end()


class SemiCircleGauge(QWidget):
    """Clean 180-degree semi-circle readiness gauge reflecting real tool/driver readiness."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._percent: int = 0
        self._caption: str = "0%"
        self.setMinimumSize(170, 108)
        self.setMaximumHeight(124)

    def set_value(self, percent: int, caption: Optional[str] = None) -> None:
        self._percent = max(0, min(100, int(percent)))
        self._caption = caption if caption is not None else f"{self._percent}%"
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        stroke = 16.0
        w = float(self.width())
        h = float(self.height())
        diameter = min(w - stroke * 2.0, (h - stroke * 1.4) * 2.0)
        if diameter < 40:
            painter.end()
            return

        left = (w - diameter) / 2.0
        top = h - diameter / 2.0 - stroke * 0.75
        arc_rect = QRectF(left, top, diameter, diameter)

        # Background track (180 degrees from left to right across top)
        track_pen = QPen(QColor(T.gauge_track), stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
        painter.setPen(track_pen)
        painter.drawArc(arc_rect, 0 * 16, 180 * 16)

        # Filled arc proportional to real readiness percentage
        if self._percent > 0:
            grad = QLinearGradient(arc_rect.left(), arc_rect.center().y(), arc_rect.right(), arc_rect.center().y())
            if self._percent >= 100:
                grad.setColorAt(0.0, QColor(T.gauge_fill))
                grad.setColorAt(1.0, QColor(T.gauge_fill_end))
            elif self._percent >= 50:
                grad.setColorAt(0.0, QColor(T.accent))
                grad.setColorAt(1.0, QColor(T.gauge_fill_end))
            else:
                grad.setColorAt(0.0, QColor(T.warning_fg))
                grad.setColorAt(1.0, QColor(T.warning_fg))
            fill_pen = QPen(grad, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
            painter.setPen(fill_pen)
            span_deg = -int(round(180.0 * (self._percent / 100.0)))
            painter.drawArc(arc_rect, 180 * 16, span_deg * 16)

        # Centered numeric value inside arch
        font = QFont(self.font())
        font.setPointSize(16)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(T.text_primary))
        text_rect = QRectF(left, top + diameter * 0.16, diameter, diameter * 0.36)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, self._caption)

        painter.end()


class PipelineStackGraphic(QWidget):
    """Crisp vector 3-layer stacked pipeline card visual for the Overview Bento showcase."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._labels: Tuple[str, str, str, str] = (
            "RECOVERY ROM .ZIP",
            "HYBRID FASTBOOTD",
            "DIRECT FLASH",
            "ANTI-BRICK GUARD · NO RELOCK",
        )
        self.setMinimumSize(240, 146)
        self.setMaximumHeight(168)

    def set_labels(self, top_lbl: str, mid_lbl: str, front_title: str, front_sub: str) -> None:
        self._labels = (top_lbl, mid_lbl, front_title, front_sub)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0), max(1.0, self.height() - 1.0))
        outer_path = QPainterPath()
        outer_path.addRoundedRect(outer, 14.0, 14.0)
        painter.fillPath(outer_path, QColor(T.stack_backdrop))
        painter.setClipPath(outer_path)

        w = outer.width()
        h = outer.height()
        card_w = w * 0.86
        card_h = h * 0.52
        base_x = (w - card_w) / 2.0

        layers = [
            (base_x + 4.0, 12.0, -4.5, T.stack_card_1, "#FFFFFF", self._labels[0], ""),
            (base_x + 2.0, 38.0, -4.5, T.stack_card_2, "#FFFFFF", self._labels[1], ""),
            (base_x, 66.0, -4.5, T.stack_card_3, "#FFFFFF", self._labels[2], self._labels[3]),
        ]

        for idx, (cx, cy, angle, bg_hex, fg_hex, title, sub) in enumerate(layers):
            painter.save()
            painter.translate(cx + card_w / 2.0, cy + card_h / 2.0)
            painter.rotate(angle)
            r = QRectF(-card_w / 2.0, -card_h / 2.0, card_w, card_h)

            card_path = QPainterPath()
            card_path.addRoundedRect(r, 12.0, 12.0)
            painter.fillPath(card_path, QColor(bg_hex))

            # Subtle specular top edge
            painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
            painter.drawRoundedRect(r, 12.0, 12.0)

            f_title = QFont(self.font())
            f_title.setPointSize(9 if idx < 2 else 10)
            f_title.setWeight(QFont.Weight.DemiBold if idx < 2 else QFont.Weight.Bold)
            painter.setFont(f_title)
            painter.setPen(QColor(fg_hex))
            painter.drawText(
                QRectF(r.left() + 14.0, r.top() + 8.0, r.width() - 28.0, 20.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                title,
            )

            if sub:
                f_sub = QFont("Consolas", 8)
                f_sub.setWeight(QFont.Weight.Medium)
                painter.setFont(f_sub)
                painter.setPen(QColor(219, 234, 254, 220))
                painter.drawText(
                    QRectF(r.left() + 14.0, r.top() + 30.0, r.width() - 28.0, 18.0),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    sub,
                )

            painter.restore()

        painter.setClipping(False)
        painter.setPen(QColor(T.border))
        painter.drawRoundedRect(outer, 14.0, 14.0)
        painter.end()


class PipelineStepper(QWidget):
    """4-stage horizontal conversion pipeline indicator."""

    def __init__(self, labels: List[str], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._items: List[Tuple[QLabel, QLabel]] = []
        self._current_index: int = -1
        self._failed: bool = False
        self._completed: bool = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        for idx, text in enumerate(labels):
            chip = QFrame()
            chip_lay = QHBoxLayout(chip)
            chip_lay.setContentsMargins(9, 6, 10, 6)
            chip_lay.setSpacing(6)

            icon_lbl = QLabel()
            icon_lbl.setFixedSize(14, 14)
            text_lbl = QLabel(text)
            chip_lay.addWidget(icon_lbl)
            chip_lay.addWidget(text_lbl)
            layout.addWidget(chip, 1)
            self._items.append((icon_lbl, text_lbl))
            chip.setObjectName(f"StepChip_{idx}")

        self._refresh()

    def set_labels(self, labels: List[str]) -> None:
        for (_, text_lbl), text in zip(self._items, labels):
            text_lbl.setText(text)

    def reset(self) -> None:
        self._current_index = -1
        self._failed = False
        self._completed = False
        self._refresh()

    def set_stage(self, index: int) -> None:
        self._current_index = index
        self._failed = False
        self._completed = False
        self._refresh()

    def set_completed(self) -> None:
        self._completed = True
        self._failed = False
        self._current_index = len(self._items)
        self._refresh()

    def set_failed(self) -> None:
        self._failed = True
        self._refresh()

    def apply_theme(self) -> None:
        self._refresh()

    def _refresh(self) -> None:
        for idx, (icon_lbl, text_lbl) in enumerate(self._items):
            chip = icon_lbl.parentWidget()
            if self._completed or idx < self._current_index:
                bg, border, fg, icon_name = T.success_bg, T.success_border, T.success_fg, "check_circle"
            elif idx == self._current_index:
                if self._failed:
                    bg, border, fg, icon_name = T.danger_bg, T.danger_border, T.danger_fg, "x_circle"
                else:
                    bg, border, fg, icon_name = T.accent_soft_bg, T.accent_soft_border, T.accent_soft_fg, "play"
            else:
                bg, border, fg, icon_name = T.well_bg, T.border, T.text_muted, "info"

            if chip:
                chip.setStyleSheet(
                    f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 9px; }}"
                )
            icon_lbl.setPixmap(svg_pixmap(icon_name, fg, size=14))
            text_lbl.setStyleSheet(
                f"background: transparent; border: none; color: {fg}; font-size: 12px; font-weight: 600;"
            )


class LogConsole(QFrame):
    """Real-time color-coded monospace log viewer with Copy & Clear controls and live theming."""

    @staticmethod
    def _level_color(level_up: str) -> str:
        mapping = {
            "INFO": T.log_info,
            "CMD": T.log_cmd,
            "OK": T.log_ok,
            "WARN": T.log_warn,
            "ERROR": T.log_error,
        }
        return mapping.get(level_up, T.log_info)

    def __init__(self, i18n: I18nManager, title_key: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self._title_key = title_key
        self._entries: List[Tuple[str, str, str]] = []
        self.setProperty("panel", True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)

        term_icon = QLabel()
        set_themed_pixmap(term_icon, "terminal", "text_secondary", size=15)
        self._title_lbl = QLabel()
        self._title_lbl.setProperty("role", "sectionTitle")

        self._copy_btn = QPushButton()
        self._copy_btn.setProperty("variant", "subtle")
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._copy_btn, "copy", "text_secondary", size=13)
        self._copy_btn.clicked.connect(self._copy_log)

        self._clear_btn = QPushButton()
        self._clear_btn.setProperty("variant", "subtle")
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._clear_btn, "trash", "text_secondary", size=13)
        self._clear_btn.clicked.connect(self.clear)

        header.addWidget(term_icon)
        header.addWidget(self._title_lbl, 1)
        header.addWidget(self._copy_btn)
        header.addWidget(self._clear_btn)

        self._editor = QPlainTextEdit()
        self._editor.setObjectName("LogConsole")
        self._editor.setReadOnly(True)
        self._editor.setMaximumBlockCount(4000)
        self._editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        layout.addLayout(header)
        layout.addWidget(self._editor, 1)
        apply_card_shadow(self, blur=18, y_offset=4)
        self.retranslate()

    def retranslate(self) -> None:
        self._title_lbl.setText(self.i18n.t(self._title_key))
        self._copy_btn.setText(self.i18n.t("common.copy"))
        self._clear_btn.setText(self.i18n.t("common.clear"))

    def _insert_formatted_entry(self, cursor: QTextCursor, ts: str, level_up: str, line_txt: str) -> None:
        color_hex = self._level_color(level_up)
        ts_fmt = QTextCharFormat()
        ts_fmt.setForeground(QColor(T.log_time))

        lvl_fmt = QTextCharFormat()
        lvl_fmt.setForeground(QColor(color_hex))
        lvl_fmt.setFontWeight(700)

        msg_fmt = QTextCharFormat()
        msg_fmt.setForeground(QColor(color_hex if level_up in ("ERROR", "WARN", "CMD") else T.log_info))

        cursor.insertText(f"[{ts}] ", ts_fmt)
        cursor.insertText(f"[{level_up:<5}] ", lvl_fmt)
        cursor.insertText(f"{line_txt}\n", msg_fmt)

    def append_log(self, level: str, message: str) -> None:
        level_up = level.upper()
        if level_up == "CMD":
            raw_lines = [message.strip()] if message and message.strip() else []
            clean_lines = [ln for ln in raw_lines if ln]
        else:
            clean_lines = []
            for seg in str(message).splitlines():
                processed = process_log_line(seg)
                if processed is not None:
                    clean_lines.append(processed)
        if not clean_lines:
            return

        ts = datetime.now().strftime("%H:%M:%S")
        cursor = self._editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)

        for line_txt in clean_lines:
            self._entries.append((ts, level_up, line_txt))
            if len(self._entries) > 2500:
                self._entries = self._entries[-2000:]
            self._insert_formatted_entry(cursor, ts, level_up, line_txt)

        self._editor.setTextCursor(cursor)
        self._editor.ensureCursorVisible()

    def apply_theme(self) -> None:
        if not self._entries:
            return
        self._editor.clear()
        cursor = self._editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        for ts, level_up, line_txt in self._entries:
            self._insert_formatted_entry(cursor, ts, level_up, line_txt)
        self._editor.setTextCursor(cursor)
        self._editor.ensureCursorVisible()

    def clear(self) -> None:
        self._entries.clear()
        self._editor.clear()

    def _copy_log(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard:
            clipboard.setText(self._editor.toPlainText())
        self._copy_btn.setText(self.i18n.t("common.copied"))
        QTimer.singleShot(1500, lambda: self._copy_btn.setText(self.i18n.t("common.copy")))


class WrappedCheckBox(QWidget):
    """Word-wrapping accessible checkbox so long Vietnamese/English labels never clip."""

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
        self._label.mousePressEvent = lambda _e: self._box.toggle()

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


class DoubleConfirmFlashDialog(QDialog):
    """Explicit double-confirmation modal required before running Direct Fastboot Flash."""

    def __init__(
        self,
        i18n: I18nManager,
        codename: str,
        serial: str,
        rom_dir: str,
        pkg_mode_label: str,
        flash_mode_label: str,
        step_count: int,
        is_clean_flash: bool,
        skipped_partitions: Optional[List[str]] = None,
        auto_reboot: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self._codename = codename.strip()
        self._is_clean = is_clean_flash

        self.setModal(True)
        self.setMinimumWidth(520)
        self.setWindowTitle(
            i18n.t("flash.confirm_title_clean" if is_clean_flash else "flash.confirm_title_update")
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        if is_clean_flash:
            danger_banner = AlertBanner(
                "danger",
                i18n.t("flash.confirm_title_clean"),
                i18n.t("flash.confirm_clean_banner"),
            )
            layout.addWidget(danger_banner)

        summary_frame = QFrame()
        summary_frame.setProperty("recessed", True)
        sum_lay = QVBoxLayout(summary_frame)
        sum_lay.setContentsMargins(14, 12, 14, 12)
        skipped_txt = (
            ", ".join(skipped_partitions)
            if skipped_partitions
            else i18n.t("flash.confirm_skip_none")
        )
        reboot_txt = i18n.t("common.yes") if auto_reboot else i18n.t("common.no")
        summary_lbl = QLabel(
            i18n.t(
                "flash.confirm_summary",
                device=codename or "unknown",
                serial=serial,
                rom_dir=rom_dir,
                pkg_mode=pkg_mode_label,
                flash_mode=flash_mode_label,
                skipped_opts=skipped_txt,
                auto_reboot=reboot_txt,
                steps=step_count,
            )
        )
        summary_lbl.setWordWrap(True)
        summary_lbl.setProperty("role", "mono")
        sum_lay.addWidget(summary_lbl)
        layout.addWidget(summary_frame)

        self._ack_check = WrappedCheckBox(i18n.t("flash.confirm_check_understand"))
        self._ack_check.toggled.connect(self._update_confirm_state)
        layout.addWidget(self._ack_check)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        cancel_btn = QPushButton(i18n.t("common.cancel"))
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)

        self._proceed_btn = QPushButton(escape_btn_text(i18n.t("flash.confirm_btn_proceed")))
        self._proceed_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._proceed_btn.setProperty("variant", "danger" if is_clean_flash else "primary")
        self._proceed_btn.setEnabled(False)
        self._proceed_btn.clicked.connect(self.accept)

        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self._proceed_btn)
        layout.addLayout(btn_row)

        self._ack_check.setFocus()

    def _update_confirm_state(self) -> None:
        self._proceed_btn.setEnabled(self._ack_check.isChecked())


class FlashStepErrorDialog(QDialog):
    """Interactive decision dialog shown when a partition fails to flash: Skip / Retry / Stop."""

    ACTION_STOP = 0
    ACTION_RETRY = 1
    ACTION_SKIP = 2

    def __init__(
        self,
        i18n: I18nManager,
        step_index: int,
        total_steps: int,
        partition_name: str,
        step_label: str,
        exit_code: int,
        error_output: str,
        is_critical: bool,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.chosen_action: int = self.ACTION_STOP

        self.setModal(True)
        self.setMinimumWidth(560)
        self.setWindowTitle(i18n.t("flash.step_err_title"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        err_banner = AlertBanner(
            "danger",
            i18n.t(
                "flash.step_err_header",
                index=step_index,
                total=total_steps,
                label=step_label,
                code=exit_code,
            ),
            i18n.t("flash.step_err_question", partition=partition_name),
        )
        layout.addWidget(err_banner)

        if is_critical:
            crit_banner = AlertBanner(
                "warning",
                i18n.t("flash.step_err_critical_title"),
                i18n.t("flash.step_err_critical_body", partition=partition_name),
            )
            layout.addWidget(crit_banner)

        out_lbl = QLabel(i18n.t("flash.step_err_output_label"))
        out_lbl.setProperty("role", "metaKey")
        layout.addWidget(out_lbl)

        err_box = QPlainTextEdit()
        err_box.setObjectName("LogConsole")
        err_box.setReadOnly(True)
        err_box.setMaximumHeight(130)
        err_box.setPlainText(error_output or i18n.t("flash.step_err_no_output"))
        layout.addWidget(err_box)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        stop_btn = QPushButton(escape_btn_text(i18n.t("flash.step_err_stop")))
        stop_btn.setProperty("variant", "danger")
        stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(stop_btn, "square", "danger_btn_on", size=13)
        stop_btn.clicked.connect(self._choose_stop)

        retry_btn = QPushButton(escape_btn_text(i18n.t("flash.step_err_retry")))
        retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(retry_btn, "refresh", "text_primary", size=14)
        retry_btn.clicked.connect(self._choose_retry)

        skip_btn = QPushButton(escape_btn_text(i18n.t("flash.step_err_skip")))
        skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if not is_critical:
            skip_btn.setProperty("variant", "primary")
            set_themed_icon(skip_btn, "arrow_right", "accent_on", size=14)
        else:
            set_themed_icon(skip_btn, "arrow_right", "warning_fg", size=14)
        skip_btn.clicked.connect(self._choose_skip)

        btn_row.addWidget(stop_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(retry_btn)
        btn_row.addWidget(skip_btn)
        layout.addLayout(btn_row)

        retry_btn.setFocus()

    def _choose_stop(self) -> None:
        self.chosen_action = self.ACTION_STOP
        self.accept()

    def _choose_retry(self) -> None:
        self.chosen_action = self.ACTION_RETRY
        self.accept()

    def _choose_skip(self) -> None:
        self.chosen_action = self.ACTION_SKIP
        self.accept()


class CheckableHeaderView(QHeaderView):
    """Horizontal table header embedding a master tri-state checkbox in column 0."""

    toggled_all = Signal(bool)

    def __init__(self, check_column: int = 0, parent: Optional[QWidget] = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._check_column = check_column
        self._check_state: Qt.CheckState = Qt.CheckState.Unchecked
        self._enabled: bool = True
        self.setSectionsClickable(True)

    @property
    def check_state(self) -> Qt.CheckState:
        return self._check_state

    def set_check_state(self, state: Qt.CheckState) -> None:
        if self._check_state != state:
            self._check_state = state
            self.viewport().update()

    def set_check_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.viewport().update()

    def _checkbox_rect(self, section_rect: QRect) -> QRectF:
        box = 16.0
        x = float(section_rect.left()) + 8.0
        y = float(section_rect.top()) + (section_rect.height() - box) / 2.0
        return QRectF(x, y, box, box)

    def paintSection(self, painter: QPainter, rect: QRect, logicalIndex: int) -> None:
        if logicalIndex != self._check_column:
            super().paintSection(painter, rect, logicalIndex)
            return

        painter.save()
        painter.fillRect(rect, QColor(T.well_bg))
        painter.setPen(QColor(T.border))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        painter.setPen(QColor(T.table_hdr_border))
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())

        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        box_rect = self._checkbox_rect(rect)
        is_checked = self._check_state == Qt.CheckState.Checked
        is_partial = self._check_state == Qt.CheckState.PartiallyChecked

        if is_checked or is_partial:
            bg_col = QColor(T.accent if self._enabled else T.primary_disabled_bg)
            border_col = bg_col
        else:
            bg_col = QColor(T.panel_bg)
            border_col = QColor(T.border_strong if self._enabled else T.btn_disabled_border)

        painter.setBrush(bg_col)
        painter.setPen(QPen(border_col, 1.0))
        painter.drawRoundedRect(box_rect, 4.5, 4.5)

        if is_checked:
            pen = QPen(
                QColor(T.accent_on),
                2.1,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(pen)
            cx, cy, w, h = box_rect.x(), box_rect.y(), box_rect.width(), box_rect.height()
            painter.drawLine(
                int(cx + w * 0.22),
                int(cy + h * 0.52),
                int(cx + w * 0.43),
                int(cy + h * 0.72),
            )
            painter.drawLine(
                int(cx + w * 0.43),
                int(cy + h * 0.72),
                int(cx + w * 0.78),
                int(cy + h * 0.30),
            )
        elif is_partial:
            pen = QPen(QColor(T.accent_on), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            cx, cy, w, h = box_rect.x(), box_rect.y(), box_rect.width(), box_rect.height()
            mid_y = int(cy + h * 0.5)
            painter.drawLine(int(cx + w * 0.24), mid_y, int(cx + w * 0.76), mid_y)

        model = self.model()
        label = ""
        if model is not None:
            hdr_val = model.headerData(logicalIndex, self.orientation(), Qt.ItemDataRole.DisplayRole)
            if hdr_val is not None:
                label = str(hdr_val)
        if label:
            text_rect = QRect(
                int(box_rect.right()) + 6,
                rect.top(),
                max(0, rect.right() - int(box_rect.right()) - 8),
                rect.height(),
            )
            font = painter.font()
            font.setPointSize(9)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(T.text_secondary))
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                label,
            )

        painter.restore()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._enabled:
            pos = event.position().toPoint()
            idx = self.logicalIndexAt(pos)
            if idx == self._check_column:
                select_all = self._check_state != Qt.CheckState.Checked
                self.toggled_all.emit(select_all)
                event.accept()
                return
        super().mousePressEvent(event)


class DriverAlertBanner(QFrame):
    """Non-intrusive dismissible banner prompting missing Qualcomm / MediaTek USB drivers."""

    install_clicked = Signal()
    update_link_clicked = Signal()
    dismiss_clicked = Signal()

    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.setProperty("banner", "warning")
        self._missing_list: List[str] = []

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 12, 10)
        lay.setSpacing(10)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(18, 18)
        set_themed_pixmap(icon_lbl, "usb", "warning_fg", size=18)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)
        self._title_lbl = QLabel()
        self._title_lbl.setProperty("role", "warning")
        self._body_lbl = QLabel()
        self._body_lbl.setWordWrap(True)
        self._body_lbl.setStyleSheet(
            f"background: transparent; border: none; color: {T.text_primary}; font-size: 12px;"
        )
        text_col.addWidget(self._title_lbl)
        text_col.addWidget(self._body_lbl)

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

        lay.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(text_col, 1)
        lay.addWidget(self._install_btn)
        lay.addWidget(self._update_btn)
        lay.addWidget(self._dismiss_btn)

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
        t = self.i18n.t
        self._title_lbl.setText(t("drivers.banner_title"))
        missing_str = ", ".join(self._missing_list) if self._missing_list else "Qualcomm / MediaTek"
        self._body_lbl.setText(t("drivers.banner_body", missing=missing_str))
        self._install_btn.setText(escape_btn_text(t("drivers.install_btn")))
        self._update_btn.setText(escape_btn_text(t("drivers.update_btn")))
        self._dismiss_btn.setText(t("drivers.dismiss_btn"))
