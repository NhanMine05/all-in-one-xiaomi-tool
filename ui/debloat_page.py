"""Trang Xóa App Rác ADB (Xiaomi Debloater): gỡ bloatware tự động an toàn, chọn thủ công và khôi phục."""

from __future__ import annotations

from typing import Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.debloater import (
    AdbDebloatWorker,
    AdbPackageScanWorker,
    AppCategory,
    InstalledAppInfo,
)
from core.device_manager import DeviceStateStore
from core.i18n import I18nManager
from core.models import DeviceInfo
from core.tool_manager import ToolManager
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

FILTER_MODES = ("all", "safe_bloat", "optional", "user", "system", "uninstalled")
FILTER_LOCALE_KEYS = {
    "all": "debloat.filter_all",
    "safe_bloat": "debloat.filter_bloat",
    "optional": "debloat.filter_optional",
    "user": "debloat.filter_user",
    "system": "debloat.filter_system",
    "uninstalled": "debloat.filter_uninstalled",
}
APP_TABLE_ROW_HEIGHT = 30
APP_COL_WIDTHS = (78, None, None, 158)
WORKER_JOIN_WAIT_MS = 500
PKG_PREVIEW_LIMIT = 12
MONO_FONT_FAMILY = "Cascadia Mono"
MONO_FONT_SIZE = 9


class DebloatPage(QWidget):
    """Quét danh sách ứng dụng qua ADB để gỡ bloatware Xiaomi an toàn và khôi phục khi cần."""

    request_device_read = Signal()
    request_reboot_to_system = Signal()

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

        self._device_info: Optional[DeviceInfo] = (
            device_store.device_info if device_store else None
        )
        self._apps: List[InstalledAppInfo] = []
        self._apps_by_pkg: Dict[str, InstalledAppInfo] = {}
        self._selected_pkgs: Dict[str, bool] = {}
        self._filter_mode: str = "all"
        # Cờ chặn phản hồi itemChanged khi đồng bộ hàng loạt checkbox
        self._populating_table: bool = False
        self._last_scanned_serial: str = ""

        self._scan_worker: Optional[AdbPackageScanWorker] = None
        self._debloat_worker: Optional[AdbDebloatWorker] = None

        self._build_ui()
        if self.device_store is not None:
            self.device_store.device_changed.connect(self.set_device_info)
            self.device_store.reading_changed.connect(self._on_device_reading_changed)
        self.retranslate()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 14, 16, 14)
        root_layout.setSpacing(10)

        main_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.setChildrenCollapsible(False)

        top_widget = QWidget()
        top_layout = QVBoxLayout(top_widget)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(10)
        top_layout.addWidget(self._build_device_panel())
        top_layout.addWidget(self._build_apps_table_panel(), 1)

        self._log_console = LogConsole(self.i18n, "debloat.log_section")

        main_splitter.addWidget(top_widget)
        main_splitter.addWidget(self._log_console)
        main_splitter.setStretchFactor(0, 74)
        main_splitter.setStretchFactor(1, 26)
        root_layout.addWidget(main_splitter, 1)

        self._set_filter_mode("all")

    def _build_device_panel(self) -> QFrame:
        """Dựng thẻ trạng thái thiết bị ADB, nút Quét lại và nút Xóa rác tự động."""
        device_panel = QFrame()
        device_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(device_panel)
        panel_layout.setContentsMargins(14, 10, 14, 10)
        panel_layout.setSpacing(8)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        header_icon = QLabel()
        set_themed_pixmap(header_icon, "sparkles", "accent", size=16)
        self._dev_title_lbl = QLabel()
        self._dev_title_lbl.setProperty("role", "sectionTitle")
        self._adb_pill = StatusPill("", "neutral", "smartphone")

        self._scan_btn = QPushButton()
        self._scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._scan_btn, "refresh", "text_primary", size=14)
        self._scan_btn.clicked.connect(self.scan_packages)

        self._auto_debloat_btn = QPushButton()
        self._auto_debloat_btn.setProperty("variant", "primary")
        self._auto_debloat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._auto_debloat_btn, "sparkles", "accent_on", size=14)
        self._auto_debloat_btn.clicked.connect(self._on_auto_debloat_clicked)

        header_row.addWidget(header_icon)
        header_row.addWidget(self._dev_title_lbl, 1)
        header_row.addWidget(self._adb_pill)
        header_row.addWidget(self._scan_btn)
        header_row.addWidget(self._auto_debloat_btn)
        panel_layout.addLayout(header_row)

        detail_row = QHBoxLayout()
        detail_row.setSpacing(10)
        self._dev_detail_lbl = QLabel()
        self._dev_detail_lbl.setProperty("role", "monoMuted")
        self._dev_detail_lbl.setWordWrap(True)

        self._reboot_sys_btn = QPushButton()
        self._reboot_sys_btn.setProperty("variant", "subtle")
        self._reboot_sys_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._reboot_sys_btn, "power", "success_fg", size=13)
        self._reboot_sys_btn.setVisible(False)
        self._reboot_sys_btn.clicked.connect(self.request_reboot_to_system.emit)

        detail_row.addWidget(self._dev_detail_lbl, 1)
        detail_row.addWidget(self._reboot_sys_btn)
        panel_layout.addLayout(detail_row)

        self._notice_banner = AlertBanner("warning", "", "")
        self._notice_banner.setVisible(False)
        panel_layout.addWidget(self._notice_banner)
        return device_panel

    def _build_apps_table_panel(self) -> QFrame:
        """Dựng thẻ lọc ứng dụng, bảng danh sách gói cài đặt và thanh hành động gỡ/khôi phục."""
        table_panel = QFrame()
        table_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(table_panel)
        panel_layout.setContentsMargins(14, 10, 14, 10)
        panel_layout.setSpacing(8)

        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        self._search_input = QLineEdit()
        self._search_input.setClearButtonEnabled(True)
        self._search_input.textChanged.connect(self._apply_table_filter)

        self._select_bloat_btn = QPushButton()
        self._select_bloat_btn.setProperty("variant", "subtle")
        self._select_bloat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._select_bloat_btn, "sparkles", "accent", size=13)
        self._select_bloat_btn.clicked.connect(self._select_safe_bloat_only)

        search_row.addWidget(self._search_input, 1)
        search_row.addWidget(self._select_bloat_btn)
        panel_layout.addLayout(search_row)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        self._filter_chips: Dict[str, QPushButton] = {}
        for mode in FILTER_MODES:
            chip_button = QPushButton()
            chip_button.setProperty("chip", True)
            chip_button.setCursor(Qt.CursorShape.PointingHandCursor)
            chip_button.clicked.connect(
                lambda _checked=False, target_mode=mode: self._set_filter_mode(target_mode)
            )
            chips_row.addWidget(chip_button)
            self._filter_chips[mode] = chip_button
        chips_row.addStretch(1)
        panel_layout.addLayout(chips_row)

        summary_row = QHBoxLayout()
        summary_row.setSpacing(6)
        self._summary_lbl = QLabel()
        self._summary_lbl.setProperty("role", "monoMuted")
        self._summary_lbl.setWordWrap(True)

        self._sel_all_btn = QPushButton()
        self._sel_all_btn.setProperty("variant", "subtle")
        self._sel_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sel_all_btn.clicked.connect(lambda: self._set_visible_checked(True))

        self._sel_none_btn = QPushButton()
        self._sel_none_btn.setProperty("variant", "subtle")
        self._sel_none_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sel_none_btn.clicked.connect(lambda: self._set_visible_checked(False))

        summary_row.addWidget(self._summary_lbl, 1)
        summary_row.addWidget(self._sel_all_btn)
        summary_row.addWidget(self._sel_none_btn)
        panel_layout.addLayout(summary_row)

        self._table = QTableWidget(0, 4)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(APP_TABLE_ROW_HEIGHT)
        self._table.setShowGrid(False)
        self._table.itemChanged.connect(self._on_table_item_changed)

        self._header_view = CheckableHeaderView(0, self._table)
        self._header_view.toggled_all.connect(self._set_visible_checked)
        self._table.setHorizontalHeader(self._header_view)
        for col_idx, fixed_width in enumerate(APP_COL_WIDTHS):
            if fixed_width is None:
                self._header_view.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Stretch)
            else:
                self._header_view.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Fixed)
                self._table.setColumnWidth(col_idx, fixed_width)

        panel_layout.addWidget(self._table, 1)
        panel_layout.addLayout(self._build_action_bar())
        return table_panel

    def _build_action_bar(self) -> QHBoxLayout:
        """Dựng thanh tiến độ cùng nút Gỡ cài đặt / Khôi phục / Hủy."""
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._status_lbl = QLabel()
        self._status_lbl.setProperty("role", "secondary")
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFixedWidth(180)
        self._progress_bar.setVisible(False)

        self._uninstall_btn = QPushButton()
        self._uninstall_btn.setProperty("variant", "danger")
        self._uninstall_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._uninstall_btn, "trash", "danger_btn_on", size=14)
        self._uninstall_btn.clicked.connect(self._on_manual_uninstall_clicked)

        self._restore_btn = QPushButton()
        self._restore_btn.setProperty("variant", "primary")
        self._restore_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._restore_btn, "rotate_ccw", "accent_on", size=14)
        self._restore_btn.setVisible(False)
        self._restore_btn.clicked.connect(self._on_restore_clicked)

        self._cancel_btn = QPushButton()
        self._cancel_btn.setProperty("variant", "danger")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._cancel_btn, "square", "danger_btn_on", size=13)
        self._cancel_btn.setVisible(False)
        self._cancel_btn.clicked.connect(self.cancel_active_jobs)

        action_row.addWidget(self._status_lbl, 1)
        action_row.addWidget(self._progress_bar)
        action_row.addWidget(self._uninstall_btn)
        action_row.addWidget(self._restore_btn)
        action_row.addWidget(self._cancel_btn)
        return action_row

    def is_busy(self) -> bool:
        return bool(
            (self._scan_worker and self._scan_worker.isRunning())
            or (self._debloat_worker and self._debloat_worker.isRunning())
        )

    def cancel_active_jobs(self) -> None:
        if self._debloat_worker and self._debloat_worker.isRunning():
            self._cancel_btn.setEnabled(False)
            self._debloat_worker.cancel()
        if self._scan_worker and self._scan_worker.isRunning():
            self._scan_worker.cancel()

    def _is_adb_ready(self) -> bool:
        return bool(
            self._device_info
            and self._device_info.is_adb
            and self._device_info.adb_state == "device"
        )

    def sync_from_device_store(self, auto_scan_if_empty: bool = False) -> None:
        if self.device_store is not None:
            self._device_info = self.device_store.device_info
            self._on_device_reading_changed(self.device_store.is_reading)
        self._refresh_device_ui()
        if (
            auto_scan_if_empty
            and self._is_adb_ready()
            and self._device_info
            and (not self._apps or self._last_scanned_serial != self._device_info.serial)
            and not self.is_busy()
        ):
            self.scan_packages()

    def set_device_info(self, device: Optional[DeviceInfo]) -> None:
        self._device_info = device
        self._refresh_device_ui()

    def _on_device_reading_changed(self, _reading: bool) -> None:
        self._refresh_device_ui()

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._log_console.retranslate()
        self._dev_title_lbl.setText(translate("debloat.device_section"))
        self._scan_btn.setText(translate("debloat.scan_btn"))
        self._auto_debloat_btn.setText(escape_btn_text(translate("debloat.auto_btn")))
        self._reboot_sys_btn.setText(translate("debloat.reboot_system_btn"))
        self._select_bloat_btn.setText(escape_btn_text(translate("debloat.select_bloat_btn")))
        self._search_input.setPlaceholderText(translate("debloat.search_placeholder"))
        self._sel_all_btn.setText(translate("debloat.select_visible_all"))
        self._sel_none_btn.setText(translate("debloat.select_visible_none"))
        self._cancel_btn.setText(translate("debloat.cancel_btn"))

        self._table.setHorizontalHeaderLabels(
            [
                translate("debloat.col_use"),
                translate("debloat.col_pkg"),
                translate("debloat.col_name"),
                translate("debloat.col_cat"),
            ]
        )

        if not self.is_busy():
            self._status_lbl.setText(translate("debloat.status_idle"))

        if self._apps:
            self._populate_table()
        self._refresh_filter_chip_counts()
        self._refresh_device_ui()
        self._refresh_selection_summary()

    def _refresh_device_ui(self) -> None:
        translate = self.i18n.t
        device = self._device_info
        busy = self.is_busy()

        if not device or not device.is_connected:
            self._adb_pill.set_state(translate("quick.transport_none"), "neutral", "smartphone")
            self._dev_detail_lbl.setText(translate("debloat.device_need_adb"))
            self._reboot_sys_btn.setVisible(False)
            self._notice_banner.setVisible(False)
            self._scan_btn.setEnabled(False)
            self._auto_debloat_btn.setEnabled(False)
            self._refresh_action_buttons()
            return

        if device.is_fastboot:
            self._adb_pill.set_state(translate("quick.transport_fastboot"), "warning", "flash")
            self._dev_detail_lbl.setText(translate("debloat.device_in_fastboot"))
            self._reboot_sys_btn.setVisible(True)
            self._reboot_sys_btn.setEnabled(not busy)
            self._notice_banner.setVisible(False)
            self._scan_btn.setEnabled(False)
            self._auto_debloat_btn.setEnabled(False)
            self._refresh_action_buttons()
            return

        # Máy đang ở chế độ ADB
        self._reboot_sys_btn.setVisible(False)
        if device.adb_state != "device":
            self._adb_pill.set_state(
                f"ADB ({device.adb_state or 'unknown'})", "warning", "alert_triangle"
            )
            self._dev_detail_lbl.setText(translate("debloat.device_unauth"))
            self._notice_banner.set_content(
                "warning", translate("common.warning"), translate("debloat.device_unauth")
            )
            self._notice_banner.setVisible(True)
            self._scan_btn.setEnabled(False)
            self._auto_debloat_btn.setEnabled(False)
            self._refresh_action_buttons()
            return

        self._notice_banner.setVisible(False)
        self._adb_pill.set_state("ADB Ready", "success", "check_circle")
        self._dev_detail_lbl.setText(
            translate(
                "debloat.device_ready",
                device=device.product or translate("common.unknown"),
                model=device.model or "—",
                serial=device.serial,
                android=device.android_version or "?",
            )
        )
        self._scan_btn.setEnabled(not busy)
        has_safe_bloat = any(
            not app.is_uninstalled and app.category == AppCategory.SAFE_BLOAT
            for app in self._apps
        )
        self._auto_debloat_btn.setEnabled((not busy) and has_safe_bloat)
        self._refresh_action_buttons()

    # ================= QUÉT & HIỂN THỊ BẢNG ỨNG DỤNG =================
    def scan_packages(self) -> None:
        if self.is_busy():
            return
        if not self._is_adb_ready() or not self._device_info:
            self.request_device_read.emit()
            return

        adb_exe = self.tool_manager.resolve_adb_exe()
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setVisible(True)
        self._status_lbl.setText(self.i18n.t("debloat.scanning"))

        worker = AdbPackageScanWorker(adb_exe, self._device_info.serial, self)
        worker.log_message.connect(self._log_console.append_log)
        worker.finished_ok.connect(self._on_scan_ok)
        worker.failed.connect(self._on_scan_failed)
        worker.finished.connect(worker.deleteLater)
        self._scan_worker = worker
        worker.start()
        self._set_busy_ui(True)

    def _on_scan_ok(self, apps: List[InstalledAppInfo]) -> None:
        if self._scan_worker is not None:
            self._scan_worker.wait(WORKER_JOIN_WAIT_MS)
            self._scan_worker = None
        self._set_busy_ui(False)
        self._progress_bar.setVisible(False)
        self._apps = list(apps)
        self._apps_by_pkg = {app.package_name: app for app in apps}
        self._selected_pkgs = {app.package_name: False for app in apps}
        if self._device_info:
            self._last_scanned_serial = self._device_info.serial
        self._populate_table()
        self._refresh_filter_chip_counts()
        self._refresh_device_ui()
        self._status_lbl.setText(self.i18n.t("debloat.status_idle"))

    def _on_scan_failed(self, error_message: str) -> None:
        if self._scan_worker is not None:
            self._scan_worker.wait(WORKER_JOIN_WAIT_MS)
            self._scan_worker = None
        self._set_busy_ui(False)
        self._progress_bar.setVisible(False)
        self._notice_banner.set_content("danger", self.i18n.t("common.error"), error_message)
        self._notice_banner.setVisible(True)
        self._status_lbl.setText(error_message)

    def _category_display(self, app: InstalledAppInfo) -> tuple[str, str]:
        translate = self.i18n.t
        if app.is_uninstalled:
            return translate("debloat.cat_uninstalled"), T.text_muted
        category_styles = {
            AppCategory.SAFE_BLOAT: (translate("debloat.cat_safe_bloat"), T.accent_soft_fg),
            AppCategory.OPTIONAL_MIUI: (translate("debloat.cat_optional"), T.info_fg),
            AppCategory.USER_APP: (translate("debloat.cat_user"), T.success_fg),
            AppCategory.SYSTEM_OTHER: (translate("debloat.cat_system"), T.text_secondary),
            AppCategory.CRITICAL: (translate("debloat.cat_critical"), T.danger_fg),
        }
        return category_styles.get(app.category, (translate("debloat.cat_system"), T.text_secondary))

    def _populate_table(self) -> None:
        self._populating_table = True
        try:
            self._table.setRowCount(len(self._apps))
            mono_font = QFont(MONO_FONT_FAMILY, MONO_FONT_SIZE)
            mono_font.setStyleHint(QFont.StyleHint.Monospace)
            lang = self.i18n.language

            for row_idx, app in enumerate(self._apps):
                check_item = QTableWidgetItem()
                check_item.setFlags(
                    Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                )
                is_checked = self._selected_pkgs.get(app.package_name, False)
                check_item.setCheckState(
                    Qt.CheckState.Checked if is_checked else Qt.CheckState.Unchecked
                )
                check_item.setData(Qt.ItemDataRole.UserRole, app.package_name)

                package_item = QTableWidgetItem(app.package_name)
                package_item.setFont(mono_font)

                description_item = QTableWidgetItem(app.display_label(lang))

                category_label, category_color = self._category_display(app)
                category_item = QTableWidgetItem(category_label)
                category_item.setForeground(QColor(category_color))
                if app.category == AppCategory.CRITICAL and not app.is_uninstalled:
                    bold_font = QFont(category_item.font())
                    bold_font.setBold(True)
                    category_item.setFont(bold_font)

                self._table.setItem(row_idx, 0, check_item)
                self._table.setItem(row_idx, 1, package_item)
                self._table.setItem(row_idx, 2, description_item)
                self._table.setItem(row_idx, 3, category_item)
        finally:
            self._populating_table = False

        self._apply_table_filter()

    def _set_filter_mode(self, mode: str) -> None:
        self._filter_mode = mode
        for chip_mode, chip_button in self._filter_chips.items():
            set_dynamic_prop(chip_button, "active", chip_mode == mode)
        # Xóa lựa chọn chéo khi chuyển giữa danh sách đang cài và danh sách đã gỡ (khôi phục)
        want_uninstalled = mode == "uninstalled"
        for pkg_name, app in self._apps_by_pkg.items():
            if app.is_uninstalled != want_uninstalled:
                self._selected_pkgs[pkg_name] = False
        self._sync_selection_to_rows()
        self._apply_table_filter()

    def _matches_filter(self, app: InstalledAppInfo, query: str) -> bool:
        if self._filter_mode == "uninstalled":
            if not app.is_uninstalled:
                return False
        else:
            if app.is_uninstalled:
                return False
            if self._filter_mode == "safe_bloat" and app.category != AppCategory.SAFE_BLOAT:
                return False
            if self._filter_mode == "optional" and app.category != AppCategory.OPTIONAL_MIUI:
                return False
            if self._filter_mode == "user" and app.category != AppCategory.USER_APP:
                return False
            if self._filter_mode == "system" and app.category not in (
                AppCategory.SYSTEM_OTHER,
                AppCategory.CRITICAL,
            ):
                return False

        if query:
            searchable = f"{app.package_name} {app.label_vi} {app.label_en}".lower()
            if query not in searchable:
                return False
        return True

    def _apply_table_filter(self) -> None:
        search_query = self._search_input.text().strip().lower()
        for row_idx, app in enumerate(self._apps):
            self._table.setRowHidden(row_idx, not self._matches_filter(app, search_query))
        self._update_header_check_state()
        self._refresh_selection_summary()
        self._refresh_action_buttons()

    def _refresh_filter_chip_counts(self) -> None:
        translate = self.i18n.t
        active_apps = [app for app in self._apps if not app.is_uninstalled]
        counts = {
            "all": len(active_apps),
            "safe_bloat": sum(1 for app in active_apps if app.category == AppCategory.SAFE_BLOAT),
            "optional": sum(
                1 for app in active_apps if app.category == AppCategory.OPTIONAL_MIUI
            ),
            "user": sum(1 for app in active_apps if app.category == AppCategory.USER_APP),
            "system": sum(
                1
                for app in active_apps
                if app.category in (AppCategory.SYSTEM_OTHER, AppCategory.CRITICAL)
            ),
            "uninstalled": sum(1 for app in self._apps if app.is_uninstalled),
        }
        for mode, chip_button in self._filter_chips.items():
            chip_button.setText(translate(FILTER_LOCALE_KEYS[mode], count=counts[mode]))

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating_table or item.column() != 0:
            return
        pkg_name = item.data(Qt.ItemDataRole.UserRole)
        if pkg_name:
            self._selected_pkgs[pkg_name] = item.checkState() == Qt.CheckState.Checked
            self._update_header_check_state()
            self._refresh_selection_summary()
            self._refresh_action_buttons()

    def _sync_selection_to_rows(self) -> None:
        self._populating_table = True
        try:
            for row_idx in range(self._table.rowCount()):
                check_item = self._table.item(row_idx, 0)
                if not check_item:
                    continue
                pkg_name = check_item.data(Qt.ItemDataRole.UserRole)
                check_item.setCheckState(
                    Qt.CheckState.Checked
                    if self._selected_pkgs.get(pkg_name, False)
                    else Qt.CheckState.Unchecked
                )
        finally:
            self._populating_table = False

    def _set_visible_checked(self, checked: bool) -> None:
        """Chọn/bỏ chọn toàn bộ dòng đang hiển thị; luôn bỏ qua gói CRITICAL để chống bootloop."""
        for row_idx in range(self._table.rowCount()):
            if self._table.isRowHidden(row_idx):
                continue
            check_item = self._table.item(row_idx, 0)
            if not check_item:
                continue
            pkg_name = check_item.data(Qt.ItemDataRole.UserRole)
            app = self._apps_by_pkg.get(pkg_name)
            if not app:
                continue
            if checked and app.category == AppCategory.CRITICAL and not app.is_uninstalled:
                # Không bao giờ tự đánh dấu gói hệ thống lõi khi bấm Chọn tất cả
                continue
            self._selected_pkgs[pkg_name] = checked
        self._sync_selection_to_rows()
        self._update_header_check_state()
        self._refresh_selection_summary()
        self._refresh_action_buttons()

    def _select_safe_bloat_only(self) -> None:
        """Chọn nhanh toàn bộ gói SAFE_BLOAT đang cài đặt và chuyển sang bộ lọc Bloatware."""
        if not self._apps:
            return
        for app in self._apps:
            self._selected_pkgs[app.package_name] = (
                (not app.is_uninstalled) and app.category == AppCategory.SAFE_BLOAT
            )
        self._set_filter_mode("safe_bloat")
        self._sync_selection_to_rows()
        self._update_header_check_state()
        self._refresh_selection_summary()
        self._refresh_action_buttons()

    def _update_header_check_state(self) -> None:
        visible_selectable: List[str] = []
        for row_idx in range(self._table.rowCount()):
            if self._table.isRowHidden(row_idx):
                continue
            check_item = self._table.item(row_idx, 0)
            if not check_item:
                continue
            pkg_name = check_item.data(Qt.ItemDataRole.UserRole)
            app = self._apps_by_pkg.get(pkg_name)
            if app and (app.is_uninstalled or app.category != AppCategory.CRITICAL):
                visible_selectable.append(pkg_name)

        if not visible_selectable:
            self._header_view.set_check_state(Qt.CheckState.Unchecked)
            return
        checked_count = sum(
            1 for pkg_name in visible_selectable if self._selected_pkgs.get(pkg_name, False)
        )
        if checked_count == 0:
            self._header_view.set_check_state(Qt.CheckState.Unchecked)
        elif checked_count == len(visible_selectable):
            self._header_view.set_check_state(Qt.CheckState.Checked)
        else:
            self._header_view.set_check_state(Qt.CheckState.PartiallyChecked)

    def _selected_packages_for_current_mode(self) -> List[str]:
        want_uninstalled = self._filter_mode == "uninstalled"
        return [
            app.package_name
            for app in self._apps
            if app.is_uninstalled == want_uninstalled
            and self._selected_pkgs.get(app.package_name, False)
        ]

    def _refresh_selection_summary(self) -> None:
        translate = self.i18n.t
        if not self._apps:
            self._summary_lbl.setText(translate("debloat.summary_empty"))
            return
        active_apps = [app for app in self._apps if not app.is_uninstalled]
        bloat_count = sum(1 for app in active_apps if app.category == AppCategory.SAFE_BLOAT)
        selected_count = len(self._selected_packages_for_current_mode())
        total_count = (
            sum(1 for app in self._apps if app.is_uninstalled)
            if self._filter_mode == "uninstalled"
            else len(active_apps)
        )
        self._summary_lbl.setText(
            translate(
                "debloat.summary_bar",
                selected=selected_count,
                total=total_count,
                bloat=bloat_count,
            )
        )

    def _refresh_action_buttons(self) -> None:
        translate = self.i18n.t
        busy = self.is_busy()
        ready = self._is_adb_ready()
        is_restore_view = self._filter_mode == "uninstalled"
        selected_count = len(self._selected_packages_for_current_mode())

        self._uninstall_btn.setVisible(not is_restore_view)
        self._restore_btn.setVisible(is_restore_view)

        self._uninstall_btn.setText(
            translate("debloat.uninstall_btn", count=selected_count)
            if selected_count > 0
            else translate("debloat.uninstall_btn_idle")
        )
        self._restore_btn.setText(
            translate("debloat.restore_btn", count=selected_count)
            if selected_count > 0
            else translate("debloat.restore_btn_idle")
        )
        self._uninstall_btn.setEnabled(ready and not busy and selected_count > 0)
        self._restore_btn.setEnabled(ready and not busy and selected_count > 0)

    # ================= GỠ TỰ ĐỘNG, GỠ THỦ CÔNG & KHÔI PHỤC =================
    def _format_pkg_preview(self, packages: List[str], limit: int = PKG_PREVIEW_LIMIT) -> str:
        lines = [f"• {pkg_name}" for pkg_name in packages[:limit]]
        if len(packages) > limit:
            lines.append(f"... (+{len(packages) - limit})")
        return "\n".join(lines)

    def _on_auto_debloat_clicked(self) -> None:
        if self.is_busy() or not self._is_adb_ready() or not self._device_info:
            return
        translate = self.i18n.t
        bloat_packages = [
            app.package_name
            for app in self._apps
            if (not app.is_uninstalled) and app.category == AppCategory.SAFE_BLOAT
        ]
        if not bloat_packages:
            QMessageBox.information(
                self, translate("common.success"), translate("debloat.no_bloat_found")
            )
            return

        answer = QMessageBox.question(
            self,
            translate("debloat.confirm_auto_title"),
            translate(
                "debloat.confirm_auto_body",
                count=len(bloat_packages),
                device=self._device_info.product or self._device_info.serial,
                preview=self._format_pkg_preview(bloat_packages),
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._start_batch_operation(bloat_packages, action="uninstall")

    def _on_manual_uninstall_clicked(self) -> None:
        if self.is_busy() or not self._is_adb_ready() or not self._device_info:
            return
        translate = self.i18n.t
        selected_packages = self._selected_packages_for_current_mode()
        if not selected_packages:
            QMessageBox.warning(
                self, translate("common.warning"), translate("debloat.no_selection")
            )
            return

        # Bật cảnh báo đỏ bổ sung nếu người dùng chủ động tích vào gói hệ thống CRITICAL
        critical_selected = [
            pkg_name
            for pkg_name in selected_packages
            if self._apps_by_pkg.get(pkg_name)
            and self._apps_by_pkg[pkg_name].category == AppCategory.CRITICAL
        ]
        if critical_selected:
            critical_answer = QMessageBox.critical(
                self,
                translate("common.warning"),
                translate(
                    "debloat.confirm_critical_warn",
                    count=len(critical_selected),
                    pkgs=", ".join(critical_selected[:5]),
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if critical_answer != QMessageBox.StandardButton.Yes:
                return

        answer = QMessageBox.question(
            self,
            translate("debloat.confirm_manual_title"),
            translate(
                "debloat.confirm_manual_body",
                count=len(selected_packages),
                device=self._device_info.product or self._device_info.serial,
                preview=self._format_pkg_preview(selected_packages),
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._start_batch_operation(selected_packages, action="uninstall")

    def _on_restore_clicked(self) -> None:
        if self.is_busy() or not self._is_adb_ready() or not self._device_info:
            return
        translate = self.i18n.t
        selected_packages = self._selected_packages_for_current_mode()
        if not selected_packages:
            QMessageBox.warning(
                self, translate("common.warning"), translate("debloat.no_selection")
            )
            return

        answer = QMessageBox.question(
            self,
            translate("debloat.confirm_restore_title"),
            translate(
                "debloat.confirm_restore_body",
                count=len(selected_packages),
                preview=self._format_pkg_preview(selected_packages),
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._start_batch_operation(selected_packages, action="restore")

    def _start_batch_operation(self, packages: List[str], action: str) -> None:
        adb_exe = self.tool_manager.resolve_adb_exe()
        if not adb_exe or not adb_exe.is_file() or not self._device_info:
            return

        self._cancel_btn.setVisible(True)
        self._cancel_btn.setEnabled(True)
        self._progress_bar.setRange(0, max(1, len(packages)))
        self._progress_bar.setValue(0)
        self._progress_bar.setVisible(True)

        worker = AdbDebloatWorker(
            adb_exe, self._device_info.serial, packages, action=action, parent=self
        )
        worker.progress_changed.connect(self._on_debloat_progress)
        worker.log_message.connect(self._log_console.append_log)
        worker.finished_summary.connect(self._on_debloat_finished)
        worker.finished.connect(worker.deleteLater)
        self._debloat_worker = worker
        worker.start()
        self._set_busy_ui(True)

    def _set_busy_ui(self, busy: bool) -> None:
        self._table.setEnabled(not busy)
        self._header_view.set_check_enabled(not busy)
        self._sel_all_btn.setEnabled(not busy)
        self._sel_none_btn.setEnabled(not busy)
        self._select_bloat_btn.setEnabled(not busy)
        self._scan_btn.setEnabled(not busy and self._is_adb_ready())
        if not busy:
            self._cancel_btn.setVisible(False)
        self._refresh_device_ui()

    def _on_debloat_progress(self, done: int, total: int, pkg_name: str) -> None:
        self._progress_bar.setRange(0, max(1, total))
        self._progress_bar.setValue(done)
        self._status_lbl.setText(
            self.i18n.t("debloat.status_working", done=done, total=total, pkg=pkg_name)
        )

    def _on_debloat_finished(self, ok_count: int, fail_count: int, action: str) -> None:
        if self._debloat_worker is not None:
            self._debloat_worker.wait(WORKER_JOIN_WAIT_MS)
            self._debloat_worker = None
        self._set_busy_ui(False)
        self._progress_bar.setVisible(False)
        locale_key = (
            "debloat.status_done_uninstall"
            if action == "uninstall"
            else "debloat.status_done_restore"
        )
        message = self.i18n.t(locale_key, ok=ok_count, fail=fail_count)
        self._status_lbl.setText(message)
        self._log_console.append_log("OK" if fail_count == 0 else "WARN", message)
        # Tự quét lại danh sách để bảng phản ánh ngay các gói vừa gỡ hoặc vừa khôi phục
        if self._is_adb_ready():
            self.scan_packages()
