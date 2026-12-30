"""Bảng điều khiển Tổng quan dạng Bento sử dụng 100% dữ liệu thực tế từ hệ thống.

Gồm 3 hàng trực quan (không dùng số liệu giả lập):
- Hàng 1 (4 thẻ KPI): Thiết bị kết nối, trạng thái Bootloader, công cụ sẵn sàng (N/4), dung lượng ổ đĩa.
- Hàng 2 (3 thẻ): Thư mục xuất & trạng thái Driver USB, đồng hồ bán nguyệt mức độ sẵn sàng, hồ sơ thiết bị.
- Hàng 3 (3 thẻ): Giới thiệu luồng chuyển đổi ROM, lối tắt công cụ nhanh và thẻ Cam kết chống Brick.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.config_store import ConfigStore
from core.driver_manager import DriverCheckResult
from core.i18n import I18nManager
from core.models import DeviceInfo, ToolStatus, format_bytes
from ui.theme import apply_card_shadow
from ui.widgets import (
    PipelineStackGraphic,
    SemiCircleGauge,
    StatusPill,
    StorageCapacityBar,
    escape_btn_text,
    set_dynamic_prop,
    set_themed_icon,
    set_themed_pixmap,
)

KPI_CARD_MIN_HEIGHT = 98
OUTPUT_PATH_MAX_DISPLAY_LEN = 36
MIN_EXPECTED_TOOLS_COUNT = 4
QUICK_ACCESS_ICON_COLORS = {
    "accent": "accent",
    "info": "info_fg",
    "success": "success_fg",
    "neutral": "text_secondary",
}


class _ClickableBentoCard(QFrame):
    """Thẻ Bento có thể bấm (tùy chọn) để điều hướng nhanh hoặc kích hoạt quét thiết bị."""

    clicked = Signal()

    def __init__(
        self,
        hero: bool = False,
        clickable: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("heroCard" if hero else "panel", True)
        if clickable:
            self.setProperty("clickable", True)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clickable = clickable
        apply_card_shadow(self, blur=22 if hero else 18, y_offset=6 if hero else 4)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._clickable and event.button() == Qt.MouseButton.LeftButton:
            if self.rect().contains(event.position().toPoint()):
                self.clicked.emit()
        super().mouseReleaseEvent(event)


class OverviewPage(QWidget):
    """Trang Tổng quan (Overview) hiển thị trạng thái thiết bị, công cụ, driver và ổ đĩa."""

    navigate_requested = Signal(str)
    read_device_requested = Signal()
    check_drivers_requested = Signal()

    def __init__(
        self,
        i18n: I18nManager,
        config_store: ConfigStore,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.config_store = config_store

        self._device: Optional[DeviceInfo] = None
        self._tool_statuses: Dict[str, ToolStatus] = {}
        self._driver_status: Optional[DriverCheckResult] = None

        self._build_ui()
        self.retranslate()
        self.refresh_workspace_metrics()

    def _build_ui(self) -> None:
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content_widget = QWidget()
        content_widget.setMinimumWidth(0)
        root_layout = QVBoxLayout(content_widget)
        root_layout.setContentsMargins(18, 6, 20, 20)
        root_layout.setSpacing(14)

        root_layout.addLayout(self._build_kpi_row())
        root_layout.addLayout(self._build_middle_row())
        root_layout.addLayout(self._build_bottom_row())
        root_layout.addStretch(1)

        scroll_area.setWidget(content_widget)
        outer_layout.addWidget(scroll_area)

    # ================= HÀNG 1: DẢI 4 THẺ KPI =================
    def _build_kpi_row(self) -> QHBoxLayout:
        row_layout = QHBoxLayout()
        row_layout.setSpacing(14)

        # KPI 1: Thiết bị đang kết nối (icon bên phải)
        (
            self._kpi_dev_card,
            self._kpi_dev_lbl,
            self._kpi_dev_val,
            self._kpi_dev_sub,
            self._kpi_dev_icon,
        ) = self._create_standard_kpi_card(
            icon_name="smartphone",
            badge_style="accent",
            icon_color="accent",
            icon_first=False,
        )
        self._kpi_dev_card.clicked.connect(self.read_device_requested.emit)

        # KPI 2: Trạng thái Bootloader
        (
            self._kpi_bl_card,
            self._kpi_bl_lbl,
            self._kpi_bl_val,
            self._kpi_bl_sub,
            self._kpi_bl_icon,
        ) = self._create_standard_kpi_card(
            icon_name="shield_check",
            badge_style="neutral",
            icon_color="text_secondary",
            icon_first=True,
        )
        self._kpi_bl_card.clicked.connect(self.read_device_requested.emit)

        # KPI 3: Số công cụ sẵn sàng (N/4)
        (
            self._kpi_tools_card,
            self._kpi_tools_lbl,
            self._kpi_tools_val,
            self._kpi_tools_sub,
            self._kpi_tools_icon,
        ) = self._create_standard_kpi_card(
            icon_name="tools",
            badge_style="info",
            icon_color="info_fg",
            icon_first=True,
            initial_value="0/4",
        )
        self._kpi_tools_card.clicked.connect(lambda: self.navigate_requested.emit("tools"))

        # KPI 4: Thẻ Hero Cobalt — Dung lượng trống ổ đĩa xuất ROM
        self._kpi_hero_card = self._build_hero_storage_kpi()

        row_layout.addWidget(self._kpi_dev_card, 1)
        row_layout.addWidget(self._kpi_bl_card, 1)
        row_layout.addWidget(self._kpi_tools_card, 1)
        row_layout.addWidget(self._kpi_hero_card, 1)
        return row_layout

    def _create_standard_kpi_card(
        self,
        icon_name: str,
        badge_style: str,
        icon_color: str,
        icon_first: bool,
        initial_value: str = "",
    ) -> tuple[_ClickableBentoCard, QLabel, QLabel, QLabel, QLabel]:
        """Tạo một thẻ KPI chuẩn có huy hiệu icon 42x42 và 3 dòng tiêu đề / giá trị / chú thích."""
        card = _ClickableBentoCard(clickable=True)
        card.setMinimumHeight(KPI_CARD_MIN_HEIGHT)
        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(12)

        text_column = QVBoxLayout()
        text_column.setSpacing(3)
        title_label = QLabel()
        title_label.setProperty("role", "kpiLabel")
        value_label = QLabel(initial_value)
        value_label.setProperty("role", "kpiValue")
        sub_label = QLabel()
        sub_label.setProperty("role", "muted")
        text_column.addWidget(title_label)
        text_column.addWidget(value_label)
        text_column.addWidget(sub_label)

        icon_label = QLabel()
        icon_label.setFixedSize(42, 42)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setProperty("iconBadge", badge_style)
        set_themed_pixmap(icon_label, icon_name, icon_color, size=20)

        if icon_first:
            card_layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignVCenter)
            card_layout.addLayout(text_column, 1)
        else:
            card_layout.addLayout(text_column, 1)
            card_layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignVCenter)

        return card, title_label, value_label, sub_label, icon_label

    def _build_hero_storage_kpi(self) -> _ClickableBentoCard:
        card = _ClickableBentoCard(hero=True, clickable=True)
        card.setMinimumHeight(KPI_CARD_MIN_HEIGHT)
        card.clicked.connect(lambda: self.navigate_requested.emit("convert"))
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 14, 18, 14)
        card_layout.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self._kpi_hero_lbl = QLabel()
        self._kpi_hero_lbl.setProperty("role", "heroLabel")
        self._kpi_hero_icon = QLabel()
        set_themed_pixmap(self._kpi_hero_icon, "hard_drive", "hero_fg", size=18)
        top_row.addWidget(self._kpi_hero_lbl, 1)
        top_row.addWidget(self._kpi_hero_icon)

        self._kpi_hero_val = QLabel("—")
        self._kpi_hero_val.setProperty("role", "heroValue")

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(10)
        self._hero_disk_bar = StorageCapacityBar(on_hero=True)
        self._kpi_hero_sub = QLabel()
        self._kpi_hero_sub.setProperty("role", "heroSub")
        bottom_row.addWidget(self._hero_disk_bar, 1)
        bottom_row.addWidget(self._kpi_hero_sub)

        card_layout.addLayout(top_row)
        card_layout.addWidget(self._kpi_hero_val)
        card_layout.addLayout(bottom_row)
        return card

    # ================= HÀNG 2: WORKSPACE + ĐỒNG HỒ SẴN SÀNG + HỒ SƠ MÁY =================
    def _build_middle_row(self) -> QHBoxLayout:
        row_layout = QHBoxLayout()
        row_layout.setSpacing(14)
        row_layout.addWidget(self._build_workspace_card(), 5)
        row_layout.addWidget(self._build_readiness_card(), 3)
        row_layout.addWidget(self._build_device_profile_card(), 3)
        return row_layout

    def _build_workspace_card(self) -> _ClickableBentoCard:
        workspace_card = _ClickableBentoCard(clickable=False)
        card_layout = QVBoxLayout(workspace_card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(14)

        header_row = QHBoxLayout()
        header_row.setSpacing(10)
        self._ws_title = QLabel()
        self._ws_title.setProperty("role", "cardTitle")
        self._ws_pill = StatusPill("", "info", "check_circle")
        self._ws_open_out_btn = QPushButton()
        self._ws_open_out_btn.setProperty("variant", "subtle")
        self._ws_open_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._ws_open_out_btn, "folder", "text_secondary", size=13)
        self._ws_open_out_btn.clicked.connect(self._open_output_dir)

        header_row.addWidget(self._ws_title)
        header_row.addWidget(self._ws_pill)
        header_row.addStretch(1)
        header_row.addWidget(self._ws_open_out_btn)
        card_layout.addLayout(header_row)

        # Hai ô thông số chìm: số ROM đã xuất và trạng thái USB Driver
        wells_row = QHBoxLayout()
        wells_row.setSpacing(12)

        roms_well = QFrame()
        roms_well.setProperty("recessed", True)
        roms_layout = QVBoxLayout(roms_well)
        roms_layout.setContentsMargins(14, 12, 14, 12)
        roms_layout.setSpacing(4)
        self._well_roms_lbl = QLabel()
        self._well_roms_lbl.setProperty("role", "kpiLabel")
        self._well_roms_val = QLabel("0")
        self._well_roms_val.setProperty("role", "kpiValue")
        self._well_roms_path = QLabel()
        self._well_roms_path.setProperty("role", "monoMuted")
        roms_layout.addWidget(self._well_roms_lbl)
        roms_layout.addWidget(self._well_roms_val)
        roms_layout.addWidget(self._well_roms_path)

        driver_well = QFrame()
        driver_well.setProperty("recessed", True)
        driver_layout = QVBoxLayout(driver_well)
        driver_layout.setContentsMargins(14, 12, 14, 12)
        driver_layout.setSpacing(4)
        self._well_drv_lbl = QLabel()
        self._well_drv_lbl.setProperty("role", "kpiLabel")
        self._well_drv_val = QLabel("—")
        self._well_drv_val.setProperty("role", "kpiValue")
        self._well_drv_sub = QLabel()
        self._well_drv_sub.setProperty("role", "muted")
        driver_layout.addWidget(self._well_drv_lbl)
        driver_layout.addWidget(self._well_drv_val)
        driver_layout.addWidget(self._well_drv_sub)

        wells_row.addWidget(roms_well, 1)
        wells_row.addWidget(driver_well, 1)
        card_layout.addLayout(wells_row)

        capacity_header = QHBoxLayout()
        self._cap_left_lbl = QLabel()
        self._cap_left_lbl.setProperty("role", "secondary")
        self._cap_right_lbl = QLabel()
        self._cap_right_lbl.setProperty("role", "monoMuted")
        capacity_header.addWidget(self._cap_left_lbl, 1)
        capacity_header.addWidget(self._cap_right_lbl)
        card_layout.addLayout(capacity_header)

        self._ws_disk_bar = StorageCapacityBar(on_hero=False)
        card_layout.addWidget(self._ws_disk_bar)

        # Các chip chuyển nhanh tới luồng việc chính
        chips_row = QHBoxLayout()
        chips_row.setSpacing(8)
        self._chip_convert = self._create_workflow_chip(
            "convert", "accent_soft_fg", "convert", active=True
        )
        self._chip_cloud = self._create_workflow_chip(
            "cloud_download", "text_secondary", "cloud_extract"
        )
        self._chip_flash = self._create_workflow_chip("flash", "text_secondary", "flash")
        self._chip_terminal = self._create_workflow_chip(
            "terminal", "text_secondary", "terminal"
        )
        chips_row.addWidget(self._chip_convert)
        chips_row.addWidget(self._chip_cloud)
        chips_row.addWidget(self._chip_flash)
        chips_row.addWidget(self._chip_terminal)
        chips_row.addStretch(1)
        card_layout.addLayout(chips_row)
        return workspace_card

    def _create_workflow_chip(
        self, icon_name: str, icon_color: str, target_page: str, active: bool = False
    ) -> QPushButton:
        chip = QPushButton()
        chip.setProperty("chip", True)
        if active:
            chip.setProperty("active", True)
        chip.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(chip, icon_name, icon_color, size=14)
        chip.clicked.connect(lambda: self.navigate_requested.emit(target_page))
        return chip

    def _build_readiness_card(self) -> _ClickableBentoCard:
        status_card = _ClickableBentoCard(clickable=True)
        status_card.clicked.connect(lambda: self.navigate_requested.emit("tools"))
        card_layout = QVBoxLayout(status_card)
        card_layout.setContentsMargins(20, 18, 20, 16)
        card_layout.setSpacing(4)

        self._status_title = QLabel()
        self._status_title.setProperty("role", "cardTitle")
        self._status_sub = QLabel()
        self._status_sub.setProperty("role", "kpiLabel")
        self._status_ratio = QLabel("0/4")
        self._status_ratio.setProperty("role", "kpiValueAccent")
        self._status_detail = QLabel()
        self._status_detail.setProperty("role", "muted")
        self._status_detail.setWordWrap(True)

        self._readiness_gauge = SemiCircleGauge()

        card_layout.addWidget(self._status_title)
        card_layout.addWidget(self._status_sub)
        card_layout.addWidget(self._status_ratio)
        card_layout.addWidget(self._status_detail)
        card_layout.addStretch(1)
        card_layout.addWidget(self._readiness_gauge, 0, Qt.AlignmentFlag.AlignHCenter)
        return status_card

    def _build_device_profile_card(self) -> _ClickableBentoCard:
        profile_card = _ClickableBentoCard(clickable=True)
        profile_card.clicked.connect(self.read_device_requested.emit)
        card_layout = QVBoxLayout(profile_card)
        card_layout.setContentsMargins(20, 22, 20, 18)
        card_layout.setSpacing(6)

        self._dev_avatar = QLabel()
        self._dev_avatar.setFixedSize(56, 56)
        self._dev_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._dev_avatar.setProperty("avatarBadge", True)
        set_themed_pixmap(self._dev_avatar, "smartphone", "accent_on", size=24)

        self._profile_name = QLabel()
        self._profile_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._profile_name.setProperty("role", "cardTitle")

        self._profile_sub = QLabel()
        self._profile_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._profile_sub.setProperty("role", "muted")
        self._profile_sub.setWordWrap(True)

        card_layout.addStretch(1)
        card_layout.addWidget(self._dev_avatar, 0, Qt.AlignmentFlag.AlignHCenter)
        card_layout.addSpacing(4)
        card_layout.addWidget(self._profile_name)
        card_layout.addWidget(self._profile_sub)
        card_layout.addStretch(1)

        # Hàng 3 cột thông số nhanh cuối thẻ (Slot / Anti / Chế độ kết nối)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        self._pstat_labels: list[QLabel] = []
        self._pstat_vals: list[QLabel] = []
        for _ in range(3):
            stat_col = QVBoxLayout()
            stat_col.setSpacing(2)
            stat_label = QLabel()
            stat_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            stat_label.setProperty("role", "muted")
            stat_value = QLabel("—")
            stat_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
            stat_value.setProperty("role", "sectionTitle")
            stat_col.addWidget(stat_label)
            stat_col.addWidget(stat_value)
            stats_row.addLayout(stat_col, 1)
            self._pstat_labels.append(stat_label)
            self._pstat_vals.append(stat_value)
        card_layout.addLayout(stats_row)
        return profile_card

    # ================= HÀNG 3: PIPELINE + LỐI TẮT + CHỐNG BRICK =================
    def _build_bottom_row(self) -> QHBoxLayout:
        row_layout = QHBoxLayout()
        row_layout.setSpacing(14)
        row_layout.addWidget(self._build_pipeline_card(), 5)
        row_layout.addWidget(self._build_quick_access_card(), 4)
        row_layout.addWidget(self._build_guard_card(), 3)
        return row_layout

    def _build_pipeline_card(self) -> _ClickableBentoCard:
        pipeline_card = _ClickableBentoCard(clickable=False)
        card_layout = QHBoxLayout(pipeline_card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(18)

        left_column = QVBoxLayout()
        left_column.setSpacing(8)
        left_column.addStretch(1)
        self._pipe_title = QLabel()
        self._pipe_title.setProperty("role", "cardTitle")
        self._pipe_desc = QLabel()
        self._pipe_desc.setProperty("role", "secondary")
        self._pipe_desc.setWordWrap(True)

        buttons_row = QHBoxLayout()
        buttons_row.setSpacing(8)
        self._pipe_cta_btn = QPushButton()
        self._pipe_cta_btn.setProperty("variant", "primary")
        self._pipe_cta_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._pipe_cta_btn, "arrow_right", "accent_on", size=14)
        self._pipe_cta_btn.clicked.connect(lambda: self.navigate_requested.emit("convert"))

        self._pipe_sec_btn = QPushButton()
        self._pipe_sec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._pipe_sec_btn, "cloud_download", "text_primary", size=14)
        self._pipe_sec_btn.clicked.connect(
            lambda: self.navigate_requested.emit("cloud_extract")
        )

        buttons_row.addWidget(self._pipe_cta_btn)
        buttons_row.addWidget(self._pipe_sec_btn)
        buttons_row.addStretch(1)

        left_column.addWidget(self._pipe_title)
        left_column.addWidget(self._pipe_desc)
        left_column.addSpacing(6)
        left_column.addLayout(buttons_row)
        left_column.addStretch(1)

        self._stack_graphic = PipelineStackGraphic()
        self._stack_graphic.setMinimumSize(185, 140)
        self._stack_graphic.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

        card_layout.addLayout(left_column, 5)
        card_layout.addWidget(self._stack_graphic, 5)
        return pipeline_card

    def _build_quick_access_card(self) -> _ClickableBentoCard:
        quick_card = _ClickableBentoCard(clickable=False)
        card_layout = QVBoxLayout(quick_card)
        card_layout.setContentsMargins(16, 16, 16, 14)
        card_layout.setSpacing(4)

        header_row = QHBoxLayout()
        self._qk_title = QLabel()
        self._qk_title.setProperty("role", "cardTitle")
        self._qk_all_target = "toolkit"
        self._qk_all_btn = QPushButton()
        self._qk_all_btn.setProperty("variant", "link")
        self._qk_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._qk_all_btn.clicked.connect(lambda: self.navigate_requested.emit(self._qk_all_target))
        header_row.addWidget(self._qk_title, 1)
        header_row.addWidget(self._qk_all_btn)
        card_layout.addLayout(header_row)

        self._quick_entries = [
            ("quick_tools", "power", "accent", "overview.qk_quick_title", "overview.qk_quick_sub", "IMG"),
            ("vendor_boot", "shield_off", "info", "overview.qk_vboot_title", "overview.qk_vboot_sub", "AVB0"),
            ("debloat", "sparkles", "success", "overview.qk_debloat_title", "overview.qk_debloat_sub", "ADB"),
            ("scrcpy", "monitor", "neutral", "overview.qk_scrcpy_title", "overview.qk_scrcpy_sub", "USB"),
        ]
        self._qk_row_titles: list[QLabel] = []
        self._qk_row_subs: list[QLabel] = []
        self._qk_row_buttons: dict[str, QPushButton] = {}

        for page_key, icon_name, badge_style, _title_key, _sub_key, tag_text in self._quick_entries:
            row_button = QPushButton()
            row_button.setProperty("quickRow", True)
            row_button.setCursor(Qt.CursorShape.PointingHandCursor)
            row_button.setMinimumHeight(46)
            row_button.clicked.connect(
                lambda _checked=False, target=page_key: self.navigate_requested.emit(target)
            )
            self._qk_row_buttons[page_key] = row_button

            row_layout = QHBoxLayout(row_button)
            row_layout.setContentsMargins(6, 4, 6, 4)
            row_layout.setSpacing(8)

            badge_icon = QLabel()
            badge_icon.setFixedSize(28, 28)
            badge_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge_icon.setProperty("iconBadge", badge_style)
            set_themed_pixmap(
                badge_icon, icon_name, QUICK_ACCESS_ICON_COLORS[badge_style], size=14
            )

            text_column = QVBoxLayout()
            text_column.setContentsMargins(0, 0, 0, 0)
            text_column.setSpacing(1)
            title_label = QLabel()
            title_label.setProperty("role", "metaVal")
            title_label.setMinimumWidth(0)
            subtitle_label = QLabel()
            subtitle_label.setProperty("role", "muted")
            subtitle_label.setMinimumWidth(0)
            text_column.addWidget(title_label)
            text_column.addWidget(subtitle_label)
            self._qk_row_titles.append(title_label)
            self._qk_row_subs.append(subtitle_label)

            tag_pill = StatusPill(
                tag_text, "accent" if badge_style in ("accent", "info") else "neutral"
            )
            tag_pill.layout().setContentsMargins(7, 2, 7, 2)
            tag_pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

            row_layout.addWidget(badge_icon)
            row_layout.addLayout(text_column, 1)
            row_layout.addWidget(tag_pill)
            card_layout.addWidget(row_button)

        return quick_card

    def set_hidden_page_keys(self, hidden_keys: set[str] | frozenset[str]) -> None:
        """Ẩn hoặc hiện các lối tắt nhanh ứng với các trang bị khóa theo trạng thái kích hoạt."""
        for page_key, btn in self._qk_row_buttons.items():
            btn.setVisible(page_key not in hidden_keys)
        self._qk_all_target = "tools" if "toolkit" in hidden_keys else "toolkit"

    def _build_guard_card(self) -> _ClickableBentoCard:
        guard_card = _ClickableBentoCard(clickable=False)
        card_layout = QVBoxLayout(guard_card)
        card_layout.setContentsMargins(20, 22, 20, 20)
        card_layout.setSpacing(10)
        card_layout.addStretch(1)

        self._guard_icon = QLabel()
        self._guard_icon.setFixedSize(50, 50)
        self._guard_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._guard_icon.setProperty("iconBadge", "accent")
        set_themed_pixmap(self._guard_icon, "shield_check", "accent", size=24)

        self._guard_title = QLabel()
        self._guard_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._guard_title.setProperty("role", "cardTitle")

        self._guard_desc = QLabel()
        self._guard_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._guard_desc.setWordWrap(True)
        self._guard_desc.setProperty("role", "secondary")

        self._guard_btn = QPushButton()
        self._guard_btn.setProperty("variant", "primary")
        self._guard_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._guard_btn.clicked.connect(lambda: self.navigate_requested.emit("tools"))

        card_layout.addWidget(self._guard_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        card_layout.addWidget(self._guard_title)
        card_layout.addWidget(self._guard_desc)
        card_layout.addSpacing(4)
        card_layout.addWidget(self._guard_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        card_layout.addStretch(1)
        return guard_card

    # ================= CẬP NHẬT DỮ LIỆU THỰC TẾ =================
    def set_device_info(self, info: Optional[DeviceInfo]) -> None:
        self._device = info
        self._refresh_device_cards()

    def set_tool_statuses(self, statuses: Dict[str, ToolStatus]) -> None:
        self._tool_statuses = dict(statuses)
        self._refresh_tools_cards()

    def set_driver_status(self, result: Optional[DriverCheckResult]) -> None:
        self._driver_status = result
        self._refresh_driver_card()

    def refresh_workspace_metrics(self) -> None:
        translate = self.i18n.t
        output_dir = Path(self.config_store.settings.default_output_dir or ".")
        rom_count = 0
        if output_dir.exists() and output_dir.is_dir():
            try:
                rom_count = sum(1 for entry in output_dir.iterdir() if entry.is_dir())
            except OSError:
                rom_count = 0
        self._well_roms_val.setText(str(rom_count))

        short_output_path = str(output_dir)
        if len(short_output_path) > OUTPUT_PATH_MAX_DISPLAY_LEN:
            short_output_path = f"...{short_output_path[-(OUTPUT_PATH_MAX_DISPLAY_LEN - 3):]}"
        self._well_roms_path.setText(short_output_path)

        probe_dir = output_dir if output_dir.exists() else Path.cwd()
        try:
            disk_usage = shutil.disk_usage(probe_dir)
            used_ratio = (
                (disk_usage.used / float(disk_usage.total)) if disk_usage.total > 0 else 0.0
            )
            free_text = format_bytes(disk_usage.free)
            used_text = format_bytes(disk_usage.used)
            total_text = format_bytes(disk_usage.total)
            drive_label = probe_dir.drive or str(probe_dir.anchor or "/")
            self._kpi_hero_val.setText(translate("overview.hero_free", free=free_text))
            self._kpi_hero_sub.setText(drive_label)
            self._hero_disk_bar.set_ratio(used_ratio)
            self._ws_disk_bar.set_ratio(used_ratio)
            self._cap_left_lbl.setText(translate("overview.disk_usage_title", drive=drive_label))
            self._cap_right_lbl.setText(
                translate(
                    "overview.disk_usage_val",
                    used=used_text,
                    total=total_text,
                    free=free_text,
                )
            )
        except OSError:
            self._kpi_hero_val.setText("—")
            self._kpi_hero_sub.setText("")
            self._hero_disk_bar.set_ratio(0.0)
            self._ws_disk_bar.set_ratio(0.0)

    def _refresh_device_cards(self) -> None:
        translate = self.i18n.t
        device = self._device
        if not device or not device.is_connected:
            self._kpi_dev_val.setText(translate("overview.not_connected"))
            self._kpi_dev_sub.setText(translate("overview.tap_to_scan"))
            set_dynamic_prop(self._kpi_dev_icon, "iconBadge", "neutral")
            set_themed_pixmap(self._kpi_dev_icon, "smartphone", "text_secondary", size=20)

            self._kpi_bl_val.setText("—")
            self._kpi_bl_sub.setText(translate("overview.bl_wait"))
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "neutral")
            set_themed_pixmap(self._kpi_bl_icon, "shield_check", "text_secondary", size=20)

            self._dev_avatar.setText("")
            set_themed_pixmap(self._dev_avatar, "smartphone", "accent_on", size=24)
            self._profile_name.setText(translate("overview.no_device_title"))
            self._profile_sub.setText(translate("overview.no_device_sub"))
            for stat_val in self._pstat_vals:
                stat_val.setText("—")
            return

        display_name = device.product or device.model or device.serial
        self._kpi_dev_val.setText(display_name)
        mode_text = "ADB" if device.is_adb else "Fastboot"
        self._kpi_dev_sub.setText(f"{mode_text} · {device.serial[:14]}")
        set_dynamic_prop(self._kpi_dev_icon, "iconBadge", "success")
        set_themed_pixmap(self._kpi_dev_icon, "smartphone", "success_fg", size=20)

        if device.is_adb:
            self._kpi_bl_val.setText("ADB")
            self._kpi_bl_sub.setText(device.adb_state or "device")
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "info")
            set_themed_pixmap(self._kpi_bl_icon, "smartphone", "info_fg", size=20)
        elif device.unlocked is True:
            self._kpi_bl_val.setText(translate("topbar.unlocked"))
            self._kpi_bl_sub.setText(translate("overview.bl_ready"))
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "success")
            set_themed_pixmap(self._kpi_bl_icon, "unlock", "success_fg", size=20)
        elif device.unlocked is False:
            self._kpi_bl_val.setText(translate("topbar.locked"))
            self._kpi_bl_sub.setText(translate("overview.bl_locked_hint"))
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "danger")
            set_themed_pixmap(self._kpi_bl_icon, "lock", "danger_fg", size=20)
        else:
            self._kpi_bl_val.setText(translate("topbar.lock_unknown"))
            self._kpi_bl_sub.setText("Fastboot")
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "warning")
            set_themed_pixmap(self._kpi_bl_icon, "shield_check", "warning_fg", size=20)

        # Chuyển huy hiệu avatar từ icon sang chữ cái đầu của thiết bị (xóa thuộc tính theme pixmap để không bị vẽ đè khi đổi theme)
        self._dev_avatar.setProperty("_themed_pixmap", None)
        self._dev_avatar.setPixmap(QPixmap())
        self._dev_avatar.setText(display_name[0].upper() if display_name else "X")
        self._profile_name.setText(display_name)
        self._profile_sub.setText(device.serial)
        self._pstat_vals[0].setText((device.current_slot or "—").upper())
        self._pstat_vals[1].setText(device.anti or "—")
        self._pstat_vals[2].setText("ADB" if device.is_adb else "FB")

    def _refresh_tools_cards(self) -> None:
        translate = self.i18n.t
        total_tools = (
            max(MIN_EXPECTED_TOOLS_COUNT, len(self._tool_statuses))
            if self._tool_statuses
            else MIN_EXPECTED_TOOLS_COUNT
        )
        ready_count = sum(1 for status in self._tool_statuses.values() if status.found)
        readiness_pct = int(round((ready_count / float(total_tools)) * 100.0)) if total_tools else 0

        self._kpi_tools_val.setText(f"{ready_count}/{total_tools}")
        self._status_ratio.setText(f"{ready_count}/{total_tools}")
        self._readiness_gauge.set_value(readiness_pct, f"{readiness_pct}%")

        if ready_count >= total_tools:
            self._kpi_tools_sub.setText(translate("overview.tools_all_ready"))
            self._status_detail.setText(translate("overview.tools_detail_ready"))
            self._ws_pill.set_state(translate("common.ready"), "success", "check_circle")
            set_dynamic_prop(self._kpi_tools_icon, "iconBadge", "success")
            set_themed_pixmap(self._kpi_tools_icon, "check_circle", "success_fg", size=20)
        else:
            missing_count = total_tools - ready_count
            self._kpi_tools_sub.setText(
                translate("overview.tools_missing_n", n=missing_count)
            )
            self._status_detail.setText(
                translate("overview.tools_detail_missing", n=missing_count)
            )
            self._ws_pill.set_state(
                translate("overview.tools_missing_n", n=missing_count),
                "warning",
                "alert_triangle",
            )
            set_dynamic_prop(self._kpi_tools_icon, "iconBadge", "warning")
            set_themed_pixmap(self._kpi_tools_icon, "tools", "warning_fg", size=20)

    def _refresh_driver_card(self) -> None:
        translate = self.i18n.t
        result = self._driver_status
        if result is None:
            self._well_drv_val.setText(translate("overview.drv_checking"))
            self._well_drv_sub.setText("Qualcomm / MediaTek")
            return
        if result.all_required_installed:
            self._well_drv_val.setText(translate("common.ready"))
            self._well_drv_sub.setText("Qualcomm & MediaTek USB")
        else:
            self._well_drv_val.setText(translate("common.missing"))
            self._well_drv_sub.setText(", ".join(result.missing_drivers))

    def _open_output_dir(self) -> None:
        output_dir = Path(self.config_store.settings.default_output_dir or ".")
        output_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir)))

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._kpi_dev_lbl.setText(translate("overview.kpi_device"))
        self._kpi_bl_lbl.setText(translate("overview.kpi_bootloader"))
        self._kpi_tools_lbl.setText(translate("overview.kpi_tools"))
        self._kpi_hero_lbl.setText(translate("overview.kpi_storage"))

        self._ws_title.setText(translate("overview.workspace_title"))
        self._ws_open_out_btn.setText(translate("common.open_folder"))
        self._well_roms_lbl.setText(translate("overview.converted_roms"))
        self._well_drv_lbl.setText(translate("overview.usb_drivers"))

        self._chip_convert.setText(escape_btn_text(translate("nav.convert")))
        self._chip_cloud.setText(escape_btn_text(translate("nav.cloud_extract")))
        self._chip_flash.setText(escape_btn_text(translate("nav.flash")))
        self._chip_terminal.setText(escape_btn_text(translate("nav.terminal")))

        self._status_title.setText(translate("overview.status_title"))
        self._status_sub.setText(translate("overview.status_sub"))

        self._pstat_labels[0].setText("Slot")
        self._pstat_labels[1].setText("Anti")
        self._pstat_labels[2].setText(translate("overview.stat_mode"))

        self._pipe_title.setText(translate("overview.pipeline_title"))
        self._pipe_desc.setText(translate("overview.pipeline_desc"))
        self._pipe_cta_btn.setText(escape_btn_text(translate("overview.pipeline_cta")))
        self._pipe_sec_btn.setText(escape_btn_text(translate("nav.cloud_extract")))
        self._stack_graphic.set_labels(
            "RECOVERY ROM .ZIP",
            "HYBRID FASTBOOTD",
            translate("overview.stack_front_title"),
            translate("overview.stack_front_sub"),
        )

        self._qk_title.setText(translate("overview.quick_title"))
        self._qk_all_btn.setText(translate("overview.quick_all"))
        for idx, (_pk, _ic, _st, title_key, sub_key, _tag) in enumerate(self._quick_entries):
            self._qk_row_titles[idx].setText(translate(title_key))
            self._qk_row_subs[idx].setText(translate(sub_key))

        self._guard_title.setText(translate("app.safety_rail_title"))
        self._guard_desc.setText(translate("overview.guard_desc"))
        self._guard_btn.setText(escape_btn_text(translate("overview.guard_cta")))

        self._refresh_device_cards()
        self._refresh_tools_cards()
        self._refresh_driver_card()
        self.refresh_workspace_metrics()
