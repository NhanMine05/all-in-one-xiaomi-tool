"""Trang Vendor Boot No-AVB Studio: kiểm tra, vá bỏ cờ AVB/dm-verity, xác minh và so sánh 2 ảnh.

Hỗ trợ trọn quy trình VNDRBOOT v3/v4 cho Android / Xiaomi HyperOS:
1. Kiểm tra (Inspect): header, page size, cmdline, vermagic `.ko`, DTB, bootconfig, ramdisk, fstab* và AVB0/AVBf.
2. Vá No-AVB (Patch): xóa cờ AVB/dm-verity trong fstab*, đóng gói CPIO + LZ4 Legacy HC-12 và tính lại AVB0 hash footer.
3. Xác minh (Verify): kiểm tra 0 cờ AVB còn sót và toàn vẹn SHA-256 của AVB0.
4. So sánh (Compare / Diff): đối chiếu 2 ảnh (tương thích vermagic, DTB, bootconfig, `.ko` và unified diff màu).
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.i18n import I18nManager
from core.models import format_bytes
from core.vendor_boot_patcher import (
    VendorBootDiffResult,
    VendorBootDiffWorker,
    VendorBootInspectResult,
    VendorBootInspectWorker,
    VendorBootPatchResult,
    VendorBootPatchWorker,
    VendorBootVerifyResult,
    VendorBootVerifyWorker,
)
from ui.icons import svg_icon
from ui.theme import TOKENS as T
from ui.widgets import (
    AlertBanner,
    LogConsole,
    StatusPill,
    WrappedCheckBox,
    escape_btn_text,
    set_dynamic_prop,
    set_themed_icon,
    set_themed_pixmap,
)

IMAGE_FILE_FILTER = "Vendor Boot Image (*.img);;All Files (*.*)"
SUBMODE_INSPECT_PATCH = 0
SUBMODE_DIFF = 1
FSTAB_ROW_HEIGHT = 30
FSTAB_TABLE_MIN_HEIGHT = 110
FSTAB_TABLE_MAX_HEIGHT = 180
FSTAB_COL_WIDTHS = (None, 84, 130, 130)
LZ4_MIN_LEVEL = 1
LZ4_MAX_LEVEL = 12
LZ4_DEFAULT_LEVEL = 12
DIFF_VIEWER_MIN_HEIGHT = 170
MONO_FONT_FAMILY = "Cascadia Mono"
MONO_FONT_SIZE = 9

INSPECT_META_FIELDS = (
    ("header", 0, 0),
    ("size", 0, 1),
    ("vermagic", 1, 0),
    ("ramdisk", 1, 1),
    ("dtb", 2, 0),
    ("bootconfig", 2, 1),
    ("avb", 3, 0),
    ("cmdline", 3, 1),
)


class VendorBootDropZone(QFrame):
    """Vùng kéo-thả chuyên dụng cho tệp ảnh `vendor_boot.img` (.img)."""

    file_selected = Signal(str)

    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self._loaded_path: Optional[Path] = None

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 12, 16, 12)
        root_layout.setSpacing(0)

        # Trạng thái trống (chưa chọn ảnh)
        self._empty_box = QWidget()
        empty_layout = QHBoxLayout(self._empty_box)
        empty_layout.setContentsMargins(0, 2, 0, 2)
        empty_layout.setSpacing(12)

        badge_icon = QLabel()
        badge_icon.setFixedSize(38, 38)
        badge_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge_icon.setProperty("iconBadge", "accent")
        set_themed_pixmap(badge_icon, "shield_off", "accent", size=20)

        text_column = QVBoxLayout()
        text_column.setSpacing(2)
        self._title_lbl = QLabel()
        self._title_lbl.setProperty("role", "sectionTitle")
        self._subtitle_lbl = QLabel()
        self._subtitle_lbl.setProperty("role", "secondary")
        self._subtitle_lbl.setWordWrap(True)
        text_column.addWidget(self._title_lbl)
        text_column.addWidget(self._subtitle_lbl)

        self._pick_btn = QPushButton()
        self._pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._pick_btn, "folder", "text_primary", size=14)
        self._pick_btn.clicked.connect(self._browse)

        empty_layout.addWidget(badge_icon)
        empty_layout.addLayout(text_column, 1)
        empty_layout.addWidget(self._pick_btn)

        # Trạng thái đã nạp tệp ảnh
        self._loaded_box = QWidget()
        self._loaded_box.setVisible(False)
        loaded_layout = QHBoxLayout(self._loaded_box)
        loaded_layout.setContentsMargins(0, 0, 0, 0)
        loaded_layout.setSpacing(12)

        loaded_icon = QLabel()
        loaded_icon.setFixedSize(36, 36)
        loaded_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loaded_icon.setProperty("iconBadge", "success")
        set_themed_pixmap(loaded_icon, "file_check", "success_fg", size=18)

        info_column = QVBoxLayout()
        info_column.setSpacing(2)
        self._file_name_lbl = QLabel()
        self._file_name_lbl.setProperty("role", "mono")
        self._file_path_lbl = QLabel()
        self._file_path_lbl.setProperty("role", "muted")
        info_column.addWidget(self._file_name_lbl)
        info_column.addWidget(self._file_path_lbl)

        self._change_btn = QPushButton()
        self._change_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._change_btn, "folder", "text_primary", size=14)
        self._change_btn.clicked.connect(self._browse)

        loaded_layout.addWidget(loaded_icon)
        loaded_layout.addLayout(info_column, 1)
        loaded_layout.addWidget(self._change_btn)

        root_layout.addWidget(self._empty_box)
        root_layout.addWidget(self._loaded_box)
        self.retranslate()

    def retranslate(self) -> None:
        self._title_lbl.setText(self.i18n.t("vendor_boot.drop_title"))
        self._subtitle_lbl.setText(self.i18n.t("vendor_boot.drop_subtitle"))
        self._pick_btn.setText(self.i18n.t("vendor_boot.pick_btn"))
        self._change_btn.setText(self.i18n.t("vendor_boot.change_btn"))

    def set_loaded_file(self, path: Optional[Path], size_bytes: int = 0) -> None:
        self._loaded_path = path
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

    def _browse(self) -> None:
        start_dir = str(self._loaded_path.parent) if self._loaded_path else ""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.i18n.t("vendor_boot.pick_btn"),
            start_dir,
            IMAGE_FILE_FILTER,
        )
        if file_path:
            self.file_selected.emit(file_path)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith(".img"):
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
            if url.isLocalFile() and url.toLocalFile().lower().endswith(".img"):
                self.file_selected.emit(url.toLocalFile())
                event.acceptProposedAction()
                return
        event.ignore()


class VendorBootPage(QWidget):
    """Bàn làm việc độc lập cho Vendor Boot No-AVB: Kiểm tra, Vá (LZ4 HC-12 + AVB0), Xác minh & So sánh."""

    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n

        self._current_image: Optional[Path] = None
        self._inspect_result: Optional[VendorBootInspectResult] = None
        self._verify_result: Optional[VendorBootVerifyResult] = None
        self._diff_result: Optional[VendorBootDiffResult] = None

        self._inspect_worker: Optional[VendorBootInspectWorker] = None
        self._patch_worker: Optional[VendorBootPatchWorker] = None
        self._verify_worker: Optional[VendorBootVerifyWorker] = None
        self._diff_worker: Optional[VendorBootDiffWorker] = None

        self._build_ui()
        self.retranslate()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 14, 16, 14)
        root_layout.setSpacing(10)

        # Thanh chuyển chế độ con (Kiểm tra & Vá <-> So sánh 2 ảnh)
        mode_bar = QHBoxLayout()
        mode_bar.setSpacing(8)
        self._tab_inspect_btn = QPushButton()
        self._tab_inspect_btn.setProperty("chip", True)
        self._tab_inspect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tab_inspect_btn.setIcon(svg_icon("shield_off", T.accent, size=14))
        self._tab_inspect_btn.clicked.connect(
            lambda: self._switch_submode(SUBMODE_INSPECT_PATCH)
        )

        self._tab_diff_btn = QPushButton()
        self._tab_diff_btn.setProperty("chip", True)
        self._tab_diff_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tab_diff_btn.setIcon(svg_icon("git_compare", T.text_secondary, size=14))
        self._tab_diff_btn.clicked.connect(lambda: self._switch_submode(SUBMODE_DIFF))

        mode_bar.addWidget(self._tab_inspect_btn)
        mode_bar.addWidget(self._tab_diff_btn)
        mode_bar.addStretch(1)
        root_layout.addLayout(mode_bar)

        self._safety_banner = AlertBanner("info", "", "")
        root_layout.addWidget(self._safety_banner)

        # Chia dọc: Stack làm việc ở trên + Log trực tiếp ở dưới
        main_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.setChildrenCollapsible(False)

        self._sub_stack = QStackedWidget()
        self._sub_stack.addWidget(self._build_inspect_patch_view())
        self._sub_stack.addWidget(self._build_diff_view())

        self._log_console = LogConsole(self.i18n, "vendor_boot.log_section")

        main_splitter.addWidget(self._sub_stack)
        main_splitter.addWidget(self._log_console)
        main_splitter.setStretchFactor(0, 72)
        main_splitter.setStretchFactor(1, 28)
        root_layout.addWidget(main_splitter, 1)

        self._switch_submode(SUBMODE_INSPECT_PATCH)

    def _build_inspect_patch_view(self) -> QWidget:
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 2, 4, 4)
        layout.setSpacing(10)

        self._drop_zone = VendorBootDropZone(self.i18n)
        self._drop_zone.file_selected.connect(self.load_image)
        layout.addWidget(self._drop_zone)

        self._err_banner = AlertBanner("danger", "", "")
        self._err_banner.setVisible(False)
        layout.addWidget(self._err_banner)

        columns = QHBoxLayout()
        columns.setSpacing(12)

        left_column = QVBoxLayout()
        left_column.setSpacing(10)
        left_column.addWidget(self._build_inspect_panel())
        left_column.addStretch(1)

        right_column = QVBoxLayout()
        right_column.setSpacing(10)
        right_column.addWidget(self._build_patch_panel())
        right_column.addStretch(1)

        columns.addLayout(left_column, 60)
        columns.addLayout(right_column, 40)
        layout.addLayout(columns, 1)

        scroll_area.setWidget(container)
        return scroll_area

    def _build_inspect_panel(self) -> QFrame:
        """Dựng thẻ thông số header/vermagic/AVB và bảng danh sách fstab* trong ramdisk."""
        inspect_panel = QFrame()
        inspect_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(inspect_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(10)

        header_row = QHBoxLayout()
        header_icon = QLabel()
        set_themed_pixmap(header_icon, "layers", "accent", size=16)
        self._inspect_title_lbl = QLabel()
        self._inspect_title_lbl.setProperty("role", "sectionTitle")
        self._avb_status_pill = StatusPill("—", "neutral", "info")
        header_row.addWidget(header_icon)
        header_row.addWidget(self._inspect_title_lbl, 1)
        header_row.addWidget(self._avb_status_pill)
        panel_layout.addLayout(header_row)

        meta_grid = QGridLayout()
        meta_grid.setHorizontalSpacing(14)
        meta_grid.setVerticalSpacing(8)
        self._meta_keys: Dict[str, QLabel] = {}
        self._meta_vals: Dict[str, QLabel] = {}
        for field_key, row_idx, col_idx in INSPECT_META_FIELDS:
            cell_layout = QVBoxLayout()
            cell_layout.setSpacing(2)
            key_label = QLabel()
            key_label.setProperty("role", "metaKey")
            value_label = QLabel("—")
            value_label.setProperty("role", "mono")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cell_layout.addWidget(key_label)
            cell_layout.addWidget(value_label)
            meta_grid.addLayout(cell_layout, row_idx, col_idx)
            self._meta_keys[field_key] = key_label
            self._meta_vals[field_key] = value_label
        meta_grid.setColumnStretch(0, 1)
        meta_grid.setColumnStretch(1, 1)
        panel_layout.addLayout(meta_grid)

        divider = QFrame()
        divider.setProperty("divider", "horizontal")
        panel_layout.addWidget(divider)

        self._fstab_title_lbl = QLabel()
        self._fstab_title_lbl.setProperty("role", "metaKey")
        panel_layout.addWidget(self._fstab_title_lbl)

        self._fstab_table = QTableWidget(0, 4)
        self._fstab_table.setAlternatingRowColors(True)
        self._fstab_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._fstab_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self._fstab_table.verticalHeader().setVisible(False)
        self._fstab_table.verticalHeader().setDefaultSectionSize(FSTAB_ROW_HEIGHT)
        self._fstab_table.setMinimumHeight(FSTAB_TABLE_MIN_HEIGHT)
        self._fstab_table.setMaximumHeight(FSTAB_TABLE_MAX_HEIGHT)
        header_view = self._fstab_table.horizontalHeader()
        for col_idx, fixed_width in enumerate(FSTAB_COL_WIDTHS):
            if fixed_width is None:
                header_view.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Stretch)
            else:
                header_view.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Fixed)
                self._fstab_table.setColumnWidth(col_idx, fixed_width)
        panel_layout.addWidget(self._fstab_table)
        return inspect_panel

    def _build_patch_panel(self) -> QFrame:
        """Dựng thẻ cấu hình đường dẫn xuất, mức nén LZ4 HC và nút Vá / Xác minh."""
        patch_panel = QFrame()
        patch_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(patch_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(10)

        header_row = QHBoxLayout()
        header_icon = QLabel()
        set_themed_pixmap(header_icon, "tools", "accent", size=16)
        self._patch_title_lbl = QLabel()
        self._patch_title_lbl.setProperty("role", "sectionTitle")
        header_row.addWidget(header_icon)
        header_row.addWidget(self._patch_title_lbl, 1)
        panel_layout.addLayout(header_row)

        self._out_path_lbl = QLabel()
        self._out_path_lbl.setProperty("role", "metaKey")
        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        self._out_path_input = QLineEdit()
        self._out_path_input.setProperty("mono", True)
        self._out_browse_btn = QPushButton()
        self._out_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._out_browse_btn, "folder", "text_primary", size=14)
        self._out_browse_btn.clicked.connect(self._browse_output_path)
        output_row.addWidget(self._out_path_input, 1)
        output_row.addWidget(self._out_browse_btn)
        panel_layout.addWidget(self._out_path_lbl)
        panel_layout.addLayout(output_row)

        lz4_row = QHBoxLayout()
        lz4_row.setSpacing(10)
        self._lz4_lvl_lbl = QLabel()
        self._lz4_lvl_lbl.setProperty("role", "metaKey")
        self._lz4_spin = QSpinBox()
        self._lz4_spin.setRange(LZ4_MIN_LEVEL, LZ4_MAX_LEVEL)
        self._lz4_spin.setValue(LZ4_DEFAULT_LEVEL)
        self._lz4_spin.setFixedWidth(74)
        lz4_row.addWidget(self._lz4_lvl_lbl, 1)
        lz4_row.addWidget(self._lz4_spin)
        panel_layout.addLayout(lz4_row)

        self._auto_verify_chk = WrappedCheckBox()
        self._auto_verify_chk.setChecked(True)
        panel_layout.addWidget(self._auto_verify_chk)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._patch_btn = QPushButton()
        self._patch_btn.setProperty("variant", "primary")
        self._patch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._patch_btn, "play", "accent_on", size=14)
        self._patch_btn.setEnabled(False)
        self._patch_btn.clicked.connect(self._start_patch)

        self._verify_btn = QPushButton()
        self._verify_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._verify_btn, "shield_check", "text_primary", size=14)
        self._verify_btn.setEnabled(False)
        self._verify_btn.clicked.connect(self._start_verify)

        action_row.addWidget(self._patch_btn, 1)
        action_row.addWidget(self._verify_btn)
        panel_layout.addLayout(action_row)

        self._verify_banner = AlertBanner("success", "", "")
        self._verify_banner.setVisible(False)
        panel_layout.addWidget(self._verify_banner)
        return patch_panel

    def _build_diff_view(self) -> QWidget:
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 2, 4, 4)
        layout.setSpacing(10)

        layout.addWidget(self._build_diff_picker_panel())

        self._diff_vermagic_banner = AlertBanner("info", "", "")
        self._diff_vermagic_banner.setVisible(False)
        layout.addWidget(self._diff_vermagic_banner)

        layout.addWidget(self._build_diff_result_panel(), 1)
        scroll_area.setWidget(container)
        return scroll_area

    def _build_diff_picker_panel(self) -> QFrame:
        """Dựng khu vực chọn 2 tệp ảnh A/B và nút chạy so sánh."""
        picker_panel = QFrame()
        picker_panel.setProperty("panel", True)
        grid = QGridLayout(picker_panel)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        self._diff_title_lbl = QLabel()
        self._diff_title_lbl.setProperty("role", "sectionTitle")
        grid.addWidget(self._diff_title_lbl, 0, 0, 1, 3)

        self._diff_a_lbl = QLabel()
        self._diff_a_lbl.setProperty("role", "metaKey")
        self._diff_a_input = QLineEdit()
        self._diff_a_input.setProperty("mono", True)
        self._diff_a_btn = QPushButton()
        self._diff_a_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._diff_a_btn, "folder", "text_primary", size=14)
        self._diff_a_btn.clicked.connect(lambda: self._browse_diff_img("a"))

        self._diff_b_lbl = QLabel()
        self._diff_b_lbl.setProperty("role", "metaKey")
        self._diff_b_input = QLineEdit()
        self._diff_b_input.setProperty("mono", True)
        self._diff_b_btn = QPushButton()
        self._diff_b_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._diff_b_btn, "folder", "text_primary", size=14)
        self._diff_b_btn.clicked.connect(lambda: self._browse_diff_img("b"))

        self._diff_run_btn = QPushButton()
        self._diff_run_btn.setProperty("variant", "primary")
        self._diff_run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._diff_run_btn, "git_compare", "accent_on", size=14)
        self._diff_run_btn.clicked.connect(self._start_diff)

        grid.addWidget(self._diff_a_lbl, 1, 0)
        grid.addWidget(self._diff_a_input, 1, 1)
        grid.addWidget(self._diff_a_btn, 1, 2)
        grid.addWidget(self._diff_b_lbl, 2, 0)
        grid.addWidget(self._diff_b_input, 2, 1)
        grid.addWidget(self._diff_b_btn, 2, 2)
        grid.addWidget(self._diff_run_btn, 3, 1, 1, 2, Qt.AlignmentFlag.AlignRight)
        grid.setColumnStretch(1, 1)
        return picker_panel

    def _build_diff_result_panel(self) -> QFrame:
        """Dựng thẻ tóm tắt DTB/Bootconfig/.ko và khung xem unified diff tô màu."""
        self._diff_res_panel = QFrame()
        self._diff_res_panel.setProperty("panel", True)
        self._diff_res_panel.setVisible(False)
        panel_layout = QVBoxLayout(self._diff_res_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(10)

        stat_row = QHBoxLayout()
        stat_row.setSpacing(10)
        self._diff_dtb_pill = StatusPill("DTB: —", "neutral", "info")
        self._diff_bc_pill = StatusPill("Bootconfig: —", "neutral", "info")
        self._diff_ko_pill = StatusPill(".ko: —", "neutral", "layers")
        self._diff_nonko_lbl = QLabel()
        self._diff_nonko_lbl.setProperty("role", "monoMuted")
        self._diff_nonko_lbl.setWordWrap(True)
        stat_row.addWidget(self._diff_dtb_pill)
        stat_row.addWidget(self._diff_bc_pill)
        stat_row.addWidget(self._diff_ko_pill)
        stat_row.addStretch(1)
        panel_layout.addLayout(stat_row)
        panel_layout.addWidget(self._diff_nonko_lbl)

        self._diff_viewer_lbl = QLabel()
        self._diff_viewer_lbl.setProperty("role", "metaKey")
        panel_layout.addWidget(self._diff_viewer_lbl)

        self._diff_viewer = QPlainTextEdit()
        self._diff_viewer.setObjectName("LogConsole")
        self._diff_viewer.setReadOnly(True)
        self._diff_viewer.setMinimumHeight(DIFF_VIEWER_MIN_HEIGHT)
        self._diff_viewer.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        panel_layout.addWidget(self._diff_viewer, 1)
        return self._diff_res_panel

    def apply_theme(self) -> None:
        self._switch_submode(self._sub_stack.currentIndex())

    def _switch_submode(self, submode_idx: int) -> None:
        self._sub_stack.setCurrentIndex(submode_idx)
        set_dynamic_prop(
            self._tab_inspect_btn, "active", submode_idx == SUBMODE_INSPECT_PATCH
        )
        set_dynamic_prop(self._tab_diff_btn, "active", submode_idx == SUBMODE_DIFF)
        self._tab_inspect_btn.setIcon(
            svg_icon(
                "shield_off",
                T.accent_soft_fg if submode_idx == SUBMODE_INSPECT_PATCH else T.text_secondary,
                size=14,
            )
        )
        self._tab_diff_btn.setIcon(
            svg_icon(
                "git_compare",
                T.accent_soft_fg if submode_idx == SUBMODE_DIFF else T.text_secondary,
                size=14,
            )
        )

    def is_busy(self) -> bool:
        return any(
            worker is not None and worker.isRunning()
            for worker in (
                self._inspect_worker,
                self._patch_worker,
                self._verify_worker,
                self._diff_worker,
            )
        )

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._drop_zone.retranslate()
        self._log_console.retranslate()
        self._tab_inspect_btn.setText(escape_btn_text(translate("vendor_boot.tab_inspect_patch")))
        self._tab_diff_btn.setText(escape_btn_text(translate("vendor_boot.tab_diff")))
        self._safety_banner.set_content(
            "info", translate("vendor_boot.safety_title"), translate("vendor_boot.safety_body")
        )

        self._inspect_title_lbl.setText(translate("vendor_boot.inspect_section"))
        self._meta_keys["header"].setText(translate("vendor_boot.meta_header"))
        self._meta_keys["size"].setText(translate("vendor_boot.meta_size"))
        self._meta_keys["vermagic"].setText(translate("vendor_boot.meta_vermagic"))
        self._meta_keys["cmdline"].setText(translate("vendor_boot.meta_cmdline"))
        self._meta_keys["dtb"].setText(translate("vendor_boot.meta_dtb"))
        self._meta_keys["bootconfig"].setText(translate("vendor_boot.meta_bootconfig"))
        self._meta_keys["ramdisk"].setText(translate("vendor_boot.meta_ramdisk"))
        self._meta_keys["avb"].setText(translate("vendor_boot.meta_avb"))

        self._fstab_title_lbl.setText(translate("vendor_boot.fstab_section"))
        self._fstab_table.setHorizontalHeaderLabels(
            [
                translate("vendor_boot.fstab_col_path"),
                translate("vendor_boot.fstab_col_size"),
                translate("vendor_boot.fstab_col_avb"),
                translate("vendor_boot.fstab_col_enc"),
            ]
        )

        self._patch_title_lbl.setText(translate("vendor_boot.patch_section"))
        self._out_path_lbl.setText(translate("vendor_boot.output_label"))
        self._out_browse_btn.setText(translate("common.browse"))
        self._lz4_lvl_lbl.setText(translate("vendor_boot.lz4_level_label"))
        self._auto_verify_chk.setText(translate("vendor_boot.auto_verify_chk"))
        self._patch_btn.setText(escape_btn_text(translate("vendor_boot.patch_btn")))
        self._verify_btn.setText(escape_btn_text(translate("vendor_boot.verify_btn")))

        self._diff_title_lbl.setText(translate("vendor_boot.diff_section"))
        self._diff_a_lbl.setText(translate("vendor_boot.diff_img_a"))
        self._diff_b_lbl.setText(translate("vendor_boot.diff_img_b"))
        self._diff_a_btn.setText(translate("common.browse"))
        self._diff_b_btn.setText(translate("common.browse"))
        self._diff_run_btn.setText(translate("vendor_boot.diff_run_btn"))
        self._diff_viewer_lbl.setText(translate("vendor_boot.diff_viewer_title"))

        if self._inspect_result is not None:
            self._render_inspect_result(self._inspect_result)
        if self._verify_result is not None:
            self._render_verify_result(self._verify_result)
        if self._diff_result is not None:
            self._render_diff_result(self._diff_result)

    # ================= KIỂM TRA / VÁ / XÁC MINH =================
    def load_image(self, file_path: str) -> None:
        """Nạp file vendor_boot.img và chạy worker phân tích cấu trúc nhị phân."""
        if self.is_busy():
            return
        image_path = Path(file_path)
        self._current_image = image_path
        self._err_banner.setVisible(False)
        self._verify_banner.setVisible(False)
        self._verify_result = None

        suggested_output = image_path.with_name(f"{image_path.stem}_noavb.img")
        self._out_path_input.setText(str(suggested_output))
        if not self._diff_a_input.text().strip():
            self._diff_a_input.setText(str(image_path))

        self._patch_btn.setEnabled(False)
        self._verify_btn.setEnabled(False)
        self._avb_status_pill.set_state(self.i18n.t("common.loading"), "accent", "refresh")

        worker = VendorBootInspectWorker(image_path, self)
        worker.log_message.connect(self._log_console.append_log)
        worker.finished_ok.connect(self._on_inspect_ok)
        worker.failed.connect(self._on_inspect_failed)
        self._inspect_worker = worker
        worker.start()

    def _on_inspect_ok(self, result: VendorBootInspectResult) -> None:
        self._inspect_result = result
        self._drop_zone.set_loaded_file(result.path, result.total_size)
        self._patch_btn.setEnabled(True)
        self._verify_btn.setEnabled(True)
        self._render_inspect_result(result)

    def _on_inspect_failed(self, error_message: str) -> None:
        self._inspect_result = None
        self._err_banner.set_content("danger", self.i18n.t("common.error"), error_message)
        self._err_banner.setVisible(True)
        self._avb_status_pill.set_state(self.i18n.t("common.error"), "danger", "x_circle")

    def _render_inspect_result(self, result: VendorBootInspectResult) -> None:
        translate = self.i18n.t
        self._meta_vals["header"].setText(
            f"VNDRBOOT v{result.version} · page={result.page_size} B · hdr={result.header_size} B"
        )
        self._meta_vals["size"].setText(
            f"{format_bytes(result.total_size)} ({result.total_size:,} B)\nSHA256: {result.sha256[:20]}..."
        )
        self._meta_vals["vermagic"].setText(result.vermagic or "N/A")
        self._meta_vals["cmdline"].setText(result.cmdline or "—")
        self._meta_vals["dtb"].setText(
            f"{format_bytes(result.dtb_size)} · FDTs={result.dtb_fdt_count} · {result.dtb_sha256[:12]}..."
        )
        self._meta_vals["bootconfig"].setText(
            f"{result.bootconfig_size:,} B · {result.bootconfig_sha256[:12]}..."
            if result.bootconfig_size
            else "0 B"
        )

        ramdisk_summaries = [
            f"[{ramdisk.index}] {ramdisk.fmt} ({format_bytes(ramdisk.compressed_size)} -> "
            f"{format_bytes(ramdisk.cpio_size)}, {ramdisk.entry_count} entries)"
            for ramdisk in result.ramdisks
        ]
        self._meta_vals["ramdisk"].setText("\n".join(ramdisk_summaries) or "—")

        if result.avb:
            hash_alg = result.avb.hashes[0].hash_alg if result.avb.hashes else "none"
            if result.avb.all_hashes_valid:
                avb_text = translate(
                    "vendor_boot.avb_valid", alg=hash_alg, type=result.avb.alg_type
                )
            else:
                avb_text = translate("vendor_boot.avb_invalid")
            fingerprint = result.avb.props.get("com.android.build.vendor_boot.fingerprint", "")
            extra_detail = f"\n{result.avb.release}" + (f" · {fingerprint}" if fingerprint else "")
            self._meta_vals["avb"].setText(avb_text + extra_detail)
        else:
            self._meta_vals["avb"].setText(translate("vendor_boot.avb_absent"))

        if result.total_avb_flags == 0:
            self._avb_status_pill.set_state(
                translate("vendor_boot.fstab_clean"), "success", "check_circle"
            )
        else:
            self._avb_status_pill.set_state(
                translate("vendor_boot.fstab_has_avb", count=result.total_avb_flags),
                "warning",
                "alert_triangle",
            )

        # Đổ danh sách fstab tìm thấy trong ramdisk vào bảng
        fstabs = result.all_fstabs
        self._fstab_table.setRowCount(len(fstabs))
        mono_font = QFont(MONO_FONT_FAMILY, MONO_FONT_SIZE)
        mono_font.setStyleHint(QFont.StyleHint.Monospace)
        for row_idx, fstab_info in enumerate(fstabs):
            path_item = QTableWidgetItem(fstab_info.path)
            path_item.setFont(mono_font)

            size_item = QTableWidgetItem(f"{fstab_info.size:,} B")
            size_item.setFont(mono_font)
            size_item.setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )

            if fstab_info.avb_flag_count == 0:
                avb_item = QTableWidgetItem(translate("vendor_boot.fstab_clean"))
                avb_item.setForeground(QColor(T.success_fg))
            else:
                avb_item = QTableWidgetItem(
                    translate("vendor_boot.fstab_has_avb", count=fstab_info.avb_flag_count)
                )
                avb_item.setForeground(QColor(T.warning_fg))

            encryption_item = QTableWidgetItem(
                translate("vendor_boot.enc_intact")
                if fstab_info.has_encryption
                else translate("vendor_boot.enc_none")
            )
            encryption_item.setForeground(
                QColor(T.info_fg if fstab_info.has_encryption else T.text_muted)
            )

            self._fstab_table.setItem(row_idx, 0, path_item)
            self._fstab_table.setItem(row_idx, 1, size_item)
            self._fstab_table.setItem(row_idx, 2, avb_item)
            self._fstab_table.setItem(row_idx, 3, encryption_item)

    def _browse_output_path(self) -> None:
        current_path = self._out_path_input.text().strip()
        selected_file, _ = QFileDialog.getSaveFileName(
            self,
            self.i18n.t("vendor_boot.pick_out"),
            current_path,
            IMAGE_FILE_FILTER,
        )
        if selected_file:
            self._out_path_input.setText(selected_file)

    def _start_patch(self) -> None:
        if self.is_busy() or not self._current_image:
            return
        output_text = self._out_path_input.text().strip()
        if not output_text:
            output_path = self._current_image.with_name(
                f"{self._current_image.stem}_noavb.img"
            )
            self._out_path_input.setText(str(output_path))
        else:
            output_path = Path(output_text)

        self._patch_btn.setEnabled(False)
        self._verify_btn.setEnabled(False)
        self._verify_banner.setVisible(False)
        self._err_banner.setVisible(False)

        worker = VendorBootPatchWorker(
            input_path=self._current_image,
            output_path=output_path,
            lz4_level=self._lz4_spin.value(),
            auto_verify=self._auto_verify_chk.isChecked(),
            parent=self,
        )
        worker.log_message.connect(self._log_console.append_log)
        worker.finished_ok.connect(self._on_patch_ok)
        worker.failed.connect(self._on_patch_failed)
        self._patch_worker = worker
        worker.start()

    def _on_patch_ok(self, result: VendorBootPatchResult) -> None:
        self._patch_btn.setEnabled(True)
        self._verify_btn.setEnabled(True)
        # Tự điền sẵn Ảnh B để người dùng có thể chuyển sang tab Diff đối chiếu ngay
        self._diff_b_input.setText(str(result.output_path))
        if result.verify_result is not None:
            self._verify_result = result.verify_result
            self._render_verify_result(result.verify_result)
        else:
            translate = self.i18n.t
            message = (
                translate("vendor_boot.done_clean", name=result.output_path.name)
                if result.already_bypassed
                else translate(
                    "vendor_boot.done_ok",
                    name=result.output_path.name,
                    count=result.flags_removed,
                    fstabs=", ".join(result.patched_fstabs),
                )
            )
            self._verify_banner.set_content("success", translate("common.success"), message)
            self._verify_banner.setVisible(True)

    def _on_patch_failed(self, error_message: str) -> None:
        self._patch_btn.setEnabled(True)
        self._verify_btn.setEnabled(True)
        self._err_banner.set_content("danger", self.i18n.t("common.error"), error_message)
        self._err_banner.setVisible(True)

    def _start_verify(self) -> None:
        if self.is_busy() or not self._current_image:
            return
        self._patch_btn.setEnabled(False)
        self._verify_btn.setEnabled(False)
        worker = VendorBootVerifyWorker(self._current_image, self)
        worker.log_message.connect(self._log_console.append_log)
        worker.finished_ok.connect(self._on_verify_ok)
        worker.failed.connect(self._on_verify_failed)
        self._verify_worker = worker
        worker.start()

    def _on_verify_ok(self, result: VendorBootVerifyResult) -> None:
        self._patch_btn.setEnabled(True)
        self._verify_btn.setEnabled(True)
        self._verify_result = result
        self._render_verify_result(result)

    def _on_verify_failed(self, error_message: str) -> None:
        self._patch_btn.setEnabled(True)
        self._verify_btn.setEnabled(True)
        self._verify_banner.set_content("danger", self.i18n.t("common.error"), error_message)
        self._verify_banner.setVisible(True)

    def _render_verify_result(self, result: VendorBootVerifyResult) -> None:
        translate = self.i18n.t
        if result.ok:
            body = translate("vendor_boot.verify_pass", fstabs=result.fstab_count)
            self._verify_banner.set_content("success", translate("common.success"), body)
        else:
            body = translate(
                "vendor_boot.verify_fail",
                count=len(result.errors),
                detail="; ".join(result.errors),
            )
            self._verify_banner.set_content("danger", translate("common.error"), body)
        self._verify_banner.setVisible(True)

    # ================= SO SÁNH / DIFF 2 ẢNH =================
    def _browse_diff_img(self, slot_key: str) -> None:
        target_input = self._diff_a_input if slot_key == "a" else self._diff_b_input
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.i18n.t("vendor_boot.pick_btn"),
            target_input.text().strip(),
            IMAGE_FILE_FILTER,
        )
        if file_path:
            target_input.setText(file_path)

    def _start_diff(self) -> None:
        if self.is_busy():
            return
        path_a = self._diff_a_input.text().strip()
        path_b = self._diff_b_input.text().strip()
        if not path_a or not path_b:
            QMessageBox.warning(
                self, self.i18n.t("common.warning"), self.i18n.t("vendor_boot.err_pick_both")
            )
            return

        self._diff_run_btn.setEnabled(False)
        worker = VendorBootDiffWorker(Path(path_a), Path(path_b), self)
        worker.log_message.connect(self._log_console.append_log)
        worker.finished_ok.connect(self._on_diff_ok)
        worker.failed.connect(self._on_diff_failed)
        self._diff_worker = worker
        worker.start()

    def _on_diff_ok(self, result: VendorBootDiffResult) -> None:
        self._diff_run_btn.setEnabled(True)
        self._diff_result = result
        self._render_diff_result(result)

    def _on_diff_failed(self, error_message: str) -> None:
        self._diff_run_btn.setEnabled(True)
        self._diff_vermagic_banner.set_content(
            "danger", self.i18n.t("common.error"), error_message
        )
        self._diff_vermagic_banner.setVisible(True)

    def _render_diff_result(self, result: VendorBootDiffResult) -> None:
        translate = self.i18n.t
        if result.vermagic_match:
            self._diff_vermagic_banner.set_content(
                "success",
                translate("vendor_boot.diff_vermagic_ok"),
                f"vermagic: {result.vermagic_a}",
            )
        else:
            self._diff_vermagic_banner.set_content(
                "danger",
                translate("vendor_boot.diff_vermagic_mismatch"),
                f"A: {result.vermagic_a}\nB: {result.vermagic_b}",
            )
        self._diff_vermagic_banner.setVisible(True)

        dtb_state = (
            translate("vendor_boot.diff_match")
            if result.dtb_match
            else translate("vendor_boot.diff_changed")
        )
        bootconfig_state = (
            translate("vendor_boot.diff_match")
            if result.bootconfig_match
            else translate("vendor_boot.diff_changed")
        )
        self._diff_dtb_pill.set_state(
            f"{translate('vendor_boot.diff_dtb')}: {dtb_state}",
            "success" if result.dtb_match else "warning",
            "check_circle" if result.dtb_match else "alert_triangle",
        )
        self._diff_bc_pill.set_state(
            f"{translate('vendor_boot.diff_bootconfig')}: {bootconfig_state}",
            "success" if result.bootconfig_match else "warning",
            "check_circle" if result.bootconfig_match else "alert_triangle",
        )
        ko_summary = translate(
            "vendor_boot.diff_ko_summary",
            changed=result.ko_changed_count,
            same=result.ko_identical_count,
        )
        self._diff_ko_pill.set_state(
            f"{translate('vendor_boot.diff_ko')}: {ko_summary}",
            "success" if result.ko_changed_count == 0 else "warning",
            "layers",
        )

        non_ko_text = ", ".join(result.non_ko_changed) if result.non_ko_changed else "—"
        self._diff_nonko_lbl.setText(f"{translate('vendor_boot.diff_non_ko')}: {non_ko_text}")

        # Hiển thị unified diff có tô màu cú pháp
        self._diff_viewer.clear()
        if not result.text_diffs:
            self._diff_viewer.setPlainText(translate("vendor_boot.diff_no_text_changes"))
        else:
            cursor = self._diff_viewer.textCursor()
            for filename, diff_text in result.text_diffs.items():
                header_format = QTextCharFormat()
                header_format.setForeground(QColor(T.accent_soft_fg))
                header_format.setFontWeight(700)
                cursor.insertText(f"=== {filename} ===\n", header_format)
                for diff_line in diff_text.splitlines():
                    line_format = QTextCharFormat()
                    if diff_line.startswith("+++") or diff_line.startswith("---"):
                        line_format.setForeground(QColor(T.text_secondary))
                    elif diff_line.startswith("@@"):
                        line_format.setForeground(QColor(T.info_fg))
                    elif diff_line.startswith("+"):
                        line_format.setForeground(QColor(T.success_fg))
                    elif diff_line.startswith("-"):
                        line_format.setForeground(QColor(T.danger_fg))
                    else:
                        line_format.setForeground(QColor(T.log_info))
                    cursor.insertText(diff_line + "\n", line_format)
                cursor.insertText("\n", QTextCharFormat())
            self._diff_viewer.moveCursor(QTextCursor.MoveOperation.Start)

        self._diff_res_panel.setVisible(True)
