"""Trang tích hợp trọn bộ K100ProMax_Tool_1.31_VI trong Xiaomi Recovery-to-Fastboot Studio.

Tổng hợp 17 mục menu chính, toàn bộ menu con [15], luồng root CVE-2026-98260 /
CVE-2026-64560, bộ chọn hồ sơ máy mở khóa mở rộng, bảng lệnh thủ công,
hướng dẫn tự cứu chấm than đỏ và tự kiểm tra toàn diện.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.device_manager import DeviceStateStore
from core.i18n import I18nManager
from core.k100_toolkit import (
    AUTHOR_INFO,
    K100DeviceStatus,
    REDBANG_GUIDE_TEXT,
    REMOTE_SUPPORT_TEXT,
    TOOL_VERSION_LABEL,
    ToolkitWorker,
    UnlockProfile,
    UnlockProfileStore,
    _timestamp,
    backup_partitions,
    capture_logcat_snapshot,
    capture_screenshot_png,
    collect_crash_bundle,
    collect_files,
    detect_k100_device,
    detect_root_manager,
    find_su_binary,
    fix_ksu_allow_shell,
    get_default_k100_root,
    get_k100_work_dir,
    get_root_mode,
    install_apk_file,
    install_ksu_apk,
    install_module_zip,
    is_dangerous_manual_command,
    launch_k100_scrcpy,
    ota_set_enabled,
    ota_status,
    record_screen_mp4,
    release_k100_processes,
    repair_adb_daemon,
    run_f10_unlock_only,
    run_f12_or_f13_init_boot,
    run_f1_auto,
    run_f1_key,
    run_f2_fake_lock_keep_data,
    run_f3_fake_lock_and_unlock,
    run_f4_fbflash_fake_wipe,
    run_f5_remove_fakelock,
    run_getroot_auto,
    run_manual_command,
    run_root_64560,
    run_root_98260,
    run_selftest,
    set_root_mode,
    unlock_adb_install_restrictions,
    wifi_adb_disconnect,
    wifi_adb_pair_and_connect,
    wifi_adb_tcpip,
    wifi_adb_usb,
)
from core.models import DeviceInfo, IS_WINDOWS
from core.tool_manager import ToolManager
from ui.toolkit_tabs import (
    build_apps_play_tab,
    build_diag_manual_tab,
    build_root_tab,
    build_unlock_tab,
    create_section_panel,
    wrap_in_scroll_area,
)
from ui.widgets import LogConsole

# Giữ alias tương thích ngược cho các helper dựng panel từng nằm trong module này
_scroll_wrap = wrap_in_scroll_area
_make_panel = create_section_panel

WORKER_CANCEL_WAIT_MS = 2000
LOG_CONSOLE_MIN_HEIGHT = 150
LOG_CONSOLE_MAX_HEIGHT = 220
APK_EXTENSIONS = (".apk", ".apks", ".xapk", ".apkm")
MODULE_EXTENSIONS = (".zip",)
ROOT_MODE_98260 = "98260"
ROOT_MODE_64560 = "64560"
BUNDLED_DRIVER_DIR = "一键安装安卓驱动_V1.0.5"
BUNDLED_DRIVER_EXE = "一键安装安卓驱动.exe"

LOG_LEVEL_MAP = {
    "info": "INFO",
    "success": "OK",
    "ok": "OK",
    "warning": "WARN",
    "warn": "WARN",
    "error": "ERROR",
    "cmd": "CMD",
}

TaskCallable = Callable[
    [Callable[[str, str], None], threading.Event], Tuple[bool, str]
]


class ToolkitPage(QWidget):
    """Trang tích hợp đầy đủ bộ công cụ K100ProMax_Tool_1.31_VI."""

    def __init__(
        self,
        i18n: I18nManager,
        tool_manager: ToolManager,
        device_store: DeviceStateStore,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.tool_manager = tool_manager
        self.device_store = device_store
        self.profile_store = UnlockProfileStore()
        self._worker: Optional[ToolkitWorker] = None
        self._active_device: Optional[DeviceInfo] = None
        self._k100_status: Optional[K100DeviceStatus] = None
        # Đánh dấu tác vụ đang chạy là quét thiết bị để tự đồng bộ dropdown sau khi xong
        self._detect_pending: bool = False

        self._build_ui()
        self._reload_device_combo()
        self._refresh_rootmode_label()

    # =================================================================
    # Khởi tạo giao diện chính (4 tab con tách sang ui/toolkit_tabs.py)
    # =================================================================
    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 12, 16, 12)
        root_layout.setSpacing(10)

        # ---- Thanh trạng thái thiết bị & bộ chọn hồ sơ máy mở khóa ----
        header_panel, header_layout = create_section_panel(
            f"K100 Pro / Pro Max Studio v{TOOL_VERSION_LABEL} ({AUTHOR_INFO})",
        )
        self._status_lbl = QLabel(
            "Thiết bị: (Chưa quét)   |   Dòng máy: -   |   Phiên bản: -   |   su: -   |   Khóa: -   |   Root mode: 98260"
        )
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setProperty("role", "accent")
        header_layout.addWidget(self._status_lbl)

        selector_grid = QGridLayout()
        selector_grid.setHorizontalSpacing(10)
        selector_grid.setVerticalSpacing(6)

        selector_grid.addWidget(QLabel("Thiết bị Unlock:"), 0, 0)
        self._device_combo = QComboBox()
        self._device_combo.currentIndexChanged.connect(self._on_device_changed)
        selector_grid.addWidget(self._device_combo, 0, 1)

        detect_btn = QPushButton("Quét thiết bị (DETECT)")
        detect_btn.setProperty("variant", "primary")
        detect_btn.clicked.connect(self._run_detect)
        selector_grid.addWidget(detect_btn, 0, 2)

        selector_grid.addWidget(QLabel("Phiên bản OS:"), 1, 0)
        self._version_combo = QComboBox()
        selector_grid.addWidget(self._version_combo, 1, 1)

        self._rootmode_lbl = QLabel("Cách lấy quyền: 98260")
        self._rootmode_lbl.setProperty("role", "secondary")
        selector_grid.addWidget(self._rootmode_lbl, 1, 2)

        header_layout.addLayout(selector_grid)

        self._profile_notes = QLabel("")
        self._profile_notes.setWordWrap(True)
        self._profile_notes.setProperty("role", "muted")
        header_layout.addWidget(self._profile_notes)
        root_layout.addWidget(header_panel)

        # ---- 4 tab con chức năng ----
        self._tabs = QTabWidget()
        self._tabs.addTab(
            wrap_in_scroll_area(build_unlock_tab(self)), "1. Mở khóa & Giả khóa"
        )
        self._tabs.addTab(
            wrap_in_scroll_area(build_root_tab(self)), "2. Root & Phân vùng"
        )
        self._tabs.addTab(
            wrap_in_scroll_area(build_apps_play_tab(self)), "3. APK, Module & Vọc máy"
        )
        self._tabs.addTab(
            wrap_in_scroll_area(build_diag_manual_tab(self)),
            "4. Tự kiểm tra, Chẩn đoán & Lệnh",
        )
        root_layout.addWidget(self._tabs, 1)

        # ---- Thanh dừng tác vụ & bảng log trực tiếp ----
        stop_row = QHBoxLayout()
        self._task_state_lbl = QLabel("Sẵn sàng")
        self._task_state_lbl.setProperty("role", "secondary")
        self._stop_btn = QPushButton("Dừng tác vụ")
        self._stop_btn.setProperty("variant", "danger")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self.cancel_active_jobs)
        stop_row.addWidget(self._task_state_lbl, 1)
        stop_row.addWidget(self._stop_btn)
        root_layout.addLayout(stop_row)

        self._log = LogConsole(self.i18n, "toolkit.log_title")
        self._log.setMinimumHeight(LOG_CONSOLE_MIN_HEIGHT)
        self._log.setMaximumHeight(LOG_CONSOLE_MAX_HEIGHT)
        root_layout.addWidget(self._log)

    # =================================================================
    # Hook công khai cho MainWindow
    # =================================================================
    def set_connected_device(self, info: Optional[DeviceInfo]) -> None:
        self._active_device = info

    def sync_from_device_store(self) -> None:
        self._active_device = self.device_store.device_info

    def is_busy(self) -> bool:
        return bool(self._worker and self._worker.isRunning())

    def cancel_active_jobs(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._emit_log("Đang gửi tín hiệu dừng tác vụ...", "WARN")
            self._worker.wait(WORKER_CANCEL_WAIT_MS)

    def retranslate(self) -> None:
        self._log.retranslate()

    # =================================================================
    # Tiện ích nội bộ & điều phối worker
    # =================================================================
    def _emit_log(self, message: str, level: str = "INFO") -> None:
        normalized_level = LOG_LEVEL_MAP.get(level.lower(), level.upper())
        self._log.append_log(normalized_level, message)

    def _k100_root(self) -> Path:
        return get_default_k100_root()

    def _resolve_binary(
        self,
        managed_path: Optional[Path],
        binary_stem: str,
        missing_title: str,
        missing_message: str,
    ) -> Optional[str]:
        """Ưu tiên dùng binary từ ToolManager, nếu thiếu sẽ dự phòng sang thư mục K100/bin."""
        if managed_path:
            return str(managed_path)
        binary_name = f"{binary_stem}.exe" if IS_WINDOWS else binary_stem
        fallback_path = self._k100_root() / "bin" / binary_name
        if fallback_path.is_file():
            return str(fallback_path)
        QMessageBox.warning(self, missing_title, missing_message)
        return None

    def _resolve_adb(self) -> Optional[str]:
        return self._resolve_binary(
            self.tool_manager.resolve_adb_exe(),
            "adb",
            "Thiếu ADB",
            "Không tìm thấy adb (cả trong Platform-Tools lẫn thư mục K100).",
        )

    def _resolve_fastboot(self) -> Optional[str]:
        return self._resolve_binary(
            self.tool_manager.resolve_fastboot_exe(),
            "fastboot",
            "Thiếu Fastboot",
            "Không tìm thấy fastboot (cả trong Platform-Tools lẫn thư mục K100).",
        )

    def _adb_serial(self) -> Optional[str]:
        if (
            self._k100_status
            and self._k100_status.transport == "adb"
            and self._k100_status.serial
        ):
            return self._k100_status.serial
        if self._active_device and self._active_device.is_adb:
            return self._active_device.serial
        return None

    def _require_profile_and_tools(
        self, need_fastboot: bool = True
    ) -> Optional[Tuple[UnlockProfile, str, str, Optional[str]]]:
        """Lấy hồ sơ máy, phiên bản OS và đường dẫn adb/fastboot; trả về None nếu thiếu."""
        profile = self._current_profile()
        os_version = self._version_combo.currentText().strip()
        adb_exe = self._resolve_adb()
        fastboot_exe = self._resolve_fastboot() if need_fastboot else None
        if not profile or not adb_exe or (need_fastboot and not fastboot_exe):
            return None
        return profile, os_version, adb_exe, fastboot_exe

    def _start_worker(self, task_label: str, task_fn: TaskCallable) -> None:
        if self.is_busy():
            QMessageBox.information(
                self,
                "Đang chạy",
                "Một tác vụ khác đang chạy, vui lòng chờ hoặc bấm Dừng tác vụ.",
            )
            return
        self._task_state_lbl.setText(f"Đang chạy: {task_label}...")
        self._stop_btn.setEnabled(True)
        self._worker = ToolkitWorker(task_fn, self)
        self._worker.log_line.connect(self._emit_log)
        self._worker.finished_task.connect(self._on_worker_done)
        self._worker.start()

    def _on_worker_done(self, ok: bool, summary: str) -> None:
        self._stop_btn.setEnabled(False)
        self._task_state_lbl.setText("Hoàn tất" if ok else "Đã dừng / Lỗi")
        if self._detect_pending:
            self._detect_pending = False
            device_status = self._k100_status
            if device_status is not None:
                self._status_lbl.setText(summary)
                if device_status.codename:
                    device_idx = self._device_combo.findData(device_status.codename)
                    if device_idx >= 0:
                        self._device_combo.setCurrentIndex(device_idx)
                if device_status.version:
                    version_idx = self._version_combo.findText(device_status.version)
                    if version_idx >= 0:
                        self._version_combo.setCurrentIndex(version_idx)
        self._emit_log(summary, "OK" if ok else "ERROR")

    def _confirm(self, title: str, body: str) -> bool:
        """Hộp thoại xác nhận mặc định nút No để tránh bấm nhầm thao tác xóa dữ liệu."""
        return (
            QMessageBox.warning(
                self,
                title,
                body,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        )

    def _refresh_rootmode_label(self) -> None:
        mode = get_root_mode(self._k100_root())
        self._rootmode_lbl.setText(f"Mode mặc định: {mode} (lưu logs/.rootmode)")

    # =================================================================
    # Quản lý danh sách hồ sơ máy mở khóa
    # =================================================================
    def _reload_device_combo(self, select_codename: Optional[str] = None) -> None:
        self._device_combo.blockSignals(True)
        self._device_combo.clear()
        target_idx = 0
        for idx, profile in enumerate(self.profile_store.profiles):
            self._device_combo.addItem(profile.display_name, profile.codename)
            if select_codename and profile.codename.lower() == select_codename.lower():
                target_idx = idx
        self._device_combo.blockSignals(False)
        if self._device_combo.count() > 0:
            self._device_combo.setCurrentIndex(target_idx)
            self._on_device_changed(target_idx)

    def _current_profile(self) -> Optional[UnlockProfile]:
        codename = self._device_combo.currentData()
        return self.profile_store.get(str(codename)) if codename else None

    def _on_device_changed(self, _idx: int) -> None:
        profile = self._current_profile()
        self._version_combo.clear()
        if not profile:
            self._profile_notes.setText("")
            return
        self._version_combo.addItems(profile.versions if profile.versions else ["default"])
        self._profile_notes.setText(
            f"Codename: {profile.codename}  |  ABL: {profile.unlock_abl}  |  "
            f"EFISP: {profile.unlock_efisp}  |  {profile.notes}"
        )

    # =================================================================
    # Quét trạng thái thiết bị (:DETECT)
    # =================================================================
    def _run_detect(self) -> None:
        adb_exe = self._resolve_adb()
        fastboot_exe = self._resolve_fastboot()
        k100_root = self._k100_root()
        self._detect_pending = True

        def task(log, _cancel_event):
            log("Đang quét thiết bị (ADB / su / SFB1 fake-lock / Fastboot)...", "INFO")
            device_status = detect_k100_device(adb_exe, fastboot_exe, k100_root)
            self._k100_status = device_status
            mode = get_root_mode(k100_root)
            summary = (
                f"Thiết bị: {device_status.serial or '(Chưa kết nối)'}  |  "
                f"Dòng máy: {device_status.codename or '-'}  |  "
                f"Phiên bản: {device_status.version or '-'}  |  "
                f"su: {device_status.su_source or 'Không'}  |  "
                f"Khóa: {device_status.lock_label}  |  Root mode: {mode}"
            )
            return bool(device_status.serial), summary

        self._start_worker("Quét thiết bị", task)

    # =================================================================
    # Tab con 1: Mở khóa & Giả khóa ([1]–[5], [10], [16])
    # =================================================================
    def _run_f1_key(self) -> None:
        context = self._require_profile_and_tools(need_fastboot=True)
        if not context:
            return
        profile, os_version, adb_exe, fastboot_exe = context
        if not self._confirm(
            "[1-2] Mở khóa chuẩn (Phím cứng)",
            f"Thực hiện quy trình đầy đủ cho {profile.display_name} ({os_version})?\nSẼ XÓA TOÀN BỘ DỮ LIỆU!",
        ):
            return
        k100_root = self._k100_root()
        self._start_worker(
            "[1-2] Mở khóa chuẩn",
            lambda log, cancel_event: run_f1_key(
                adb_exe, fastboot_exe, k100_root, profile, os_version, log, cancel_event
            ),
        )

    def _run_f1_auto(self) -> None:
        context = self._require_profile_and_tools(need_fastboot=True)
        if not context:
            return
        profile, os_version, adb_exe, fastboot_exe = context
        if not self._confirm(
            "[1-1] Mở khóa tự động",
            f"Chế độ tự động (Fastboot cam + oem unlock) cho {profile.display_name} ({os_version})?\nSẼ XÓA TOÀN BỘ DỮ LIỆU!",
        ):
            return
        k100_root = self._k100_root()
        self._start_worker(
            "[1-1] Mở khóa tự động",
            lambda log, cancel_event: run_f1_auto(
                adb_exe, fastboot_exe, k100_root, profile, os_version, log, cancel_event
            ),
        )

    def _run_f2(self) -> None:
        context = self._require_profile_and_tools(need_fastboot=False)
        if not context:
            return
        profile, os_version, adb_exe, _ = context
        if not self._confirm(
            "[2] Giả khóa + KernelSU",
            f"Ghi giả khóa (abl + efisp + init_boot KSU) cho {profile.display_name} ({os_version})?\n(Giữ dữ liệu)",
        ):
            return
        k100_root = self._k100_root()
        self._start_worker(
            "[2] Giả khóa + KSU",
            lambda log, cancel_event: run_f2_fake_lock_keep_data(
                adb_exe, k100_root, profile, os_version, log, cancel_event
            ),
        )

    def _run_f3(self) -> None:
        context = self._require_profile_and_tools(need_fastboot=True)
        if not context:
            return
        profile, os_version, adb_exe, fastboot_exe = context
        if not self._confirm(
            "[3] Giả khóa + Mở khóa",
            f"Ghi giả khóa rồi mở khóa Superfastboot cho {profile.display_name} ({os_version})?\n(Giữ dữ liệu)",
        ):
            return
        k100_root = self._k100_root()
        self._start_worker(
            "[3] Giả khóa + Mở khóa",
            lambda log, cancel_event: run_f3_fake_lock_and_unlock(
                adb_exe, fastboot_exe, k100_root, profile, os_version, log, cancel_event
            ),
        )

    def _run_f4(self) -> None:
        context = self._require_profile_and_tools(need_fastboot=True)
        if not context:
            return
        profile, os_version, adb_exe, fastboot_exe = context
        if not self._confirm(
            "[4] Cài giả khóa (Đã mở khóa)",
            f"Flash giả khóa + KernelSU qua Fastboot cho {profile.display_name} ({os_version})?\nSẼ XÓA DỮ LIỆU!",
        ):
            return
        k100_root = self._k100_root()
        self._start_worker(
            "[4] Cài giả khóa",
            lambda log, cancel_event: run_f4_fbflash_fake_wipe(
                adb_exe, fastboot_exe, k100_root, profile, os_version, log, cancel_event
            ),
        )

    def _run_f5(self) -> None:
        context = self._require_profile_and_tools(need_fastboot=True)
        if not context:
            return
        profile, os_version, adb_exe, fastboot_exe = context
        if not self._confirm(
            "[5] Gỡ giả khóa BL",
            f"Khôi phục abl gốc ({os_version}) + erase efisp + xóa dữ liệu cho {profile.display_name}?",
        ):
            return
        k100_root = self._k100_root()
        self._start_worker(
            "[5] Gỡ giả khóa",
            lambda log, cancel_event: run_f5_remove_fakelock(
                adb_exe, fastboot_exe, k100_root, profile, os_version, log, cancel_event
            ),
        )

    def _run_f10(self) -> None:
        adb_exe = self._resolve_adb()
        fastboot_exe = self._resolve_fastboot()
        if not (adb_exe and fastboot_exe):
            return
        if not self._confirm(
            "[10] Chỉ mở khóa Superfastboot",
            "Gửi flashing unlock + unlock_critical (không sửa phân vùng, giữ dữ liệu)?",
        ):
            return
        k100_root = self._k100_root()
        self._start_worker(
            "[10] Chỉ mở khóa",
            lambda log, cancel_event: run_f10_unlock_only(
                adb_exe, fastboot_exe, log, cancel_event, k100_root
            ),
        )

    def _show_redbang_guide(self) -> None:
        QMessageBox.information(self, "[16] Tự cứu lỗi Chấm than đỏ", REDBANG_GUIDE_TEXT)

    # =================================================================
    # Tab con 2: Root & Phân vùng ([8], [12], [13], [6], [15-5], [15-6])
    # =================================================================
    def _run_getroot(self, mode_override: Optional[str]) -> None:
        context = self._require_profile_and_tools(need_fastboot=False)
        if not context:
            return
        profile, os_version, adb_exe, _ = context
        k100_root = self._k100_root()
        task_label = f"[8] Lấy quyền ({mode_override or get_root_mode(k100_root)})"

        def task(log, cancel_event):
            if mode_override == ROOT_MODE_98260:
                return run_root_98260(
                    adb_exe, k100_root, profile.codename, os_version, log, cancel_event
                )
            if mode_override == ROOT_MODE_64560:
                return run_root_64560(adb_exe, k100_root, os_version, log, cancel_event)
            return run_getroot_auto(
                adb_exe, k100_root, profile.codename, os_version, log, cancel_event
            )

        self._start_worker(task_label, task)

    def _toggle_root_mode(self) -> None:
        k100_root = self._k100_root()
        current_mode = get_root_mode(k100_root)
        next_mode = (
            ROOT_MODE_64560 if current_mode == ROOT_MODE_98260 else ROOT_MODE_98260
        )
        if self._confirm(
            "[15-6] Chuyển phương thức Root",
            f"Đổi mặc định từ {current_mode} sang {next_mode}?",
        ):
            set_root_mode(k100_root, next_mode)
            self._refresh_rootmode_label()
            self._emit_log(f"Đã chuyển chế độ lấy quyền mặc định sang {next_mode}.", "OK")

    def _run_f12_f13(self, patched: bool) -> None:
        context = self._require_profile_and_tools(need_fastboot=True)
        if not context:
            return
        profile, os_version, adb_exe, fastboot_exe = context
        task_label = "[12] Root 1 chạm" if patched else "[13] Gỡ Root 1 chạm"
        if not self._confirm(
            task_label,
            f"Flash init_boot_a & init_boot_b ({os_version}) cho {profile.display_name}? (Giữ dữ liệu)",
        ):
            return
        k100_root = self._k100_root()
        self._start_worker(
            task_label,
            lambda log, cancel_event: run_f12_or_f13_init_boot(
                adb_exe, fastboot_exe, k100_root, profile, os_version, patched, log, cancel_event
            ),
        )

    def _run_backup(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        os_version = self._version_combo.currentText().strip()
        serial = self._adb_serial()

        def task(log, cancel_event):
            if not serial:
                return False, "Cần kết nối thiết bị ADB đã cấp quyền."
            su_path, _ = find_su_binary(adb_exe, serial)
            if not su_path:
                return False, "Chưa có root (su). Chạy [8] Lấy quyền trước khi sao lưu!"
            return backup_partitions(
                adb_exe, k100_root, serial, os_version, su_path, log, cancel_event
            )

        self._start_worker("[6] Sao lưu phân vùng", task)

    def _run_allow_shell(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        serial = self._adb_serial()
        self._start_worker(
            "[15-5] Sửa allow_shell",
            lambda log, _cancel_event: fix_ksu_allow_shell(adb_exe, serial, log, k100_root),
        )

    # =================================================================
    # Tab con 3: APK, Module, Scrcpy, Wireless ADB & OTA
    # =================================================================
    def _run_install_ksu_apk(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        serial = self._adb_serial()
        self._start_worker(
            "[15-8] Cài KernelSU APK",
            lambda log, _cancel_event: install_ksu_apk(adb_exe, k100_root, serial, log),
        )

    def _pick_apks(self) -> None:
        selected_files, _ = QFileDialog.getOpenFileNames(
            self, "Chọn tệp APK", "", "Android Packages (*.apk *.apks *.xapk *.apkm)"
        )
        if selected_files:
            self._run_install_apks(selected_files)

    def _pick_apk_dir(self) -> None:
        selected_folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục chứa APK")
        if selected_folder:
            self._run_install_apks([selected_folder])

    def _run_install_apks(self, raw_paths: List[str]) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        target_files = collect_files(raw_paths, APK_EXTENSIONS)
        if not target_files:
            self._emit_log("Không tìm thấy tệp APK hợp lệ.", "WARN")
            return
        serial = self._adb_serial()

        def task(log, _cancel_event):
            unlock_adb_install_restrictions(adb_exe, serial, log)
            success_count = 0
            for idx, apk_path in enumerate(target_files, 1):
                log(f"[{idx}/{len(target_files)}] Đang cài {apk_path.name}...", "INFO")
                ok, message = install_apk_file(adb_exe, apk_path, serial, log)
                if ok:
                    success_count += 1
                    log(f"Thành công: {apk_path.name}", "OK")
                else:
                    log(f"Thất bại ({apk_path.name}): {message}", "ERROR")
            return (
                success_count == len(target_files),
                f"Cài APK xong: {success_count}/{len(target_files)} thành công.",
            )

        self._start_worker("[15-9] Cài APK", task)

    def _pick_modules(self) -> None:
        selected_files, _ = QFileDialog.getOpenFileNames(
            self, "Chọn Module ZIP", "", "Module ZIP (*.zip)"
        )
        if selected_files:
            self._run_install_modules(selected_files)

    def _pick_module_dir(self) -> None:
        selected_folder = QFileDialog.getExistingDirectory(
            self, "Chọn thư mục chứa Module ZIP"
        )
        if selected_folder:
            self._run_install_modules([selected_folder])

    def _run_install_modules(self, raw_paths: List[str]) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        target_files = collect_files(raw_paths, MODULE_EXTENSIONS)
        if not target_files:
            self._emit_log("Không tìm thấy tệp .zip nào.", "WARN")
            return
        serial = self._adb_serial()

        def task(log, _cancel_event):
            root_manager, install_cmd = detect_root_manager(adb_exe, serial)
            if not root_manager or not install_cmd:
                return (
                    False,
                    "Không nhận diện được KernelSU / APatch / Magisk (cần root).",
                )
            log(f"Phát hiện trình quản lý: {root_manager} ({install_cmd})", "INFO")
            success_count = 0
            for idx, module_path in enumerate(target_files, 1):
                log(f"[{idx}/{len(target_files)}] Đang cài module {module_path.name}...", "INFO")
                ok, message = install_module_zip(adb_exe, module_path, install_cmd, serial, log)
                if ok:
                    success_count += 1
                    log(f"Thành công: {module_path.name}", "OK")
                else:
                    log(f"Thất bại ({module_path.name}): {message}", "ERROR")
            return (
                success_count == len(target_files),
                f"Cài module xong: {success_count}/{len(target_files)} thành công.",
            )

        self._start_worker("[15-10] Cài Module", task)

    def _run_scrcpy(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        scrcpy_exe = k100_root / "bin" / "scrcpy" / ("scrcpy.exe" if IS_WINDOWS else "scrcpy")
        if not scrcpy_exe.is_file():
            managed_scrcpy = self.tool_manager.resolve_scrcpy_exe()
            if managed_scrcpy:
                scrcpy_exe = managed_scrcpy
            else:
                QMessageBox.warning(
                    self,
                    "Thiếu Scrcpy",
                    "Không tìm thấy scrcpy.exe trong bin/scrcpy hoặc ToolManager.",
                )
                return
        quality = str(self._sc_quality.currentData())
        record_output_path = (
            (get_k100_work_dir(k100_root) / "_out" / f"screen_{_timestamp()}.mp4")
            if self._sc_rec.isChecked()
            else None
        )
        ok, message = launch_k100_scrcpy(
            scrcpy_exe,
            adb_exe,
            self._adb_serial(),
            quality,
            self._sc_ro.isChecked(),
            self._sc_off.isChecked(),
            record_output_path,
            self._emit_log,
        )
        self._emit_log(message, "OK" if ok else "ERROR")

    def _run_wifi_pair(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        pair_address = self._wifi_pair_addr.text()
        pair_code = self._wifi_pair_code.text()
        connect_address = self._wifi_conn_addr.text()
        if not pair_address.strip() or not pair_code.strip():
            QMessageBox.warning(
                self, "Thiếu thông tin", "Vui lòng nhập IP:Cổng ghép đôi và mã 6 số."
            )
            return
        k100_root = self._k100_root()
        self._start_worker(
            "ADB WiFi Pair",
            lambda log, _cancel_event: wifi_adb_pair_and_connect(
                adb_exe, pair_address, pair_code, connect_address, k100_root, log
            ),
        )

    def _run_wifi_tcpip(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        self._start_worker(
            "ADB TCP/IP 5555",
            lambda log, _cancel_event: wifi_adb_tcpip(
                adb_exe, self._adb_serial(), k100_root, log
            ),
        )

    def _run_wifi_disconnect(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        self._start_worker(
            "Ngắt ADB WiFi",
            lambda log, _cancel_event: wifi_adb_disconnect(adb_exe, k100_root, log),
        )

    def _run_wifi_usb(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        self._start_worker(
            "ADB về USB",
            lambda log, _cancel_event: wifi_adb_usb(
                adb_exe, self._adb_serial(), k100_root, log
            ),
        )

    def _run_screenshot(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        output_dir = get_k100_work_dir(k100_root) / "_out"
        self._start_worker(
            "Chụp màn hình",
            lambda _log, _cancel_event: capture_screenshot_png(
                adb_exe, output_dir, self._adb_serial(), k100_root
            ),
        )

    def _run_record(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        output_dir = get_k100_work_dir(k100_root) / "_out"
        duration_sec = self._rec_sec.value()
        self._start_worker(
            f"Quay màn hình {duration_sec}s",
            lambda log, _cancel_event: record_screen_mp4(
                adb_exe, output_dir, duration_sec, self._adb_serial(), k100_root, log
            ),
        )

    def _run_ota_check(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        self._start_worker(
            "Kiểm tra OTA",
            lambda _log, _cancel_event: ota_status(adb_exe, self._adb_serial(), k100_root),
        )

    def _run_ota_toggle(self, enable: bool) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        self._start_worker(
            "Bật OTA" if enable else "Tắt OTA",
            lambda _log, _cancel_event: ota_set_enabled(
                adb_exe, self._adb_serial(), enable, k100_root
            ),
        )

    # =================================================================
    # Tab con 4: Tự kiểm tra, Chẩn đoán, Driver & Lệnh thủ công
    # =================================================================
    def _run_selftest(self) -> None:
        adb_exe = self._resolve_adb()
        k100_root = self._k100_root()
        self._start_worker(
            "[7] Tự kiểm tra",
            lambda log, _cancel_event: run_selftest(adb_exe, k100_root, log),
        )

    def _logs_dir(self) -> Path:
        logs_dir = get_k100_work_dir(self._k100_root()) / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        return logs_dir

    def _run_logcat(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        logs_dir = self._logs_dir()
        self._start_worker(
            "Thu thập Logcat",
            lambda log, _cancel_event: (
                True,
                f"Đã lưu: {capture_logcat_snapshot(adb_exe, logs_dir, self._adb_serial(), log, k100_root)}",
            ),
        )

    def _run_crash_bundle(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        logs_dir = self._logs_dir()
        self._start_worker(
            "Thu thập gói Crash",
            lambda log, _cancel_event: (
                True,
                f"Đã lưu: {collect_crash_bundle(adb_exe, logs_dir, self._adb_serial(), log, k100_root)}",
            ),
        )

    def _run_fix_adb(self) -> None:
        adb_exe = self._resolve_adb()
        if not adb_exe:
            return
        k100_root = self._k100_root()
        self._start_worker(
            "Sửa ADB Daemon",
            lambda log, _cancel_event: repair_adb_daemon(adb_exe, log, k100_root),
        )

    def _run_release_procs(self) -> None:
        adb_exe = self._resolve_adb()
        k100_root = self._k100_root()
        self._start_worker(
            "[14] Giải phóng tiến trình",
            lambda log, _cancel_event: release_k100_processes(adb_exe, k100_root, log),
        )

    def _open_bundled_driver(self) -> None:
        driver_installer = self._k100_root() / BUNDLED_DRIVER_DIR / BUNDLED_DRIVER_EXE
        if not driver_installer.is_file():
            QMessageBox.warning(
                self, "Không tìm thấy", f"Không tìm thấy bộ cài driver tại:\n{driver_installer}"
            )
            return
        try:
            subprocess.Popen([str(driver_installer)], cwd=str(driver_installer.parent))
            self._emit_log(f"Đã mở bộ cài driver: {driver_installer.name}", "OK")
        except OSError as exc:
            self._emit_log(f"Không mở được bộ cài driver: {exc}", "ERROR")

    def _open_k100_outputs(self) -> None:
        work_dir = get_k100_work_dir(self._k100_root())
        work_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(work_dir)))

    def _show_author_info(self) -> None:
        QMessageBox.information(
            self, "[11]/[17] Thông tin & Hỗ trợ từ xa", REMOTE_SUPPORT_TEXT
        )

    def _run_manual_cmd(self) -> None:
        command_text = self._manual_cmd_edit.text().strip()
        if not command_text:
            return
        if is_dangerous_manual_command(command_text):
            if not self._confirm(
                "Xác nhận lệnh nguy hiểm",
                f"Lệnh này có thể ghi hoặc xóa phân vùng:\n\n{command_text}\n\nBạn chắc chắn muốn chạy?",
            ):
                self._emit_log("Đã hủy lệnh thủ công.", "WARN")
                return
        adb_exe = self._resolve_adb()
        fastboot_exe = self._resolve_fastboot()
        k100_root = self._k100_root()
        self._start_worker(
            "Lệnh thủ công",
            lambda log, _cancel_event: run_manual_command(
                command_text, adb_exe, fastboot_exe, k100_root, log
            ),
        )
