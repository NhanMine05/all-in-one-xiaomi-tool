"""Trang Chuyển đổi Recovery ROM sang Fastboot ROM: phân tích ZIP, chọn phân vùng và xuất gói flash."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
    QTableWidgetItem,
    QWidget,
)

from core.config_store import ConfigStore
from core.converter import (
    ConversionWorker,
    SuperSizeOverflowError,
    check_disk_space,
    estimate_required_disk_bytes,
    validate_super_partition_budget,
)
from core.device_manager import DeviceStateStore
from core.i18n import I18nManager
from core.models import (
    ArchiveFormat,
    ConversionConfig,
    ConversionMode,
    DEFAULT_SUPER_GROUP_OVERHEAD,
    DEFAULT_SUPER_METADATA_SIZE,
    DeviceInfo,
    PartitionInfo,
    RomInfo,
    SuperBuildConfig,
    format_bytes,
    parse_size_bytes,
    parse_strict_super_size,
)
from core.rom_inspector import RomInspectorWorker, build_fastboot_rom_name
from core.tool_manager import ToolManager
from ui.convert_panels import build_convert_page_layout
from ui.theme import TOKENS as T
from ui.widgets import set_dynamic_prop

INSPECT_CANCEL_WAIT_MS = 1500
FILTER_ALL = "all"
FILTER_LOGICAL = "logical"
FILTER_PHYSICAL = "physical"
PARTITION_COL_CHECK = 0
PARTITION_COL_NAME = 1
PARTITION_COL_TYPE = 2
PARTITION_COL_SIZE = 3
TABLE_MONO_FONT_FAMILY = "Cascadia Mono"
TABLE_MONO_FONT_SIZE = 9
DEFAULT_META_SIZE_FALLBACK = str(DEFAULT_SUPER_METADATA_SIZE)


class ConvertPage(QWidget):
    """Không gian làm việc chính để phân tích Recovery ROM ZIP và chuyển đổi sang Fastboot ROM."""

    open_in_flash_requested = Signal(str)
    open_tools_requested = Signal()
    request_device_read = Signal()

    def __init__(
        self,
        i18n: I18nManager,
        config_store: ConfigStore,
        tool_manager: ToolManager,
        device_store: Optional[DeviceStateStore] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.config_store = config_store
        self.tool_manager = tool_manager
        self.device_store = device_store

        self._rom_info: Optional[RomInfo] = None
        self._device_info: Optional[DeviceInfo] = (
            device_store.device_info if device_store else None
        )
        self._inspect_worker: Optional[RomInspectorWorker] = None
        self._convert_worker: Optional[ConversionWorker] = None
        self._filter_mode: str = FILTER_ALL
        self._selection_map: Dict[str, bool] = {}
        self._last_output_dir: str = ""
        # Cờ chặn vòng lặp tín hiệu itemChanged khi cập nhật hàng loạt checkbox bảng
        self._populating_table: bool = False
        self._super_size_error_key: str = ""

        self._build_ui()
        if self.device_store is not None:
            self.device_store.device_changed.connect(self.set_device_info)
        self.retranslate()

    def _build_ui(self) -> None:
        """Khởi tạo bố cục qua bộ dựng panel và đặt trạng thái lọc/chế độ mặc định."""
        build_convert_page_layout(self)
        self._set_filter_mode(FILTER_ALL)
        self._on_mode_changed()

    def _format_vab_status(self, rom_info: RomInfo) -> str:
        """Định dạng chuỗi trạng thái Virtual A/B (có kèm ghi chú nén nếu ROM hỗ trợ)."""
        vab_text = (
            self.i18n.t("common.yes")
            if rom_info.dynamic_info.virtual_ab
            else self.i18n.t("common.no")
        )
        if rom_info.dynamic_info.virtual_ab_compression:
            vab_text += " (Compressed)"
        return vab_text

    def _set_post_actions_visible(self, visible: bool) -> None:
        """Ẩn hoặc hiện cụm nút sau khi hoàn tất (Mở sang Flash / Mở thư mục xuất)."""
        self._post_actions_widget.setVisible(visible)
        self._open_flash_btn.setVisible(visible)
        self._open_folder_btn.setVisible(visible)

    def retranslate(self) -> None:
        """Cập nhật toàn bộ chuỗi giao diện khi người dùng đổi ngôn ngữ VI <-> EN."""
        translate = self.i18n.t
        self._drop_zone.retranslate()
        self._log_console.retranslate()
        self._meta_title_lbl.setText(translate("convert.meta_section"))
        self._meta_keys["codename"].setText(translate("convert.meta_codename"))
        self._meta_keys["version"].setText(translate("convert.meta_version"))
        self._meta_keys["android"].setText(translate("convert.meta_android"))
        self._meta_keys["patch"].setText(translate("convert.meta_patch"))
        self._meta_keys["group"].setText(translate("convert.meta_group"))
        self._meta_keys["vab"].setText(translate("convert.meta_vab"))

        self._parts_title_lbl.setText(translate("convert.partitions_section"))
        self._sel_all_btn.setText(translate("convert.select_all"))
        self._sel_none_btn.setText(translate("convert.select_none"))
        self._sel_logical_btn.setText(translate("convert.select_logical"))
        self._search_input.setPlaceholderText(translate("convert.search_placeholder"))
        self._chip_all.setText(translate("convert.filter_all"))
        self._chip_logical.setText(translate("convert.filter_logical"))
        self._chip_physical.setText(translate("convert.filter_physical"))
        self._fallback_lbl.setText(translate("convert.fallback_notice"))

        self._table.setHorizontalHeaderLabels(
            [
                translate("convert.col_use"),
                translate("convert.col_name"),
                translate("convert.col_type"),
                translate("convert.col_size"),
            ]
        )
        if self._rom_info:
            self._populate_partition_table()

        self._mode_section_lbl.setText(translate("convert.mode_section"))
        self._radio_hybrid.setText(translate("convert.mode_hybrid_title"))
        self._hybrid_badge.set_state(translate("convert.mode_hybrid_badge"), "accent")
        self._hybrid_desc_lbl.setText(translate("convert.mode_hybrid_desc"))

        self._radio_super.setText(translate("convert.mode_super_title"))
        self._super_badge.set_state(translate("convert.mode_super_badge"), "info")
        self._super_desc_lbl.setText(translate("convert.mode_super_desc"))

        self._sp_header_lbl.setText(translate("convert.super_params_section"))
        self._fill_device_btn.setText(translate("convert.super_fill_device"))
        self._super_size_lbl.setText(translate("convert.super_size_label"))
        self._super_size_input.setPlaceholderText(
            translate("convert.super_size_placeholder")
        )
        self._group_name_lbl.setText(translate("convert.super_group_label"))
        self._group_size_lbl.setText(translate("convert.super_group_size_label"))
        self._slots_lbl.setText(translate("convert.super_slots_label"))
        self._meta_size_lbl.setText(translate("convert.super_meta_size_label"))
        self._cleanup_logical_chk.setText(translate("convert.super_cleanup_check"))

        self._out_section_lbl.setText(translate("convert.output_section"))
        self._out_dir_lbl.setText(translate("convert.output_dir_label"))
        self._out_browse_btn.setText(translate("common.browse"))
        self._archive_lbl.setText(translate("convert.archive_label"))
        self._archive_combo.setItemText(0, translate("convert.archive_none"))
        self._archive_combo.setItemText(1, translate("convert.archive_zip"))
        self._archive_combo.setItemText(2, translate("convert.archive_tgz"))
        self._no_relock_lbl.setText(translate("convert.no_relock_note"))

        self._start_btn.setText(translate("convert.start_convert"))
        self._cancel_btn.setText(translate("convert.cancel_convert"))
        self._open_flash_btn.setText(translate("convert.open_in_flash"))
        self._open_folder_btn.setText(translate("common.open_folder"))

        self._stepper.set_labels(
            [
                translate("convert.step_preflight"),
                translate("convert.step_extract"),
                translate("convert.step_build"),
                translate("convert.step_package"),
            ]
        )

        self._validate_super_size_state()

        if not self._rom_info:
            self._status_lbl.setText(translate("convert.status_idle"))
        else:
            self._meta_vals["vab"].setText(self._format_vab_status(self._rom_info))
            self._refresh_region_pill(self._rom_info)
            if not self._is_converting():
                self._status_lbl.setText(
                    translate(
                        "convert.status_ready",
                        codename=self._rom_info.codename or translate("common.unknown"),
                        count=len(self._rom_info.partitions),
                    )
                )
            self._update_mismatch_banner()
            self._update_storage_and_budget()
            self._update_disk_space_indicator()

    # ================= ĐỒNG BỘ THIẾT BỊ & TRẠNG THÁI CHẠY =================
    def set_device_info(self, device: Optional[DeviceInfo]) -> None:
        """Nhận thông tin thiết bị mới từ DeviceStateStore và tự điền super size nếu đang trống."""
        self._device_info = device
        self._update_mismatch_banner()
        if device and device.super_size_bytes and not self._super_size_input.text().strip():
            self._super_size_input.setText(str(device.super_size_bytes))
            self._validate_super_size_state()
            self._update_storage_and_budget()

    def is_busy(self) -> bool:
        return bool(
            (self._convert_worker and self._convert_worker.isRunning())
            or (self._inspect_worker and self._inspect_worker.isRunning())
        )

    def cancel_active_jobs(self) -> None:
        if self._inspect_worker and self._inspect_worker.isRunning():
            self._inspect_worker.cancel()
        if self._convert_worker and self._convert_worker.isRunning():
            self._convert_worker.cancel()

    # ================= PHÂN TÍCH RECOVERY ROM =================
    def load_rom_zip(self, zip_path_str: str) -> None:
        """Khởi chạy worker phân tích file Recovery ROM ZIP ở luồng nền."""
        if self._is_converting():
            return
        if self._inspect_worker and self._inspect_worker.isRunning():
            self._inspect_worker.cancel()
            self._inspect_worker.wait(INSPECT_CANCEL_WAIT_MS)

        zip_path = Path(zip_path_str)
        self._error_banner.setVisible(False)
        self._set_post_actions_visible(False)
        self._region_pill.setVisible(False)
        self._inspect_pill.set_state(self.i18n.t("common.loading"), "accent", "refresh")
        self._inspect_pill.setVisible(True)
        self._status_lbl.setText(self.i18n.t("convert.inspecting"))
        self._stepper.reset()
        self._progress_bar.setRange(0, 0)  # Chạy thanh vô định trong lúc đọc metadata

        payload_dumper_exe, _ = self.tool_manager.resolve_payload_dumper()
        worker = RomInspectorWorker(zip_path, payload_dumper_exe, self)
        worker.log_message.connect(self._log_console.append_log)
        worker.finished_ok.connect(self._on_inspect_ok)
        worker.failed.connect(self._on_inspect_failed)
        self._inspect_worker = worker
        worker.start()

    def _refresh_region_pill(self, info: RomInfo) -> None:
        """Hiển thị huy hiệu vùng ROM (China / Global / EEA / ...) ngay trên thẻ thông tin ROM."""
        region = info.rom_region
        if not region:
            self._region_pill.setVisible(False)
            return
        variant = "warning" if region == "China" else ("accent" if region == "Global" else "info")
        self._region_pill.set_state(self.i18n.t("convert.region_badge", region=region), variant, "info")
        self._region_pill.setVisible(True)

    def _on_inspect_ok(self, info: RomInfo) -> None:
        """Đổ dữ liệu metadata, tự gợi ý thông số super/thư mục xuất và nạp bảng phân vùng."""
        self._rom_info = info
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._pct_lbl.setText("0%")
        self._drop_zone.set_loaded_file(info.zip_path, info.zip_size_bytes)
        self._inspect_pill.set_state(self.i18n.t("common.ready"), "success", "check_circle")
        self._refresh_region_pill(info)
        self._error_banner.setVisible(False)

        # Đổ thông tin metadata lên lưới 6 ô
        self._meta_vals["codename"].setText(info.codename or self.i18n.t("common.unknown"))
        self._meta_vals["version"].setText(
            info.miui_or_hyperos_version or self.i18n.t("common.unknown")
        )
        android_text = info.android_version or self.i18n.t("common.unknown")
        if info.sdk_level:
            android_text = f"Android {android_text} (API {info.sdk_level})"
        self._meta_vals["android"].setText(android_text)
        self._meta_vals["patch"].setText(info.security_patch or "—")
        self._meta_vals["group"].setText(info.dynamic_info.group_name or "—")
        self._meta_vals["vab"].setText(self._format_vab_status(info))

        # Ưu tiên điền tham số super theo thứ tự: dynamic_partitions_info -> máy đang cắm -> group_size + overhead
        if info.dynamic_info.group_name:
            self._group_name_input.setText(info.dynamic_info.group_name)
        if info.dynamic_info.group_size:
            self._group_size_input.setText(str(info.dynamic_info.group_size))
        if info.dynamic_info.super_device_size:
            self._super_size_input.setText(str(info.dynamic_info.super_device_size))
        elif self._device_info and self._device_info.super_size_bytes:
            self._super_size_input.setText(str(self._device_info.super_size_bytes))
        elif info.dynamic_info.group_size:
            self._super_size_input.setText(
                str(info.dynamic_info.group_size + DEFAULT_SUPER_GROUP_OVERHEAD)
            )

        # Gợi ý tên thư mục / gói Fastboot ROM sạch (kèm vùng + bản ROM, không có ngày tháng hay mã băm)
        base_output_dir = Path(
            self.config_store.settings.default_output_dir
            or (info.zip_path.parent / "fastboot_output")
        )
        folder_name = build_fastboot_rom_name(info)
        self._out_dir_input.setText(str(base_output_dir / folder_name))

        # Mặc định chọn toàn bộ phân vùng
        self._selection_map = {partition.name: True for partition in info.partitions}
        self._fallback_lbl.setVisible(info.used_logical_fallback)
        self._populate_partition_table()
        self._validate_super_size_state()
        self._update_mismatch_banner()
        self._update_storage_and_budget()
        self._update_disk_space_indicator()

        self._status_lbl.setText(
            self.i18n.t(
                "convert.status_ready",
                codename=info.codename or "unknown",
                count=len(info.partitions),
            )
        )

    def _on_inspect_failed(self, error_type: str, message: str) -> None:
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._inspect_pill.set_state(self.i18n.t("common.error"), "danger", "x_circle")
        title = self.i18n.t("common.error")
        body = (
            self.i18n.t("convert.err_missing_dumper")
            if error_type == "missing_tool"
            else message
        )
        self._error_banner.set_content("danger", title, body)
        self._error_banner.setVisible(True)
        self._status_lbl.setText(body)

    # ================= BẢNG PHÂN VÙNG & THỐNG KÊ DUNG LƯỢNG =================
    def _populate_partition_table(self) -> None:
        """Dựng lại các dòng phân vùng trong QTableWidget theo `_rom_info` và `_selection_map`."""
        if not self._rom_info:
            self._table.setRowCount(0)
            return

        self._populating_table = True
        try:
            partitions = self._rom_info.partitions
            self._table.setRowCount(len(partitions))
            mono_font = QFont(TABLE_MONO_FONT_FAMILY, TABLE_MONO_FONT_SIZE)
            mono_font.setStyleHint(QFont.StyleHint.Monospace)

            for row_idx, partition in enumerate(partitions):
                check_item = QTableWidgetItem()
                check_item.setFlags(
                    Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                )
                is_checked = self._selection_map.get(partition.name, True)
                check_item.setCheckState(
                    Qt.CheckState.Checked if is_checked else Qt.CheckState.Unchecked
                )
                check_item.setData(Qt.ItemDataRole.UserRole, partition.name)

                name_item = QTableWidgetItem(partition.name)
                name_item.setFont(mono_font)
                name_item.setData(Qt.ItemDataRole.UserRole, partition.partition_type.value)

                type_label = (
                    self.i18n.t("convert.type_logical")
                    if partition.is_logical
                    else self.i18n.t("convert.type_physical")
                )
                type_item = QTableWidgetItem(type_label)
                type_item.setForeground(
                    QColor(T.info_fg if partition.is_logical else T.accent_soft_fg)
                )

                size_item = QTableWidgetItem(partition.formatted_size)
                size_item.setFont(mono_font)
                size_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                size_item.setToolTip(f"{partition.size_bytes:,} bytes")

                self._table.setItem(row_idx, PARTITION_COL_CHECK, check_item)
                self._table.setItem(row_idx, PARTITION_COL_NAME, name_item)
                self._table.setItem(row_idx, PARTITION_COL_TYPE, type_item)
                self._table.setItem(row_idx, PARTITION_COL_SIZE, size_item)
        finally:
            self._populating_table = False

        self._refresh_table_visibility()
        self._update_header_check_state()
        self._update_storage_and_budget()

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating_table or item.column() != PARTITION_COL_CHECK:
            return
        partition_name = item.data(Qt.ItemDataRole.UserRole)
        if partition_name:
            self._selection_map[partition_name] = (
                item.checkState() == Qt.CheckState.Checked
            )
            self._update_header_check_state()
            self._update_storage_and_budget()

    def _on_header_toggle_all(self, select_all: bool) -> None:
        if select_all:
            self._select_all_partitions()
        else:
            self._select_no_partitions()

    def _update_header_check_state(self) -> None:
        """Đồng bộ trạng thái 3 nấc (Checked / PartiallyChecked / Unchecked) cho checkbox tổng."""
        if not self._rom_info or not self._rom_info.partitions:
            self._header_view.set_check_state(Qt.CheckState.Unchecked)
            return
        total_count = len(self._rom_info.partitions)
        checked_count = sum(
            1
            for partition in self._rom_info.partitions
            if self._selection_map.get(partition.name, False)
        )
        if checked_count == 0:
            self._header_view.set_check_state(Qt.CheckState.Unchecked)
        elif checked_count == total_count:
            self._header_view.set_check_state(Qt.CheckState.Checked)
        else:
            self._header_view.set_check_state(Qt.CheckState.PartiallyChecked)

    def _apply_selection_to_table_rows(self) -> None:
        """Đồng bộ nhanh checkbox cột 0 tại chỗ mà không tạo lại toàn bộ bảng."""
        self._populating_table = True
        try:
            for row_idx in range(self._table.rowCount()):
                check_item = self._table.item(row_idx, PARTITION_COL_CHECK)
                if not check_item:
                    continue
                partition_name = check_item.data(Qt.ItemDataRole.UserRole)
                is_checked = self._selection_map.get(partition_name, False)
                check_item.setCheckState(
                    Qt.CheckState.Checked if is_checked else Qt.CheckState.Unchecked
                )
        finally:
            self._populating_table = False

    def _set_filter_mode(self, mode: str) -> None:
        self._filter_mode = mode
        for chip_button, chip_mode in (
            (self._chip_all, FILTER_ALL),
            (self._chip_logical, FILTER_LOGICAL),
            (self._chip_physical, FILTER_PHYSICAL),
        ):
            set_dynamic_prop(chip_button, "active", chip_mode == mode)
        self._refresh_table_visibility()

    def _refresh_table_visibility(self) -> None:
        search_query = self._search_input.text().strip().lower()
        for row_idx in range(self._table.rowCount()):
            name_item = self._table.item(row_idx, PARTITION_COL_NAME)
            if not name_item:
                continue
            partition_name = name_item.text().lower()
            partition_type = name_item.data(Qt.ItemDataRole.UserRole)
            matches_query = (not search_query) or (search_query in partition_name)
            matches_type = (
                self._filter_mode == FILTER_ALL or partition_type == self._filter_mode
            )
            self._table.setRowHidden(row_idx, not (matches_query and matches_type))

    def _apply_bulk_selection(
        self, predicate: Callable[[PartitionInfo], bool]
    ) -> None:
        """Áp dụng chọn hàng loạt theo điều kiện và cập nhật thanh dung lượng ngay lập tức."""
        if not self._rom_info:
            return
        for partition in self._rom_info.partitions:
            self._selection_map[partition.name] = predicate(partition)
        self._apply_selection_to_table_rows()
        self._update_header_check_state()
        self._update_storage_and_budget()

    def _select_all_partitions(self) -> None:
        self._apply_bulk_selection(lambda _partition: True)

    def _select_no_partitions(self) -> None:
        self._apply_bulk_selection(lambda _partition: False)

    def _select_logical_only(self) -> None:
        self._apply_bulk_selection(lambda partition: partition.is_logical)

    def _update_mismatch_banner(self) -> None:
        """Hiện cảnh báo vàng nếu codename thiết bị đang kết nối không nằm trong danh sách ROM cho phép."""
        if (
            self._rom_info
            and self._rom_info.codename
            and self._device_info
            and self._device_info.is_connected
            and self._device_info.product
        ):
            device_codename = self._device_info.product.strip().lower()
            allowed_codenames = [
                code.lower() for code in self._rom_info.allowed_codenames
            ] or [self._rom_info.codename.lower()]
            if device_codename not in allowed_codenames:
                self._mismatch_banner.set_content(
                    "warning",
                    self.i18n.t("convert.mismatch_title"),
                    self.i18n.t(
                        "convert.mismatch_body",
                        device=self._device_info.product,
                        rom=self._rom_info.codename,
                    ),
                )
                self._mismatch_banner.setVisible(True)
                return
        self._mismatch_banner.setVisible(False)

    # ================= CHẾ ĐỘ XUẤT & KIỂM TRA SUPER SIZE =================
    def _current_mode(self) -> ConversionMode:
        return (
            ConversionMode.MIFLASH_SUPER
            if self._radio_super.isChecked()
            else ConversionMode.HYBRID_FASTBOOTD
        )

    def _on_mode_changed(self) -> None:
        is_super_mode = self._radio_super.isChecked()
        set_dynamic_prop(self._hybrid_card, "selected", not is_super_mode)
        set_dynamic_prop(self._super_card, "selected", is_super_mode)
        self._super_params_box.setVisible(is_super_mode)
        self._validate_super_size_state()
        self._update_storage_and_budget()
        self._update_disk_space_indicator()

    def _on_super_size_changed(self) -> None:
        self._validate_super_size_state()
        self._update_storage_and_budget()

    def _is_converting(self) -> bool:
        return bool(self._convert_worker and self._convert_worker.isRunning())

    def _set_super_size_error(self, error_key: str) -> bool:
        """Cập nhật trạng thái viền đỏ/thông báo lỗi và khóa nút Bắt đầu khi super size không hợp lệ."""
        self._super_size_error_key = error_key
        has_error = bool(error_key)
        set_dynamic_prop(self._super_size_input, "invalid", has_error)
        if has_error:
            self._super_size_err_lbl.setText(self.i18n.t(error_key))
            self._super_size_err_lbl.setVisible(True)
            self._start_btn.setEnabled(False)
            return False
        self._super_size_err_lbl.setVisible(False)
        self._start_btn.setEnabled(not self._is_converting())
        return True

    def _validate_super_size_state(self) -> bool:
        """Kiểm tra nghiêm ngặt kích thước phân vùng super khi chế độ MiFlash super.img được bật."""
        if self._current_mode() != ConversionMode.MIFLASH_SUPER:
            return self._set_super_size_error("")

        raw_value = self._super_size_input.text().strip()
        if not raw_value:
            return self._set_super_size_error("convert.super_size_err_empty")

        try:
            parse_strict_super_size(raw_value)
        except ValueError:
            return self._set_super_size_error("convert.super_size_err_invalid")

        return self._set_super_size_error("")

    def _parse_current_super_limit(self) -> int:
        if self._current_mode() != ConversionMode.MIFLASH_SUPER:
            return 0
        group_size_text = self._group_size_input.text().strip()
        if group_size_text:
            try:
                return parse_size_bytes(group_size_text)
            except ValueError:
                return 0
        super_size_text = self._super_size_input.text().strip()
        if super_size_text:
            try:
                return max(
                    0, parse_strict_super_size(super_size_text) - DEFAULT_SUPER_GROUP_OVERHEAD
                )
            except ValueError:
                return 0
        return 0

    def apply_theme(self) -> None:
        self._update_storage_and_budget()

    def _update_storage_and_budget(self) -> None:
        if not self._rom_info:
            self._storage_bar.set_metrics(0, 0, 0)
            self._storage_summary_lbl.setText("—")
            self._super_budget_lbl.setVisible(False)
            return

        selected_partitions = [
            partition
            for partition in self._rom_info.partitions
            if self._selection_map.get(partition.name, False)
        ]
        physical_bytes = sum(
            partition.size_bytes for partition in selected_partitions if not partition.is_logical
        )
        logical_bytes = sum(
            partition.size_bytes for partition in selected_partitions if partition.is_logical
        )
        super_limit = self._parse_current_super_limit()

        self._storage_bar.set_metrics(physical_bytes, logical_bytes, super_limit)
        self._storage_summary_lbl.setText(
            self.i18n.t(
                "convert.storage_bar_summary",
                count=len(selected_partitions),
                total=len(self._rom_info.partitions),
                phys=format_bytes(physical_bytes),
                log=format_bytes(logical_bytes),
            )
        )

        if super_limit > 0:
            self._super_budget_lbl.setVisible(True)
            if logical_bytes > super_limit:
                overflow_bytes = logical_bytes - super_limit
                self._super_budget_lbl.setText(
                    self.i18n.t(
                        "convert.storage_bar_overflow", over=format_bytes(overflow_bytes)
                    )
                )
                self._super_budget_lbl.setStyleSheet(
                    f"font-family: {T.font_mono}; font-size: 12px; font-weight: 600; color: {T.danger_fg};"
                )
            else:
                self._super_budget_lbl.setText(
                    self.i18n.t(
                        "convert.storage_bar_super",
                        log=format_bytes(logical_bytes),
                        limit=format_bytes(super_limit),
                    )
                )
                self._super_budget_lbl.setStyleSheet(
                    f"font-family: {T.font_mono}; font-size: 12px; color: {T.info_fg};"
                )
        else:
            self._super_budget_lbl.setVisible(False)

    def _update_disk_space_indicator(self) -> None:
        if not self._rom_info:
            self._disk_pill.setVisible(False)
            return
        output_dir_text = self._out_dir_input.text().strip()
        if not output_dir_text:
            self._disk_pill.setVisible(False)
            return
        try:
            archive_format = ArchiveFormat(self._archive_combo.currentData())
            estimated_bytes = estimate_required_disk_bytes(
                self._rom_info.zip_size_bytes, self._current_mode(), archive_format
            )
            has_enough_space, free_bytes, required_bytes = check_disk_space(
                Path(output_dir_text), estimated_bytes
            )
            if has_enough_space:
                self._disk_pill.set_state(
                    self.i18n.t(
                        "convert.disk_ok",
                        free=format_bytes(free_bytes),
                        req=format_bytes(required_bytes),
                    ),
                    "success",
                    "hard_drive",
                )
            else:
                self._disk_pill.set_state(
                    self.i18n.t(
                        "convert.disk_low",
                        free=format_bytes(free_bytes),
                        req=format_bytes(required_bytes),
                    ),
                    "danger",
                    "alert_triangle",
                )
            self._disk_pill.setVisible(True)
        except Exception:
            self._disk_pill.setVisible(False)

    def _browse_output_dir(self) -> None:
        current_path = self._out_dir_input.text().strip()
        selected_folder = QFileDialog.getExistingDirectory(
            self, self.i18n.t("convert.output_dir_label"), current_path
        )
        if selected_folder:
            self._out_dir_input.setText(selected_folder)

    def _on_fill_from_device_clicked(self) -> None:
        if self._device_info and self._device_info.super_size_bytes:
            self._super_size_input.setText(str(self._device_info.super_size_bytes))
            if self._device_info.slot_count in (1, 2):
                self._slots_spin.setValue(self._device_info.slot_count)
            self._validate_super_size_state()
            self._update_storage_and_budget()
            self._log_console.append_log(
                "OK",
                f"Populated super size from device ({self._device_info.product}): "
                f"{self._device_info.super_size_bytes:,} bytes ({self._device_info.super_size_raw})",
            )
        else:
            self.request_device_read.emit()

    # ================= THỰC THI CHUYỂN ĐỔI =================
    def _build_super_config(self) -> SuperBuildConfig:
        super_size_raw = self._super_size_input.text().strip()
        super_size_bytes = parse_strict_super_size(super_size_raw)
        group_name = self._group_name_input.text().strip()
        if not group_name:
            raise ValueError("Dynamic partition group name is required.")
        group_size_raw = self._group_size_input.text().strip()
        group_size_bytes = parse_size_bytes(group_size_raw) if group_size_raw else None
        metadata_size = parse_size_bytes(
            self._meta_size_input.text().strip() or DEFAULT_META_SIZE_FALLBACK
        )
        return SuperBuildConfig(
            super_size_bytes=super_size_bytes,
            group_name=group_name,
            group_size_bytes=group_size_bytes,
            metadata_size=metadata_size,
            metadata_slots=self._slots_spin.value(),
            cleanup_logical_images=self._cleanup_logical_chk.isChecked(),
            super_size_raw=super_size_raw,
        )

    def _start_conversion(self) -> None:
        """Kiểm tra đủ công cụ, ngân sách super, dung lượng ổ đĩa rồi khởi chạy ConversionWorker."""
        translate = self.i18n.t
        mode = self._current_mode()
        if mode == ConversionMode.MIFLASH_SUPER and not self._validate_super_size_state():
            self._super_size_input.setFocus()
            return

        if not self._rom_info:
            QMessageBox.warning(self, translate("common.warning"), translate("convert.err_no_rom"))
            return

        selected_names = [
            partition.name
            for partition in self._rom_info.partitions
            if self._selection_map.get(partition.name, False)
        ]
        if not selected_names:
            QMessageBox.warning(
                self, translate("common.warning"), translate("convert.err_no_parts")
            )
            return

        # Kiểm tra công cụ bắt buộc trước khi chạy pipeline
        tool_statuses = self.tool_manager.get_all_statuses()
        if not tool_statuses["payload_dumper"].found or not tool_statuses["platform_tools"].found:
            QMessageBox.warning(
                self, translate("common.warning"), translate("convert.err_missing_dumper")
            )
            self.open_tools_requested.emit()
            return

        super_config: Optional[SuperBuildConfig] = None
        if mode == ConversionMode.MIFLASH_SUPER:
            if not tool_statuses["lpmake"].found:
                QMessageBox.warning(
                    self, translate("common.warning"), translate("convert.err_missing_lpmake")
                )
                self.open_tools_requested.emit()
                return
            try:
                super_config = self._build_super_config()
                logical_pairs = [
                    (partition.name, partition.size_bytes)
                    for partition in self._rom_info.partitions
                    if partition.is_logical and partition.name in selected_names
                ]
                validate_super_partition_budget(logical_pairs, super_config)
            except (ValueError, SuperSizeOverflowError) as exc:
                QMessageBox.critical(
                    self,
                    translate("common.error"),
                    translate("convert.err_invalid_super", detail=str(exc)),
                )
                return

        output_dir = Path(self._out_dir_input.text().strip())
        archive_format = ArchiveFormat(self._archive_combo.currentData())

        # Cổng chặn trước nếu ổ đĩa không đủ chỗ trống
        required_bytes = estimate_required_disk_bytes(
            self._rom_info.zip_size_bytes, mode, archive_format
        )
        has_enough_space, free_bytes, _ = check_disk_space(output_dir, required_bytes)
        if not has_enough_space:
            QMessageBox.critical(
                self,
                translate("common.error"),
                translate(
                    "convert.disk_low",
                    free=format_bytes(free_bytes),
                    req=format_bytes(required_bytes),
                ),
            )
            return

        conversion_config = ConversionConfig(
            rom_info=self._rom_info,
            output_dir=output_dir,
            mode=mode,
            selected_partitions=selected_names,
            archive_format=archive_format,
            super_config=super_config,
            concurrency=self.config_store.settings.extraction_concurrency,
        )

        self._set_running_ui(True)
        self._stepper.set_stage(0)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        set_dynamic_prop(self._progress_bar, "state", "")
        self._pct_lbl.setText("0%")
        self._error_banner.setVisible(False)
        self._set_post_actions_visible(False)

        worker = ConversionWorker(conversion_config, self.tool_manager, self)
        worker.stage_changed.connect(self._on_stage_changed)
        worker.progress_changed.connect(self._on_progress_changed)
        worker.log_message.connect(self._log_console.append_log)
        worker.conversion_finished.connect(self._on_conversion_finished)
        worker.conversion_failed.connect(self._on_conversion_failed)
        worker.conversion_cancelled.connect(self._on_conversion_cancelled)
        self._convert_worker = worker
        worker.start()

    def _cancel_conversion(self) -> None:
        if self._convert_worker and self._convert_worker.isRunning():
            self._cancel_btn.setEnabled(False)
            self._convert_worker.cancel()

    def _set_running_ui(self, running: bool) -> None:
        self._cancel_btn.setVisible(running)
        self._cancel_btn.setEnabled(running)
        self._drop_zone.setEnabled(not running)
        self._table.setEnabled(not running)
        self._header_view.set_check_enabled(not running)
        self._sel_all_btn.setEnabled(not running)
        self._sel_none_btn.setEnabled(not running)
        self._sel_logical_btn.setEnabled(not running)
        self._radio_hybrid.setEnabled(not running)
        self._radio_super.setEnabled(not running)
        if running:
            self._start_btn.setEnabled(False)
        else:
            self._validate_super_size_state()

    def _on_stage_changed(self, stage_idx: int, _label: str) -> None:
        self._stepper.set_stage(stage_idx)

    def _on_progress_changed(self, percent: int, detail: str) -> None:
        self._progress_bar.setValue(max(0, min(100, percent)))
        self._pct_lbl.setText(f"{percent}%")
        self._status_lbl.setText(detail)

    def _on_conversion_finished(self, output_dir: str, archive_path: str) -> None:
        self._set_running_ui(False)
        self._stepper.set_completed()
        self._progress_bar.setValue(100)
        set_dynamic_prop(self._progress_bar, "state", "success")
        self._pct_lbl.setText("100%")
        self._last_output_dir = output_dir
        self.config_store.settings.last_converted_dir = output_dir
        self.config_store.save()

        self._set_post_actions_visible(True)
        summary = self.i18n.t("convert.status_done")
        if archive_path:
            summary += f" ({Path(archive_path).name})"
        self._status_lbl.setText(summary)

    def _on_conversion_failed(self, message: str) -> None:
        self._set_running_ui(False)
        self._stepper.set_failed()
        set_dynamic_prop(self._progress_bar, "state", "danger")
        self._error_banner.set_content("danger", self.i18n.t("common.error"), message)
        self._error_banner.setVisible(True)
        self._status_lbl.setText(message)

    def _on_conversion_cancelled(self) -> None:
        self._set_running_ui(False)
        self._stepper.reset()
        self._progress_bar.setValue(0)
        self._pct_lbl.setText("0%")
        self._status_lbl.setText(self.i18n.t("convert.status_cancelled"))

    def _on_open_in_flash(self) -> None:
        if self._last_output_dir:
            self.open_in_flash_requested.emit(self._last_output_dir)

    def _on_open_output_folder(self) -> None:
        if self._last_output_dir and Path(self._last_output_dir).exists():
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(Path(self._last_output_dir).resolve()))
            )
