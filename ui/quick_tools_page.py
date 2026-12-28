"""Trang Flash nhanh file .img & Khởi động lại đa chế độ (ADB / Fastboot / Fastbootd / Recovery / EDL)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.device_manager import DeviceRebootWorker, DeviceStateStore
from core.flasher import (
    FlashPlanError,
    QUICK_FLASH_PARTITIONS,
    QuickImageFlashController,
    build_quick_flash_commands,
    guess_partition_from_filename,
)
from core.i18n import I18nManager
from core.models import DeviceInfo, RebootTarget, SlotTarget, format_bytes
from core.tool_manager import ToolManager
from ui.widgets import (
    AlertBanner,
    LogConsole,
    StatusPill,
    escape_btn_text,
    set_dynamic_prop,
    set_themed_icon,
    set_themed_pixmap,
)

SUPPORTED_IMG_EXTENSIONS = (".img", ".bin")
IMG_FILE_FILTER = "Partition Image (*.img *.bin);;All Files (*.*)"
REBOOT_AUTO_REFRESH_MS = 3000
FLASH_REBOOT_REFRESH_MS = 3500

REBOOT_BUTTON_SPECS = (
    (RebootTarget.SYSTEM, "power", "success_fg"),
    (RebootTarget.BOOTLOADER, "flash", "accent"),
    (RebootTarget.FASTBOOTD, "layers", "info_fg"),
    (RebootTarget.RECOVERY, "shield_check", "text_primary"),
    (RebootTarget.EDL, "cpu", "warning_fg"),
)

ADB_STATE_LOCALE_KEYS = {
    "device": "topbar.adb_state_device",
    "recovery": "topbar.adb_state_recovery",
    "sideload": "topbar.adb_state_sideload",
    "unauthorized": "topbar.adb_state_unauthorized",
    "offline": "topbar.adb_state_offline",
}


def _format_fastboot_preview_lines(
    commands: List[Tuple[str, List[str]]], indent: str = ""
) -> str:
    """Định dạng danh sách lệnh fastboot thành chuỗi xem trước dễ đọc (tự bọc dấu ngoặc kép nếu có dấu cách)."""
    return "\n".join(
        f"{indent}fastboot {' '.join(f'\"{arg}\"' if ' ' in arg else arg for arg in args)}"
        for _, args in commands
    )


class QuickImgDropZone(QFrame):
    """Vùng kéo-thả gọn nhẹ cho từng tệp ảnh phân vùng đơn lẻ (`.img` / `.bin`)."""

    file_selected = Signal(str)

    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self._loaded_path: Optional[Path] = None
        self._drop_enabled: bool = True

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 10, 14, 10)
        root_layout.setSpacing(0)

        # Trạng thái trống
        self._empty_box = QWidget()
        empty_layout = QHBoxLayout(self._empty_box)
        empty_layout.setContentsMargins(0, 2, 0, 2)
        empty_layout.setSpacing(12)

        badge_icon = QLabel()
        badge_icon.setFixedSize(36, 36)
        badge_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge_icon.setProperty("iconBadge", "accent")
        set_themed_pixmap(badge_icon, "upload", "accent", size=20)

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

        # Trạng thái đã nạp ảnh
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

    def set_drop_enabled(self, enabled: bool) -> None:
        self._drop_enabled = enabled
        self._pick_btn.setEnabled(enabled)
        self._change_btn.setEnabled(enabled)
        if not enabled:
            set_dynamic_prop(self, "dragOver", False)

    def retranslate(self) -> None:
        self._title_lbl.setText(self.i18n.t("quick.drop_title"))
        self._subtitle_lbl.setText(self.i18n.t("quick.drop_subtitle"))
        self._pick_btn.setText(self.i18n.t("quick.pick_img_btn"))
        self._change_btn.setText(self.i18n.t("quick.change_img_btn"))

    def set_loaded_file(self, path: Optional[Path]) -> None:
        self._loaded_path = path
        if path is None or not path.is_file():
            self._empty_box.setVisible(True)
            self._loaded_box.setVisible(False)
            set_dynamic_prop(self, "loaded", False)
        else:
            size_bytes = path.stat().st_size
            self._empty_box.setVisible(False)
            self._loaded_box.setVisible(True)
            self._file_name_lbl.setText(path.name)
            self._file_path_lbl.setText(f"{path.parent}  ·  {format_bytes(size_bytes)}")
            set_dynamic_prop(self, "loaded", True)

    def _browse(self) -> None:
        if not self._drop_enabled:
            return
        start_dir = str(self._loaded_path.parent) if self._loaded_path else ""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.i18n.t("quick.pick_img_btn"),
            start_dir,
            IMG_FILE_FILTER,
        )
        if file_path:
            self.file_selected.emit(file_path)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._drop_enabled and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    candidate = Path(url.toLocalFile())
                    if (
                        candidate.is_file()
                        and candidate.suffix.lower() in SUPPORTED_IMG_EXTENSIONS
                    ):
                        set_dynamic_prop(self, "dragOver", True)
                        event.acceptProposedAction()
                        return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        set_dynamic_prop(self, "dragOver", False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        set_dynamic_prop(self, "dragOver", False)
        if not self._drop_enabled:
            event.ignore()
            return
        for url in event.mimeData().urls():
            if url.isLocalFile():
                candidate = Path(url.toLocalFile())
                if (
                    candidate.is_file()
                    and candidate.suffix.lower() in SUPPORTED_IMG_EXTENSIONS
                ):
                    self.file_selected.emit(str(candidate))
                    event.acceptProposedAction()
                    return
        event.ignore()


class QuickToolsPage(QWidget):
    """Không gian hợp nhất cho Khởi động lại nhanh (ADB/Fastboot) và Flash nhanh từng file .img."""

    request_device_read = Signal()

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
        self._selected_img: Optional[Path] = None
        self._reboot_worker: Optional[DeviceRebootWorker] = None
        self._flash_ctrl = QuickImageFlashController(self)
        self._flash_ctrl.step_started.connect(self._on_flash_step_started)
        self._flash_ctrl.log_message.connect(self._on_log)
        self._flash_ctrl.finished_result.connect(self._on_flash_finished)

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
        top_layout.addWidget(self._build_reboot_panel())
        top_layout.addWidget(self._build_quick_flash_panel(), 1)

        self._log_console = LogConsole(self.i18n, "quick.log_section")

        main_splitter.addWidget(top_widget)
        main_splitter.addWidget(self._log_console)
        main_splitter.setStretchFactor(0, 68)
        main_splitter.setStretchFactor(1, 32)
        root_layout.addWidget(main_splitter, 1)

    def _build_reboot_panel(self) -> QFrame:
        """Dựng thẻ hiển thị trạng thái kết nối và 5 nút khởi động lại nhanh."""
        reboot_panel = QFrame()
        reboot_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(reboot_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(10)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        header_icon = QLabel()
        set_themed_pixmap(header_icon, "power", "accent", size=16)
        self._reboot_title_lbl = QLabel()
        self._reboot_title_lbl.setProperty("role", "sectionTitle")
        self._transport_pill = StatusPill("", "neutral", "smartphone")
        self._refresh_dev_btn = QPushButton()
        self._refresh_dev_btn.setProperty("variant", "subtle")
        self._refresh_dev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._refresh_dev_btn, "refresh", "text_secondary", size=13)
        self._refresh_dev_btn.clicked.connect(self.request_device_read.emit)

        header_row.addWidget(header_icon)
        header_row.addWidget(self._reboot_title_lbl, 1)
        header_row.addWidget(self._transport_pill)
        header_row.addWidget(self._refresh_dev_btn)
        panel_layout.addLayout(header_row)

        self._device_detail_lbl = QLabel()
        self._device_detail_lbl.setProperty("role", "monoMuted")
        self._device_detail_lbl.setWordWrap(True)
        self._device_detail_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        panel_layout.addWidget(self._device_detail_lbl)

        self._unauth_banner = AlertBanner("warning", "", "")
        self._unauth_banner.setVisible(False)
        panel_layout.addWidget(self._unauth_banner)

        buttons_row = QHBoxLayout()
        buttons_row.setSpacing(8)
        self._reboot_buttons: Dict[RebootTarget, QPushButton] = {}
        for target, icon_name, color_token in REBOOT_BUTTON_SPECS:
            button = QPushButton()
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            set_themed_icon(button, icon_name, color_token, size=14)
            button.clicked.connect(
                lambda _checked=False, target_mode=target: self.trigger_reboot(target_mode)
            )
            buttons_row.addWidget(button, 1)
            self._reboot_buttons[target] = button
        panel_layout.addLayout(buttons_row)

        self._reboot_hint_lbl = QLabel()
        self._reboot_hint_lbl.setProperty("role", "muted")
        panel_layout.addWidget(self._reboot_hint_lbl)
        return reboot_panel

    def _build_quick_flash_panel(self) -> QFrame:
        """Dựng thẻ kéo-thả ảnh `.img`, chọn phân vùng/slot, xem trước lệnh và nút Flash."""
        flash_panel = QFrame()
        flash_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(flash_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(10)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        header_icon = QLabel()
        set_themed_pixmap(header_icon, "flash", "accent", size=16)
        self._flash_title_lbl = QLabel()
        self._flash_title_lbl.setProperty("role", "sectionTitle")
        self._flash_state_pill = StatusPill("", "neutral", "flash")
        self._flash_state_pill.setVisible(False)
        header_row.addWidget(header_icon)
        header_row.addWidget(self._flash_title_lbl, 1)
        header_row.addWidget(self._flash_state_pill)
        panel_layout.addLayout(header_row)

        self._img_drop = QuickImgDropZone(self.i18n)
        self._img_drop.file_selected.connect(self.load_image_file)
        panel_layout.addWidget(self._img_drop)

        form_grid = QGridLayout()
        form_grid.setContentsMargins(0, 0, 0, 0)
        form_grid.setHorizontalSpacing(12)
        form_grid.setVerticalSpacing(6)

        self._part_lbl = QLabel()
        self._part_lbl.setProperty("role", "metaKey")
        self._part_combo = QComboBox()
        self._part_combo.setEditable(True)
        self._part_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for partition_name in QUICK_FLASH_PARTITIONS:
            self._part_combo.addItem(partition_name)
        self._part_combo.setCurrentText("")
        self._part_combo.currentTextChanged.connect(self._refresh_command_preview)

        self._slot_lbl = QLabel()
        self._slot_lbl.setProperty("role", "metaKey")
        self._slot_combo = QComboBox()
        self._slot_combo.addItem("", SlotTarget.DEFAULT.value)
        self._slot_combo.addItem("", SlotTarget.SLOT_A.value)
        self._slot_combo.addItem("", SlotTarget.SLOT_B.value)
        self._slot_combo.addItem("", SlotTarget.BOTH.value)
        self._slot_combo.currentIndexChanged.connect(self._refresh_command_preview)

        form_grid.addWidget(self._part_lbl, 0, 0)
        form_grid.addWidget(self._slot_lbl, 0, 1)
        form_grid.addWidget(self._part_combo, 1, 0)
        form_grid.addWidget(self._slot_combo, 1, 1)
        form_grid.setColumnStretch(0, 3)
        form_grid.setColumnStretch(1, 2)
        panel_layout.addLayout(form_grid)

        self._auto_reboot_chk = QCheckBox()
        self._auto_reboot_chk.setChecked(False)
        self._auto_reboot_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._auto_reboot_chk.toggled.connect(self._refresh_command_preview)
        panel_layout.addWidget(self._auto_reboot_chk)

        preview_box = QFrame()
        preview_box.setProperty("recessed", True)
        preview_layout = QHBoxLayout(preview_box)
        preview_layout.setContentsMargins(10, 7, 10, 7)
        preview_layout.setSpacing(8)
        self._preview_key_lbl = QLabel()
        self._preview_key_lbl.setProperty("role", "metaKey")
        self._preview_val_lbl = QLabel()
        self._preview_val_lbl.setProperty("role", "mono")
        self._preview_val_lbl.setWordWrap(True)
        self._preview_val_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        preview_layout.addWidget(self._preview_key_lbl, 0, Qt.AlignmentFlag.AlignTop)
        preview_layout.addWidget(self._preview_val_lbl, 1)
        panel_layout.addWidget(preview_box)

        self._flash_warn_banner = AlertBanner("warning", "", "")
        self._flash_warn_banner.setVisible(False)
        panel_layout.addWidget(self._flash_warn_banner)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._flash_btn = QPushButton()
        self._flash_btn.setProperty("variant", "primary")
        self._flash_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._flash_btn, "flash", "accent_on", size=15)
        self._flash_btn.clicked.connect(self._on_flash_clicked)

        self._abort_btn = QPushButton()
        self._abort_btn.setProperty("variant", "danger")
        self._abort_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._abort_btn, "square", "danger_btn_on", size=14)
        self._abort_btn.setVisible(False)
        self._abort_btn.clicked.connect(self._flash_ctrl.abort)

        action_row.addWidget(self._flash_btn, 1)
        action_row.addWidget(self._abort_btn)
        panel_layout.addLayout(action_row)
        return flash_panel

    def is_busy(self) -> bool:
        return bool(
            self._flash_ctrl.is_running
            or (self._reboot_worker and self._reboot_worker.isRunning())
        )

    def sync_from_device_store(self) -> None:
        if self.device_store is not None:
            self._device_info = self.device_store.device_info
            self._on_device_reading_changed(self.device_store.is_reading)
            self._refresh_device_ui()
            self._refresh_command_preview()

    def set_device_info(self, device: Optional[DeviceInfo]) -> None:
        self._device_info = device
        self._refresh_device_ui()
        self._refresh_command_preview()

    def _on_device_reading_changed(self, reading: bool) -> None:
        translate = self.i18n.t
        self._refresh_dev_btn.setEnabled(not reading and not self.is_busy())
        self._refresh_dev_btn.setText(
            translate("topbar.reading_device") if reading else translate("topbar.read_device")
        )

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._img_drop.retranslate()
        self._log_console.retranslate()
        self._reboot_title_lbl.setText(translate("quick.reboot_section"))
        is_reading = bool(self.device_store and self.device_store.is_reading)
        self._refresh_dev_btn.setText(
            translate("topbar.reading_device") if is_reading else translate("topbar.read_device")
        )

        self._reboot_buttons[RebootTarget.SYSTEM].setText(
            escape_btn_text(translate("quick.reboot_system"))
        )
        self._reboot_buttons[RebootTarget.BOOTLOADER].setText(
            escape_btn_text(translate("quick.reboot_bootloader"))
        )
        self._reboot_buttons[RebootTarget.FASTBOOTD].setText(
            escape_btn_text(translate("quick.reboot_fastbootd"))
        )
        self._reboot_buttons[RebootTarget.RECOVERY].setText(
            escape_btn_text(translate("quick.reboot_recovery"))
        )
        self._reboot_buttons[RebootTarget.EDL].setText(
            escape_btn_text(translate("quick.reboot_edl"))
        )

        self._flash_title_lbl.setText(translate("quick.flash_section"))
        self._part_lbl.setText(translate("quick.partition_label"))
        if self._part_combo.lineEdit():
            self._part_combo.lineEdit().setPlaceholderText(
                translate("quick.partition_placeholder")
            )
        self._slot_lbl.setText(translate("quick.slot_label"))
        self._slot_combo.setItemText(0, translate("quick.slot_default"))
        self._slot_combo.setItemText(1, translate("quick.slot_a"))
        self._slot_combo.setItemText(2, translate("quick.slot_b"))
        self._slot_combo.setItemText(3, translate("quick.slot_both"))
        self._auto_reboot_chk.setText(translate("quick.auto_reboot_chk"))
        self._preview_key_lbl.setText(translate("quick.preview_label"))
        self._flash_btn.setText(escape_btn_text(translate("quick.flash_btn")))
        self._abort_btn.setText(translate("quick.abort_btn"))

        self._refresh_device_ui()
        self._refresh_command_preview()

    def _adb_state_label(self, state: str) -> str:
        return self.i18n.t(ADB_STATE_LOCALE_KEYS.get(state, "topbar.adb_state_device"))

    def _refresh_device_ui(self) -> None:
        translate = self.i18n.t
        device = self._device_info
        busy = self.is_busy()

        if not device or not device.is_connected:
            self._transport_pill.set_state(
                translate("quick.transport_none"), "neutral", "smartphone"
            )
            self._device_detail_lbl.setText(translate("quick.device_disconnected"))
            self._unauth_banner.setVisible(False)
            self._reboot_hint_lbl.setText(translate("quick.reboot_hint_none"))
            for button in self._reboot_buttons.values():
                button.setEnabled(False)
            self._flash_warn_banner.setVisible(False)
            self._flash_btn.setEnabled(False)
            return

        if device.is_adb:
            state_label = self._adb_state_label(device.adb_state)
            is_unauth = device.adb_state in ("unauthorized", "offline")
            self._transport_pill.set_state(
                translate("quick.transport_adb", state=state_label),
                "warning" if is_unauth else "info",
                "alert_triangle" if is_unauth else "smartphone",
            )
            self._device_detail_lbl.setText(
                translate(
                    "quick.info_adb_detail",
                    device=device.product or translate("common.unknown"),
                    model=device.model or "—",
                    serial=device.serial,
                    android=device.android_version or "—",
                    slot=(device.current_slot or "—").upper(),
                )
            )
            if is_unauth:
                self._unauth_banner.set_content(
                    "warning", translate("common.warning"), translate("quick.adb_unauth_warn")
                )
                self._unauth_banner.setVisible(True)
            else:
                self._unauth_banner.setVisible(False)

            self._reboot_hint_lbl.setText(translate("quick.reboot_hint_adb"))
            can_reboot = (not busy) and (not is_unauth)
            for button in self._reboot_buttons.values():
                button.setEnabled(can_reboot)

            self._flash_warn_banner.set_content(
                "info", translate("common.warning"), translate("quick.need_fastboot_warn")
            )
            self._flash_warn_banner.setVisible(True)
            self._flash_btn.setEnabled(False)
            return

        # Fastboot / fastbootd
        self._unauth_banner.setVisible(False)
        if device.is_fastbootd:
            self._transport_pill.set_state(
                translate("quick.transport_fastbootd"), "info", "layers"
            )
        else:
            self._transport_pill.set_state(
                translate("quick.transport_fastboot"), "success", "flash"
            )

        lock_label = (
            translate("topbar.unlocked")
            if device.unlocked is True
            else (
                translate("topbar.locked")
                if device.unlocked is False
                else translate("topbar.lock_unknown")
            )
        )
        self._device_detail_lbl.setText(
            translate(
                "quick.info_fb_detail",
                device=device.product or translate("common.unknown"),
                serial=device.serial,
                slot=(device.current_slot or "?").upper(),
                lock=lock_label,
            )
        )
        self._reboot_hint_lbl.setText(translate("quick.reboot_hint_fb"))
        for button in self._reboot_buttons.values():
            button.setEnabled(not busy)

        if device.unlocked is False:
            self._flash_warn_banner.set_content(
                "warning", translate("common.warning"), translate("quick.locked_bl_warn")
            )
            self._flash_warn_banner.setVisible(True)
        else:
            self._flash_warn_banner.setVisible(False)

        can_flash = (
            not busy
            and self._selected_img is not None
            and self._selected_img.is_file()
            and bool(self._part_combo.currentText().strip())
        )
        self._flash_btn.setEnabled(can_flash)

    # ================= KHỞI ĐỘNG LẠI NHANH =================
    def trigger_reboot(self, target: RebootTarget) -> None:
        if self.is_busy() or not self._device_info or not self._device_info.is_connected:
            return
        translate = self.i18n.t
        if target == RebootTarget.EDL:
            answer = QMessageBox.warning(
                self,
                translate("quick.edl_confirm_title"),
                translate("quick.edl_confirm_body"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        fastboot_exe = self.tool_manager.resolve_fastboot_exe()
        adb_exe = self.tool_manager.resolve_adb_exe()
        self._set_busy_ui(True)

        worker = DeviceRebootWorker(self._device_info, target, fastboot_exe, adb_exe, self)
        worker.log_message.connect(self._on_log)
        worker.finished_result.connect(self._on_reboot_finished)
        self._reboot_worker = worker
        worker.start()

    def _on_reboot_finished(self, ok: bool, _message: str) -> None:
        self._set_busy_ui(False)
        if ok:
            # Chờ thiết bị nhận lại cổng USB rồi tự quét lại trạng thái
            QTimer.singleShot(REBOOT_AUTO_REFRESH_MS, self.request_device_read.emit)

    # ================= FLASH NHANH FILE .IMG =================
    def load_image_file(self, file_path: str) -> None:
        image_path = Path(file_path)
        if not image_path.is_file():
            return
        self._selected_img = image_path
        self._img_drop.set_loaded_file(image_path)

        guessed_partition = guess_partition_from_filename(image_path)
        if guessed_partition:
            self._part_combo.setCurrentText(guessed_partition)
            self._log_console.append_log(
                "INFO",
                f"Loaded {image_path.name} ({format_bytes(image_path.stat().st_size)}) "
                f"-> auto-detected partition '{guessed_partition}'",
            )
        else:
            self._log_console.append_log(
                "INFO",
                f"Loaded {image_path.name} ({format_bytes(image_path.stat().st_size)}). "
                "Select target partition.",
            )

        self._refresh_command_preview()
        self._refresh_device_ui()

    def _current_slot_target(self) -> SlotTarget:
        slot_value = self._slot_combo.currentData()
        try:
            return SlotTarget(slot_value)
        except ValueError:
            return SlotTarget.DEFAULT

    def _refresh_command_preview(self) -> None:
        translate = self.i18n.t
        partition_name = self._part_combo.currentText().strip()
        if not self._selected_img or not partition_name:
            self._preview_val_lbl.setText(translate("quick.preview_empty"))
            self._refresh_device_ui()
            return
        serial = (
            self._device_info.serial
            if (self._device_info and self._device_info.is_fastboot)
            else ""
        )
        try:
            commands = build_quick_flash_commands(
                partition=partition_name,
                img_path=self._selected_img,
                slot_target=self._current_slot_target(),
                auto_reboot=self._auto_reboot_chk.isChecked(),
                serial=serial,
            )
            self._preview_val_lbl.setText(_format_fastboot_preview_lines(commands))
        except FlashPlanError as exc:
            self._preview_val_lbl.setText(str(exc))
        self._refresh_device_ui()

    def _on_flash_clicked(self) -> None:
        if self.is_busy():
            return
        translate = self.i18n.t
        if not self._selected_img or not self._selected_img.is_file():
            QMessageBox.warning(self, translate("common.warning"), translate("quick.err_no_img"))
            return
        if not self._device_info or not self._device_info.is_fastboot:
            QMessageBox.warning(
                self, translate("common.warning"), translate("quick.err_no_fastboot_dev")
            )
            return

        fastboot_exe = self.tool_manager.resolve_fastboot_exe()
        if not fastboot_exe or not fastboot_exe.is_file():
            QMessageBox.critical(
                self, translate("common.error"), translate("quick.err_no_fastboot_exe")
            )
            return

        partition_name = self._part_combo.currentText().strip()
        try:
            commands = build_quick_flash_commands(
                partition=partition_name,
                img_path=self._selected_img,
                slot_target=self._current_slot_target(),
                auto_reboot=self._auto_reboot_chk.isChecked(),
                serial=self._device_info.serial,
            )
        except FlashPlanError as exc:
            QMessageBox.warning(self, translate("common.warning"), str(exc))
            return

        command_preview = _format_fastboot_preview_lines(commands, indent="  ")
        answer = QMessageBox.question(
            self,
            translate("quick.confirm_title"),
            translate(
                "quick.confirm_body",
                device=self._device_info.product or translate("common.unknown"),
                serial=self._device_info.serial,
                file=self._selected_img.name,
                size=format_bytes(self._selected_img.stat().st_size),
                partition=partition_name,
                slot=self._slot_combo.currentText(),
                commands=command_preview,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._set_busy_ui(True)
        self._abort_btn.setVisible(True)
        self._flash_state_pill.set_state(translate("common.loading"), "accent", "flash")
        self._flash_state_pill.setVisible(True)
        self._flash_ctrl.start_flash(fastboot_exe, commands)

    def _set_busy_ui(self, busy: bool) -> None:
        self._img_drop.set_drop_enabled(not busy)
        self._part_combo.setEnabled(not busy)
        self._slot_combo.setEnabled(not busy)
        self._auto_reboot_chk.setEnabled(not busy)
        self._refresh_dev_btn.setEnabled(not busy)
        if not busy:
            self._abort_btn.setVisible(False)
        self._refresh_device_ui()

    def _on_flash_step_started(self, idx: int, total: int, label: str) -> None:
        self._flash_state_pill.set_state(
            self.i18n.t("quick.status_flashing", idx=idx, total=total, label=label),
            "accent",
            "flash",
        )

    def _on_flash_finished(self, ok: bool, _summary: str) -> None:
        self._set_busy_ui(False)
        translate = self.i18n.t
        if ok:
            self._flash_state_pill.set_state(
                translate("common.success"), "success", "check_circle"
            )
            if self._auto_reboot_chk.isChecked():
                QTimer.singleShot(FLASH_REBOOT_REFRESH_MS, self.request_device_read.emit)
        else:
            self._flash_state_pill.set_state(translate("common.error"), "danger", "x_circle")

    def _on_log(self, level: str, message: str) -> None:
        self._log_console.append_log(level, message)
