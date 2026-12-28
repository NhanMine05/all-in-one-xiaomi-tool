"""Trang Quản lý Công cụ & Driver USB: quét ./bin/, ghi đè đường dẫn tùy chỉnh và tải 1 chạm."""

from __future__ import annotations

from typing import Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.config_store import ConfigStore
from core.driver_manager import DriverCheckResult
from core.i18n import I18nManager
from core.models import IS_WINDOWS, ToolStatus, format_bytes
from core.tool_manager import (
    LPMAKE_BIN,
    PAYLOAD_DUMPER_BIN,
    SCRCPY_BIN,
    ToolDownloadWorker,
    ToolManager,
)
from ui.theme import apply_card_shadow
from ui.widgets import (
    LogConsole,
    StatusPill,
    escape_btn_text,
    set_themed_icon,
    set_themed_pixmap,
)

OPTIONAL_TOOL_KEYS = ("lpmake", "scrcpy")
TOOL_OVERRIDE_SETTING_ATTRS = {
    "payload_dumper": "payload_dumper_override",
    "platform_tools": "platform_tools_override",
    "lpmake": "lpmake_override",
    "scrcpy": "scrcpy_override",
}
TOOL_REQUIREMENT_LOCALE_KEYS = {
    "lpmake": "tools.required_super",
    "scrcpy": "tools.required_scrcpy",
}


class ToolsPage(QWidget):
    """Phát hiện bộ công cụ CLI trong ./bin/, quản lý Driver USB, ghi đè đường dẫn và tải tự động."""

    tools_updated = Signal(dict)  # Dict[str, ToolStatus]
    check_drivers_requested = Signal()
    install_drivers_requested = Signal()
    open_driver_url_requested = Signal()

    def __init__(
        self,
        i18n: I18nManager,
        config_store: ConfigStore,
        tool_manager: ToolManager,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.config_store = config_store
        self.tool_manager = tool_manager

        self._statuses: Dict[str, ToolStatus] = {}
        self._driver_status: Optional[DriverCheckResult] = None
        self._driver_busy: bool = False
        self._download_worker: Optional[ToolDownloadWorker] = None
        self._rows: Dict[str, dict] = {}

        self._build_ui()
        self.retranslate()
        self.refresh_statuses()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 14, 16, 14)
        root_layout.setSpacing(12)

        root_layout.addLayout(self._build_toolbar())

        main_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.setChildrenCollapsible(False)

        cards_scroll = QScrollArea()
        cards_scroll.setWidgetResizable(True)
        cards_scroll.setFrameShape(QFrame.Shape.NoFrame)
        cards_container = QWidget()
        cards_layout = QVBoxLayout(cards_container)
        cards_layout.setContentsMargins(0, 0, 4, 0)
        cards_layout.setSpacing(10)

        platform_tools_title = (
            "Android Platform-Tools (fastboot.exe + DLLs)"
            if IS_WINDOWS
            else "Android Platform-Tools (fastboot + adb)"
        )
        tool_specs = (
            ("payload_dumper", PAYLOAD_DUMPER_BIN),
            ("platform_tools", platform_tools_title),
            ("lpmake", LPMAKE_BIN),
            ("scrcpy", f"Scrcpy ({SCRCPY_BIN} + scrcpy-server)"),
        )
        for tool_key, display_title in tool_specs:
            cards_layout.addWidget(self._build_tool_card(tool_key, display_title))

        drivers_panel = self._build_drivers_panel()
        cards_layout.addWidget(drivers_panel)
        if not IS_WINDOWS:
            drivers_panel.setVisible(False)
        cards_layout.addStretch(1)
        cards_scroll.setWidget(cards_container)

        self._log_console = LogConsole(self.i18n, "tools.log_section")
        main_splitter.addWidget(cards_scroll)
        main_splitter.addWidget(self._log_console)
        main_splitter.setStretchFactor(0, 68)
        main_splitter.setStretchFactor(1, 32)
        root_layout.addWidget(main_splitter, 1)

    def _build_toolbar(self) -> QHBoxLayout:
        toolbar_layout = QHBoxLayout()
        toolbar_layout.setSpacing(8)

        self._rescan_btn = QPushButton()
        self._rescan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._rescan_btn, "refresh", "text_primary", size=14)
        self._rescan_btn.clicked.connect(lambda: self.refresh_statuses(probe_versions=True))

        self._download_all_btn = QPushButton()
        self._download_all_btn.setProperty("variant", "primary")
        self._download_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._download_all_btn, "download", "accent_on", size=14)
        self._download_all_btn.clicked.connect(self._download_all_missing)

        self._import_sys_btn = QPushButton()
        self._import_sys_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._import_sys_btn, "folder", "accent", size=14)
        self._import_sys_btn.setVisible(False)
        self._import_sys_btn.clicked.connect(self._import_system_platform_tools)

        self._cancel_dl_btn = QPushButton()
        self._cancel_dl_btn.setProperty("variant", "danger")
        self._cancel_dl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._cancel_dl_btn, "square", "danger_btn_on", size=13)
        self._cancel_dl_btn.setVisible(False)
        self._cancel_dl_btn.clicked.connect(self._cancel_downloads)

        toolbar_layout.addWidget(self._download_all_btn)
        toolbar_layout.addWidget(self._rescan_btn)
        toolbar_layout.addWidget(self._import_sys_btn)
        toolbar_layout.addStretch(1)
        toolbar_layout.addWidget(self._cancel_dl_btn)
        return toolbar_layout

    def _build_tool_card(self, tool_key: str, display_title: str) -> QFrame:
        """Dựng thẻ thông tin cho một công cụ CLI (trạng thái, tải, chọn đường dẫn, thanh tiến độ)."""
        panel = QFrame()
        panel.setProperty("panel", True)
        apply_card_shadow(panel, blur=16, y_offset=4)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        icon_label = QLabel()
        icon_label.setFixedSize(36, 36)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setProperty("iconBadge", "accent")
        set_themed_pixmap(icon_label, "tools", "accent", size=17)

        info_column = QVBoxLayout()
        info_column.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_label = QLabel(display_title)
        name_label.setProperty("role", "sectionTitle")
        status_pill = StatusPill("", "neutral", "info")
        custom_pill = StatusPill("", "info")
        custom_pill.setVisible(False)
        name_row.addWidget(name_label)
        name_row.addWidget(status_pill)
        name_row.addWidget(custom_pill)
        name_row.addStretch(1)

        requirement_label = QLabel()
        requirement_label.setProperty("role", "muted")
        path_label = QLabel()
        path_label.setProperty("role", "monoMuted")
        path_label.setWordWrap(True)
        path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        info_column.addLayout(name_row)
        info_column.addWidget(requirement_label)
        info_column.addWidget(path_label)

        download_btn = QPushButton()
        download_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(download_btn, "download", "text_primary", size=14)
        download_btn.clicked.connect(
            lambda _checked=False, key=tool_key: self._start_download([key])
        )

        browse_btn = QPushButton()
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(browse_btn, "folder", "text_primary", size=14)
        browse_btn.clicked.connect(
            lambda _checked=False, key=tool_key: self._browse_override(key)
        )

        reset_btn = QPushButton()
        reset_btn.setProperty("variant", "subtle")
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_btn.setVisible(False)
        reset_btn.clicked.connect(
            lambda _checked=False, key=tool_key: self._reset_override(key)
        )

        top_row.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
        top_row.addLayout(info_column, 1)
        top_row.addWidget(download_btn)
        top_row.addWidget(browse_btn)
        top_row.addWidget(reset_btn)
        panel_layout.addLayout(top_row)

        progress_bar = QProgressBar()
        progress_bar.setRange(0, 100)
        progress_bar.setVisible(False)
        progress_label = QLabel()
        progress_label.setProperty("role", "monoMuted")
        progress_label.setVisible(False)
        panel_layout.addWidget(progress_bar)
        panel_layout.addWidget(progress_label)

        url_row_widgets = None
        if tool_key == "lpmake":
            url_row = QHBoxLayout()
            url_row.setSpacing(8)
            url_label = QLabel()
            url_label.setProperty("role", "metaKey")
            url_edit = QLineEdit(self.config_store.settings.lpmake_download_url)
            url_edit.setProperty("mono", True)
            url_save_btn = QPushButton()
            url_save_btn.setProperty("variant", "subtle")
            url_save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            url_save_btn.clicked.connect(self._save_lpmake_url)
            url_row.addWidget(url_label)
            url_row.addWidget(url_edit, 1)
            url_row.addWidget(url_save_btn)
            panel_layout.addLayout(url_row)
            url_row_widgets = (url_label, url_edit, url_save_btn)

        self._rows[tool_key] = {
            "status_pill": status_pill,
            "custom_pill": custom_pill,
            "req_lbl": requirement_label,
            "path_lbl": path_label,
            "dl_btn": download_btn,
            "browse_btn": browse_btn,
            "reset_btn": reset_btn,
            "prog_bar": progress_bar,
            "prog_lbl": progress_label,
            "url_widgets": url_row_widgets,
        }
        return panel

    def _build_drivers_panel(self) -> QFrame:
        """Dựng thẻ kiểm tra và cài đặt Driver USB Qualcomm / MediaTek / Google trên Windows."""
        drivers_panel = QFrame()
        drivers_panel.setProperty("panel", True)
        apply_card_shadow(drivers_panel, blur=16, y_offset=4)
        panel_layout = QVBoxLayout(drivers_panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        icon_label = QLabel()
        icon_label.setFixedSize(36, 36)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setProperty("iconBadge", "accent")
        set_themed_pixmap(icon_label, "usb", "accent", size=17)

        info_column = QVBoxLayout()
        info_column.setSpacing(3)
        self._drv_title_lbl = QLabel()
        self._drv_title_lbl.setProperty("role", "sectionTitle")
        self._drv_desc_lbl = QLabel()
        self._drv_desc_lbl.setProperty("role", "muted")
        self._drv_desc_lbl.setWordWrap(True)
        info_column.addWidget(self._drv_title_lbl)
        info_column.addWidget(self._drv_desc_lbl)

        self._drv_check_btn = QPushButton()
        self._drv_check_btn.setProperty("variant", "subtle")
        self._drv_check_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._drv_check_btn, "refresh", "text_secondary", size=13)
        self._drv_check_btn.clicked.connect(self.check_drivers_requested.emit)

        self._drv_install_btn = QPushButton()
        self._drv_install_btn.setProperty("variant", "primary")
        self._drv_install_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._drv_install_btn, "download", "accent_on", size=13)
        self._drv_install_btn.clicked.connect(self.install_drivers_requested.emit)

        self._drv_update_btn = QPushButton()
        self._drv_update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._drv_update_btn, "external_link", "text_primary", size=13)
        self._drv_update_btn.clicked.connect(self.open_driver_url_requested.emit)

        top_row.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
        top_row.addLayout(info_column, 1)
        top_row.addWidget(self._drv_check_btn)
        top_row.addWidget(self._drv_install_btn)
        top_row.addWidget(self._drv_update_btn)
        panel_layout.addLayout(top_row)

        pills_row = QHBoxLayout()
        pills_row.setSpacing(8)
        self._qcom_pill = StatusPill("", "neutral", "info")
        self._mtk_pill = StatusPill("", "neutral", "info")
        self._google_pill = StatusPill("", "neutral", "info")
        pills_row.addWidget(self._qcom_pill)
        pills_row.addWidget(self._mtk_pill)
        pills_row.addWidget(self._google_pill)
        pills_row.addStretch(1)
        panel_layout.addLayout(pills_row)

        self._drv_local_lbl = QLabel()
        self._drv_local_lbl.setProperty("role", "monoMuted")
        self._drv_local_lbl.setWordWrap(True)
        panel_layout.addWidget(self._drv_local_lbl)
        return drivers_panel

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._log_console.retranslate()
        self._rescan_btn.setText(translate("tools.toolbar_rescan"))
        self._download_all_btn.setText(translate("tools.toolbar_download_all"))
        self._import_sys_btn.setText(translate("tools.toolbar_import_system"))
        self._cancel_dl_btn.setText(translate("common.cancel"))

        for tool_key, widgets in self._rows.items():
            widgets["dl_btn"].setText(translate("tools.download_btn"))
            widgets["browse_btn"].setText(translate("tools.override_btn"))
            widgets["reset_btn"].setText(translate("tools.reset_override"))
            widgets["custom_pill"].set_state(translate("tools.custom_badge"), "info")
            requirement_key = TOOL_REQUIREMENT_LOCALE_KEYS.get(
                tool_key, "tools.required_core"
            )
            widgets["req_lbl"].setText(translate(requirement_key))
            if widgets["url_widgets"]:
                url_label, _, url_save_btn = widgets["url_widgets"]
                url_label.setText(translate("tools.lpmake_url_label"))
                url_save_btn.setText(translate("tools.lpmake_url_save"))

        self._drv_title_lbl.setText(translate("drivers.section_title"))
        self._drv_desc_lbl.setText(translate("drivers.section_desc"))
        self._drv_check_btn.setText(translate("drivers.check_btn"))
        self._drv_install_btn.setText(escape_btn_text(translate("drivers.install_btn")))
        self._drv_update_btn.setText(escape_btn_text(translate("drivers.update_btn")))

        self._render_statuses()
        self._render_driver_status()

    def append_log(self, level: str, message: str) -> None:
        self._log_console.append_log(level, message)

    def set_driver_status(self, result: Optional[DriverCheckResult]) -> None:
        self._driver_status = result
        self._render_driver_status()

    def set_driver_busy(self, busy: bool) -> None:
        self._driver_busy = busy
        self._drv_check_btn.setEnabled(not busy)
        self._drv_install_btn.setEnabled(not busy)

    def _set_driver_pill(
        self,
        pill: StatusPill,
        label_key: str,
        installed: bool,
        installed_tone: str = "success",
        missing_tone: str = "warning",
        missing_icon: str = "alert_triangle",
    ) -> None:
        translate = self.i18n.t
        if installed:
            pill.set_state(
                f"{translate(label_key)}: {translate('drivers.installed')}",
                installed_tone,
                "check_circle",
            )
        else:
            pill.set_state(
                f"{translate(label_key)}: {translate('drivers.not_installed')}",
                missing_tone,
                missing_icon,
            )

    def _render_driver_status(self) -> None:
        translate = self.i18n.t
        status = self._driver_status
        if status is None:
            checking_text = translate("drivers.checking")
            self._qcom_pill.set_state(
                f"{translate('drivers.qcom_label')}: {checking_text}", "neutral", "refresh"
            )
            self._mtk_pill.set_state(
                f"{translate('drivers.mtk_label')}: {checking_text}", "neutral", "refresh"
            )
            self._google_pill.set_state(
                f"{translate('drivers.google_label')}: {checking_text}", "neutral", "refresh"
            )
            self._drv_local_lbl.setText("")
            return

        self._set_driver_pill(self._qcom_pill, "drivers.qcom_label", status.qualcomm_installed)
        self._set_driver_pill(self._mtk_pill, "drivers.mtk_label", status.mediatek_installed)
        self._set_driver_pill(
            self._google_pill,
            "drivers.google_label",
            status.google_fastboot_installed,
            installed_tone="info",
            missing_tone="neutral",
            missing_icon="info",
        )

        local_count = len(status.local_inf_files) + len(status.local_installers)
        if status.local_package_available:
            self._drv_local_lbl.setText(
                translate(
                    "drivers.local_ready",
                    count=local_count,
                    path=str(status.local_drivers_dir),
                )
            )
        else:
            self._drv_local_lbl.setText(translate("drivers.local_missing"))

    def sync_urls_from_settings(self) -> None:
        url_widgets = self._rows["lpmake"]["url_widgets"]
        if url_widgets:
            url_widgets[1].setText(self.config_store.settings.lpmake_download_url)

    def is_busy(self) -> bool:
        return bool(self._download_worker and self._download_worker.isRunning())

    def cancel_active_jobs(self) -> None:
        self._cancel_downloads()

    def refresh_statuses(self, probe_versions: bool = False) -> Dict[str, ToolStatus]:
        self._statuses = self.tool_manager.get_all_statuses(probe_versions=probe_versions)
        self._render_statuses()
        self.tools_updated.emit(self._statuses)
        return self._statuses

    def _render_statuses(self) -> None:
        translate = self.i18n.t
        missing_any = False
        for tool_key, status in self._statuses.items():
            row_widgets = self._rows[tool_key]
            if status.found:
                row_widgets["status_pill"].set_state(
                    translate("common.ready"), "success", "check_circle"
                )
                detail = str(status.path)
                if status.version_info:
                    detail += f"  ({status.version_info})"
                row_widgets["path_lbl"].setText(detail)
            else:
                missing_any = True
                is_optional = tool_key in OPTIONAL_TOOL_KEYS
                row_widgets["status_pill"].set_state(
                    translate("common.missing"),
                    "warning" if is_optional else "danger",
                    "alert_triangle" if is_optional else "x_circle",
                )
                if status.path and status.missing_files:
                    row_widgets["path_lbl"].setText(
                        f"{status.path} — {translate('tools.missing_files', files=', '.join(status.missing_files))}"
                    )
                else:
                    row_widgets["path_lbl"].setText(translate("tools.path_missing"))

            row_widgets["custom_pill"].setVisible(status.is_custom_override)
            row_widgets["reset_btn"].setVisible(status.is_custom_override)

        self._download_all_btn.setEnabled(missing_any and not self.is_busy())

        # Gợi ý nhập nhanh nếu thiếu platform-tools trong ./bin/ nhưng hệ thống đã có sẵn trên PATH
        pt_missing = not self._statuses.get(
            "platform_tools", ToolStatus("platform_tools", "", False)
        ).found
        system_pt_dir = (
            self.tool_manager.find_system_platform_tools_dir() if pt_missing else None
        )
        self._import_sys_btn.setVisible(bool(pt_missing and system_pt_dir))

    def _save_lpmake_url(self) -> None:
        url_widgets = self._rows["lpmake"]["url_widgets"]
        if not url_widgets:
            return
        new_url = url_widgets[1].text().strip()
        self.config_store.settings.lpmake_download_url = new_url
        self.config_store.save()
        self._log_console.append_log("OK", f"Saved lpmake download URL: {new_url}")

    def _import_system_platform_tools(self) -> None:
        try:
            dest_dir = self.tool_manager.import_system_platform_tools()
            self._log_console.append_log("OK", f"Imported system Platform-Tools -> {dest_dir}")
            self.refresh_statuses(probe_versions=True)
        except Exception as exc:
            self._log_console.append_log("ERROR", str(exc))

    def _browse_override(self, tool_key: str) -> None:
        if tool_key == "platform_tools":
            hint = "fastboot.exe & DLLs" if IS_WINDOWS else "fastboot & adb"
            selected_folder = QFileDialog.getExistingDirectory(
                self, f"Select platform-tools folder (containing {hint})"
            )
            if selected_folder:
                self.config_store.settings.platform_tools_override = selected_folder
                self.config_store.save()
                self._log_console.append_log(
                    "INFO", f"Custom Platform-Tools path set: {selected_folder}"
                )
                self.refresh_statuses(probe_versions=True)
        elif tool_key == "scrcpy":
            selected_folder = QFileDialog.getExistingDirectory(
                self, f"Select scrcpy folder (containing {SCRCPY_BIN} & scrcpy-server)"
            )
            if selected_folder:
                self.config_store.settings.scrcpy_override = selected_folder
                self.config_store.save()
                self._log_console.append_log("INFO", f"Custom Scrcpy path set: {selected_folder}")
                self.refresh_statuses(probe_versions=True)
        else:
            exe_label = PAYLOAD_DUMPER_BIN if tool_key == "payload_dumper" else LPMAKE_BIN
            file_filter = (
                "Windows Executable (*.exe);;All Files (*.*)" if IS_WINDOWS else "All Files (*)"
            )
            selected_file, _ = QFileDialog.getOpenFileName(
                self, f"Select {exe_label}", "", file_filter
            )
            if selected_file:
                setting_attr = TOOL_OVERRIDE_SETTING_ATTRS[tool_key]
                setattr(self.config_store.settings, setting_attr, selected_file)
                self.config_store.save()
                self._log_console.append_log(
                    "INFO", f"Custom {exe_label} path set: {selected_file}"
                )
                self.refresh_statuses(probe_versions=True)

    def _reset_override(self, tool_key: str) -> None:
        setting_attr = TOOL_OVERRIDE_SETTING_ATTRS.get(tool_key)
        if setting_attr:
            setattr(self.config_store.settings, setting_attr, "")
        self.config_store.save()
        self._log_console.append_log("INFO", f"Reset custom path override for {tool_key}.")
        self.refresh_statuses(probe_versions=True)

    def _download_all_missing(self) -> None:
        missing_keys = [key for key, status in self._statuses.items() if not status.found]
        if missing_keys:
            self._start_download(missing_keys)

    def _start_download(self, keys: List[str]) -> None:
        if self.is_busy():
            return
        self._save_lpmake_url()
        self._set_downloading_ui(True, keys)

        worker = ToolDownloadWorker(self.tool_manager, keys, self)
        worker.progress.connect(self._on_dl_progress)
        worker.log_message.connect(self._log_console.append_log)
        worker.tool_finished.connect(self._on_tool_finished)
        worker.all_finished.connect(self._on_all_finished)
        self._download_worker = worker
        worker.start()

    def _cancel_downloads(self) -> None:
        if self._download_worker and self._download_worker.isRunning():
            self._cancel_dl_btn.setEnabled(False)
            self._download_worker.cancel()

    def _set_downloading_ui(self, active: bool, keys: Optional[List[str]] = None) -> None:
        self._download_all_btn.setEnabled(not active)
        self._rescan_btn.setEnabled(not active)
        self._cancel_dl_btn.setVisible(active)
        self._cancel_dl_btn.setEnabled(active)
        for tool_key, row_widgets in self._rows.items():
            row_widgets["dl_btn"].setEnabled(not active)
            row_widgets["browse_btn"].setEnabled(not active)
            if active and keys and tool_key in keys:
                row_widgets["prog_bar"].setRange(0, 0)
                row_widgets["prog_bar"].setVisible(True)
                row_widgets["prog_lbl"].setText(
                    self.i18n.t("tools.download_started", tool=tool_key)
                )
                row_widgets["prog_lbl"].setVisible(True)
            elif not active:
                row_widgets["prog_bar"].setVisible(False)
                row_widgets["prog_lbl"].setVisible(False)

    def _on_dl_progress(self, tool_key: str, downloaded: int, total: int, status: str) -> None:
        row_widgets = self._rows.get(tool_key)
        if not row_widgets:
            return
        if total > 0:
            row_widgets["prog_bar"].setRange(0, 100)
            percent = min(100, int((downloaded / total) * 100))
            row_widgets["prog_bar"].setValue(percent)
            row_widgets["prog_lbl"].setText(
                f"{status}: {format_bytes(downloaded)} / {format_bytes(total)} ({percent}%)"
            )
        else:
            row_widgets["prog_bar"].setRange(0, 0)
            row_widgets["prog_lbl"].setText(f"{status}: {format_bytes(downloaded)}")

    def _on_tool_finished(self, tool_key: str, ok: bool, detail: str) -> None:
        row_widgets = self._rows.get(tool_key)
        if row_widgets:
            row_widgets["prog_bar"].setVisible(False)
            row_widgets["prog_lbl"].setVisible(False)
        if ok:
            self._log_console.append_log("OK", self.i18n.t("tools.download_ok", tool=tool_key))
        else:
            self._log_console.append_log(
                "ERROR", self.i18n.t("tools.download_failed", tool=tool_key, detail=detail)
            )

    def _on_all_finished(self, _all_ok: bool) -> None:
        self._set_downloading_ui(False)
        self.refresh_statuses(probe_versions=True)
