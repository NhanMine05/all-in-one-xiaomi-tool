"""Trang ABL / SuperFastboot Patcher tích hợp vào All In One Xiaomi Tool.

Cung cấp giao diện Cobalt Bento (Sáng / Tối, song ngữ VI/EN) cho trọn bộ quy trình
vá ảnh `abl.img` / `LinuxLoader.efi` Qualcomm/Xiaomi (6 bước chuẩn, 4 công cụ chạy lẻ
và dọn tệp xuất an toàn).
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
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
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.abl_patcher import (
    STEP_IDS,
    AblCompareResult,
    AblInputDiagnostic,
    AblOutputArtifact,
    AblPatchLogSummary,
    AblPipelineConfig,
    AblPipelineResult,
    AblTaskWorker,
    check_abl_environment,
    clean_abl_outputs,
    compare_abl_files,
    format_abl_diff_report,
    get_abl_vendor_dir,
    get_default_abl_output_dir,
    inspect_abl_input,
    run_abl_pipeline,
    run_extractfv,
    run_hwc_global,
    run_patch_abl,
    run_superfastboot_inject,
    scan_abl_outputs,
)
from core.i18n import I18nManager
from core.models import IS_WINDOWS, format_bytes
from ui.widgets import (
    AlertBanner,
    LogConsole,
    PipelineStepper,
    StatusPill,
    WrappedCheckBox,
    escape_btn_text,
    set_dynamic_prop,
    set_themed_icon,
    set_themed_pixmap,
)

INPUT_FILE_FILTER = "ABL / UEFI Files (*.img *.efi *.bin *.elf *.mbn);;All Files (*.*)"
EFI_FILE_FILTER = "UEFI EFI (*.efi);;All Files (*.*)"
LOADER_FILE_FILTER = "ELF Loader (*.elf *.dll);;All Files (*.*)"
WORKER_WAIT_MS = 2000
LOG_CONSOLE_MIN_HEIGHT = 125
LOG_CONSOLE_MAX_HEIGHT = 190


class _AblDropZone(QFrame):
    """Vùng kéo-thả tệp `abl.img` hoặc `LinuxLoader.efi` theo phong cách DropZone chuẩn."""

    file_selected = Signal(str)
    inspect_requested = Signal()

    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self._loaded_path: Optional[Path] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(6)

        # Trạng thái chưa chọn tệp
        self._empty_box = QWidget()
        empty_row = QHBoxLayout(self._empty_box)
        empty_row.setContentsMargins(0, 2, 0, 2)
        empty_row.setSpacing(12)

        badge = QLabel()
        badge.setFixedSize(38, 38)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setProperty("iconBadge", "accent")
        set_themed_pixmap(badge, "cpu", "accent", size=20)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self._title_lbl = QLabel()
        self._title_lbl.setProperty("role", "sectionTitle")
        self._subtitle_lbl = QLabel()
        self._subtitle_lbl.setProperty("role", "secondary")
        self._subtitle_lbl.setWordWrap(True)
        text_col.addWidget(self._title_lbl)
        text_col.addWidget(self._subtitle_lbl)

        self._pick_btn = QPushButton()
        self._pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._pick_btn, "folder", "text_primary", size=14)
        self._pick_btn.clicked.connect(self._browse)

        empty_row.addWidget(badge)
        empty_row.addLayout(text_col, 1)
        empty_row.addWidget(self._pick_btn)

        # Trạng thái đã nạp tệp
        self._loaded_box = QWidget()
        self._loaded_box.setVisible(False)
        loaded_row = QHBoxLayout(self._loaded_box)
        loaded_row.setContentsMargins(0, 0, 0, 0)
        loaded_row.setSpacing(10)

        loaded_icon = QLabel()
        loaded_icon.setFixedSize(36, 36)
        loaded_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loaded_icon.setProperty("iconBadge", "success")
        set_themed_pixmap(loaded_icon, "file_check", "success_fg", size=18)

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        self._file_name_lbl = QLabel()
        self._file_name_lbl.setProperty("role", "mono")
        self._file_meta_lbl = QLabel()
        self._file_meta_lbl.setProperty("role", "muted")
        self._file_meta_lbl.setWordWrap(True)
        info_col.addWidget(self._file_name_lbl)
        info_col.addWidget(self._file_meta_lbl)

        self._inspect_btn = QPushButton()
        self._inspect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._inspect_btn, "search", "text_primary", size=14)
        self._inspect_btn.clicked.connect(self.inspect_requested.emit)

        self._change_btn = QPushButton()
        self._change_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._change_btn, "folder", "text_primary", size=14)
        self._change_btn.clicked.connect(self._browse)

        loaded_row.addWidget(loaded_icon)
        loaded_row.addLayout(info_col, 1)
        loaded_row.addWidget(self._inspect_btn)
        loaded_row.addWidget(self._change_btn)

        root.addWidget(self._empty_box)
        root.addWidget(self._loaded_box)

    @property
    def loaded_path(self) -> Optional[Path]:
        return self._loaded_path

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._title_lbl.setText(translate("abl_patcher.drop_title"))
        self._subtitle_lbl.setText(translate("abl_patcher.drop_subtitle"))
        self._pick_btn.setText(escape_btn_text(translate("abl_patcher.pick_btn")))
        self._change_btn.setText(escape_btn_text(translate("abl_patcher.change_btn")))
        self._inspect_btn.setText(escape_btn_text(translate("abl_patcher.inspect_btn")))

    def set_loaded_file(self, path: Optional[Path], meta_text: str = "") -> None:
        self._loaded_path = path
        if path is None:
            self._empty_box.setVisible(True)
            self._loaded_box.setVisible(False)
            set_dynamic_prop(self, "loaded", False)
        else:
            self._empty_box.setVisible(False)
            self._loaded_box.setVisible(True)
            self._file_name_lbl.setText(path.name)
            self._file_meta_lbl.setText(meta_text or str(path.parent))
            set_dynamic_prop(self, "loaded", True)

    def _browse(self) -> None:
        start_dir = str(self._loaded_path.parent) if self._loaded_path else ""
        file_path, _ = QFileDialog.getOpenFileName(
            self, self.i18n.t("abl_patcher.pick_btn"), start_dir, INPUT_FILE_FILTER
        )
        if file_path:
            self.file_selected.emit(file_path)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).is_file():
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
            if url.isLocalFile():
                fpath = Path(url.toLocalFile())
                if fpath.is_file():
                    self.file_selected.emit(str(fpath))
                    event.acceptProposedAction()
                    return
        event.ignore()


class AblPatcherPage(QWidget):
    """Trang vá ABL Qualcomm/Xiaomi tích hợp 6 bước Auto, 4 công cụ lẻ và dọn tệp xuất."""

    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self._worker: Optional[AblTaskWorker] = None
        self._last_diag: Optional[AblInputDiagnostic] = None
        self._last_patch_summary: Optional[AblPatchLogSummary] = None
        self._last_elapsed_ms: int = 0
        self._last_patch_log_path: Optional[Path] = None
        self._last_outputs: List[AblOutputArtifact] = []
        self._last_compare_result: Optional[AblCompareResult] = None
        self._cleanup_artifacts: List[AblOutputArtifact] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 12)
        root.setSpacing(10)

        # Cảnh báo nền tảng nếu chạy trên Linux (các .exe gốc yêu cầu Windows)
        self._platform_banner = AlertBanner("warning", "", "")
        self._platform_banner.setVisible(not IS_WINDOWS)
        root.addWidget(self._platform_banner)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_pipeline_tab(), "")
        self._tabs.addTab(self._build_individual_tools_tab(), "")
        self._tabs.addTab(self._build_compare_tab(), "")
        self._tabs.addTab(self._build_cleanup_tab(), "")
        self._tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self._tabs, 1)

        self._log_console = LogConsole(self.i18n, "abl_patcher.log_section")
        self._log_console.setMinimumHeight(LOG_CONSOLE_MIN_HEIGHT)
        self._log_console.setMaximumHeight(LOG_CONSOLE_MAX_HEIGHT)
        root.addWidget(self._log_console)

        self.retranslate()
        self._refresh_env_status()
        self._refresh_cleanup_table()

    # ------------------------------------------------------------------
    # Dựng 3 tab chức năng gọn gàng
    # ------------------------------------------------------------------

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(inner)
        return scroll

    def _build_pipeline_tab(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        self._dropzone = _AblDropZone(self.i18n)
        self._dropzone.file_selected.connect(self.load_image)
        self._dropzone.inspect_requested.connect(self._run_quick_inspect)
        layout.addWidget(self._dropzone)

        # Thẻ cấu hình đầu ra & hành động chính
        options_panel = QFrame()
        options_panel.setProperty("panel", True)
        opt_lay = QVBoxLayout(options_panel)
        opt_lay.setContentsMargins(14, 12, 14, 12)
        opt_lay.setSpacing(8)

        hdr_row = QHBoxLayout()
        self._opt_title_lbl = QLabel()
        self._opt_title_lbl.setProperty("role", "sectionTitle")
        self._env_pill = StatusPill()
        hdr_row.addWidget(self._opt_title_lbl)
        hdr_row.addStretch(1)
        hdr_row.addWidget(self._env_pill)
        opt_lay.addLayout(hdr_row)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(8)
        self._out_dir_lbl = QLabel()
        self._out_dir_lbl.setProperty("role", "secondary")
        self._out_dir_edit = QLineEdit(str(get_default_abl_output_dir()))
        self._browse_out_btn = QPushButton()
        self._browse_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._browse_out_btn, "folder", "text_primary", size=14)
        self._browse_out_btn.clicked.connect(self._pick_output_dir)

        self._open_out_btn = QPushButton()
        self._open_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._open_out_btn, "external_link", "text_primary", size=14)
        self._open_out_btn.clicked.connect(self._open_output_dir)

        dir_row.addWidget(self._out_dir_lbl)
        dir_row.addWidget(self._out_dir_edit, 1)
        dir_row.addWidget(self._browse_out_btn)
        dir_row.addWidget(self._open_out_btn)
        opt_lay.addLayout(dir_row)

        chk_grid = QGridLayout()
        chk_grid.setHorizontalSpacing(16)
        chk_grid.setVerticalSpacing(4)
        self._chk_superfastboot = WrappedCheckBox()
        self._chk_superfastboot.setChecked(True)
        self._chk_hwc_global = WrappedCheckBox()
        self._chk_hwc_global.setChecked(True)
        self._chk_bmp = WrappedCheckBox()
        self._chk_keep_dll = WrappedCheckBox()
        chk_grid.addWidget(self._chk_superfastboot, 0, 0)
        chk_grid.addWidget(self._chk_hwc_global, 0, 1)
        chk_grid.addWidget(self._chk_bmp, 1, 0)
        chk_grid.addWidget(self._chk_keep_dll, 1, 1)
        opt_lay.addLayout(chk_grid)

        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self._run_btn = QPushButton()
        self._run_btn.setProperty("variant", "primary")
        self._run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._run_btn, "play", "accent_on", size=14)
        self._run_btn.clicked.connect(self.start_pipeline)

        self._stop_btn = QPushButton()
        self._stop_btn.setProperty("variant", "danger")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._stop_btn, "square", "danger_btn_on", size=13)
        self._stop_btn.setVisible(False)
        self._stop_btn.clicked.connect(self.cancel_active_jobs)

        self._view_log_btn = QPushButton()
        self._view_log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._view_log_btn, "file_check", "text_primary", size=14)
        self._view_log_btn.setVisible(False)
        self._view_log_btn.clicked.connect(self._open_patch_log_dialog)

        self._status_lbl = QLabel()
        self._status_lbl.setProperty("role", "secondary")

        act_row.addWidget(self._run_btn)
        act_row.addWidget(self._stop_btn)
        act_row.addWidget(self._view_log_btn)
        act_row.addWidget(self._status_lbl, 1)
        opt_lay.addLayout(act_row)
        layout.addWidget(options_panel)

        # Thanh tiến trình 6 bước dùng chung widget PipelineStepper của ứng dụng
        self._stepper = PipelineStepper([""] * len(STEP_IDS))
        layout.addWidget(self._stepper)

        # Thẻ tóm tắt kết quả vá & tệp UEFI đầu ra
        summary_panel = QFrame()
        summary_panel.setProperty("panel", True)
        sum_lay = QVBoxLayout(summary_panel)
        sum_lay.setContentsMargins(14, 12, 14, 12)
        sum_lay.setSpacing(8)

        self._summary_title_lbl = QLabel()
        self._summary_title_lbl.setProperty("role", "sectionTitle")
        sum_lay.addWidget(self._summary_title_lbl)

        metric_row = QHBoxLayout()
        metric_row.setSpacing(10)
        self._metric_lbls: List[Tuple[QLabel, QLabel]] = []
        for _ in range(4):
            box = QFrame()
            box.setProperty("recessed", True)
            box_lay = QVBoxLayout(box)
            box_lay.setContentsMargins(10, 8, 10, 8)
            box_lay.setSpacing(2)
            key_lbl = QLabel()
            key_lbl.setProperty("role", "muted")
            val_lbl = QLabel("—")
            val_lbl.setProperty("role", "mono")
            box_lay.addWidget(key_lbl)
            box_lay.addWidget(val_lbl)
            metric_row.addWidget(box, 1)
            self._metric_lbls.append((key_lbl, val_lbl))
        sum_lay.addLayout(metric_row)

        self._outputs_lbl = QLabel()
        self._outputs_lbl.setProperty("role", "mono")
        self._outputs_lbl.setWordWrap(True)
        sum_lay.addWidget(self._outputs_lbl)
        layout.addWidget(summary_panel)

        layout.addStretch(1)
        return self._wrap_scroll(inner)

    def _make_picker_row(
        self,
        default_val: str,
        save_mode: bool = False,
        dir_mode: bool = False,
        file_filter: str = INPUT_FILE_FILTER,
    ) -> Tuple[QHBoxLayout, QLabel, QLineEdit, QPushButton]:
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel()
        lbl.setFixedWidth(145)
        lbl.setProperty("role", "secondary")
        edit = QLineEdit(default_val)
        btn = QPushButton()
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(btn, "folder", "text_primary", size=14)

        def _pick() -> None:
            start = edit.text().strip() or str(get_default_abl_output_dir())
            if dir_mode:
                chosen = QFileDialog.getExistingDirectory(self, lbl.text(), start)
            elif save_mode:
                chosen, _ = QFileDialog.getSaveFileName(self, lbl.text(), start, file_filter)
            else:
                chosen, _ = QFileDialog.getOpenFileName(self, lbl.text(), start, file_filter)
            if chosen:
                edit.setText(chosen)

        btn.clicked.connect(_pick)
        row.addWidget(lbl)
        row.addWidget(edit, 1)
        row.addWidget(btn)
        return row, lbl, edit, btn

    def _make_tool_panel(self, parent_layout: QVBoxLayout) -> Tuple[QVBoxLayout, QLabel]:
        panel = QFrame()
        panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(8)
        title_lbl = QLabel()
        title_lbl.setProperty("role", "sectionTitle")
        panel_layout.addWidget(title_lbl)
        parent_layout.addWidget(panel)
        return panel_layout, title_lbl

    def _make_primary_btn(self, slot) -> QPushButton:
        btn = QPushButton()
        btn.setProperty("variant", "primary")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(slot)
        return btn

    def _build_individual_tools_tab(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        out_base = get_default_abl_output_dir()
        vendor_loader = get_abl_vendor_dir() / "loader.elf"
        self._tool_browse_btns: List[QPushButton] = []

        # 1. extractfv.exe
        l1, self._t1_title = self._make_tool_panel(layout)
        r1a, self._t1_in_lbl, self._t1_in, b1a = self._make_picker_row("", file_filter=INPUT_FILE_FILTER)
        r1b, self._t1_out_lbl, self._t1_out, b1b = self._make_picker_row(str(out_base / "extracted"), dir_mode=True)
        self._tool_browse_btns.extend((b1a, b1b))
        l1.addLayout(r1a)
        l1.addLayout(r1b)
        r1c = QHBoxLayout()
        self._t1_mode_lbl = QLabel()
        self._t1_mode_lbl.setProperty("role", "secondary")
        self._t1_mode = QComboBox()
        self._t1_mode.addItems(["", "", "", ""])
        self._t1_info = QCheckBox()
        self._t1_verbose = QCheckBox()
        self._t1_verbose.setChecked(True)
        self._t1_run_btn = self._make_primary_btn(self._run_tool_extract)
        r1c.addWidget(self._t1_mode_lbl)
        r1c.addWidget(self._t1_mode)
        r1c.addWidget(self._t1_info)
        r1c.addWidget(self._t1_verbose)
        r1c.addStretch(1)
        r1c.addWidget(self._t1_run_btn)
        l1.addLayout(r1c)

        # 2. patch_abl.exe
        l2, self._t2_title = self._make_tool_panel(layout)
        r2a, self._t2_in_lbl, self._t2_in, b2a = self._make_picker_row(
            str(out_base / "ABL_original.efi"), file_filter=EFI_FILE_FILTER
        )
        r2b, self._t2_out_lbl, self._t2_out, b2b = self._make_picker_row(
            str(out_base / "ABL.efi"), save_mode=True, file_filter=EFI_FILE_FILTER
        )
        self._tool_browse_btns.extend((b2a, b2b))
        l2.addLayout(r2a)
        l2.addLayout(r2b)
        self._t2_run_btn = self._make_primary_btn(self._run_tool_patch_abl)
        l2.addWidget(self._t2_run_btn, 0, Qt.AlignmentFlag.AlignRight)

        # 3. elf_inject.exe + GenFw.exe
        l3, self._t3_title = self._make_tool_panel(layout)
        r3a, self._t3_ld_lbl, self._t3_loader, b3a = self._make_picker_row(
            str(vendor_loader), file_filter=LOADER_FILE_FILTER
        )
        r3b, self._t3_abl_lbl, self._t3_abl, b3b = self._make_picker_row(
            str(out_base / "ABL.efi"), file_filter=EFI_FILE_FILTER
        )
        r3c, self._t3_out_lbl, self._t3_out, b3c = self._make_picker_row(
            str(out_base / "ABL_with_superfastboot.efi"), save_mode=True, file_filter=EFI_FILE_FILTER
        )
        self._tool_browse_btns.extend((b3a, b3b, b3c))
        l3.addLayout(r3a)
        l3.addLayout(r3b)
        l3.addLayout(r3c)
        r3d = QHBoxLayout()
        self._t3_keep_dll = QCheckBox()
        self._t3_run_btn = self._make_primary_btn(self._run_tool_inject)
        r3d.addWidget(self._t3_keep_dll)
        r3d.addStretch(1)
        r3d.addWidget(self._t3_run_btn)
        l3.addLayout(r3d)

        # 4. Vá HWC Global (pure Python ARM64)
        l4, self._t4_title = self._make_tool_panel(layout)
        r4a, self._t4_in_lbl, self._t4_in, b4a = self._make_picker_row(
            str(out_base / "ABL.efi"), file_filter=EFI_FILE_FILTER
        )
        r4b, self._t4_out_lbl, self._t4_out, b4b = self._make_picker_row(
            str(out_base / "efisp_fakelock_global.efi"), save_mode=True, file_filter=EFI_FILE_FILTER
        )
        self._tool_browse_btns.extend((b4a, b4b))
        l4.addLayout(r4a)
        l4.addLayout(r4b)
        self._t4_run_btn = self._make_primary_btn(self._run_tool_hwc)
        l4.addWidget(self._t4_run_btn, 0, Qt.AlignmentFlag.AlignRight)

        layout.addStretch(1)
        return self._wrap_scroll(inner)

    def _build_compare_tab(self) -> QWidget:
        """Tab 3: So sánh đối chiếu 2 tệp ABL / EFISP (SHA-256, PE32+/FAT, cờ patch và offset byte)."""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        out_base = get_default_abl_output_dir()
        picker_panel = QFrame()
        picker_panel.setProperty("panel", True)
        p_lay = QVBoxLayout(picker_panel)
        p_lay.setContentsMargins(14, 10, 14, 10)
        p_lay.setSpacing(8)

        row_a, self._cmp_a_lbl, self._cmp_a_edit, btn_a = self._make_picker_row(
            str(out_base / "ABL_original.efi"), file_filter=INPUT_FILE_FILTER
        )
        row_b, self._cmp_b_lbl, self._cmp_b_edit, btn_b = self._make_picker_row(
            str(out_base / "efisp_fakelock_global.efi"), file_filter=INPUT_FILE_FILTER
        )
        self._tool_browse_btns.extend((btn_a, btn_b))
        p_lay.addLayout(row_a)
        p_lay.addLayout(row_b)

        # Hàng chọn nhanh các cặp tệp ABL / EFISP thường đối chiếu trong thư mục xuất
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        self._cmp_preset_lbl = QLabel()
        self._cmp_preset_lbl.setProperty("role", "muted")
        preset_row.addWidget(self._cmp_preset_lbl)
        self._cmp_preset_orig_abl = QPushButton("ABL_original ↔ ABL")
        self._cmp_preset_abl_efisp = QPushButton("ABL ↔ efisp_fakelock_global")
        self._cmp_preset_abl_sfb = QPushButton("ABL ↔ SuperFastboot")
        for btn, pair in (
            (self._cmp_preset_orig_abl, ("ABL_original.efi", "ABL.efi")),
            (self._cmp_preset_abl_efisp, ("ABL.efi", "efisp_fakelock_global.efi")),
            (self._cmp_preset_abl_sfb, ("ABL.efi", "ABL_with_superfastboot.efi")),
        ):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, p=pair: self._apply_compare_preset(p[0], p[1]))
            preset_row.addWidget(btn)
        preset_row.addStretch(1)
        p_lay.addLayout(preset_row)

        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self._cmp_run_btn = self._make_primary_btn(self.run_compare)
        set_themed_icon(self._cmp_run_btn, "git_compare", "accent_on", size=14)
        self._cmp_swap_btn = QPushButton()
        self._cmp_swap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._cmp_swap_btn, "refresh", "text_primary", size=14)
        self._cmp_swap_btn.clicked.connect(self._swap_compare_inputs)
        self._cmp_status_pill = StatusPill()
        act_row.addWidget(self._cmp_run_btn)
        act_row.addWidget(self._cmp_swap_btn)
        act_row.addStretch(1)
        act_row.addWidget(self._cmp_status_pill)
        p_lay.addLayout(act_row)
        layout.addWidget(picker_panel)

        self._cmp_table = QTableWidget(0, 3)
        self._cmp_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._cmp_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._cmp_table.verticalHeader().setVisible(False)
        self._cmp_table.setMinimumHeight(140)
        self._cmp_table.setMaximumHeight(210)
        cmp_hdr = self._cmp_table.horizontalHeader()
        cmp_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        cmp_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        cmp_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self._cmp_table)

        self._cmp_diff_view = QPlainTextEdit()
        self._cmp_diff_view.setReadOnly(True)
        self._cmp_diff_view.setProperty("role", "mono")
        layout.addWidget(self._cmp_diff_view, 1)
        return tab

    def _build_cleanup_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        self._cleanup_desc_lbl = QLabel()
        self._cleanup_desc_lbl.setProperty("role", "secondary")
        self._cleanup_desc_lbl.setWordWrap(True)
        layout.addWidget(self._cleanup_desc_lbl)

        self._cleanup_table = QTableWidget(0, 4)
        self._cleanup_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._cleanup_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._cleanup_table.verticalHeader().setVisible(False)
        hdr = self._cleanup_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._cleanup_table, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._cleanup_refresh_btn = QPushButton()
        self._cleanup_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._cleanup_refresh_btn, "refresh", "text_primary", size=14)
        self._cleanup_refresh_btn.clicked.connect(self._refresh_cleanup_table)

        self._cleanup_del_sel_btn = QPushButton()
        self._cleanup_del_sel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._cleanup_del_sel_btn, "trash", "text_primary", size=14)
        self._cleanup_del_sel_btn.clicked.connect(lambda: self._run_cleanup(all_items=False))

        self._cleanup_del_all_btn = QPushButton()
        self._cleanup_del_all_btn.setProperty("variant", "danger")
        self._cleanup_del_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._cleanup_del_all_btn, "trash", "danger_btn_on", size=14)
        self._cleanup_del_all_btn.clicked.connect(lambda: self._run_cleanup(all_items=True))

        btn_row.addWidget(self._cleanup_refresh_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._cleanup_del_sel_btn)
        btn_row.addWidget(self._cleanup_del_all_btn)
        layout.addLayout(btn_row)
        return tab

    # ------------------------------------------------------------------
    # API công khai tương thích MainWindow & CloudExtractPage
    # ------------------------------------------------------------------

    def load_image(self, path_str: str) -> None:
        """Nạp tệp `abl.img` / `.efi` (dùng khi kéo-thả hoặc chuyển tiếp từ Cloud Extractor)."""
        path = Path(path_str)
        if not path.is_file():
            return
        self._tabs.setCurrentIndex(0)
        # Chẩn đoán nhẹ ngay trên luồng UI (không chạy subprocess) để phản hồi tức thì
        diag = inspect_abl_input(path, run_extractfv_probe=False)
        self._last_diag = diag
        self._t1_in.setText(str(path))
        self._update_dropzone_meta(diag)

    def is_busy(self) -> bool:
        return bool(self._worker and self._worker.isRunning())

    def cancel_active_jobs(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(WORKER_WAIT_MS)

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._platform_banner.set_content(
            "warning", translate("abl_patcher.page_title"), translate("abl_patcher.linux_notice")
        )
        self._tabs.setTabText(0, translate("abl_patcher.tab_pipeline"))
        self._tabs.setTabText(1, translate("abl_patcher.tab_tools"))
        self._tabs.setTabText(2, translate("abl_patcher.tab_compare"))
        self._tabs.setTabText(3, translate("abl_patcher.tab_cleanup"))

        self._dropzone.retranslate()
        if self._last_diag is not None:
            self._update_dropzone_meta(self._last_diag)

        self._opt_title_lbl.setText(translate("abl_patcher.options_title"))
        self._out_dir_lbl.setText(translate("abl_patcher.out_dir_label"))
        self._browse_out_btn.setText(escape_btn_text(translate("common.browse")))
        self._open_out_btn.setText(escape_btn_text(translate("common.open_folder")))
        self._chk_superfastboot.setText(translate("abl_patcher.chk_superfastboot"))
        self._chk_hwc_global.setText(translate("abl_patcher.chk_hwc_global"))
        self._chk_bmp.setText(translate("abl_patcher.chk_bmp"))
        self._chk_keep_dll.setText(translate("abl_patcher.chk_keep_dll"))

        self._run_btn.setText(escape_btn_text(translate("abl_patcher.run_btn")))
        self._stop_btn.setText(escape_btn_text(translate("abl_patcher.stop_btn")))
        self._view_log_btn.setText(escape_btn_text(translate("abl_patcher.view_log_btn")))

        self._stepper.set_labels(
            [
                translate("abl_patcher.step_extract"),
                translate("abl_patcher.step_stage"),
                translate("abl_patcher.step_patch"),
                translate("abl_patcher.step_inject"),
                translate("abl_patcher.step_genfw"),
                translate("abl_patcher.step_hwc"),
            ]
        )

        self._summary_title_lbl.setText(translate("abl_patcher.summary_title"))
        metric_keys = (
            "abl_patcher.metric_boot",
            "abl_patcher.metric_adrl",
            "abl_patcher.metric_orange",
            "abl_patcher.metric_time",
        )
        for (key_lbl, _), key in zip(self._metric_lbls, metric_keys):
            key_lbl.setText(translate(key))
        self._refresh_summary_display()

        # Tab 2: Công cụ lẻ
        self._t1_title.setText(translate("abl_patcher.tool_extract_title"))
        self._t1_in_lbl.setText(translate("abl_patcher.tool_extract_in"))
        self._t1_out_lbl.setText(translate("abl_patcher.tool_extract_out"))
        self._t1_mode_lbl.setText(translate("abl_patcher.tool_extract_mode"))
        for idx, key in enumerate(("mode_default", "mode_pe32", "mode_bmp", "mode_all")):
            self._t1_mode.setItemText(idx, translate(f"abl_patcher.{key}"))
        self._t1_info.setText(translate("abl_patcher.tool_extract_info"))
        self._t1_verbose.setText(translate("abl_patcher.tool_extract_verbose"))
        self._t1_run_btn.setText(escape_btn_text(translate("abl_patcher.tool_extract_btn")))

        self._t2_title.setText(translate("abl_patcher.tool_patch_title"))
        self._t2_in_lbl.setText(translate("abl_patcher.tool_patch_in"))
        self._t2_out_lbl.setText(translate("abl_patcher.tool_patch_out"))
        self._t2_run_btn.setText(escape_btn_text(translate("abl_patcher.tool_patch_btn")))

        self._t3_title.setText(translate("abl_patcher.tool_inject_title"))
        self._t3_ld_lbl.setText(translate("abl_patcher.tool_inject_loader"))
        self._t3_abl_lbl.setText(translate("abl_patcher.tool_inject_abl"))
        self._t3_out_lbl.setText(translate("abl_patcher.tool_inject_out"))
        self._t3_keep_dll.setText(translate("abl_patcher.chk_keep_dll"))
        self._t3_run_btn.setText(escape_btn_text(translate("abl_patcher.tool_inject_btn")))

        self._t4_title.setText(translate("abl_patcher.tool_hwc_title"))
        self._t4_in_lbl.setText(translate("abl_patcher.tool_hwc_in"))
        self._t4_out_lbl.setText(translate("abl_patcher.tool_hwc_out"))
        self._t4_run_btn.setText(escape_btn_text(translate("abl_patcher.tool_hwc_btn")))

        browse_text = escape_btn_text(translate("common.browse"))
        for btn in self._tool_browse_btns:
            btn.setText(browse_text)

        # Tab 3: So sánh ABL / EFISP
        self._cmp_a_lbl.setText(translate("abl_patcher.cmp_file_a"))
        self._cmp_b_lbl.setText(translate("abl_patcher.cmp_file_b"))
        self._cmp_preset_lbl.setText(translate("abl_patcher.cmp_presets"))
        self._cmp_run_btn.setText(escape_btn_text(translate("abl_patcher.cmp_run_btn")))
        self._cmp_swap_btn.setText(escape_btn_text(translate("abl_patcher.cmp_swap_btn")))
        self._cmp_table.setHorizontalHeaderLabels(
            [
                translate("abl_patcher.cmp_col_field"),
                translate("abl_patcher.cmp_col_a"),
                translate("abl_patcher.cmp_col_b"),
            ]
        )
        self._cmp_diff_view.setPlaceholderText(translate("abl_patcher.cmp_placeholder"))
        self._render_compare_result()

        # Tab 4: Dọn tệp xuất
        self._cleanup_desc_lbl.setText(translate("abl_patcher.cleanup_desc"))
        self._cleanup_table.setHorizontalHeaderLabels(
            [
                translate("abl_patcher.cleanup_col_name"),
                translate("abl_patcher.cleanup_col_status"),
                translate("abl_patcher.cleanup_col_size"),
                translate("abl_patcher.cleanup_col_sha"),
            ]
        )
        self._cleanup_refresh_btn.setText(escape_btn_text(translate("abl_patcher.cleanup_refresh")))
        self._cleanup_del_sel_btn.setText(escape_btn_text(translate("abl_patcher.cleanup_delete_selected")))
        self._cleanup_del_all_btn.setText(escape_btn_text(translate("abl_patcher.cleanup_delete_all")))

        self._log_console.retranslate()
        self._refresh_env_status()
        self._refresh_cleanup_table()

    # ------------------------------------------------------------------
    # Trợ lý cập nhật trạng thái UI
    # ------------------------------------------------------------------

    def _current_output_dir(self) -> Path:
        raw = self._out_dir_edit.text().strip()
        return Path(raw) if raw else get_default_abl_output_dir()

    def _refresh_env_status(self) -> None:
        statuses = check_abl_environment()
        ready = sum(1 for item in statuses if item.exists)
        total = len(statuses)
        if ready == total:
            self._env_pill.set_state(
                self.i18n.t("abl_patcher.env_ready", ready=ready, total=total),
                "success",
                "check_circle",
            )
        else:
            self._env_pill.set_state(
                self.i18n.t("abl_patcher.env_missing", ready=ready, total=total),
                "danger",
                "alert_triangle",
            )

    def _update_dropzone_meta(self, diag: AblInputDiagnostic) -> None:
        translate = self.i18n.t
        kind_key = {
            "pe_efi": "abl_patcher.kind_pe",
            "abl_fv_img": "abl_patcher.kind_fv",
        }.get(diag.detected_kind, "abl_patcher.kind_unknown")
        parts = [
            f"{translate(kind_key)} · {format_bytes(diag.size_bytes)} · SHA-256: {diag.sha256_short}",
        ]
        if diag.pe_count or diag.bmp_count:
            parts.append(translate("abl_patcher.diag_probe_counts", pe=diag.pe_count, bmp=diag.bmp_count))
        if diag.markers:
            parts.append(translate("abl_patcher.diag_markers", markers=", ".join(diag.markers)))
        self._dropzone.set_loaded_file(diag.path, "  |  ".join(parts))

    def _refresh_summary_display(self) -> None:
        translate = self.i18n.t
        summary = self._last_patch_summary
        if summary is None:
            for _, val_lbl in self._metric_lbls:
                val_lbl.setText("—")
        else:
            self._metric_lbls[0][1].setText(f"{summary.boot_patches} ({summary.lock_register})")
            self._metric_lbls[1][1].setText(str(summary.adrl_patches))
            self._metric_lbls[2][1].setText(
                translate("abl_patcher.orange_disabled")
                if summary.warning_disabled
                else translate("abl_patcher.orange_kept")
            )
            self._metric_lbls[3][1].setText(f"{self._last_elapsed_ms} ms")

        primary_files = [
            item
            for item in self._last_outputs
            if item.exists and item.name in ("ABL_with_superfastboot.efi", "efisp_fakelock_global.efi")
        ]
        if primary_files:
            lines = [
                f"{item.name}  ({format_bytes(item.size_bytes)} · SHA-256: {item.sha256_short})"
                for item in primary_files
            ]
            self._outputs_lbl.setText(f"{translate('abl_patcher.outputs_title')}\n" + "\n".join(lines))
        else:
            self._outputs_lbl.setText(translate("abl_patcher.no_outputs_yet"))

    def _set_busy(self, busy: bool) -> None:
        self._run_btn.setEnabled(not busy)
        self._stop_btn.setVisible(busy)
        for btn in (self._t1_run_btn, self._t2_run_btn, self._t3_run_btn, self._t4_run_btn, self._cmp_run_btn):
            btn.setEnabled(not busy)

    def _start_worker(self, task_fn, on_finished) -> None:
        if self.is_busy():
            QMessageBox.information(self, self.i18n.t("abl_patcher.page_title"), self.i18n.t("abl_patcher.err_busy"))
            return
        self._set_busy(True)
        worker = AblTaskWorker(task_fn, self)
        worker.log_message.connect(self._log_console.append_log)
        worker.step_changed.connect(self._on_step_changed)
        worker.finished_result.connect(on_finished)
        worker.failed.connect(self._on_worker_failed)
        self._worker = worker
        worker.start()

    def _on_worker_failed(self, err: str) -> None:
        self._set_busy(False)
        self._stepper.set_failed()
        self._log_console.append_log("ERROR", err)
        QMessageBox.critical(self, self.i18n.t("common.error"), err)

    def _on_step_changed(self, step_id: str, state: str, _detail: str, _elapsed_ms: int) -> None:
        if step_id not in STEP_IDS:
            return
        idx = STEP_IDS.index(step_id)
        if state == "running":
            self._stepper.set_stage(idx)
        elif state == "error":
            self._stepper.set_stage(idx)
            self._stepper.set_failed()

    # ------------------------------------------------------------------
    # Hành động Tab 1: Kiểm tra nhanh & Quy trình Auto 6 bước
    # ------------------------------------------------------------------

    def _pick_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, self.i18n.t("abl_patcher.out_dir_label"), str(self._current_output_dir())
        )
        if chosen:
            self._out_dir_edit.setText(chosen)
            self._refresh_cleanup_table()

    def _open_output_dir(self) -> None:
        out_dir = self._current_output_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_dir)))

    def _run_quick_inspect(self) -> None:
        target = self._dropzone.loaded_path
        if target is None or not target.is_file():
            QMessageBox.warning(self, self.i18n.t("common.warning"), self.i18n.t("abl_patcher.err_no_input"))
            return

        def _task(log_cb, _step_cb, _cancel_check) -> AblInputDiagnostic:
            diag = inspect_abl_input(target, run_extractfv_probe=True)
            if diag.extractfv_info:
                for line in diag.extractfv_info.splitlines():
                    if line.strip():
                        log_cb("INFO", line)
            return diag

        def _done(diag: AblInputDiagnostic) -> None:
            self._set_busy(False)
            self._last_diag = diag
            self._update_dropzone_meta(diag)

        self._start_worker(_task, _done)

    def start_pipeline(self) -> None:
        """Khởi chạy quy trình vá ABL 6 bước chuẩn giống `build.bat`."""
        target = self._dropzone.loaded_path
        if target is None or not target.is_file():
            QMessageBox.warning(self, self.i18n.t("common.warning"), self.i18n.t("abl_patcher.err_no_input"))
            return

        out_dir = self._current_output_dir()
        cfg = AblPipelineConfig(
            input_path=target,
            output_dir=out_dir,
            build_superfastboot=self._chk_superfastboot.isChecked(),
            build_hwc_global=self._chk_hwc_global.isChecked(),
            extract_bmp_assets=self._chk_bmp.isChecked(),
            keep_intermediate_dll=self._chk_keep_dll.isChecked(),
        )
        self._stepper.reset()
        self._status_lbl.setText("")

        def _task(log_cb, step_cb, cancel_check) -> AblPipelineResult:
            return run_abl_pipeline(cfg, step_cb=step_cb, log_cb=log_cb, cancel_check=cancel_check)

        def _done(result: AblPipelineResult) -> None:
            self._set_busy(False)
            self._last_patch_summary = result.patch_summary
            self._last_elapsed_ms = result.elapsed_ms
            self._last_patch_log_path = result.patch_log_path
            self._last_outputs = result.outputs
            self._view_log_btn.setVisible(bool(result.patch_log_path and result.patch_log_path.is_file()))
            self._refresh_summary_display()
            self._refresh_cleanup_table()

            if result.success:
                self._stepper.set_completed()
                self._status_lbl.setText(self.i18n.t("abl_patcher.status_done", ms=result.elapsed_ms))
            elif result.cancelled:
                self._status_lbl.setText(self.i18n.t("abl_patcher.status_cancelled"))
            else:
                self._stepper.set_failed()
                self._status_lbl.setText(self.i18n.t("abl_patcher.status_failed"))
                QMessageBox.critical(self, self.i18n.t("common.error"), result.error_message)

        self._start_worker(_task, _done)

    def _open_patch_log_dialog(self) -> None:
        if not self._last_patch_log_path or not self._last_patch_log_path.is_file():
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(self.i18n.t("abl_patcher.patch_log_dialog_title"))
        dlg.resize(740, 480)
        lay = QVBoxLayout(dlg)
        viewer = QPlainTextEdit()
        viewer.setReadOnly(True)
        viewer.setPlainText(self._last_patch_log_path.read_text(encoding="utf-8", errors="replace"))
        lay.addWidget(viewer, 1)
        close_btn = QPushButton(self.i18n.t("common.close"))
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    # ------------------------------------------------------------------
    # Hành động Tab 2: 4 công cụ chạy độc lập
    # ------------------------------------------------------------------

    def _run_tool_extract(self) -> None:
        mode_map = ("default", "pe32", "bmp", "all")
        in_path = Path(self._t1_in.text().strip())
        out_dir = Path(self._t1_out.text().strip())
        mode = mode_map[max(0, min(self._t1_mode.currentIndex(), 3))]
        info_only = self._t1_info.isChecked()
        verbose = self._t1_verbose.isChecked()

        def _task(log_cb, _step_cb, cancel_check):
            return run_extractfv(
                in_path, out_dir, mode=mode, info_only=info_only, verbose=verbose, log_cb=log_cb, cancel_check=cancel_check
            )

        def _done(res) -> None:
            ok, out = res
            self._set_busy(False)
            self._refresh_cleanup_table()
            if not ok:
                QMessageBox.warning(self, self.i18n.t("common.warning"), out or "extractfv failed")

        self._start_worker(_task, _done)

    def _run_tool_patch_abl(self) -> None:
        in_efi = Path(self._t2_in.text().strip())
        out_efi = Path(self._t2_out.text().strip())
        log_path = out_efi.parent / "patch_log.txt"

        def _task(log_cb, _step_cb, cancel_check):
            return run_patch_abl(in_efi, out_efi, patch_log_path=log_path, log_cb=log_cb, cancel_check=cancel_check)

        def _done(res) -> None:
            ok, summary = res
            self._set_busy(False)
            self._last_patch_summary = summary
            self._last_patch_log_path = log_path if log_path.is_file() else None
            self._view_log_btn.setVisible(bool(self._last_patch_log_path))
            self._refresh_summary_display()
            self._refresh_cleanup_table()
            if not ok:
                err = "; ".join(summary.errors) if summary.errors else "patch_abl failed"
                QMessageBox.warning(self, self.i18n.t("common.warning"), err)

        self._start_worker(_task, _done)

    def _run_tool_inject(self) -> None:
        loader = Path(self._t3_loader.text().strip())
        abl_efi = Path(self._t3_abl.text().strip())
        out_efi = Path(self._t3_out.text().strip())
        keep_dll = self._t3_keep_dll.isChecked()

        def _task(log_cb, _step_cb, cancel_check):
            return run_superfastboot_inject(
                loader, abl_efi, out_efi, keep_temp_dll=keep_dll, log_cb=log_cb, cancel_check=cancel_check
            )

        def _done(res) -> None:
            ok, out = res
            self._set_busy(False)
            self._refresh_cleanup_table()
            if not ok:
                QMessageBox.warning(self, self.i18n.t("common.warning"), out)

        self._start_worker(_task, _done)

    def _run_tool_hwc(self) -> None:
        in_efi = Path(self._t4_in.text().strip())
        out_efi = Path(self._t4_out.text().strip())

        def _task(log_cb, _step_cb, _cancel_check):
            return run_hwc_global(in_efi, out_efi, log_cb=log_cb)

        def _done(res) -> None:
            ok, out = res
            self._set_busy(False)
            self._refresh_cleanup_table()
            if not ok:
                QMessageBox.warning(self, self.i18n.t("common.warning"), out)

        self._start_worker(_task, _done)

    # ------------------------------------------------------------------
    # Hành động Tab 3: So sánh tệp ABL / EFISP
    # ------------------------------------------------------------------

    def _apply_compare_preset(self, name_a: str, name_b: str) -> None:
        base = self._current_output_dir()
        self._cmp_a_edit.setText(str(base / name_a))
        self._cmp_b_edit.setText(str(base / name_b))

    def _swap_compare_inputs(self) -> None:
        val_a, val_b = self._cmp_a_edit.text(), self._cmp_b_edit.text()
        self._cmp_a_edit.setText(val_b)
        self._cmp_b_edit.setText(val_a)

    def run_compare(self) -> None:
        """So sánh 2 tệp ABL / EFISP trên luồng nền để không làm đơ giao diện khi tệp lớn."""
        path_a = Path(self._cmp_a_edit.text().strip())
        path_b = Path(self._cmp_b_edit.text().strip())
        if not path_a.is_file() or not path_b.is_file():
            QMessageBox.warning(self, self.i18n.t("common.warning"), self.i18n.t("abl_patcher.cmp_err_missing"))
            return

        def _task(log_cb, _step_cb, _cancel_check) -> AblCompareResult:
            log_cb("INFO", f"Comparing {path_a.name} <-> {path_b.name}...")
            result = compare_abl_files(path_a, path_b)
            log_cb(
                "OK",
                "Files are 100% identical."
                if result.identical
                else f"Diff: {result.changed_bytes:,} byte(s) across {result.total_diff_regions} region(s).",
            )
            return result

        def _done(result: AblCompareResult) -> None:
            self._set_busy(False)
            self._last_compare_result = result
            self._render_compare_result()

        self._start_worker(_task, _done)

    def _render_compare_result(self) -> None:
        translate = self.i18n.t
        result = self._last_compare_result
        if result is None:
            self._cmp_status_pill.set_state(translate("abl_patcher.cmp_idle"), "neutral", "git_compare")
            return

        if result.identical:
            self._cmp_status_pill.set_state(translate("abl_patcher.cmp_identical"), "success", "check_circle")
        else:
            self._cmp_status_pill.set_state(
                translate(
                    "abl_patcher.cmp_different",
                    bytes=f"{result.changed_bytes:,}",
                    regions=result.total_diff_regions,
                ),
                "warning",
                "alert_triangle",
            )

        kind_keys = {
            "pe_efi": "abl_patcher.kind_pe",
            "abl_fv_img": "abl_patcher.kind_fv",
            "efisp_fat_img": "abl_patcher.kind_efisp",
            "elf_raw": "abl_patcher.kind_elf",
        }
        kind_a = translate(kind_keys.get(result.file_a.detected_kind, "abl_patcher.kind_unknown"))
        kind_b = translate(kind_keys.get(result.file_b.detected_kind, "abl_patcher.kind_unknown"))
        delta_txt = (
            ""
            if result.size_delta == 0
            else f" ({'+' if result.size_delta > 0 else ''}{result.size_delta:,} B)"
        )

        rows = [
            (translate("abl_patcher.cmp_row_name"), result.file_a.path.name, result.file_b.path.name),
            (translate("abl_patcher.cmp_row_kind"), kind_a, kind_b),
            (
                translate("abl_patcher.cmp_row_size"),
                f"{format_bytes(result.file_a.size_bytes)} ({result.file_a.size_bytes:,} B)",
                f"{format_bytes(result.file_b.size_bytes)} ({result.file_b.size_bytes:,} B){delta_txt}",
            ),
            ("SHA-256", result.file_a.sha256[:16], result.file_b.sha256[:16]),
            ("PE32+ Header", result.file_a.pe_info or "—", result.file_b.pe_info or "—"),
            (
                translate("abl_patcher.cmp_row_markers"),
                ", ".join(result.file_a.markers) or "—",
                ", ".join(result.file_b.markers) or "—",
            ),
            (
                translate("abl_patcher.cmp_row_efi"),
                ", ".join(result.file_a.efi_entries[:6]) or "—",
                ", ".join(result.file_b.efi_entries[:6]) or "—",
            ),
        ]
        self._cmp_table.setRowCount(len(rows))
        for r_idx, (field_name, val_a, val_b) in enumerate(rows):
            self._cmp_table.setItem(r_idx, 0, QTableWidgetItem(field_name))
            self._cmp_table.setItem(r_idx, 1, QTableWidgetItem(val_a))
            self._cmp_table.setItem(r_idx, 2, QTableWidgetItem(val_b))

        self._cmp_diff_view.setPlainText(format_abl_diff_report(result))

    # ------------------------------------------------------------------
    # Hành động Tab 4: Dọn tệp xuất an toàn
    # ------------------------------------------------------------------

    def _on_tab_changed(self, idx: int) -> None:
        if idx == 3:
            self._refresh_cleanup_table()

    def _refresh_cleanup_table(self) -> None:
        translate = self.i18n.t
        self._cleanup_artifacts = scan_abl_outputs(self._current_output_dir())
        self._cleanup_table.setRowCount(len(self._cleanup_artifacts))
        for row, item in enumerate(self._cleanup_artifacts):
            name_item = QTableWidgetItem(f"{item.name}/" if item.is_dir else item.name)
            name_item.setFlags(name_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            name_item.setCheckState(Qt.CheckState.Checked if item.exists else Qt.CheckState.Unchecked)
            status_item = QTableWidgetItem(
                translate("abl_patcher.cleanup_exists") if item.exists else translate("abl_patcher.cleanup_absent")
            )
            size_item = QTableWidgetItem(format_bytes(item.size_bytes) if item.exists else "—")
            sha_item = QTableWidgetItem(item.sha256_short or "—")
            self._cleanup_table.setItem(row, 0, name_item)
            self._cleanup_table.setItem(row, 1, status_item)
            self._cleanup_table.setItem(row, 2, size_item)
            self._cleanup_table.setItem(row, 3, sha_item)

    def _run_cleanup(self, all_items: bool) -> None:
        translate = self.i18n.t
        targets: List[Path] = []
        for row, item in enumerate(self._cleanup_artifacts):
            if not item.exists:
                continue
            if all_items:
                targets.append(item.path)
            else:
                cell = self._cleanup_table.item(row, 0)
                if cell and cell.checkState() == Qt.CheckState.Checked:
                    targets.append(item.path)

        if not targets:
            QMessageBox.information(self, translate("abl_patcher.page_title"), translate("abl_patcher.cleanup_nothing"))
            return

        answer = QMessageBox.question(
            self,
            translate("abl_patcher.cleanup_confirm_title"),
            translate("abl_patcher.cleanup_confirm_msg", count=len(targets)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        removed, _ = clean_abl_outputs(targets, self._current_output_dir(), log_cb=self._log_console.append_log)
        self._refresh_cleanup_table()
        self._status_lbl.setText(translate("abl_patcher.cleanup_done", count=removed))
