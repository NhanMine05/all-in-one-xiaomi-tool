"""Các widget nhập liệu và hiển thị dữ liệu tái sử dụng: RomDropZone, LogConsole và CheckableHeaderView."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.i18n import I18nManager
from core.log_sanitizer import process_log_line
from core.models import format_bytes
from ui.theme import TOKENS as T, apply_card_shadow
from ui.widgets.theme_helpers import set_dynamic_prop, set_themed_icon, set_themed_pixmap

LOG_MAX_BLOCK_COUNT = 4000
LOG_HISTORY_LIMIT = 2500
LOG_HISTORY_TRIM_TO = 2000
COPIED_BADGE_RESET_MS = 1500


class RomDropZone(QFrame):
    """Vùng kéo-thả tệp Recovery ROM (.zip), tự thu gọn thành thanh thông tin gọn gàng sau khi nạp."""

    file_selected = Signal(str)

    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self._loaded_path: Optional[Path] = None
        self._loaded_size: int = 0

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(18, 16, 18, 16)
        root_layout.setSpacing(0)

        # Trạng thái chờ kéo thả
        self._empty_box = QWidget()
        empty_layout = QHBoxLayout(self._empty_box)
        empty_layout.setContentsMargins(0, 4, 0, 4)
        empty_layout.setSpacing(14)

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

        empty_layout.addWidget(self._drop_icon)
        empty_layout.addLayout(text_box, 1)
        empty_layout.addWidget(self._pick_btn)

        # Trạng thái đã chọn ROM (thu gọn)
        self._loaded_box = QWidget()
        self._loaded_box.setVisible(False)
        loaded_layout = QHBoxLayout(self._loaded_box)
        loaded_layout.setContentsMargins(0, 0, 0, 0)
        loaded_layout.setSpacing(12)

        self._file_icon = QLabel()
        self._file_icon.setFixedSize(38, 38)
        self._file_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._file_icon.setProperty("iconBadge", "success")
        set_themed_pixmap(self._file_icon, "file_archive", "success_fg", size=19)

        file_info_layout = QVBoxLayout()
        file_info_layout.setSpacing(2)
        self._file_name_lbl = QLabel()
        self._file_name_lbl.setWordWrap(True)
        self._file_name_lbl.setMinimumWidth(0)
        self._file_name_lbl.setProperty("role", "mono")
        self._file_path_lbl = QLabel()
        self._file_path_lbl.setMinimumWidth(0)
        self._file_path_lbl.setProperty("role", "muted")
        file_info_layout.addWidget(self._file_name_lbl)
        file_info_layout.addWidget(self._file_path_lbl)

        self._change_btn = QPushButton()
        self._change_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._change_btn, "folder", "text_primary", size=15)
        self._change_btn.clicked.connect(self._browse_rom)

        loaded_layout.addWidget(self._file_icon)
        loaded_layout.addLayout(file_info_layout, 1)
        loaded_layout.addWidget(self._change_btn)

        root_layout.addWidget(self._empty_box)
        root_layout.addWidget(self._loaded_box)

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


class LogConsole(QFrame):
    """Khung nhật ký thời gian thực phân màu theo mức log, hỗ trợ Sao chép, Xóa và đổi theme trực tiếp."""

    @staticmethod
    def _level_color(level_upper: str) -> str:
        mapping = {
            "INFO": T.log_info,
            "CMD": T.log_cmd,
            "OK": T.log_ok,
            "WARN": T.log_warn,
            "ERROR": T.log_error,
        }
        return mapping.get(level_upper, T.log_info)

    def __init__(self, i18n: I18nManager, title_key: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self._title_key = title_key
        # Lưu lại lịch sử thô để có thể dựng lại màu sắc chuẩn khi chuyển giữa Sáng/Tối
        self._entries: List[Tuple[str, str, str]] = []
        self.setProperty("panel", True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(8)

        terminal_icon = QLabel()
        set_themed_pixmap(terminal_icon, "terminal", "text_secondary", size=15)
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

        header_layout.addWidget(terminal_icon)
        header_layout.addWidget(self._title_lbl, 1)
        header_layout.addWidget(self._copy_btn)
        header_layout.addWidget(self._clear_btn)

        self._editor = QPlainTextEdit()
        self._editor.setObjectName("LogConsole")
        self._editor.setReadOnly(True)
        self._editor.setMaximumBlockCount(LOG_MAX_BLOCK_COUNT)
        self._editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        layout.addLayout(header_layout)
        layout.addWidget(self._editor, 1)
        apply_card_shadow(self, blur=18, y_offset=4)
        self.retranslate()

    def retranslate(self) -> None:
        self._title_lbl.setText(self.i18n.t(self._title_key))
        self._copy_btn.setText(self.i18n.t("common.copy"))
        self._clear_btn.setText(self.i18n.t("common.clear"))

    def _insert_formatted_entry(
        self,
        cursor: QTextCursor,
        timestamp: str,
        level_upper: str,
        line_text: str,
    ) -> None:
        color_hex = self._level_color(level_upper)
        timestamp_fmt = QTextCharFormat()
        timestamp_fmt.setForeground(QColor(T.log_time))

        level_fmt = QTextCharFormat()
        level_fmt.setForeground(QColor(color_hex))
        level_fmt.setFontWeight(700)

        message_fmt = QTextCharFormat()
        message_fmt.setForeground(
            QColor(color_hex if level_upper in ("ERROR", "WARN", "CMD") else T.log_info)
        )

        cursor.insertText(f"[{timestamp}] ", timestamp_fmt)
        cursor.insertText(f"[{level_upper:<5}] ", level_fmt)
        cursor.insertText(f"{line_text}\n", message_fmt)

    def append_log(self, level: str, message: str) -> None:
        level_upper = level.upper()
        if level_upper == "CMD":
            raw_lines = [message.strip()] if message and message.strip() else []
            clean_lines = [line for line in raw_lines if line]
        else:
            clean_lines = []
            for segment in str(message).splitlines():
                processed = process_log_line(segment)
                if processed is not None:
                    clean_lines.append(processed)
        if not clean_lines:
            return

        timestamp = datetime.now().strftime("%H:%M:%S")
        cursor = self._editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)

        for line_text in clean_lines:
            self._entries.append((timestamp, level_upper, line_text))
            if len(self._entries) > LOG_HISTORY_LIMIT:
                self._entries = self._entries[-LOG_HISTORY_TRIM_TO:]
            self._insert_formatted_entry(cursor, timestamp, level_upper, line_text)

        self._editor.setTextCursor(cursor)
        self._editor.ensureCursorVisible()

    def apply_theme(self) -> None:
        if not self._entries:
            return
        self._editor.clear()
        cursor = self._editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        for timestamp, level_upper, line_text in self._entries:
            self._insert_formatted_entry(cursor, timestamp, level_upper, line_text)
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
        QTimer.singleShot(
            COPIED_BADGE_RESET_MS,
            lambda: self._copy_btn.setText(self.i18n.t("common.copy")),
        )


class CheckableHeaderView(QHeaderView):
    """Tiêu đề bảng ngang tích hợp checkbox 3 trạng thái (Chọn hết / Một phần / Bỏ hết) ngay tại cột 0."""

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
        box_size = 16.0
        box_x = float(section_rect.left()) + 8.0
        box_y = float(section_rect.top()) + (section_rect.height() - box_size) / 2.0
        return QRectF(box_x, box_y, box_size, box_size)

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
            bg_color = QColor(T.accent if self._enabled else T.primary_disabled_bg)
            border_color = bg_color
        else:
            bg_color = QColor(T.panel_bg)
            border_color = QColor(T.border_strong if self._enabled else T.btn_disabled_border)

        painter.setBrush(bg_color)
        painter.setPen(QPen(border_color, 1.0))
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
            bx, by, bw, bh = box_rect.x(), box_rect.y(), box_rect.width(), box_rect.height()
            painter.drawLine(int(bx + bw * 0.22), int(by + bh * 0.52), int(bx + bw * 0.43), int(by + bh * 0.72))
            painter.drawLine(int(bx + bw * 0.43), int(by + bh * 0.72), int(bx + bw * 0.78), int(by + bh * 0.30))
        elif is_partial:
            pen = QPen(QColor(T.accent_on), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            bx, by, bw, bh = box_rect.x(), box_rect.y(), box_rect.width(), box_rect.height()
            mid_y = int(by + bh * 0.5)
            painter.drawLine(int(bx + bw * 0.24), mid_y, int(bx + bw * 0.76), mid_y)

        model = self.model()
        label = ""
        if model is not None:
            header_value = model.headerData(logicalIndex, self.orientation(), Qt.ItemDataRole.DisplayRole)
            if header_value is not None:
                label = str(header_value)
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
            click_pos = event.position().toPoint()
            column_index = self.logicalIndexAt(click_pos)
            if column_index == self._check_column:
                select_all = self._check_state != Qt.CheckState.Checked
                self.toggled_all.emit(select_all)
                event.accept()
                return
        super().mousePressEvent(event)
