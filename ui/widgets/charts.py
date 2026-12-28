"""Các widget tự vẽ bằng QPainter và thanh tiến trình 4 giai đoạn: thanh dung lượng, đồng hồ bán nguyệt, thẻ xếp lớp và stepper."""

from __future__ import annotations

from typing import List, Optional, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from ui.icons import svg_pixmap
from ui.theme import TOKENS as T

# Màu chữ trắng trên 3 lớp thẻ màu đậm trong PipelineStackGraphic
_STACK_CARD_FOREGROUND_HEX = "#FFFFFF"


class PartitionStorageBar(QWidget):
    """Thanh đo tỷ lệ phân vùng Vật lý / Động hoặc mức sử dụng ngân sách `super.img` (cảnh báo đỏ khi tràn)."""

    _NEEDS_THEME_REPAINT = True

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
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.5, 1.5, max(1.0, self.width() - 1.0), self.height() - 3.0)
        corner_radius = 5.0

        track_path = QPainterPath()
        track_path.addRoundedRect(rect, corner_radius, corner_radius)
        painter.fillPath(track_path, QColor(T.well_bg))
        painter.setClipPath(track_path)

        if self._super_limit_bytes > 0:
            usage_ratio = self._logical_bytes / float(self._super_limit_bytes)
            fill_width = rect.width() * min(1.0, max(0.0, usage_ratio))
            if usage_ratio > 1.0:
                fill_color = QColor(T.danger_fg)
            elif usage_ratio > 0.90:
                fill_color = QColor(T.warning_fg)
            else:
                fill_color = QColor(T.info_fg)
            if fill_width > 0:
                painter.fillRect(QRectF(rect.x(), rect.y(), fill_width, rect.height()), fill_color)
        else:
            total_bytes = self._physical_bytes + self._logical_bytes
            if total_bytes > 0:
                physical_width = rect.width() * (self._physical_bytes / float(total_bytes))
                logical_width = rect.width() - physical_width
                if physical_width > 0:
                    painter.fillRect(
                        QRectF(rect.x(), rect.y(), physical_width, rect.height()),
                        QColor(T.accent),
                    )
                if logical_width > 0:
                    gap = 2.0 if physical_width > 0 else 0.0
                    painter.fillRect(
                        QRectF(
                            rect.x() + physical_width + gap,
                            rect.y(),
                            max(0.0, logical_width - gap),
                            rect.height(),
                        ),
                        QColor(T.info_fg),
                    )

        painter.setClipping(False)
        painter.setPen(QColor(T.border))
        painter.drawRoundedRect(rect, corner_radius, corner_radius)
        painter.end()


class StorageCapacityBar(QWidget):
    """Thanh đo dung lượng trống thực tế của ổ đĩa đầu ra trên màn hình Tổng quan."""

    _NEEDS_THEME_REPAINT = True

    def __init__(self, on_hero: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ratio: float = 0.0
        self._on_hero = on_hero
        bar_height = 8 if on_hero else 12
        self.setMinimumHeight(bar_height)
        self.setMaximumHeight(bar_height)

    def set_ratio(self, used_ratio: float) -> None:
        self._ratio = max(0.0, min(1.0, float(used_ratio)))
        self.update()

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0), max(1.0, self.height() - 1.0))
        radius = rect.height() / 2.0

        track_path = QPainterPath()
        track_path.addRoundedRect(rect, radius, radius)
        track_color = QColor(T.hero_track) if self._on_hero else QColor(T.gauge_track)
        painter.fillPath(track_path, track_color)
        painter.setClipPath(track_path)

        fill_width = rect.width() * self._ratio
        if fill_width > 1.0:
            if self._on_hero:
                fill_color = QColor(T.hero_fg)
            elif self._ratio >= 0.90:
                fill_color = QColor(T.danger_fg)
            elif self._ratio >= 0.75:
                fill_color = QColor(T.warning_fg)
            else:
                fill_color = QColor(T.accent)
            fill_rect = QRectF(rect.x(), rect.y(), fill_width, rect.height())
            fill_path = QPainterPath()
            fill_path.addRoundedRect(fill_rect, radius, radius)
            painter.fillPath(fill_path, fill_color)

        painter.end()


class SemiCircleGauge(QWidget):
    """Đồng hồ bán nguyệt 180 độ hiển thị tỷ lệ sẵn sàng của bộ công cụ CLI và driver."""

    _NEEDS_THEME_REPAINT = True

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
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        stroke_width = 16.0
        canvas_width = float(self.width())
        canvas_height = float(self.height())
        diameter = min(canvas_width - stroke_width * 2.0, (canvas_height - stroke_width * 1.4) * 2.0)
        if diameter < 40:
            painter.end()
            return

        left = (canvas_width - diameter) / 2.0
        top = canvas_height - diameter / 2.0 - stroke_width * 0.75
        arc_rect = QRectF(left, top, diameter, diameter)

        # Vẽ vòng cung nền 180 độ (Qt đo góc theo đơn vị 1/16 độ)
        track_pen = QPen(
            QColor(T.gauge_track),
            stroke_width,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.FlatCap,
        )
        painter.setPen(track_pen)
        painter.drawArc(arc_rect, 0 * 16, 180 * 16)

        if self._percent > 0:
            gradient = QLinearGradient(
                arc_rect.left(),
                arc_rect.center().y(),
                arc_rect.right(),
                arc_rect.center().y(),
            )
            if self._percent >= 100:
                gradient.setColorAt(0.0, QColor(T.gauge_fill))
                gradient.setColorAt(1.0, QColor(T.gauge_fill_end))
            elif self._percent >= 50:
                gradient.setColorAt(0.0, QColor(T.accent))
                gradient.setColorAt(1.0, QColor(T.gauge_fill_end))
            else:
                gradient.setColorAt(0.0, QColor(T.warning_fg))
                gradient.setColorAt(1.0, QColor(T.warning_fg))
            fill_pen = QPen(gradient, stroke_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
            painter.setPen(fill_pen)
            span_degrees = -int(round(180.0 * (self._percent / 100.0)))
            painter.drawArc(arc_rect, 180 * 16, span_degrees * 16)

        font = QFont(self.font())
        font.setPointSize(16)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(T.text_primary))
        text_rect = QRectF(left, top + diameter * 0.16, diameter, diameter * 0.36)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, self._caption)

        painter.end()


class PipelineStackGraphic(QWidget):
    """Đồ họa vector 3 lớp thẻ xếp chồng minh họa quy trình chuyển đổi & flash an toàn trên trang Tổng quan."""

    _NEEDS_THEME_REPAINT = True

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
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer_rect = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0), max(1.0, self.height() - 1.0))
        outer_path = QPainterPath()
        outer_path.addRoundedRect(outer_rect, 14.0, 14.0)
        painter.fillPath(outer_path, QColor(T.stack_backdrop))
        painter.setClipPath(outer_path)

        canvas_width = outer_rect.width()
        canvas_height = outer_rect.height()
        card_width = canvas_width * 0.86
        card_height = canvas_height * 0.52
        base_x = (canvas_width - card_width) / 2.0

        layers = [
            (base_x + 4.0, 12.0, -4.5, T.stack_card_1, _STACK_CARD_FOREGROUND_HEX, self._labels[0], ""),
            (base_x + 2.0, 38.0, -4.5, T.stack_card_2, _STACK_CARD_FOREGROUND_HEX, self._labels[1], ""),
            (base_x, 66.0, -4.5, T.stack_card_3, _STACK_CARD_FOREGROUND_HEX, self._labels[2], self._labels[3]),
        ]

        for idx, (card_x, card_y, angle, bg_hex, fg_hex, title, subtitle) in enumerate(layers):
            painter.save()
            painter.translate(card_x + card_width / 2.0, card_y + card_height / 2.0)
            painter.rotate(angle)
            card_rect = QRectF(-card_width / 2.0, -card_height / 2.0, card_width, card_height)

            card_path = QPainterPath()
            card_path.addRoundedRect(card_rect, 12.0, 12.0)
            painter.fillPath(card_path, QColor(bg_hex))

            painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
            painter.drawRoundedRect(card_rect, 12.0, 12.0)

            title_font = QFont(self.font())
            title_font.setPointSize(9 if idx < 2 else 10)
            title_font.setWeight(QFont.Weight.DemiBold if idx < 2 else QFont.Weight.Bold)
            painter.setFont(title_font)
            painter.setPen(QColor(fg_hex))
            painter.drawText(
                QRectF(card_rect.left() + 14.0, card_rect.top() + 8.0, card_rect.width() - 28.0, 20.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                title,
            )

            if subtitle:
                subtitle_font = QFont("Consolas", 8)
                subtitle_font.setWeight(QFont.Weight.Medium)
                painter.setFont(subtitle_font)
                painter.setPen(QColor(219, 234, 254, 220))
                painter.drawText(
                    QRectF(card_rect.left() + 14.0, card_rect.top() + 30.0, card_rect.width() - 28.0, 18.0),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    subtitle,
                )

            painter.restore()

        painter.setClipping(False)
        painter.setPen(QColor(T.border))
        painter.drawRoundedRect(outer_rect, 14.0, 14.0)
        painter.end()


class PipelineStepper(QWidget):
    """Thanh hiển thị 4 bước tiến trình chuyển đổi ROM theo chiều ngang."""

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
            chip_layout = QHBoxLayout(chip)
            chip_layout.setContentsMargins(9, 6, 10, 6)
            chip_layout.setSpacing(6)

            icon_label = QLabel()
            icon_label.setFixedSize(14, 14)
            text_label = QLabel(text)
            chip_layout.addWidget(icon_label)
            chip_layout.addWidget(text_label)
            layout.addWidget(chip, 1)
            self._items.append((icon_label, text_label))
            chip.setObjectName(f"StepChip_{idx}")

        self._refresh()

    def set_labels(self, labels: List[str]) -> None:
        for (_, text_label), text in zip(self._items, labels):
            text_label.setText(text)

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
        for idx, (icon_label, text_label) in enumerate(self._items):
            chip = icon_label.parentWidget()
            if self._completed or idx < self._current_index:
                bg_color, border_color, fg_color, icon_name = (
                    T.success_bg,
                    T.success_border,
                    T.success_fg,
                    "check_circle",
                )
            elif idx == self._current_index:
                if self._failed:
                    bg_color, border_color, fg_color, icon_name = (
                        T.danger_bg,
                        T.danger_border,
                        T.danger_fg,
                        "x_circle",
                    )
                else:
                    bg_color, border_color, fg_color, icon_name = (
                        T.accent_soft_bg,
                        T.accent_soft_border,
                        T.accent_soft_fg,
                        "play",
                    )
            else:
                bg_color, border_color, fg_color, icon_name = (
                    T.well_bg,
                    T.border,
                    T.text_muted,
                    "info",
                )

            if chip:
                chip.setStyleSheet(
                    f"QFrame {{ background-color: {bg_color}; border: 1px solid {border_color}; border-radius: 9px; }}"
                )
            icon_label.setPixmap(svg_pixmap(icon_name, fg_color, size=14))
            text_label.setStyleSheet(
                f"background: transparent; border: none; color: {fg_color}; font-size: 12px; font-weight: 600;"
            )
