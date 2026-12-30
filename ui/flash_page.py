"""Trang Flash Fastboot trực tiếp: kiểm tra an toàn 3 lớp, chọn bỏ qua phân vùng và chạy QProcess."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.device_manager import DeviceStateStore
from core.flasher import (
    DirectFlashController,
    FlashPlanError,
    evaluate_preflight_checks,
    inspect_fastboot_rom_folder,
)
from core.i18n import I18nManager
from core.models import (
    ConversionMode,
    DeviceInfo,
    FlashMode,
    FlashPlan,
    format_bytes,
)
from core.tool_manager import ToolManager
from ui.icons import svg_icon
from ui.theme import TOKENS as T
from ui.widgets import (
    AlertBanner,
    DoubleConfirmFlashDialog,
    FlashStepErrorDialog,
    LogConsole,
    StatusPill,
    set_dynamic_prop,
    set_themed_icon,
    set_themed_pixmap,
)

DEVICE_INFO_FIELDS = (
    ("serial", 0, 0),
    ("product", 0, 1),
    ("unlocked", 0, 2),
    ("slot", 1, 0),
    ("super", 1, 1),
    ("anti", 1, 2),
)
PREFLIGHT_CHECK_KEYS = ("connected", "unlocked", "codename")


def resolve_dropped_rom_folder(dropped: Path) -> Optional[Path]:
    """Chuẩn hóa đường dẫn kéo-thả (thư mục ROM, thư mục `images/` hoặc file `.img`/`.bat`) về thư mục gốc ROM."""
    candidate = Path(dropped)
    if candidate.is_dir():
        # Nếu người dùng kéo thẳng thư mục `images/` bên trong thì lùi ra thư mục cha chứa gói ROM
        if (
            candidate.name.lower() == "images"
            and not (candidate / "images").is_dir()
            and any(candidate.glob("*.img"))
        ):
            return candidate.parent
        return candidate
    if candidate.is_file():
        parent_dir = candidate.parent
        if (parent_dir / "images").is_dir():
            return parent_dir
        if parent_dir.name.lower() == "images" and candidate.suffix.lower() == ".img":
            return parent_dir.parent
    return None


class RomFolderDropPanel(QFrame):
    """Thẻ hỗ trợ kéo-thả thư mục Fastboot ROM với hiệu ứng viền nét đứt khi rê qua."""

    folder_dropped = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setProperty("panel", True)
        self.setAcceptDrops(True)
        self._drop_enabled: bool = True

    def set_drop_enabled(self, enabled: bool) -> None:
        self._drop_enabled = enabled
        if not enabled:
            set_dynamic_prop(self, "dragOver", False)

    def _extract_folder(self, event: QDragEnterEvent | QDropEvent) -> Optional[Path]:
        if not self._drop_enabled or not event.mimeData().hasUrls():
            return None
        for url in event.mimeData().urls():
            if url.isLocalFile():
                resolved = resolve_dropped_rom_folder(Path(url.toLocalFile()))
                if resolved is not None:
                    return resolved
        return None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._extract_folder(event) is not None:
            set_dynamic_prop(self, "dragOver", True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        set_dynamic_prop(self, "dragOver", False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        set_dynamic_prop(self, "dragOver", False)
        folder = self._extract_folder(event)
        if folder is not None:
            self.folder_dropped.emit(str(folder))
            event.acceptProposedAction()
            return
        event.ignore()


class FlashPage(QWidget):
    """Trình flash Fastboot tích hợp kèm cổng kiểm tra an toàn 3 lớp và hộp thoại xác nhận kép."""

    request_device_read = Signal()
    request_reboot_to_fastboot = Signal()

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
        self._rom_dir: Optional[Path] = None
        self._plan: Optional[FlashPlan] = None

        self._controller = DirectFlashController(self)
        self._controller.step_started.connect(self._on_step_started)
        self._controller.progress_changed.connect(self._on_progress_changed)
        self._controller.log_message.connect(self._on_flash_log)
        self._controller.step_failed_prompt.connect(self._on_step_failed_prompt)
        self._controller.flash_finished.connect(self._on_flash_finished)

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

        # Nửa trên: 2 cột (trái: ROM & chế độ flash, phải: thiết bị & checklist 3 lớp)
        top_widget = QWidget()
        top_grid = QGridLayout(top_widget)
        top_grid.setContentsMargins(0, 0, 0, 0)
        top_grid.setHorizontalSpacing(12)
        top_grid.setVerticalSpacing(10)

        left_column = QVBoxLayout()
        left_column.setSpacing(10)
        left_column.addWidget(self._build_rom_panel())
        left_column.addWidget(self._build_flash_mode_panel(), 1)

        right_column = QVBoxLayout()
        right_column.setSpacing(10)
        right_column.addWidget(self._build_device_panel())
        right_column.addWidget(self._build_preflight_panel(), 1)

        top_grid.addLayout(left_column, 0, 0)
        top_grid.addLayout(right_column, 0, 1)
        top_grid.setColumnStretch(0, 50)
        top_grid.setColumnStretch(1, 50)

        # Nửa dưới: thanh tiến trình + console log Fastboot trực tiếp
        bottom_widget = self._build_progress_and_log_area()

        main_splitter.addWidget(top_widget)
        main_splitter.addWidget(bottom_widget)
        main_splitter.setStretchFactor(0, 58)
        main_splitter.setStretchFactor(1, 42)
        root_layout.addWidget(main_splitter, 1)

        self._on_flash_mode_changed()

    def _build_rom_panel(self) -> RomFolderDropPanel:
        """Dựng thẻ chọn/kéo-thả thư mục Fastboot ROM và hiển thị tóm tắt kế hoạch flash."""
        self._rom_panel = RomFolderDropPanel()
        self._rom_panel.folder_dropped.connect(self.load_rom_folder)
        panel_layout = QVBoxLayout(self._rom_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(8)

        self._rom_title_lbl = QLabel()
        self._rom_title_lbl.setProperty("role", "sectionTitle")

        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self._rom_path_input = QLineEdit()
        self._rom_path_input.setProperty("mono", True)
        self._rom_path_input.setReadOnly(True)
        self._rom_path_input.setAcceptDrops(False)
        self._rom_browse_btn = QPushButton()
        self._rom_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._rom_browse_btn, "folder", "text_primary", size=14)
        self._rom_browse_btn.clicked.connect(self._browse_rom_folder)
        path_row.addWidget(self._rom_path_input, 1)
        path_row.addWidget(self._rom_browse_btn)

        self._rom_summary_lbl = QLabel()
        self._rom_summary_lbl.setProperty("role", "monoMuted")
        self._rom_summary_lbl.setWordWrap(True)

        self._rom_error_banner = AlertBanner("danger", "", "")
        self._rom_error_banner.setVisible(False)

        panel_layout.addWidget(self._rom_title_lbl)
        panel_layout.addLayout(path_row)
        panel_layout.addWidget(self._rom_summary_lbl)
        panel_layout.addWidget(self._rom_error_banner)
        return self._rom_panel

    def _create_mode_card(
        self, is_danger: bool, checked: bool
    ) -> tuple[QFrame, QRadioButton, QLabel]:
        """Tạo thẻ chọn chế độ Flash (Cập nhật giữ dữ liệu / Flash sạch xóa dữ liệu)."""
        card = QFrame()
        card.setProperty("modeOption", "danger" if is_danger else True)
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(10, 7, 10, 7)
        card_layout.setSpacing(3)

        radio = QRadioButton()
        radio.setChecked(checked)
        radio.setStyleSheet(
            f"font-weight: 600; color: {T.danger_fg};" if is_danger else "font-weight: 600;"
        )
        desc_label = QLabel()
        desc_label.setProperty("role", "secondary")
        desc_label.setWordWrap(True)

        card_layout.addWidget(radio)
        card_layout.addWidget(desc_label)
        card.mousePressEvent = lambda _event: radio.setChecked(True)
        return card, radio, desc_label

    def _build_flash_mode_panel(self) -> QFrame:
        """Dựng thẻ chọn chế độ flash, lưới checkbox bỏ qua phân vùng và tùy chọn tự khởi động lại."""
        mode_panel = QFrame()
        mode_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(mode_panel)
        panel_layout.setContentsMargins(12, 10, 12, 10)
        panel_layout.setSpacing(6)

        self._mode_title_lbl = QLabel()
        self._mode_title_lbl.setProperty("role", "sectionTitle")
        panel_layout.addWidget(self._mode_title_lbl)

        self._update_card, self._radio_update, self._update_desc_lbl = (
            self._create_mode_card(is_danger=False, checked=True)
        )
        self._clean_card, self._radio_clean, self._clean_desc_lbl = (
            self._create_mode_card(is_danger=True, checked=False)
        )

        self._flash_mode_group = QButtonGroup(self)
        self._flash_mode_group.setExclusive(True)
        self._flash_mode_group.addButton(self._radio_update)
        self._flash_mode_group.addButton(self._radio_clean)

        self._radio_update.toggled.connect(self._on_flash_mode_changed)
        self._radio_clean.toggled.connect(self._on_flash_mode_changed)

        panel_layout.addWidget(self._update_card)
        panel_layout.addWidget(self._clean_card)

        divider = QFrame()
        divider.setProperty("divider", "horizontal")
        panel_layout.addWidget(divider)

        self._options_title_lbl = QLabel()
        self._options_title_lbl.setProperty("role", "metaKey")
        panel_layout.addWidget(self._options_title_lbl)

        skip_grid = QGridLayout()
        skip_grid.setContentsMargins(0, 0, 0, 0)
        skip_grid.setHorizontalSpacing(14)
        skip_grid.setVerticalSpacing(6)

        self._skip_abl_chk = QCheckBox()
        self._skip_init_boot_chk = QCheckBox()
        self._skip_modem_chk = QCheckBox()
        self._skip_modemfirmware_chk = QCheckBox()
        self._skip_boot_chk = QCheckBox()

        skip_positions = (
            (self._skip_abl_chk, 0, 0),
            (self._skip_init_boot_chk, 0, 1),
            (self._skip_modem_chk, 1, 0),
            (self._skip_modemfirmware_chk, 1, 1),
            (self._skip_boot_chk, 2, 0),
        )
        for checkbox, row_idx, col_idx in skip_positions:
            checkbox.setCursor(Qt.CursorShape.PointingHandCursor)
            checkbox.toggled.connect(self._on_flash_options_changed)
            skip_grid.addWidget(checkbox, row_idx, col_idx)

        skip_grid.setColumnStretch(0, 1)
        skip_grid.setColumnStretch(1, 1)
        panel_layout.addLayout(skip_grid)

        self._auto_reboot_chk = QCheckBox()
        self._auto_reboot_chk.setChecked(True)
        self._auto_reboot_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._auto_reboot_chk.toggled.connect(self._on_flash_options_changed)
        panel_layout.addWidget(self._auto_reboot_chk)
        return mode_panel

    def _build_device_panel(self) -> QFrame:
        """Dựng thẻ thông số thiết bị Fastboot đang cắm (hoặc nút chuyển từ ADB sang Fastboot)."""
        device_panel = QFrame()
        device_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(device_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(10)

        header_row = QHBoxLayout()
        device_icon = QLabel()
        set_themed_pixmap(device_icon, "smartphone", "accent", size=16)
        self._dev_title_lbl = QLabel()
        self._dev_title_lbl.setProperty("role", "sectionTitle")
        self._read_dev_btn = QPushButton()
        self._read_dev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._read_dev_btn, "refresh", "text_primary", size=14)
        self._read_dev_btn.clicked.connect(self.request_device_read.emit)
        header_row.addWidget(device_icon)
        header_row.addWidget(self._dev_title_lbl, 1)
        header_row.addWidget(self._read_dev_btn)
        panel_layout.addLayout(header_row)

        self._dev_empty_lbl = QLabel()
        self._dev_empty_lbl.setProperty("role", "secondary")
        self._dev_empty_lbl.setWordWrap(True)
        panel_layout.addWidget(self._dev_empty_lbl)

        self._dev_adb_box = QWidget()
        self._dev_adb_box.setVisible(False)
        adb_box_layout = QHBoxLayout(self._dev_adb_box)
        adb_box_layout.setContentsMargins(0, 0, 0, 0)
        adb_box_layout.setSpacing(10)
        self._dev_adb_lbl = QLabel()
        self._dev_adb_lbl.setProperty("role", "secondary")
        self._dev_adb_lbl.setWordWrap(True)
        self._reboot_fb_btn = QPushButton()
        self._reboot_fb_btn.setProperty("variant", "primary")
        self._reboot_fb_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._reboot_fb_btn, "flash", "accent_on", size=13)
        self._reboot_fb_btn.clicked.connect(self.request_reboot_to_fastboot.emit)
        adb_box_layout.addWidget(self._dev_adb_lbl, 1)
        adb_box_layout.addWidget(self._reboot_fb_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        panel_layout.addWidget(self._dev_adb_box)

        self._dev_grid_widget = QWidget()
        self._dev_grid_widget.setVisible(False)
        device_grid = QGridLayout(self._dev_grid_widget)
        device_grid.setContentsMargins(0, 0, 0, 0)
        device_grid.setHorizontalSpacing(14)
        device_grid.setVerticalSpacing(8)

        self._dev_keys: Dict[str, QLabel] = {}
        self._dev_vals: Dict[str, QLabel] = {}
        for field_key, row_idx, col_idx in DEVICE_INFO_FIELDS:
            cell_layout = QVBoxLayout()
            cell_layout.setSpacing(2)
            key_label = QLabel()
            key_label.setProperty("role", "metaKey")
            value_label = QLabel("—")
            value_label.setProperty("role", "mono")
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cell_layout.addWidget(key_label)
            cell_layout.addWidget(value_label)
            device_grid.addLayout(cell_layout, row_idx, col_idx)
            self._dev_keys[field_key] = key_label
            self._dev_vals[field_key] = value_label
        panel_layout.addWidget(self._dev_grid_widget)
        return device_panel

    def _build_preflight_panel(self) -> QFrame:
        """Dựng thẻ kiểm tra an toàn 3 lớp (Kết nối / Mở khóa BL / Khớp codename) và nút Flash."""
        check_panel = QFrame()
        check_panel.setProperty("panel", True)
        panel_layout = QVBoxLayout(check_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(8)

        header_row = QHBoxLayout()
        shield_icon = QLabel()
        set_themed_pixmap(shield_icon, "shield_check", "success_fg", size=16)
        self._preflight_title_lbl = QLabel()
        self._preflight_title_lbl.setProperty("role", "sectionTitle")
        header_row.addWidget(shield_icon)
        header_row.addWidget(self._preflight_title_lbl, 1)
        panel_layout.addLayout(header_row)

        self._check_rows: Dict[str, tuple[QLabel, StatusPill]] = {}
        for check_key in PREFLIGHT_CHECK_KEYS:
            row_layout = QHBoxLayout()
            row_layout.setSpacing(10)
            row_label = QLabel()
            row_label.setProperty("role", "secondary")
            status_pill = StatusPill("", "neutral", "x_circle")
            row_layout.addWidget(row_label, 1)
            row_layout.addWidget(status_pill)
            panel_layout.addLayout(row_layout)
            self._check_rows[check_key] = (row_label, status_pill)

        self._blocked_hint_lbl = QLabel()
        self._blocked_hint_lbl.setProperty("role", "warning")
        self._blocked_hint_lbl.setWordWrap(True)
        panel_layout.addWidget(self._blocked_hint_lbl)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._start_flash_btn = QPushButton()
        self._start_flash_btn.setProperty("variant", "primary")
        self._start_flash_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._start_flash_btn, "flash", "accent_on", size=15)
        self._start_flash_btn.setEnabled(False)
        self._start_flash_btn.clicked.connect(self._on_start_flash_clicked)

        self._abort_btn = QPushButton()
        self._abort_btn.setProperty("variant", "danger")
        self._abort_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._abort_btn, "square", "danger_btn_on", size=14)
        self._abort_btn.setVisible(False)
        self._abort_btn.clicked.connect(self._on_abort_clicked)

        action_row.addWidget(self._start_flash_btn, 1)
        action_row.addWidget(self._abort_btn)
        panel_layout.addLayout(action_row)
        return check_panel

    def _build_progress_and_log_area(self) -> QWidget:
        """Dựng thanh tiến trình theo bước và khung log Fastboot ở nửa dưới."""
        bottom_widget = QWidget()
        bottom_layout = QVBoxLayout(bottom_widget)
        bottom_layout.setContentsMargins(0, 4, 0, 0)
        bottom_layout.setSpacing(8)

        progress_frame = QFrame()
        progress_frame.setProperty("panel", True)
        progress_layout = QVBoxLayout(progress_frame)
        progress_layout.setContentsMargins(14, 10, 14, 10)
        progress_layout.setSpacing(6)

        status_row = QHBoxLayout()
        self._phase_pill = StatusPill("Idle", "neutral", "flash")
        self._flash_status_lbl = QLabel()
        self._flash_status_lbl.setProperty("role", "secondary")
        self._flash_pct_lbl = QLabel("0%")
        self._flash_pct_lbl.setProperty("role", "mono")
        status_row.addWidget(self._phase_pill)
        status_row.addWidget(self._flash_status_lbl, 1)
        status_row.addWidget(self._flash_pct_lbl)

        self._flash_progress = QProgressBar()
        self._flash_progress.setRange(0, 100)
        self._flash_progress.setValue(0)

        progress_layout.addLayout(status_row)
        progress_layout.addWidget(self._flash_progress)
        bottom_layout.addWidget(progress_frame)

        self._log_console = LogConsole(self.i18n, "flash.log_section")
        bottom_layout.addWidget(self._log_console, 1)
        return bottom_widget

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._log_console.retranslate()
        self._rom_title_lbl.setText(translate("flash.rom_section"))
        self._rom_path_input.setPlaceholderText(translate("flash.rom_placeholder"))
        self._rom_browse_btn.setText(translate("flash.rom_browse"))

        self._mode_title_lbl.setText(translate("flash.mode_section"))
        self._radio_update.setText(translate("flash.mode_update_title"))
        self._update_desc_lbl.setText(translate("flash.mode_update_desc"))
        self._radio_clean.setText(translate("flash.mode_clean_title"))
        self._clean_desc_lbl.setText(translate("flash.mode_clean_desc"))
        self._options_title_lbl.setText(translate("flash.options_title"))
        self._skip_abl_chk.setText(translate("flash.skip_abl_chk"))
        self._skip_init_boot_chk.setText(translate("flash.skip_init_boot_chk"))
        self._skip_modem_chk.setText(translate("flash.skip_modem_chk"))
        self._skip_modemfirmware_chk.setText(translate("flash.skip_modemfirmware_chk"))
        self._skip_boot_chk.setText(translate("flash.skip_boot_chk"))
        self._auto_reboot_chk.setText(translate("flash.auto_reboot_chk"))

        self._dev_title_lbl.setText(translate("flash.device_section"))
        is_reading = bool(self.device_store and self.device_store.is_reading)
        self._read_dev_btn.setText(
            translate("topbar.reading_device") if is_reading else translate("flash.device_read_btn")
        )
        self._dev_empty_lbl.setText(translate("flash.device_empty"))
        self._reboot_fb_btn.setText(translate("flash.reboot_to_fastboot_btn"))
        self._dev_keys["serial"].setText(translate("flash.dev_serial"))
        self._dev_keys["product"].setText(translate("flash.dev_product"))
        self._dev_keys["unlocked"].setText(translate("flash.dev_unlocked"))
        self._dev_keys["slot"].setText(translate("flash.dev_slot"))
        self._dev_keys["super"].setText(translate("flash.dev_super"))
        self._dev_keys["anti"].setText(translate("flash.dev_anti"))

        self._preflight_title_lbl.setText(translate("flash.preflight_section"))
        self._check_rows["connected"][0].setText(translate("flash.check_connected"))
        self._check_rows["unlocked"][0].setText(translate("flash.check_unlocked"))
        self._check_rows["codename"][0].setText(translate("flash.check_codename"))
        self._blocked_hint_lbl.setText(translate("flash.status_preflight_blocked"))

        self._start_flash_btn.setText(translate("flash.start_flash"))
        self._abort_btn.setText(translate("flash.abort_flash"))

        if not self._controller.is_running:
            self._flash_status_lbl.setText(translate("flash.status_idle"))

        self._refresh_rom_summary()
        self._refresh_device_view()
        self._refresh_preflight()

    def apply_theme(self) -> None:
        self._radio_clean.setStyleSheet(f"font-weight: 600; color: {T.danger_fg};")
        self._on_flash_mode_changed()

    def is_busy(self) -> bool:
        return self._controller.is_running

    def set_device_info(self, device: Optional[DeviceInfo]) -> None:
        self._device_info = device
        self._refresh_device_view()
        self._refresh_preflight()

    def sync_from_device_store(self) -> None:
        """Đồng bộ tức thì thông tin thiết bị từ DeviceStateStore dùng chung mà không cần đọc lại."""
        if self.device_store is not None:
            self._device_info = self.device_store.device_info
            self._on_device_reading_changed(self.device_store.is_reading)
            self._refresh_device_view()
            self._refresh_preflight()

    def _on_device_reading_changed(self, reading: bool) -> None:
        translate = self.i18n.t
        if not self._controller.is_running:
            self._read_dev_btn.setEnabled(not reading)
        self._read_dev_btn.setText(
            translate("topbar.reading_device") if reading else translate("flash.device_read_btn")
        )

    def load_rom_folder(self, folder_str: str) -> None:
        self._rom_dir = Path(folder_str)
        self._rom_path_input.setText(str(self._rom_dir))
        self._rebuild_plan()

    def _browse_rom_folder(self) -> None:
        start_dir = str(self._rom_dir) if self._rom_dir else ""
        selected_folder = QFileDialog.getExistingDirectory(
            self, self.i18n.t("flash.rom_browse"), start_dir
        )
        if selected_folder:
            self.load_rom_folder(selected_folder)

    def _current_flash_mode(self) -> FlashMode:
        return (
            FlashMode.CLEAN_WIPE_DATA
            if self._radio_clean.isChecked()
            else FlashMode.UPDATE_KEEP_DATA
        )

    def _on_flash_mode_changed(self) -> None:
        is_clean_mode = self._radio_clean.isChecked()
        set_dynamic_prop(self._update_card, "selected", not is_clean_mode)
        set_dynamic_prop(self._clean_card, "selected", is_clean_mode)
        set_dynamic_prop(
            self._start_flash_btn, "variant", "danger" if is_clean_mode else "primary"
        )
        self._start_flash_btn.setIcon(
            svg_icon("flash", T.danger_btn_on if is_clean_mode else T.accent_on, size=15)
        )
        if self._rom_dir:
            self._rebuild_plan()

    def _selected_skip_partitions(self) -> list[str]:
        skip_checks = (
            (self._skip_abl_chk, "abl"),
            (self._skip_init_boot_chk, "init_boot"),
            (self._skip_modem_chk, "modem"),
            (self._skip_modemfirmware_chk, "modemfirmware"),
            (self._skip_boot_chk, "boot"),
        )
        return [name for checkbox, name in skip_checks if checkbox.isChecked()]

    def _on_flash_options_changed(self) -> None:
        if self._rom_dir:
            self._rebuild_plan()

    def _rebuild_plan(self) -> None:
        if not self._rom_dir:
            self._plan = None
            self._refresh_rom_summary()
            self._refresh_preflight()
            return
        try:
            fallback_fastboot = self.tool_manager.resolve_fastboot_exe()
            self._plan = inspect_fastboot_rom_folder(
                self._rom_dir,
                flash_mode=self._current_flash_mode(),
                fallback_fastboot_exe=fallback_fastboot,
                skip_partitions=self._selected_skip_partitions(),
                auto_reboot=self._auto_reboot_chk.isChecked(),
            )
            self._rom_error_banner.setVisible(False)
            extra_notes = ""
            if self._plan.skipped_by_option:
                extra_notes += f", skipped={','.join(self._plan.skipped_by_option)}"
            if not self._plan.auto_reboot:
                extra_notes += ", auto_reboot=off"
            self._log_console.append_log(
                "OK",
                f"Loaded Fastboot ROM '{self._rom_dir.name}': codename={self._plan.codename or '?'}, "
                f"mode={self._plan.conversion_mode.value}, steps={len(self._plan.steps)}{extra_notes}",
            )
        except FlashPlanError as exc:
            self._plan = None
            self._rom_error_banner.set_content("danger", self.i18n.t("common.error"), str(exc))
            self._rom_error_banner.setVisible(True)
            self._log_console.append_log("ERROR", str(exc))
        self._refresh_rom_summary()
        self._refresh_preflight()

    def _refresh_rom_summary(self) -> None:
        translate = self.i18n.t
        if not self._plan:
            self._rom_summary_lbl.setText(translate("flash.rom_not_loaded"))
            return
        mode_label = (
            "Hybrid fastbootd"
            if self._plan.conversion_mode == ConversionMode.HYBRID_FASTBOOTD
            else "MiFlash super.img"
        )
        codename_display = self._plan.codename or translate("common.unknown")
        if self._plan.rom_region:
            codename_display = f"{codename_display} [{self._plan.rom_region}]"
        summary_text = translate(
            "flash.rom_summary",
            codename=codename_display,
            mode=mode_label,
            steps=len(self._plan.steps),
        )
        if self._plan.skipped_by_option:
            summary_text += " · " + translate(
                "flash.rom_summary_skip", parts=", ".join(self._plan.skipped_by_option)
            )
        if not self._plan.auto_reboot:
            summary_text += " · " + translate("flash.rom_summary_no_reboot")
        self._rom_summary_lbl.setText(summary_text)

    def _refresh_device_view(self) -> None:
        translate = self.i18n.t
        device = self._device_info
        if not device or not device.is_connected:
            self._dev_empty_lbl.setVisible(True)
            self._dev_adb_box.setVisible(False)
            self._dev_grid_widget.setVisible(False)
            return

        if device.is_adb:
            self._dev_empty_lbl.setVisible(False)
            self._dev_adb_box.setVisible(True)
            self._dev_grid_widget.setVisible(False)
            self._dev_adb_lbl.setText(
                translate(
                    "flash.device_adb_notice",
                    device=device.product or device.model or translate("common.unknown"),
                    serial=device.serial,
                )
            )
            self._reboot_fb_btn.setEnabled(
                device.adb_state not in ("unauthorized", "offline")
                and not self._controller.is_running
            )
            return

        self._dev_empty_lbl.setVisible(False)
        self._dev_adb_box.setVisible(False)
        self._dev_grid_widget.setVisible(True)
        self._dev_vals["serial"].setText(device.serial)
        self._dev_vals["product"].setText(device.product or translate("common.unknown"))
        if device.unlocked is True:
            self._dev_vals["unlocked"].setText(f"{translate('topbar.unlocked')} (yes)")
            self._dev_vals["unlocked"].setStyleSheet(
                f"font-family: {T.font_mono}; font-size: 12px; font-weight: 600; color: {T.success_fg};"
            )
        elif device.unlocked is False:
            self._dev_vals["unlocked"].setText(f"{translate('topbar.locked')} (no)")
            self._dev_vals["unlocked"].setStyleSheet(
                f"font-family: {T.font_mono}; font-size: 12px; font-weight: 600; color: {T.danger_fg};"
            )
        else:
            self._dev_vals["unlocked"].setText(device.unlocked_raw or translate("common.unknown"))
            self._dev_vals["unlocked"].setStyleSheet(
                f"font-family: {T.font_mono}; font-size: 12px; color: {T.warning_fg};"
            )

        slot_val = device.current_slot.upper() if device.current_slot else "—"
        slot_count = str(device.slot_count) if device.slot_count else "—"
        slot_text = f"{slot_val} / {slot_count}"
        if device.is_fastbootd:
            slot_text += " (fastbootd)"
        self._dev_vals["slot"].setText(slot_text)

        if device.super_size_bytes:
            self._dev_vals["super"].setText(
                f"{format_bytes(device.super_size_bytes)} ({device.super_size_raw})"
            )
        else:
            self._dev_vals["super"].setText("—")

        self._dev_vals["anti"].setText(device.anti or "—")

    def _refresh_preflight(self) -> None:
        translate = self.i18n.t
        connected, unlocked, codename_ok = evaluate_preflight_checks(
            self._device_info, self._plan
        )
        check_results = {
            "connected": connected,
            "unlocked": unlocked,
            "codename": codename_ok,
        }
        for check_key, passed in check_results.items():
            _, status_pill = self._check_rows[check_key]
            if passed:
                status_pill.set_state(translate("flash.check_pass"), "success", "check_circle")
            else:
                status_pill.set_state(translate("flash.check_fail"), "danger", "x_circle")

        all_passed = connected and unlocked and codename_ok and self._plan is not None
        self._blocked_hint_lbl.setVisible(not all_passed)
        self._start_flash_btn.setEnabled(all_passed and not self._controller.is_running)

    def _on_start_flash_clicked(self) -> None:
        if not self._plan or not self._device_info:
            return
        fastboot_exe = self._plan.fastboot_exe or self.tool_manager.resolve_fastboot_exe()
        if not fastboot_exe or not fastboot_exe.is_file():
            QMessageBox.critical(
                self,
                self.i18n.t("common.error"),
                "fastboot.exe not found. Download Android Platform-Tools in the Tools tab.",
            )
            return

        is_clean_flash = self._plan.flash_mode == FlashMode.CLEAN_WIPE_DATA
        pkg_mode_label = (
            "Hybrid Fastboot (fastbootd)"
            if self._plan.conversion_mode == ConversionMode.HYBRID_FASTBOOTD
            else "MiFlash super.img (bootloader)"
        )
        flash_mode_label = self.i18n.t(
            "flash.mode_clean_title" if is_clean_flash else "flash.mode_update_title"
        )

        dialog = DoubleConfirmFlashDialog(
            i18n=self.i18n,
            codename=self._plan.codename or self._device_info.product,
            serial=self._device_info.serial,
            rom_dir=str(self._plan.rom_dir),
            pkg_mode_label=pkg_mode_label,
            flash_mode_label=flash_mode_label,
            step_count=len(self._plan.steps),
            is_clean_flash=is_clean_flash,
            skipped_partitions=self._plan.skipped_by_option,
            auto_reboot=self._plan.auto_reboot,
            parent=self,
        )
        if dialog.exec() != DoubleConfirmFlashDialog.DialogCode.Accepted:
            return

        self._set_flashing_ui(True)
        self._flash_progress.setValue(0)
        set_dynamic_prop(self._flash_progress, "state", "")
        self._flash_pct_lbl.setText("0%")
        self._controller.start_flash(self._plan, self._device_info.serial, fastboot_exe)

    def _on_abort_clicked(self) -> None:
        answer = QMessageBox.warning(
            self,
            self.i18n.t("flash.abort_confirm_title"),
            self.i18n.t("flash.abort_confirm_body"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._controller.abort()

    def _set_flashing_ui(self, running: bool) -> None:
        self._start_flash_btn.setEnabled(not running)
        self._abort_btn.setVisible(running)
        self._rom_browse_btn.setEnabled(not running)
        self._rom_panel.set_drop_enabled(not running)
        self._read_dev_btn.setEnabled(not running)
        self._radio_update.setEnabled(not running)
        self._radio_clean.setEnabled(not running)
        self._skip_abl_chk.setEnabled(not running)
        self._skip_init_boot_chk.setEnabled(not running)
        self._skip_modem_chk.setEnabled(not running)
        self._skip_modemfirmware_chk.setEnabled(not running)
        self._skip_boot_chk.setEnabled(not running)
        self._auto_reboot_chk.setEnabled(not running)

    def _on_step_started(self, idx: int, total: int, phase: str, label: str) -> None:
        variant = "info" if phase in ("transition", "fastbootd") else "accent"
        self._phase_pill.set_state(phase.upper(), variant, "flash")
        self._flash_status_lbl.setText(f"[{idx}/{total}] {label}")

    def _on_progress_changed(self, percent: int, detail: str) -> None:
        self._flash_progress.setValue(max(0, min(100, percent)))
        self._flash_pct_lbl.setText(f"{percent}%")
        self._flash_status_lbl.setText(detail)

    def _on_flash_log(self, level: str, message: str) -> None:
        self._log_console.append_log(level, message)

    def _on_step_failed_prompt(
        self,
        step_index: int,
        total_steps: int,
        partition_name: str,
        step_label: str,
        exit_code: int,
        error_output: str,
        is_critical: bool,
    ) -> None:
        self._phase_pill.set_state(
            self.i18n.t("flash.phase_paused"), "warning", "alert_triangle"
        )
        dialog = FlashStepErrorDialog(
            i18n=self.i18n,
            step_index=step_index,
            total_steps=total_steps,
            partition_name=partition_name,
            step_label=step_label,
            exit_code=exit_code,
            error_output=error_output,
            is_critical=is_critical,
            parent=self,
        )
        dialog.exec()

        if dialog.chosen_action == FlashStepErrorDialog.ACTION_RETRY:
            self._controller.retry_failed_step()
        elif dialog.chosen_action == FlashStepErrorDialog.ACTION_SKIP:
            self._controller.skip_failed_step()
        else:
            self._controller.stop_after_failure()

    def _on_flash_finished(self, ok: bool, summary: str) -> None:
        self._set_flashing_ui(False)
        self._refresh_preflight()
        skipped_steps = self._controller.skipped_steps
        if ok and skipped_steps:
            self._phase_pill.set_state(
                self.i18n.t("flash.pill_completed_skipped"), "warning", "alert_triangle"
            )
            self._flash_progress.setValue(100)
            set_dynamic_prop(self._flash_progress, "state", "")
            self._flash_pct_lbl.setText("100%")
            self._flash_status_lbl.setText(
                self.i18n.t(
                    "flash.status_completed_skipped",
                    count=len(skipped_steps),
                    items=", ".join(skipped_steps),
                )
            )
            return
        if ok:
            self._phase_pill.set_state(
                self.i18n.t("common.success"), "success", "check_circle"
            )
            self._flash_progress.setValue(100)
            set_dynamic_prop(self._flash_progress, "state", "success")
            self._flash_pct_lbl.setText("100%")
        else:
            self._phase_pill.set_state(self.i18n.t("common.error"), "danger", "x_circle")
            set_dynamic_prop(self._flash_progress, "state", "danger")
        self._flash_status_lbl.setText(summary)
