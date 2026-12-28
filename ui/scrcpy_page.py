"""Trang Phản chiếu & điều khiển màn hình Android qua Scrcpy (ADB)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.device_manager import DeviceStateStore
from core.i18n import I18nManager
from core.models import DeviceInfo, format_bytes
from core.scrcpy_manager import (
    SCRCPY_BITRATE_CHOICES,
    SCRCPY_CODEC_CHOICES,
    SCRCPY_FPS_CHOICES,
    SCRCPY_RESOLUTION_CHOICES,
    ScrcpyController,
    ScrcpyError,
    ScrcpyOptions,
    format_scrcpy_preview,
)
from core.tool_manager import ToolDownloadWorker, ToolManager
from ui.theme import TOKENS as T, apply_card_shadow
from ui.widgets import (
    AlertBanner,
    LogConsole,
    StatusPill,
    WrappedCheckBox,
    escape_btn_text,
    set_themed_icon,
    set_themed_pixmap,
)

DEFAULT_FPS_CHOICE = 60
DEFAULT_BITRATE_CHOICE = "8M"
DEFAULT_CODEC_CHOICE = "h264"
DEFAULT_RECORD_FILENAME = "scrcpy_recording.mp4"


class ScrcpyPage(QWidget):
    """Trang chuyên dụng để chiếu và điều khiển thiết bị Android qua ADB bằng Scrcpy."""

    request_device_read = Signal()
    request_reboot_to_system = Signal()
    scrcpy_downloaded = Signal()

    def __init__(
        self,
        i18n: I18nManager,
        tool_manager: ToolManager,
        device_store: Optional[DeviceStateStore] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.tool_manager = tool_manager
        self.device_store = device_store

        self._device_info: Optional[DeviceInfo] = None
        self._controller = ScrcpyController(self)
        self._controller.running_changed.connect(self._on_running_changed)
        self._controller.log_message.connect(self._on_controller_log)
        self._controller.process_finished.connect(self._on_process_finished)

        self._dl_worker: Optional[ToolDownloadWorker] = None

        self._build_ui()
        if self.device_store is not None:
            self.device_store.device_changed.connect(self.set_device_info)
            if self.device_store.device_info is not None:
                self._device_info = self.device_store.device_info
        self.retranslate()

    def apply_theme(self) -> None:
        self._preview_val.setStyleSheet(
            f"background-color: {T.well_bg}; border: 1px solid {T.border}; "
            f"border-radius: {T.radius_sm}px; padding: 7px 9px; "
            f"font-family: {T.font_mono}; font-size: 11px; color: {T.text_secondary};"
        )

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 14, 16, 14)
        root_layout.setSpacing(12)

        main_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.setChildrenCollapsible(False)

        top_scroll = QScrollArea()
        top_scroll.setWidgetResizable(True)
        top_scroll.setFrameShape(QFrame.Shape.NoFrame)
        top_container = QWidget()
        top_layout = QVBoxLayout(top_container)
        top_layout.setContentsMargins(0, 0, 4, 0)
        top_layout.setSpacing(12)

        top_layout.addWidget(self._build_device_panel())

        config_row = QHBoxLayout()
        config_row.setSpacing(12)
        config_row.addWidget(self._build_video_config_panel(), 52)
        config_row.addWidget(self._build_behavior_options_panel(), 48)
        top_layout.addLayout(config_row)

        self._status_lbl = QLabel()
        self._status_lbl.setProperty("role", "muted")
        self._status_lbl.setWordWrap(True)
        top_layout.addWidget(self._status_lbl)

        top_scroll.setWidget(top_container)

        self._log_console = LogConsole(self.i18n, "scrcpy.log_section")

        main_splitter.addWidget(top_scroll)
        main_splitter.addWidget(self._log_console)
        main_splitter.setStretchFactor(0, 68)
        main_splitter.setStretchFactor(1, 32)
        root_layout.addWidget(main_splitter, 1)

    def _build_device_panel(self) -> QFrame:
        """Dựng thẻ trạng thái ADB/Scrcpy, nút Tải Scrcpy và nút Khởi chạy / Dừng."""
        device_panel = QFrame()
        device_panel.setProperty("panel", True)
        apply_card_shadow(device_panel, blur=16, y_offset=4)
        panel_layout = QVBoxLayout(device_panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(8)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        header_icon = QLabel()
        set_themed_pixmap(header_icon, "monitor", "accent", size=17)
        self._dev_title_lbl = QLabel()
        self._dev_title_lbl.setProperty("role", "sectionTitle")

        self._adb_pill = StatusPill("", "neutral", "smartphone")
        self._tool_pill = StatusPill("", "neutral", "tools")

        self._reboot_sys_btn = QPushButton()
        self._reboot_sys_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._reboot_sys_btn, "power", "accent", size=14)
        self._reboot_sys_btn.setVisible(False)
        self._reboot_sys_btn.clicked.connect(self.request_reboot_to_system.emit)

        self._dl_scrcpy_btn = QPushButton()
        self._dl_scrcpy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._dl_scrcpy_btn, "download", "text_primary", size=14)
        self._dl_scrcpy_btn.setVisible(False)
        self._dl_scrcpy_btn.clicked.connect(self._download_scrcpy)

        self._start_btn = QPushButton()
        self._start_btn.setProperty("variant", "primary")
        self._start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._start_btn, "play", "accent_on", size=14)
        self._start_btn.clicked.connect(self._on_start_clicked)

        self._stop_btn = QPushButton()
        self._stop_btn.setProperty("variant", "danger")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._stop_btn, "square", "danger_btn_on", size=13)
        self._stop_btn.setVisible(False)
        self._stop_btn.clicked.connect(self._on_stop_clicked)

        header_row.addWidget(header_icon)
        header_row.addWidget(self._dev_title_lbl)
        header_row.addStretch(1)
        header_row.addWidget(self._adb_pill)
        header_row.addWidget(self._tool_pill)
        header_row.addWidget(self._reboot_sys_btn)
        header_row.addWidget(self._dl_scrcpy_btn)
        header_row.addWidget(self._start_btn)
        header_row.addWidget(self._stop_btn)
        panel_layout.addLayout(header_row)

        self._dev_detail_lbl = QLabel()
        self._dev_detail_lbl.setProperty("role", "monoMuted")
        self._dev_detail_lbl.setWordWrap(True)
        panel_layout.addWidget(self._dev_detail_lbl)

        self._notice_banner = AlertBanner()
        self._notice_banner.setVisible(False)
        panel_layout.addWidget(self._notice_banner)

        # Thanh tiến độ tải Scrcpy tại chỗ (ẩn khi không tải)
        self._dl_bar = QProgressBar()
        self._dl_bar.setRange(0, 100)
        self._dl_bar.setVisible(False)
        self._dl_lbl = QLabel()
        self._dl_lbl.setProperty("role", "monoMuted")
        self._dl_lbl.setVisible(False)
        panel_layout.addWidget(self._dl_bar)
        panel_layout.addWidget(self._dl_lbl)
        return device_panel

    def _build_video_config_panel(self) -> QFrame:
        """Dựng thẻ cấu hình độ phân giải, FPS, bitrate, codec, quay video và xem trước lệnh."""
        video_panel = QFrame()
        video_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(video_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(10)

        self._video_title_lbl = QLabel()
        self._video_title_lbl.setProperty("role", "sectionTitle")
        panel_layout.addWidget(self._video_title_lbl)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)

        self._max_size_lbl = QLabel()
        self._max_size_lbl.setProperty("role", "metaKey")
        self._max_size_combo = QComboBox()
        for resolution in SCRCPY_RESOLUTION_CHOICES:
            self._max_size_combo.addItem(
                "" if resolution == 0 else f"{resolution}p", resolution
            )
        self._max_size_combo.currentIndexChanged.connect(self._update_preview)

        self._fps_lbl = QLabel()
        self._fps_lbl.setProperty("role", "metaKey")
        self._fps_combo = QComboBox()
        for fps_value in SCRCPY_FPS_CHOICES:
            self._fps_combo.addItem("" if fps_value == 0 else f"{fps_value} FPS", fps_value)
        default_fps_idx = self._fps_combo.findData(DEFAULT_FPS_CHOICE)
        if default_fps_idx >= 0:
            self._fps_combo.setCurrentIndex(default_fps_idx)
        self._fps_combo.currentIndexChanged.connect(self._update_preview)

        self._bitrate_lbl = QLabel()
        self._bitrate_lbl.setProperty("role", "metaKey")
        self._bitrate_combo = QComboBox()
        for bitrate in SCRCPY_BITRATE_CHOICES:
            self._bitrate_combo.addItem(f"{bitrate}bps", bitrate)
        default_bitrate_idx = self._bitrate_combo.findData(DEFAULT_BITRATE_CHOICE)
        if default_bitrate_idx >= 0:
            self._bitrate_combo.setCurrentIndex(default_bitrate_idx)
        self._bitrate_combo.currentIndexChanged.connect(self._update_preview)

        self._codec_lbl = QLabel()
        self._codec_lbl.setProperty("role", "metaKey")
        self._codec_combo = QComboBox()
        for codec in SCRCPY_CODEC_CHOICES:
            self._codec_combo.addItem(codec.upper(), codec)
        self._codec_combo.currentIndexChanged.connect(self._update_preview)

        grid.addWidget(self._max_size_lbl, 0, 0)
        grid.addWidget(self._fps_lbl, 0, 1)
        grid.addWidget(self._max_size_combo, 1, 0)
        grid.addWidget(self._fps_combo, 1, 1)
        grid.addWidget(self._bitrate_lbl, 2, 0)
        grid.addWidget(self._codec_lbl, 2, 1)
        grid.addWidget(self._bitrate_combo, 3, 0)
        grid.addWidget(self._codec_combo, 3, 1)
        panel_layout.addLayout(grid)

        self._record_lbl = QLabel()
        self._record_lbl.setProperty("role", "metaKey")
        record_row = QHBoxLayout()
        record_row.setSpacing(6)
        self._record_edit = QLineEdit()
        self._record_edit.setProperty("mono", True)
        self._record_edit.textChanged.connect(self._update_preview)
        self._record_browse_btn = QPushButton()
        self._record_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._record_browse_btn, "folder", "text_primary", size=14)
        self._record_browse_btn.clicked.connect(self._browse_record_file)
        self._record_clear_btn = QPushButton()
        self._record_clear_btn.setProperty("variant", "subtle")
        self._record_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._record_clear_btn.clicked.connect(lambda: self._record_edit.setText(""))
        record_row.addWidget(self._record_edit, 1)
        record_row.addWidget(self._record_browse_btn)
        record_row.addWidget(self._record_clear_btn)
        panel_layout.addWidget(self._record_lbl)
        panel_layout.addLayout(record_row)

        self._extra_lbl = QLabel()
        self._extra_lbl.setProperty("role", "metaKey")
        self._extra_edit = QLineEdit()
        self._extra_edit.setProperty("mono", True)
        self._extra_edit.textChanged.connect(self._update_preview)
        panel_layout.addWidget(self._extra_lbl)
        panel_layout.addWidget(self._extra_edit)

        self._preview_lbl = QLabel()
        self._preview_lbl.setProperty("role", "metaKey")
        self._preview_val = QLabel()
        self._preview_val.setProperty("role", "monoMuted")
        self._preview_val.setWordWrap(True)
        self._preview_val.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.apply_theme()
        panel_layout.addWidget(self._preview_lbl)
        panel_layout.addWidget(self._preview_val)
        panel_layout.addStretch(1)
        return video_panel

    def _build_behavior_options_panel(self) -> QFrame:
        """Dựng thẻ tùy chọn điều khiển Scrcpy và ghi chú bật USB Debugging (Security settings) của Xiaomi."""
        options_panel = QFrame()
        options_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(options_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(8)

        self._opts_title_lbl = QLabel()
        self._opts_title_lbl.setProperty("role", "sectionTitle")
        panel_layout.addWidget(self._opts_title_lbl)

        self._chk_audio = WrappedCheckBox()
        self._chk_audio.setChecked(True)
        self._chk_stay_awake = WrappedCheckBox()
        self._chk_stay_awake.setChecked(True)
        self._chk_screen_off = WrappedCheckBox()
        self._chk_always_on_top = WrappedCheckBox()
        self._chk_show_touches = WrappedCheckBox()
        self._chk_read_only = WrappedCheckBox()
        self._chk_fullscreen = WrappedCheckBox()

        for checkbox in (
            self._chk_audio,
            self._chk_stay_awake,
            self._chk_screen_off,
            self._chk_always_on_top,
            self._chk_show_touches,
            self._chk_read_only,
            self._chk_fullscreen,
        ):
            checkbox.toggled.connect(self._on_option_toggled)
            panel_layout.addWidget(checkbox)

        self._xiaomi_tip = AlertBanner()
        panel_layout.addSpacing(4)
        panel_layout.addWidget(self._xiaomi_tip)
        panel_layout.addStretch(1)
        return options_panel

    # ================= ĐỒNG BỘ TRẠNG THÁI & THIẾT BỊ =================
    def is_busy(self) -> bool:
        return self._controller.is_running() or bool(
            self._dl_worker and self._dl_worker.isRunning()
        )

    def cancel_active_jobs(self) -> None:
        if self._dl_worker and self._dl_worker.isRunning():
            self._dl_worker.cancel()
        if self._controller.is_running():
            self._controller.stop_sync()

    def _is_adb_ready(self) -> bool:
        return bool(
            self._device_info
            and self._device_info.is_connected
            and self._device_info.is_adb
            and self._device_info.adb_state == "device"
        )

    def set_device_info(self, info: Optional[DeviceInfo]) -> None:
        self._device_info = info
        self._refresh_state_ui()

    def sync_from_device_store(self) -> None:
        if self.device_store is not None:
            self._device_info = self.device_store.device_info
        self._refresh_state_ui()

    def refresh_tool_status(self) -> None:
        self._refresh_state_ui()

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._log_console.retranslate()

        self._dev_title_lbl.setText(translate("scrcpy.device_section"))
        self._reboot_sys_btn.setText(escape_btn_text(translate("scrcpy.reboot_system_btn")))
        self._dl_scrcpy_btn.setText(escape_btn_text(translate("scrcpy.download_btn")))
        self._start_btn.setText(escape_btn_text(translate("scrcpy.start_btn")))
        self._stop_btn.setText(escape_btn_text(translate("scrcpy.stop_btn")))

        self._video_title_lbl.setText(translate("scrcpy.video_section"))
        self._max_size_lbl.setText(translate("scrcpy.max_size_label"))
        self._max_size_combo.setItemText(0, translate("scrcpy.max_size_native"))
        self._fps_lbl.setText(translate("scrcpy.fps_label"))
        self._fps_combo.setItemText(0, translate("scrcpy.fps_default"))
        self._bitrate_lbl.setText(translate("scrcpy.bitrate_label"))
        self._codec_lbl.setText(translate("scrcpy.codec_label"))
        self._record_lbl.setText(translate("scrcpy.record_label"))
        self._record_edit.setPlaceholderText(translate("scrcpy.record_placeholder"))
        self._record_browse_btn.setText(translate("scrcpy.record_browse"))
        self._record_clear_btn.setText(translate("scrcpy.record_clear"))
        self._extra_lbl.setText(translate("scrcpy.extra_args_label"))
        self._extra_edit.setPlaceholderText(translate("scrcpy.extra_args_placeholder"))
        self._preview_lbl.setText(translate("scrcpy.preview_label"))

        self._opts_title_lbl.setText(translate("scrcpy.options_section"))
        self._chk_audio.setText(translate("scrcpy.opt_audio"))
        self._chk_stay_awake.setText(translate("scrcpy.opt_stay_awake"))
        self._chk_screen_off.setText(translate("scrcpy.opt_screen_off"))
        self._chk_always_on_top.setText(translate("scrcpy.opt_always_on_top"))
        self._chk_show_touches.setText(translate("scrcpy.opt_show_touches"))
        self._chk_read_only.setText(translate("scrcpy.opt_read_only"))
        self._chk_fullscreen.setText(translate("scrcpy.opt_fullscreen"))
        self._xiaomi_tip.set_content(
            "info", translate("scrcpy.xiaomi_tip_title"), translate("scrcpy.xiaomi_tip_body")
        )

        if not self._controller.is_running():
            self._status_lbl.setText(translate("scrcpy.status_idle"))

        self._refresh_state_ui()

    def _current_options(self) -> ScrcpyOptions:
        device = self._device_info
        serial = (
            device.serial
            if (device and device.is_adb and device.adb_state == "device")
            else ""
        )
        window_title = ""
        if device and (device.product or device.model):
            window_title = f"{device.product or device.model} — AIO Xiaomi Tool Scrcpy"

        return ScrcpyOptions(
            serial=serial,
            max_size=int(self._max_size_combo.currentData() or 0),
            max_fps=int(self._fps_combo.currentData() or 0),
            video_bitrate=str(self._bitrate_combo.currentData() or DEFAULT_BITRATE_CHOICE),
            video_codec=str(self._codec_combo.currentData() or DEFAULT_CODEC_CHOICE),
            audio_enabled=self._chk_audio.isChecked(),
            stay_awake=self._chk_stay_awake.isChecked(),
            turn_screen_off=self._chk_screen_off.isChecked(),
            always_on_top=self._chk_always_on_top.isChecked(),
            show_touches=self._chk_show_touches.isChecked(),
            read_only=self._chk_read_only.isChecked(),
            fullscreen=self._chk_fullscreen.isChecked(),
            record_path=self._record_edit.text().strip(),
            window_title=window_title,
            extra_args=self._extra_edit.text().strip(),
        )

    def _on_option_toggled(self) -> None:
        # Chế độ chỉ xem (--no-control) vô hiệu hóa các cờ cần gửi sự kiện điều khiển tới thiết bị
        is_read_only = self._chk_read_only.isChecked()
        for checkbox in (self._chk_stay_awake, self._chk_screen_off, self._chk_show_touches):
            checkbox.setEnabled(not is_read_only)
        self._update_preview()

    def _update_preview(self) -> None:
        scrcpy_exe = self.tool_manager.resolve_scrcpy_exe()
        self._preview_val.setText(format_scrcpy_preview(scrcpy_exe, self._current_options()))

    def _refresh_state_ui(self) -> None:
        translate = self.i18n.t
        device = self._device_info
        running = self._controller.is_running()
        downloading = bool(self._dl_worker and self._dl_worker.isRunning())
        scrcpy_exe = self.tool_manager.resolve_scrcpy_exe()
        has_scrcpy = scrcpy_exe is not None and scrcpy_exe.is_file()

        if has_scrcpy:
            self._tool_pill.set_state(translate("scrcpy.tool_ready"), "success", "check_circle")
            self._dl_scrcpy_btn.setVisible(False)
        else:
            self._tool_pill.set_state(
                translate("scrcpy.tool_missing"), "warning", "alert_triangle"
            )
            self._dl_scrcpy_btn.setVisible(True)
            self._dl_scrcpy_btn.setEnabled(not downloading)

        adb_ready = False
        if not device or not device.is_connected:
            self._adb_pill.set_state(translate("quick.transport_none"), "neutral", "smartphone")
            self._dev_detail_lbl.setText(translate("scrcpy.device_need_adb"))
            self._reboot_sys_btn.setVisible(False)
            self._notice_banner.setVisible(False)
        elif device.is_fastboot:
            self._adb_pill.set_state(translate("quick.transport_fastboot"), "warning", "flash")
            self._dev_detail_lbl.setText(translate("scrcpy.device_in_fastboot"))
            self._reboot_sys_btn.setVisible(True)
            self._reboot_sys_btn.setEnabled(not running)
            self._notice_banner.setVisible(False)
        elif device.adb_state != "device":
            self._adb_pill.set_state(
                f"ADB ({device.adb_state or 'unknown'})", "warning", "alert_triangle"
            )
            self._dev_detail_lbl.setText(translate("scrcpy.device_unauth"))
            self._notice_banner.set_content(
                "warning", translate("common.warning"), translate("scrcpy.device_unauth")
            )
            self._notice_banner.setVisible(True)
            self._reboot_sys_btn.setVisible(False)
        else:
            adb_ready = True
            self._adb_pill.set_state("ADB Ready", "success", "check_circle")
            self._dev_detail_lbl.setText(
                translate(
                    "scrcpy.device_ready",
                    device=device.product or translate("common.unknown"),
                    model=device.model or "—",
                    serial=device.serial,
                    android=device.android_version or "?",
                )
            )
            self._notice_banner.setVisible(False)
            self._reboot_sys_btn.setVisible(False)

        self._start_btn.setVisible(not running)
        self._stop_btn.setVisible(running)
        self._start_btn.setEnabled(adb_ready and has_scrcpy and not running and not downloading)
        self._stop_btn.setEnabled(running)

        self._update_preview()

    # ================= TÁC VỤ TẢI & CHẠY SCRCPY =================
    def _browse_record_file(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.i18n.t("scrcpy.record_label"),
            DEFAULT_RECORD_FILENAME,
            "Video (*.mp4 *.mkv);;All Files (*.*)",
        )
        if file_path:
            self._record_edit.setText(file_path)

    def _download_scrcpy(self) -> None:
        if self._dl_worker and self._dl_worker.isRunning():
            return
        self._dl_bar.setRange(0, 0)
        self._dl_bar.setVisible(True)
        self._dl_lbl.setText(self.i18n.t("scrcpy.downloading"))
        self._dl_lbl.setVisible(True)
        self._dl_scrcpy_btn.setEnabled(False)

        worker = ToolDownloadWorker(self.tool_manager, ["scrcpy"], parent=self)
        worker.progress.connect(self._on_dl_progress)
        worker.log_message.connect(self._log_console.append_log)
        worker.tool_finished.connect(self._on_dl_finished)
        self._dl_worker = worker
        worker.start()

    def _on_dl_progress(self, _key: str, downloaded: int, total: int, status: str) -> None:
        if total > 0:
            self._dl_bar.setRange(0, 100)
            percent = min(100, int((downloaded / total) * 100))
            self._dl_bar.setValue(percent)
            self._dl_lbl.setText(
                f"{status}: {format_bytes(downloaded)} / {format_bytes(total)} ({percent}%)"
            )
        else:
            self._dl_bar.setRange(0, 0)
            self._dl_lbl.setText(f"{status}: {format_bytes(downloaded)}")

    def _on_dl_finished(self, _key: str, ok: bool, detail: str) -> None:
        self._dl_bar.setVisible(False)
        self._dl_lbl.setVisible(False)
        translate = self.i18n.t
        if ok:
            self._log_console.append_log("OK", translate("scrcpy.download_ok"))
            self._status_lbl.setText(translate("scrcpy.download_ok"))
            self.scrcpy_downloaded.emit()
        else:
            message = translate("scrcpy.download_failed", detail=detail)
            self._log_console.append_log("ERROR", message)
            self._status_lbl.setText(message)
        self._refresh_state_ui()

    def _on_start_clicked(self) -> None:
        if self._controller.is_running():
            return
        scrcpy_exe = self.tool_manager.resolve_scrcpy_exe()
        if not scrcpy_exe or not scrcpy_exe.is_file():
            QMessageBox.warning(
                self, self.i18n.t("common.warning"), self.i18n.t("scrcpy.tool_missing")
            )
            return
        if not self._is_adb_ready() or not self._device_info:
            self.request_device_read.emit()
            return

        options = self._current_options()
        adb_exe = self.tool_manager.resolve_adb_exe()
        try:
            self._controller.start(scrcpy_exe, options, adb_exe=adb_exe)
            device_name = (
                self._device_info.product or self._device_info.model or self._device_info.serial
            )
            self._status_lbl.setText(
                self.i18n.t("scrcpy.status_running", device=device_name)
            )
        except ScrcpyError as exc:
            QMessageBox.critical(self, self.i18n.t("common.error"), str(exc))
            self._refresh_state_ui()

    def _on_stop_clicked(self) -> None:
        self._controller.stop()

    def _on_running_changed(self, _running: bool) -> None:
        self._refresh_state_ui()

    def _on_controller_log(self, level: str, text: str) -> None:
        self._log_console.append_log(level, text)

    def _on_process_finished(self, exit_code: int, reason: str) -> None:
        translate = self.i18n.t
        if reason == "stopped":
            self._status_lbl.setText(translate("scrcpy.status_stopped"))
        elif reason == "closed":
            self._status_lbl.setText(translate("scrcpy.status_closed"))
        else:
            self._status_lbl.setText(translate("scrcpy.status_error", code=exit_code))
        self._refresh_state_ui()
