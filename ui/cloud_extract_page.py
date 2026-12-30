"""Trang Trích xuất từ Link (Cloud Extractor) qua HTTP Range (206 Partial Content) và chuyển tiếp nhanh sang tab Flash/No-AVB."""

from __future__ import annotations

from multiprocessing import cpu_count
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.cloud_extractor import (
    CloudExtractSummary,
    CloudExtractWorker,
    CloudInspectWorker,
    CloudSession,
    CloudSourceInfo,
)
from core.device_manager import DeviceStateStore
from core.i18n import I18nManager
from core.models import format_bytes, get_app_root
from ui.rom_lookup_dialog import RomLookupDialog, XiaomiRomLookupDialog
from ui.theme import TOKENS as T
from ui.widgets import (
    AlertBanner,
    CheckableHeaderView,
    LogConsole,
    StatusPill,
    escape_btn_text,
    set_dynamic_prop,
    set_themed_icon,
    set_themed_pixmap,
)

_SUPPORTED_LOCAL_SUFFIXES = (".zip", ".bin", ".img")
_PREFERRED_QUICK_FLASH_NAMES = ("boot.img", "init_boot.img", "vendor_boot.img")
_PROGRESS_BAR_SCALE = 1000


class CloudExtractPage(QWidget):
    """Trang kiểm tra mục lục và trích xuất phân vùng lẻ từ link ROM OTA / tệp ZIP cục bộ."""

    open_in_quick_flash_requested = Signal(str)
    open_in_vendor_boot_requested = Signal(str)
    open_in_abl_patcher_requested = Signal(str)

    def __init__(
        self,
        i18n: I18nManager,
        device_store: Optional[DeviceStateStore] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.device_store = device_store
        self.setAcceptDrops(True)

        self._session: Optional[CloudSession] = None
        self._source_info: Optional[CloudSourceInfo] = None
        self._selection_map: Dict[int, bool] = {}
        self._status_map: Dict[int, Tuple[str, str]] = {}
        self._last_extracted_paths: List[Path] = []
        self._allow_vboot_handoff: bool = True
        self._allow_abl_handoff: bool = True
        self._updating_table = False

        self._inspect_worker: Optional[CloudInspectWorker] = None
        self._extract_worker: Optional[CloudExtractWorker] = None

        self._build_ui()
        self.retranslate()

    # ------------------------------------------------------------------
    # Dựng giao diện
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 14, 16, 14)
        root_layout.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        top_widget = QWidget()
        top_layout = QVBoxLayout(top_widget)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(10)

        top_layout.addWidget(self._build_source_panel())

        self._err_banner = AlertBanner("danger", "", "")
        self._err_banner.setVisible(False)
        top_layout.addWidget(self._err_banner)

        top_layout.addWidget(self._build_table_panel(), 1)
        top_layout.addWidget(self._build_action_panel())

        self._log_console = LogConsole(self.i18n, "cloud.log_section")

        splitter.addWidget(top_widget)
        splitter.addWidget(self._log_console)
        splitter.setStretchFactor(0, 76)
        splitter.setStretchFactor(1, 24)
        root_layout.addWidget(splitter, 1)

    def _build_source_panel(self) -> QFrame:
        source_panel = QFrame()
        source_panel.setProperty("panel", True)
        source_layout = QVBoxLayout(source_panel)
        source_layout.setContentsMargins(14, 12, 14, 12)
        source_layout.setSpacing(10)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        header_icon = QLabel()
        set_themed_pixmap(header_icon, "cloud_download", "accent", size=17)
        self._src_title_lbl = QLabel()
        self._src_title_lbl.setProperty("role", "sectionTitle")

        self._mode_pill = StatusPill("—", "neutral", "link")
        self._size_pill = StatusPill("—", "neutral", "hard_drive")
        self._size_pill.setVisible(False)
        self._patch_pill = StatusPill("—", "info", "shield_check")
        self._patch_pill.setVisible(False)

        header_row.addWidget(header_icon)
        header_row.addWidget(self._src_title_lbl, 1)
        header_row.addWidget(self._patch_pill)
        header_row.addWidget(self._size_pill)
        header_row.addWidget(self._mode_pill)
        source_layout.addLayout(header_row)

        url_row = QHBoxLayout()
        url_row.setSpacing(8)

        self._url_input = QLineEdit()
        self._url_input.setProperty("mono", True)
        self._url_input.returnPressed.connect(self.inspect_current_source)
        url_row.addWidget(self._url_input, 1)

        self._paste_btn = QPushButton()
        self._paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._paste_btn, "copy", "text_primary", size=14)
        self._paste_btn.clicked.connect(self._paste_and_inspect)
        url_row.addWidget(self._paste_btn)

        self._browse_file_btn = QPushButton()
        self._browse_file_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._browse_file_btn, "folder", "text_primary", size=14)
        self._browse_file_btn.clicked.connect(self._browse_local_archive)
        url_row.addWidget(self._browse_file_btn)

        self._lookup_btn = QPushButton()
        self._lookup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._lookup_btn, "search", "accent", size=14)
        self._lookup_btn.clicked.connect(self.open_rom_lookup_dialog)
        url_row.addWidget(self._lookup_btn)

        self._inspect_btn = QPushButton()
        self._inspect_btn.setProperty("variant", "primary")
        self._inspect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._inspect_btn, "play", "accent_on", size=13)
        self._inspect_btn.clicked.connect(self.inspect_current_source)
        url_row.addWidget(self._inspect_btn)

        source_layout.addLayout(url_row)

        self._src_hint_lbl = QLabel()
        self._src_hint_lbl.setProperty("role", "muted")
        self._src_hint_lbl.setWordWrap(True)
        source_layout.addWidget(self._src_hint_lbl)
        return source_panel

    def _build_table_panel(self) -> QFrame:
        table_panel = QFrame()
        table_panel.setProperty("panel", True)
        table_layout = QVBoxLayout(table_panel)
        table_layout.setContentsMargins(14, 12, 14, 12)
        table_layout.setSpacing(8)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self._filter_input = QLineEdit()
        self._filter_input.setMaximumWidth(280)
        self._filter_input.textChanged.connect(self._populate_table)
        filter_row.addWidget(self._filter_input)

        self._sel_all_btn = QPushButton()
        self._sel_all_btn.setProperty("variant", "subtle")
        self._sel_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sel_all_btn.clicked.connect(lambda: self._set_visible_checked(True))
        filter_row.addWidget(self._sel_all_btn)

        self._sel_none_btn = QPushButton()
        self._sel_none_btn.setProperty("variant", "subtle")
        self._sel_none_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sel_none_btn.clicked.connect(self._clear_all_checked)
        filter_row.addWidget(self._sel_none_btn)

        self._meta_btn = QPushButton()
        self._meta_btn.setProperty("variant", "subtle")
        self._meta_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._meta_btn, "info", "info_fg", size=13)
        self._meta_btn.setEnabled(False)
        self._meta_btn.clicked.connect(self._show_metadata_dialog)
        filter_row.addWidget(self._meta_btn)

        filter_row.addStretch(1)

        self._sel_summary_lbl = QLabel()
        self._sel_summary_lbl.setProperty("role", "monoMuted")
        filter_row.addWidget(self._sel_summary_lbl)

        table_layout.addLayout(filter_row)

        self._table = QTableWidget(0, 5)
        self._header_view = CheckableHeaderView(0, self._table)
        self._table.setHorizontalHeader(self._header_view)
        self._header_view.toggled_all.connect(self._on_master_header_toggled)

        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)

        self._header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(0, 74)
        self._header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

        self._table.itemChanged.connect(self._on_table_item_changed)
        self._table.cellClicked.connect(self._on_table_cell_clicked)
        table_layout.addWidget(self._table, 1)
        return table_panel

    def _build_action_panel(self) -> QFrame:
        action_panel = QFrame()
        action_panel.setProperty("panel", True)
        action_layout = QVBoxLayout(action_panel)
        action_layout.setContentsMargins(14, 10, 14, 12)
        action_layout.setSpacing(8)

        output_row = QHBoxLayout()
        output_row.setSpacing(8)

        self._out_lbl = QLabel()
        self._out_lbl.setProperty("role", "metaKey")
        output_row.addWidget(self._out_lbl)

        default_output = get_app_root() / "output" / "cloud_extracted"
        self._out_input = QLineEdit(str(default_output))
        self._out_input.setProperty("mono", True)
        output_row.addWidget(self._out_input, 1)

        self._browse_out_btn = QPushButton()
        self._browse_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._browse_out_btn, "folder", "text_primary", size=14)
        self._browse_out_btn.clicked.connect(self._browse_output_dir)
        output_row.addWidget(self._browse_out_btn)

        self._open_out_btn = QPushButton()
        self._open_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._open_out_btn, "external_link", "text_primary", size=14)
        self._open_out_btn.clicked.connect(self._open_output_dir)
        output_row.addWidget(self._open_out_btn)

        self._workers_lbl = QLabel()
        self._workers_lbl.setProperty("role", "metaKey")
        output_row.addWidget(self._workers_lbl)

        self._workers_spin = QSpinBox()
        self._workers_spin.setRange(1, 16)
        self._workers_spin.setValue(min(8, max(2, cpu_count())))
        output_row.addWidget(self._workers_spin)

        action_layout.addLayout(output_row)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, _PROGRESS_BAR_SCALE)
        self._progress_bar.setValue(0)
        action_layout.addWidget(self._progress_bar)

        run_row = QHBoxLayout()
        run_row.setSpacing(8)

        self._status_lbl = QLabel()
        self._status_lbl.setProperty("role", "secondary")
        run_row.addWidget(self._status_lbl, 1)

        self._send_quick_flash_btn = QPushButton()
        self._send_quick_flash_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._send_quick_flash_btn, "flash", "accent", size=14)
        self._send_quick_flash_btn.setVisible(False)
        self._send_quick_flash_btn.clicked.connect(self._handoff_to_quick_flash)
        run_row.addWidget(self._send_quick_flash_btn)

        self._send_vboot_btn = QPushButton()
        self._send_vboot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._send_vboot_btn, "shield_off", "info_fg", size=14)
        self._send_vboot_btn.setVisible(False)
        self._send_vboot_btn.clicked.connect(self._handoff_to_vendor_boot)
        run_row.addWidget(self._send_vboot_btn)

        self._send_abl_btn = QPushButton()
        self._send_abl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._send_abl_btn, "cpu", "accent", size=14)
        self._send_abl_btn.setVisible(False)
        self._send_abl_btn.clicked.connect(self._handoff_to_abl_patcher)
        run_row.addWidget(self._send_abl_btn)

        self._cancel_btn = QPushButton()
        self._cancel_btn.setProperty("variant", "danger")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._cancel_btn, "square", "danger_btn_on", size=13)
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self.cancel_active_jobs)
        run_row.addWidget(self._cancel_btn)

        self._extract_btn = QPushButton()
        self._extract_btn.setProperty("variant", "primary")
        self._extract_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._extract_btn, "download", "accent_on", size=15)
        self._extract_btn.setEnabled(False)
        self._extract_btn.clicked.connect(self.start_extraction)
        run_row.addWidget(self._extract_btn)

        action_layout.addLayout(run_row)
        return action_panel

    # ------------------------------------------------------------------
    # Bản địa hóa & Đồng bộ thiết bị
    # ------------------------------------------------------------------

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._src_title_lbl.setText(translate("cloud.source_section"))
        self._url_input.setPlaceholderText(translate("cloud.url_placeholder"))
        self._paste_btn.setText(escape_btn_text(translate("cloud.paste_btn")))
        self._browse_file_btn.setText(escape_btn_text(translate("cloud.browse_file_btn")))
        self._lookup_btn.setText(escape_btn_text(translate("cloud.lookup_btn")))
        self._inspect_btn.setText(escape_btn_text(translate("cloud.inspect_btn")))
        self._src_hint_lbl.setText(translate("cloud.source_hint"))

        self._filter_input.setPlaceholderText(translate("cloud.filter_placeholder"))
        self._sel_all_btn.setText(escape_btn_text(translate("convert.select_all")))
        self._sel_none_btn.setText(escape_btn_text(translate("convert.select_none")))
        self._meta_btn.setText(escape_btn_text(translate("cloud.metadata_btn")))

        self._table.setHorizontalHeaderLabels(
            [
                translate("convert.col_use"),
                translate("cloud.col_name"),
                translate("cloud.col_orig_size"),
                translate("cloud.col_comp_size"),
                translate("cloud.col_status"),
            ]
        )

        self._out_lbl.setText(translate("cloud.out_dir_label"))
        self._browse_out_btn.setText(escape_btn_text(translate("common.browse")))
        self._open_out_btn.setText(escape_btn_text(translate("common.open_folder")))
        self._workers_lbl.setText(translate("cloud.workers_label"))
        self._cancel_btn.setText(escape_btn_text(translate("common.cancel")))
        self._extract_btn.setText(escape_btn_text(translate("cloud.extract_btn")))
        self._send_quick_flash_btn.setText(escape_btn_text(translate("cloud.handoff_quick_flash")))
        self._send_vboot_btn.setText(escape_btn_text(translate("cloud.handoff_vendor_boot")))
        self._send_abl_btn.setText(escape_btn_text(translate("cloud.handoff_abl_patcher")))

        self._log_console.retranslate()
        self._refresh_header_pills()
        self._populate_table()
        if not self.is_busy() and self._source_info is None:
            self._status_lbl.setText(translate("cloud.status_idle"))

    def sync_from_device_store(self) -> None:
        pass

    def set_hidden_page_keys(self, hidden_keys: set[str] | frozenset[str]) -> None:
        """Ẩn các nút chuyển tiếp sang Vendor Boot / ABL Patcher khi các trang đó đang bị ẩn."""
        self._allow_vboot_handoff = "vendor_boot" not in hidden_keys
        self._allow_abl_handoff = "abl_patcher" not in hidden_keys
        self._refresh_handoff_buttons()

    def _refresh_handoff_buttons(self) -> None:
        image_paths = [
            path for path in self._last_extracted_paths if path.is_file() and path.suffix.lower() == ".img"
        ]
        vendor_boot_paths = [path for path in image_paths if path.name.lower() == "vendor_boot.img"]
        abl_paths = [path for path in image_paths if path.name.lower() == "abl.img"]
        self._send_quick_flash_btn.setVisible(len(image_paths) > 0)
        self._send_vboot_btn.setVisible(self._allow_vboot_handoff and len(vendor_boot_paths) > 0)
        self._send_abl_btn.setVisible(self._allow_abl_handoff and len(abl_paths) > 0)

    def _connected_codename(self) -> str:
        if self.device_store and self.device_store.device_info:
            device = self.device_store.device_info
            if device.product:
                return device.product.strip().lower()
        return ""

    # ------------------------------------------------------------------
    # Hỗ trợ kéo thả tệp hoặc liên kết
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if not self.is_busy() and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    file_path = Path(url.toLocalFile())
                    if file_path.is_file() and file_path.suffix.lower() in _SUPPORTED_LOCAL_SUFFIXES:
                        event.acceptProposedAction()
                        return
                elif url.scheme().lower() in ("http", "https"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if self.is_busy():
            event.ignore()
            return
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self._url_input.setText(url.toLocalFile())
                self.inspect_current_source()
                event.acceptProposedAction()
                return
            if url.scheme().lower() in ("http", "https"):
                self._url_input.setText(url.toString())
                self.inspect_current_source()
                event.acceptProposedAction()
                return
        event.ignore()

    # ------------------------------------------------------------------
    # Thao tác chọn nguồn & Tra cứu ROM
    # ------------------------------------------------------------------

    def _paste_and_inspect(self) -> None:
        if self.is_busy():
            return
        clipboard = QApplication.clipboard()
        if not clipboard:
            return
        clipboard_text = clipboard.text().strip()
        if clipboard_text:
            self._url_input.setText(clipboard_text)
            if clipboard_text.lower().startswith(("http://", "https://")) or Path(
                clipboard_text.strip('"')
            ).is_file():
                self.inspect_current_source()

    def _browse_local_archive(self) -> None:
        if self.is_busy():
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.i18n.t("cloud.browse_file_btn"),
            "",
            "ROM / OTA Archive (*.zip *.bin *.img);;All Files (*.*)",
        )
        if file_path:
            self._url_input.setText(file_path)
            self.inspect_current_source()

    def _browse_output_dir(self) -> None:
        chosen_dir = QFileDialog.getExistingDirectory(
            self,
            self.i18n.t("cloud.out_dir_label"),
            self._out_input.text().strip(),
        )
        if chosen_dir:
            self._out_input.setText(chosen_dir)

    def _open_output_dir(self) -> None:
        output_dir = Path(self._out_input.text().strip() or (get_app_root() / "output" / "cloud_extracted"))
        output_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir.resolve())))

    def open_rom_lookup_dialog(self) -> None:
        if self.is_busy():
            return
        dialog = XiaomiRomLookupDialog(
            self.i18n,
            initial_codename=self._connected_codename(),
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_entry is not None:
            entry = dialog.selected_entry
            self._url_input.setText(entry.url)
            base_output = get_app_root() / "output" / "cloud_extracted" / entry.filename.replace(".zip", "")
            self._out_input.setText(str(base_output))
            source_tag = f" · {entry.source}" if entry.source else ""
            self._log_console.append_log(
                "INFO",
                f"Selected ROM [{entry.region}{source_tag}] {entry.version} ({entry.filename})",
            )
            self.inspect_current_source()

    # ------------------------------------------------------------------
    # Kiểm tra mục lục nguồn từ xa / tệp cục bộ
    # ------------------------------------------------------------------

    def is_busy(self) -> bool:
        return bool(
            (self._inspect_worker and self._inspect_worker.isRunning())
            or (self._extract_worker and self._extract_worker.isRunning())
        )

    def cancel_active_jobs(self) -> None:
        if self._extract_worker and self._extract_worker.isRunning():
            self._extract_worker.cancel()
            self._status_lbl.setText(self.i18n.t("cloud.status_cancelling"))
            self._log_console.append_log("WARN", self.i18n.t("cloud.status_cancelling"))

    def _set_controls_busy(self, busy: bool) -> None:
        self._inspect_btn.setEnabled(not busy)
        self._lookup_btn.setEnabled(not busy)
        self._paste_btn.setEnabled(not busy)
        self._browse_file_btn.setEnabled(not busy)
        self._url_input.setEnabled(not busy)
        self._sel_all_btn.setEnabled(not busy and self._source_info is not None)
        self._sel_none_btn.setEnabled(not busy and self._source_info is not None)
        self._header_view.set_check_enabled(not busy and self._source_info is not None)
        self._cancel_btn.setEnabled(busy and self._extract_worker is not None and self._extract_worker.isRunning())
        self._update_extract_btn_state()

    def _close_session(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None

    def inspect_current_source(self) -> None:
        source_text = self._url_input.text().strip().strip('"')
        if not source_text or self.is_busy():
            return

        self._err_banner.setVisible(False)
        self._send_quick_flash_btn.setVisible(False)
        self._send_vboot_btn.setVisible(False)
        self._send_abl_btn.setVisible(False)
        self._close_session()
        self._source_info = None
        self._selection_map.clear()
        self._status_map.clear()
        self._table.setRowCount(0)
        self._progress_bar.setValue(0)
        set_dynamic_prop(self._progress_bar, "state", "")

        self._status_lbl.setText(self.i18n.t("cloud.status_inspecting"))
        self._log_console.append_log("INFO", f"{self.i18n.t('cloud.status_inspecting')} {source_text}")

        worker = CloudInspectWorker(source_text, parent=self)
        worker.finished_ok.connect(self._on_inspect_ok)
        worker.failed.connect(self._on_inspect_failed)
        self._inspect_worker = worker
        self._set_controls_busy(True)
        worker.start()

    def _on_inspect_ok(self, session: CloudSession, info: CloudSourceInfo) -> None:
        self._session = session
        self._source_info = info
        self._selection_map = {item.index: (info.mode == "direct") for item in info.items}
        self._status_map = {item.index: ("ready", "") for item in info.items}
        self._meta_btn.setEnabled(bool(info.metadata_text))

        self._refresh_header_pills()
        self._populate_table()
        self._set_controls_busy(False)

        meta_overhead = (
            f" ({self.i18n.t('cloud.meta_traffic', used=format_bytes(info.metadata_Read_bytes))})"
            if info.is_url and info.metadata_Read_bytes > 0
            else ""
        )
        message = self.i18n.t("cloud.status_inspected", count=len(info.items)) + meta_overhead
        self._status_lbl.setText(message)
        self._log_console.append_log("OK", message)

    def _on_inspect_failed(self, detail: str) -> None:
        self._set_controls_busy(False)
        self._refresh_header_pills()
        self._err_banner.set_content("danger", self.i18n.t("cloud.err_inspect_title"), detail)
        self._err_banner.setVisible(True)
        self._status_lbl.setText(self.i18n.t("common.error"))
        self._log_console.append_log("ERROR", detail)

    def _refresh_header_pills(self) -> None:
        translate = self.i18n.t
        if self._source_info is None:
            self._mode_pill.set_state(translate("cloud.pill_no_source"), "neutral", "link")
            self._size_pill.setVisible(False)
            self._patch_pill.setVisible(False)
            return

        info = self._source_info
        mode_labels = {
            "zip_payload": translate("cloud.mode_zip_payload"),
            "payload": translate("cloud.mode_payload"),
            "zip": translate("cloud.mode_zip"),
            "direct": translate("cloud.mode_direct"),
        }
        self._mode_pill.set_state(mode_labels.get(info.mode, info.mode), "accent", "cloud_download")
        self._size_pill.set_state(format_bytes(info.total_size), "success", "hard_drive")
        self._size_pill.setVisible(True)

        if info.security_patch:
            self._patch_pill.set_state(info.security_patch, "info", "shield_check")
            self._patch_pill.setVisible(True)
        else:
            self._patch_pill.setVisible(False)

    # ------------------------------------------------------------------
    # Đổ bảng phân vùng & Quản lý checkbox chọn
    # ------------------------------------------------------------------

    def _format_row_status(self, code: str, detail: str) -> Tuple[str, str]:
        translate = self.i18n.t
        mapping = {
            "ready": (translate("common.ready"), T.text_muted),
            "downloading": (translate("cloud.row_downloading"), T.info_fg),
            "done": (translate("common.success"), T.success_fg),
            "done_sha_ok": (translate("cloud.row_sha_ok"), T.success_fg),
            "done_sha_warn": (translate("cloud.row_sha_warn"), T.warning_fg),
            "cancelled": (translate("cloud.row_cancelled"), T.warning_fg),
            "error": (f"{translate('common.error')}: {detail}" if detail else translate("common.error"), T.danger_fg),
        }
        return mapping.get(code, (code, T.text_secondary))

    def _populate_table(self) -> None:
        self._updating_table = True
        try:
            if self._source_info is None:
                self._table.setRowCount(0)
                self._header_view.set_check_state(Qt.CheckState.Unchecked)
                self._update_selection_summary()
                return

            keyword = self._filter_input.text().strip().lower()
            visible_items = [
                item for item in self._source_info.items if not keyword or keyword in item.name.lower()
            ]
            self._table.setRowCount(len(visible_items))
            mono_font = QFont("Consolas", 9)

            for row_idx, item in enumerate(visible_items):
                check_item = QTableWidgetItem()
                check_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                check_item.setData(Qt.ItemDataRole.UserRole, item.index)
                check_item.setCheckState(
                    Qt.CheckState.Checked
                    if self._selection_map.get(item.index, False)
                    else Qt.CheckState.Unchecked
                )

                name_item = QTableWidgetItem(item.name)
                name_item.setFont(mono_font)

                orig_item = QTableWidgetItem(format_bytes(item.orig_size))
                orig_item.setFont(mono_font)
                orig_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                comp_item = QTableWidgetItem(format_bytes(item.comp_size))
                comp_item.setFont(mono_font)
                comp_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                comp_item.setForeground(QColor(T.text_secondary))

                status_code, status_detail = self._status_map.get(item.index, ("ready", ""))
                status_text, status_color = self._format_row_status(status_code, status_detail)
                status_item = QTableWidgetItem(status_text)
                status_item.setForeground(QColor(status_color))

                self._table.setItem(row_idx, 0, check_item)
                self._table.setItem(row_idx, 1, name_item)
                self._table.setItem(row_idx, 2, orig_item)
                self._table.setItem(row_idx, 3, comp_item)
                self._table.setItem(row_idx, 4, status_item)

            self._sync_header_check_state()
            self._update_selection_summary()
        finally:
            self._updating_table = False

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_table or item.column() != 0:
            return
        item_index = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(item_index, int):
            self._selection_map[item_index] = item.checkState() == Qt.CheckState.Checked
            self._sync_header_check_state()
            self._update_selection_summary()

    def _on_table_cell_clicked(self, row: int, col: int) -> None:
        if self.is_busy() or col == 0:
            return
        check_item = self._table.item(row, 0)
        if check_item is not None:
            new_state = (
                Qt.CheckState.Unchecked
                if check_item.checkState() == Qt.CheckState.Checked
                else Qt.CheckState.Checked
            )
            check_item.setCheckState(new_state)

    def _on_master_header_toggled(self, checked: bool) -> None:
        if self.is_busy():
            return
        self._set_visible_checked(checked)

    def _set_visible_checked(self, checked: bool) -> None:
        if self.is_busy() or self._source_info is None:
            return
        for row in range(self._table.rowCount()):
            check_item = self._table.item(row, 0)
            if check_item is not None:
                item_index = check_item.data(Qt.ItemDataRole.UserRole)
                if isinstance(item_index, int):
                    self._selection_map[item_index] = checked
        self._populate_table()

    def _clear_all_checked(self) -> None:
        if self.is_busy() or self._source_info is None:
            return
        for key in list(self._selection_map.keys()):
            self._selection_map[key] = False
        self._populate_table()

    def _sync_header_check_state(self) -> None:
        if self._source_info is None or not self._source_info.items:
            self._header_view.set_check_state(Qt.CheckState.Unchecked)
            return
        total_items = len(self._source_info.items)
        selected_count = sum(1 for selected in self._selection_map.values() if selected)
        if selected_count == 0:
            self._header_view.set_check_state(Qt.CheckState.Unchecked)
        elif selected_count == total_items:
            self._header_view.set_check_state(Qt.CheckState.Checked)
        else:
            self._header_view.set_check_state(Qt.CheckState.PartiallyChecked)

    def _update_selection_summary(self) -> None:
        if self._source_info is None:
            self._sel_summary_lbl.setText("")
            self._update_extract_btn_state()
            return
        selected_items = [
            item for item in self._source_info.items if self._selection_map.get(item.index, False)
        ]
        download_bytes = sum(item.comp_size for item in selected_items)
        original_bytes = sum(item.orig_size for item in selected_items)
        self._sel_summary_lbl.setText(
            self.i18n.t(
                "cloud.selection_summary",
                selected=len(selected_items),
                total=len(self._source_info.items),
                dl=format_bytes(download_bytes),
                orig=format_bytes(original_bytes),
            )
        )
        self._update_extract_btn_state()

    def _update_extract_btn_state(self) -> None:
        has_selection = any(self._selection_map.values())
        self._extract_btn.setEnabled((not self.is_busy()) and self._session is not None and has_selection)

    def _show_metadata_dialog(self) -> None:
        if self._source_info is None or not self._source_info.metadata_text:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(self.i18n.t("cloud.metadata_btn"))
        dialog.resize(640, 400)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 14)
        text_box = QPlainTextEdit()
        text_box.setObjectName("LogConsole")
        text_box.setReadOnly(True)
        text_box.setPlainText(self._source_info.metadata_text)
        layout.addWidget(text_box, 1)
        close_btn = QPushButton(escape_btn_text(self.i18n.t("common.close")))
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    # ------------------------------------------------------------------
    # Trích xuất song song HTTP Range & Chuyển tiếp nhanh sang tab khác
    # ------------------------------------------------------------------

    def start_extraction(self) -> None:
        if self.is_busy() or self._session is None or self._source_info is None:
            return
        chosen_items = [
            item for item in self._source_info.items if self._selection_map.get(item.index, False)
        ]
        if not chosen_items:
            return

        output_dir = Path(self._out_input.text().strip() or (get_app_root() / "output" / "cloud_extracted"))
        worker_count = int(self._workers_spin.value())

        self._err_banner.setVisible(False)
        self._send_quick_flash_btn.setVisible(False)
        self._send_vboot_btn.setVisible(False)
        self._send_abl_btn.setVisible(False)
        self._progress_bar.setValue(0)
        set_dynamic_prop(self._progress_bar, "state", "")

        self._log_console.append_log(
            "INFO",
            self.i18n.t("cloud.log_extract_start", count=len(chosen_items), out=str(output_dir)),
        )

        worker = CloudExtractWorker(
            session=self._session,
            items=chosen_items,
            output_dir=output_dir,
            workers=worker_count,
            parent=self,
        )
        worker.progress_changed.connect(self._on_extract_progress)
        worker.item_status_changed.connect(self._on_item_status_changed)
        worker.log_message.connect(self._log_console.append_log)
        worker.finished_summary.connect(self._on_extract_finished)
        self._extract_worker = worker
        self._set_controls_busy(True)
        worker.start()

    def _on_extract_progress(
        self,
        pct: float,
        speed_bps: float,
        done_bytes: int,
        total_bytes: int,
        label: str,
    ) -> None:
        self._progress_bar.setValue(int(max(0.0, min(100.0, pct)) * 10))
        self._status_lbl.setText(
            self.i18n.t(
                "cloud.status_extracting",
                name=label,
                pct=f"{pct:.1f}",
                done=format_bytes(done_bytes),
                total=format_bytes(total_bytes),
                speed=format_bytes(int(speed_bps)),
            )
        )

    def _on_item_status_changed(self, item_index: int, status_code: str, detail: str) -> None:
        self._status_map[item_index] = (status_code, detail)
        status_text, status_color = self._format_row_status(status_code, detail)
        for row in range(self._table.rowCount()):
            check_item = self._table.item(row, 0)
            if check_item and check_item.data(Qt.ItemDataRole.UserRole) == item_index:
                status_item = self._table.item(row, 4)
                if status_item is not None:
                    status_item.setText(status_text)
                    status_item.setForeground(QColor(status_color))
                break

    def _on_extract_finished(self, summary: CloudExtractSummary) -> None:
        self._extract_worker = None
        self._set_controls_busy(False)
        self._last_extracted_paths = summary.extracted_paths

        if summary.cancelled:
            set_dynamic_prop(self._progress_bar, "state", "danger")
            message = self.i18n.t("cloud.status_cancelled", ok=summary.succeeded, total=summary.total)
            self._status_lbl.setText(message)
            self._log_console.append_log("WARN", message)
            return

        self._progress_bar.setValue(_PROGRESS_BAR_SCALE)
        set_dynamic_prop(
            self._progress_bar,
            "state",
            "success" if summary.succeeded == summary.total else "danger",
        )

        saved_note = ""
        if summary.downloaded_bytes > 0 and summary.source_total_bytes > summary.downloaded_bytes:
            saved_bytes = summary.source_total_bytes - summary.downloaded_bytes
            saved_note = " · " + self.i18n.t(
                "cloud.bandwidth_saved",
                used=format_bytes(summary.downloaded_bytes),
                saved=format_bytes(saved_bytes),
            )

        message = (
            self.i18n.t(
                "cloud.status_done",
                ok=summary.succeeded,
                total=summary.total,
                sec=f"{summary.elapsed_sec:.1f}",
            )
            + saved_note
        )
        self._status_lbl.setText(message)
        self._log_console.append_log("OK", message)

        # Hiện nút chuyển tiếp 1 chạm khi có ảnh .img, vendor_boot.img hoặc abl.img vừa trích xuất xong
        self._refresh_handoff_buttons()

    def _handoff_to_quick_flash(self) -> None:
        images = [path for path in self._last_extracted_paths if path.is_file() and path.suffix.lower() == ".img"]
        if images:
            preferred = next(
                (path for path in images if path.name.lower() in _PREFERRED_QUICK_FLASH_NAMES),
                images[0],
            )
            self.open_in_quick_flash_requested.emit(str(preferred))

    def _handoff_to_vendor_boot(self) -> None:
        vendor_boot = next(
            (path for path in self._last_extracted_paths if path.is_file() and path.name.lower() == "vendor_boot.img"),
            None,
        )
        if vendor_boot is not None:
            self.open_in_vendor_boot_requested.emit(str(vendor_boot))

    def _handoff_to_abl_patcher(self) -> None:
        abl_img = next(
            (path for path in self._last_extracted_paths if path.is_file() and path.name.lower() == "abl.img"),
            None,
        )
        if abl_img is not None:
            self.open_in_abl_patcher_requested.emit(str(abl_img))


__all__ = ["CloudExtractPage", "XiaomiRomLookupDialog", "RomLookupDialog"]
