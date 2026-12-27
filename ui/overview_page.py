"""Real-data Cobalt Bento Overview Dashboard for Xiaomi Recovery-to-Fastboot Studio.

Displays live system state only (zero placeholder charts or synthetic figures):
- Top 4-card KPI strip: Connected Device, Bootloader state, Tools ready (N/4), and Hero Cobalt Disk Capacity card.
- Middle 3-card asymmetric row: Output Workspace & USB Driver telemetry, System Readiness Semi-Circle Gauge, and Active Device Profile.
- Bottom 3-card asymmetric row: ROM Pipeline Showcase (with 3-layer vector card stack + primary CTA), Quick Tool Shortcuts, and Anti-Brick Guard card.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QMouseEvent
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
from ui.theme import TOKENS as T, apply_card_shadow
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


class _ClickableBentoCard(QFrame):
    """Bento card that optionally emits clicked when pressed (clean hit target)."""

    clicked = Signal()

    def __init__(self, hero: bool = False, clickable: bool = True, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        if hero:
            self.setProperty("heroCard", True)
        else:
            self.setProperty("panel", True)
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
    """Real-data Bento overview landing page modeled for calm operational clarity."""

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
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content.setMinimumWidth(0)
        root = QVBoxLayout(content)
        root.setContentsMargins(18, 6, 20, 20)
        root.setSpacing(14)

        # ==================== ROW 1: 4-CARD KPI STRIP ====================
        row1 = QHBoxLayout()
        row1.setSpacing(14)

        # KPI 1: Connected Device
        self._kpi_dev_card = _ClickableBentoCard(clickable=True)
        self._kpi_dev_card.setMinimumHeight(98)
        self._kpi_dev_card.clicked.connect(self.read_device_requested.emit)
        k1 = QHBoxLayout(self._kpi_dev_card)
        k1.setContentsMargins(18, 16, 18, 16)
        k1.setSpacing(12)

        k1_txt = QVBoxLayout()
        k1_txt.setSpacing(3)
        self._kpi_dev_lbl = QLabel()
        self._kpi_dev_lbl.setProperty("role", "kpiLabel")
        self._kpi_dev_val = QLabel()
        self._kpi_dev_val.setProperty("role", "kpiValue")
        self._kpi_dev_sub = QLabel()
        self._kpi_dev_sub.setProperty("role", "muted")
        k1_txt.addWidget(self._kpi_dev_lbl)
        k1_txt.addWidget(self._kpi_dev_val)
        k1_txt.addWidget(self._kpi_dev_sub)

        self._kpi_dev_icon = QLabel()
        self._kpi_dev_icon.setFixedSize(42, 42)
        self._kpi_dev_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._kpi_dev_icon.setProperty("iconBadge", "accent")
        set_themed_pixmap(self._kpi_dev_icon, "smartphone", "accent", size=20)

        k1.addLayout(k1_txt, 1)
        k1.addWidget(self._kpi_dev_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        # KPI 2: Bootloader / Security State
        self._kpi_bl_card = _ClickableBentoCard(clickable=True)
        self._kpi_bl_card.setMinimumHeight(98)
        self._kpi_bl_card.clicked.connect(self.read_device_requested.emit)
        k2 = QHBoxLayout(self._kpi_bl_card)
        k2.setContentsMargins(18, 16, 18, 16)
        k2.setSpacing(12)

        self._kpi_bl_icon = QLabel()
        self._kpi_bl_icon.setFixedSize(42, 42)
        self._kpi_bl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._kpi_bl_icon.setProperty("iconBadge", "neutral")
        set_themed_pixmap(self._kpi_bl_icon, "shield_check", "text_secondary", size=20)

        k2_txt = QVBoxLayout()
        k2_txt.setSpacing(3)
        self._kpi_bl_lbl = QLabel()
        self._kpi_bl_lbl.setProperty("role", "kpiLabel")
        self._kpi_bl_val = QLabel()
        self._kpi_bl_val.setProperty("role", "kpiValue")
        self._kpi_bl_sub = QLabel()
        self._kpi_bl_sub.setProperty("role", "muted")
        k2_txt.addWidget(self._kpi_bl_lbl)
        k2_txt.addWidget(self._kpi_bl_val)
        k2_txt.addWidget(self._kpi_bl_sub)

        k2.addWidget(self._kpi_bl_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        k2.addLayout(k2_txt, 1)

        # KPI 3: Ready Tools Counter (N/4)
        self._kpi_tools_card = _ClickableBentoCard(clickable=True)
        self._kpi_tools_card.setMinimumHeight(98)
        self._kpi_tools_card.clicked.connect(lambda: self.navigate_requested.emit("tools"))
        k3 = QHBoxLayout(self._kpi_tools_card)
        k3.setContentsMargins(18, 16, 18, 16)
        k3.setSpacing(12)

        self._kpi_tools_icon = QLabel()
        self._kpi_tools_icon.setFixedSize(42, 42)
        self._kpi_tools_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._kpi_tools_icon.setProperty("iconBadge", "info")
        set_themed_pixmap(self._kpi_tools_icon, "tools", "info_fg", size=20)

        k3_txt = QVBoxLayout()
        k3_txt.setSpacing(3)
        self._kpi_tools_lbl = QLabel()
        self._kpi_tools_lbl.setProperty("role", "kpiLabel")
        self._kpi_tools_val = QLabel("0/4")
        self._kpi_tools_val.setProperty("role", "kpiValue")
        self._kpi_tools_sub = QLabel()
        self._kpi_tools_sub.setProperty("role", "muted")
        k3_txt.addWidget(self._kpi_tools_lbl)
        k3_txt.addWidget(self._kpi_tools_val)
        k3_txt.addWidget(self._kpi_tools_sub)

        k3.addWidget(self._kpi_tools_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        k3.addLayout(k3_txt, 1)

        # KPI 4: HERO COBALT CARD — Real Free Disk Space for ROM Workspace
        self._kpi_hero_card = _ClickableBentoCard(hero=True, clickable=True)
        self._kpi_hero_card.setMinimumHeight(98)
        self._kpi_hero_card.clicked.connect(lambda: self.navigate_requested.emit("convert"))
        k4 = QVBoxLayout(self._kpi_hero_card)
        k4.setContentsMargins(18, 14, 18, 14)
        k4.setSpacing(6)

        k4_top = QHBoxLayout()
        k4_top.setSpacing(8)
        self._kpi_hero_lbl = QLabel()
        self._kpi_hero_lbl.setProperty("role", "heroLabel")
        self._kpi_hero_icon = QLabel()
        set_themed_pixmap(self._kpi_hero_icon, "hard_drive", "hero_fg", size=18)
        k4_top.addWidget(self._kpi_hero_lbl, 1)
        k4_top.addWidget(self._kpi_hero_icon)

        self._kpi_hero_val = QLabel("—")
        self._kpi_hero_val.setProperty("role", "heroValue")

        k4_bottom = QHBoxLayout()
        k4_bottom.setSpacing(10)
        self._hero_disk_bar = StorageCapacityBar(on_hero=True)
        self._kpi_hero_sub = QLabel()
        self._kpi_hero_sub.setProperty("role", "heroSub")
        k4_bottom.addWidget(self._hero_disk_bar, 1)
        k4_bottom.addWidget(self._kpi_hero_sub)

        k4.addLayout(k4_top)
        k4.addWidget(self._kpi_hero_val)
        k4.addLayout(k4_bottom)

        row1.addWidget(self._kpi_dev_card, 1)
        row1.addWidget(self._kpi_bl_card, 1)
        row1.addWidget(self._kpi_tools_card, 1)
        row1.addWidget(self._kpi_hero_card, 1)
        root.addLayout(row1)

        # ==================== ROW 2: WORKSPACE + READINESS GAUGE + DEVICE PROFILE ====================
        row2 = QHBoxLayout()
        row2.setSpacing(14)

        # Middle Left (Wide): Workspace & Output Telemetry
        ws_card = _ClickableBentoCard(clickable=False)
        ws_lay = QVBoxLayout(ws_card)
        ws_lay.setContentsMargins(20, 18, 20, 18)
        ws_lay.setSpacing(14)

        ws_hdr = QHBoxLayout()
        ws_hdr.setSpacing(10)
        self._ws_title = QLabel()
        self._ws_title.setProperty("role", "cardTitle")
        self._ws_pill = StatusPill("", "info", "check_circle")
        self._ws_open_out_btn = QPushButton()
        self._ws_open_out_btn.setProperty("variant", "subtle")
        self._ws_open_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._ws_open_out_btn, "folder", "text_secondary", size=13)
        self._ws_open_out_btn.clicked.connect(self._open_output_dir)

        ws_hdr.addWidget(self._ws_title)
        ws_hdr.addWidget(self._ws_pill)
        ws_hdr.addStretch(1)
        ws_hdr.addWidget(self._ws_open_out_btn)
        ws_lay.addLayout(ws_hdr)

        # Two clean recessed metric wells inside the workspace card
        wells_row = QHBoxLayout()
        wells_row.setSpacing(12)

        well_roms = QFrame()
        well_roms.setProperty("recessed", True)
        wr_lay = QVBoxLayout(well_roms)
        wr_lay.setContentsMargins(14, 12, 14, 12)
        wr_lay.setSpacing(4)
        self._well_roms_lbl = QLabel()
        self._well_roms_lbl.setProperty("role", "kpiLabel")
        self._well_roms_val = QLabel("0")
        self._well_roms_val.setProperty("role", "kpiValue")
        self._well_roms_path = QLabel()
        self._well_roms_path.setProperty("role", "monoMuted")
        wr_lay.addWidget(self._well_roms_lbl)
        wr_lay.addWidget(self._well_roms_val)
        wr_lay.addWidget(self._well_roms_path)

        well_drv = QFrame()
        well_drv.setProperty("recessed", True)
        wd_lay = QVBoxLayout(well_drv)
        wd_lay.setContentsMargins(14, 12, 14, 12)
        wd_lay.setSpacing(4)
        self._well_drv_lbl = QLabel()
        self._well_drv_lbl.setProperty("role", "kpiLabel")
        self._well_drv_val = QLabel("—")
        self._well_drv_val.setProperty("role", "kpiValue")
        self._well_drv_sub = QLabel()
        self._well_drv_sub.setProperty("role", "muted")
        wd_lay.addWidget(self._well_drv_lbl)
        wd_lay.addWidget(self._well_drv_val)
        wd_lay.addWidget(self._well_drv_sub)

        wells_row.addWidget(well_roms, 1)
        wells_row.addWidget(well_drv, 1)
        ws_lay.addLayout(wells_row)

        # Real output drive capacity telemetry bar
        cap_hdr = QHBoxLayout()
        self._cap_left_lbl = QLabel()
        self._cap_left_lbl.setProperty("role", "secondary")
        self._cap_right_lbl = QLabel()
        self._cap_right_lbl.setProperty("role", "monoMuted")
        cap_hdr.addWidget(self._cap_left_lbl, 1)
        cap_hdr.addWidget(self._cap_right_lbl)
        ws_lay.addLayout(cap_hdr)

        self._ws_disk_bar = StorageCapacityBar(on_hero=False)
        ws_lay.addWidget(self._ws_disk_bar)

        # Direct workflow action chips
        chips_row = QHBoxLayout()
        chips_row.setSpacing(8)
        self._chip_convert = QPushButton()
        self._chip_convert.setProperty("chip", True)
        self._chip_convert.setProperty("active", True)
        self._chip_convert.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._chip_convert, "convert", "accent_soft_fg", size=14)
        self._chip_convert.clicked.connect(lambda: self.navigate_requested.emit("convert"))

        self._chip_cloud = QPushButton()
        self._chip_cloud.setProperty("chip", True)
        self._chip_cloud.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._chip_cloud, "cloud_download", "text_secondary", size=14)
        self._chip_cloud.clicked.connect(lambda: self.navigate_requested.emit("cloud_extract"))

        self._chip_flash = QPushButton()
        self._chip_flash.setProperty("chip", True)
        self._chip_flash.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._chip_flash, "flash", "text_secondary", size=14)
        self._chip_flash.clicked.connect(lambda: self.navigate_requested.emit("flash"))

        self._chip_terminal = QPushButton()
        self._chip_terminal.setProperty("chip", True)
        self._chip_terminal.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._chip_terminal, "terminal", "text_secondary", size=14)
        self._chip_terminal.clicked.connect(lambda: self.navigate_requested.emit("terminal"))

        chips_row.addWidget(self._chip_convert)
        chips_row.addWidget(self._chip_cloud)
        chips_row.addWidget(self._chip_flash)
        chips_row.addWidget(self._chip_terminal)
        chips_row.addStretch(1)
        ws_lay.addLayout(chips_row)

        # Middle Center: System Readiness Arc Gauge
        status_card = _ClickableBentoCard(clickable=True)
        status_card.clicked.connect(lambda: self.navigate_requested.emit("tools"))
        st_lay = QVBoxLayout(status_card)
        st_lay.setContentsMargins(20, 18, 20, 16)
        st_lay.setSpacing(4)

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

        st_lay.addWidget(self._status_title)
        st_lay.addWidget(self._status_sub)
        st_lay.addWidget(self._status_ratio)
        st_lay.addWidget(self._status_detail)
        st_lay.addStretch(1)
        st_lay.addWidget(self._readiness_gauge, 0, Qt.AlignmentFlag.AlignHCenter)

        # Middle Right: Active Device Profile Card
        profile_card = _ClickableBentoCard(clickable=True)
        profile_card.clicked.connect(self.read_device_requested.emit)
        pr_lay = QVBoxLayout(profile_card)
        pr_lay.setContentsMargins(20, 22, 20, 18)
        pr_lay.setSpacing(6)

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

        pr_lay.addStretch(1)
        pr_lay.addWidget(self._dev_avatar, 0, Qt.AlignmentFlag.AlignHCenter)
        pr_lay.addSpacing(4)
        pr_lay.addWidget(self._profile_name)
        pr_lay.addWidget(self._profile_sub)
        pr_lay.addStretch(1)

        # 3-column device stats footer (Slot / Anti / Mode)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        self._pstat_labels: list[QLabel] = []
        self._pstat_vals: list[QLabel] = []
        for _ in range(3):
            col = QVBoxLayout()
            col.setSpacing(2)
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setProperty("role", "muted")
            val = QLabel("—")
            val.setAlignment(Qt.AlignmentFlag.AlignCenter)
            val.setProperty("role", "sectionTitle")
            col.addWidget(lbl)
            col.addWidget(val)
            stats_row.addLayout(col, 1)
            self._pstat_labels.append(lbl)
            self._pstat_vals.append(val)
        pr_lay.addLayout(stats_row)

        row2.addWidget(ws_card, 5)
        row2.addWidget(status_card, 3)
        row2.addWidget(profile_card, 3)
        root.addLayout(row2)

        # ==================== ROW 3: PIPELINE SHOWCASE + QUICK ACCESS + ANTI-BRICK ====================
        row3 = QHBoxLayout()
        row3.setSpacing(14)

        # Bottom Left (Wide): Pipeline Showcase + Stacked 3-Tier Vector Graphic
        pipe_card = _ClickableBentoCard(clickable=False)
        pipe_lay = QHBoxLayout(pipe_card)
        pipe_lay.setContentsMargins(20, 18, 20, 18)
        pipe_lay.setSpacing(18)

        pipe_left = QVBoxLayout()
        pipe_left.setSpacing(8)
        pipe_left.addStretch(1)
        self._pipe_title = QLabel()
        self._pipe_title.setProperty("role", "cardTitle")
        self._pipe_desc = QLabel()
        self._pipe_desc.setProperty("role", "secondary")
        self._pipe_desc.setWordWrap(True)

        pipe_btns = QHBoxLayout()
        pipe_btns.setSpacing(8)
        self._pipe_cta_btn = QPushButton()
        self._pipe_cta_btn.setProperty("variant", "primary")
        self._pipe_cta_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._pipe_cta_btn, "arrow_right", "accent_on", size=14)
        self._pipe_cta_btn.clicked.connect(lambda: self.navigate_requested.emit("convert"))

        self._pipe_sec_btn = QPushButton()
        self._pipe_sec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._pipe_sec_btn, "cloud_download", "text_primary", size=14)
        self._pipe_sec_btn.clicked.connect(lambda: self.navigate_requested.emit("cloud_extract"))

        pipe_btns.addWidget(self._pipe_cta_btn)
        pipe_btns.addWidget(self._pipe_sec_btn)
        pipe_btns.addStretch(1)

        pipe_left.addWidget(self._pipe_title)
        pipe_left.addWidget(self._pipe_desc)
        pipe_left.addSpacing(6)
        pipe_left.addLayout(pipe_btns)
        pipe_left.addStretch(1)

        self._stack_graphic = PipelineStackGraphic()
        self._stack_graphic.setMinimumSize(185, 140)
        self._stack_graphic.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        pipe_lay.addLayout(pipe_left, 5)
        pipe_lay.addWidget(self._stack_graphic, 5)

        # Bottom Center: Quick Tool Shortcuts List
        quick_card = _ClickableBentoCard(clickable=False)
        qk_lay = QVBoxLayout(quick_card)
        qk_lay.setContentsMargins(16, 16, 16, 14)
        qk_lay.setSpacing(4)

        qk_hdr = QHBoxLayout()
        self._qk_title = QLabel()
        self._qk_title.setProperty("role", "cardTitle")
        self._qk_all_btn = QPushButton()
        self._qk_all_btn.setProperty("variant", "link")
        self._qk_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._qk_all_btn.clicked.connect(lambda: self.navigate_requested.emit("toolkit"))
        qk_hdr.addWidget(self._qk_title, 1)
        qk_hdr.addWidget(self._qk_all_btn)
        qk_lay.addLayout(qk_hdr)

        self._quick_entries = [
            ("quick_tools", "power", "accent", "overview.qk_quick_title", "overview.qk_quick_sub", "IMG"),
            ("vendor_boot", "shield_off", "info", "overview.qk_vboot_title", "overview.qk_vboot_sub", "AVB0"),
            ("debloat", "sparkles", "success", "overview.qk_debloat_title", "overview.qk_debloat_sub", "ADB"),
            ("scrcpy", "monitor", "neutral", "overview.qk_scrcpy_title", "overview.qk_scrcpy_sub", "USB"),
        ]
        self._qk_row_titles: list[QLabel] = []
        self._qk_row_subs: list[QLabel] = []

        for page_key, icon_name, badge_style, title_key, sub_key, tag_text in self._quick_entries:
            row_btn = QPushButton()
            row_btn.setProperty("quickRow", True)
            row_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            row_btn.setMinimumHeight(46)
            row_btn.clicked.connect(lambda _=False, pk=page_key: self.navigate_requested.emit(pk))

            rl = QHBoxLayout(row_btn)
            rl.setContentsMargins(6, 4, 6, 4)
            rl.setSpacing(8)

            ic = QLabel()
            ic.setFixedSize(28, 28)
            ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ic.setProperty("iconBadge", badge_style)
            color_tok = {
                "accent": "accent",
                "info": "info_fg",
                "success": "success_fg",
                "neutral": "text_secondary",
            }[badge_style]
            set_themed_pixmap(ic, icon_name, color_tok, size=14)

            tx = QVBoxLayout()
            tx.setContentsMargins(0, 0, 0, 0)
            tx.setSpacing(1)
            tl = QLabel()
            tl.setProperty("role", "metaVal")
            tl.setMinimumWidth(0)
            sl = QLabel()
            sl.setProperty("role", "muted")
            sl.setMinimumWidth(0)
            tx.addWidget(tl)
            tx.addWidget(sl)
            self._qk_row_titles.append(tl)
            self._qk_row_subs.append(sl)

            tag = StatusPill(tag_text, "accent" if badge_style in ("accent", "info") else "neutral")
            tag.layout().setContentsMargins(7, 2, 7, 2)
            tag.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

            rl.addWidget(ic)
            rl.addLayout(tx, 1)
            rl.addWidget(tag)
            qk_lay.addWidget(row_btn)

        # Bottom Right: Anti-Brick Security Guard Card
        guard_card = _ClickableBentoCard(clickable=False)
        gd_lay = QVBoxLayout(guard_card)
        gd_lay.setContentsMargins(20, 22, 20, 20)
        gd_lay.setSpacing(10)
        gd_lay.addStretch(1)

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

        gd_lay.addWidget(self._guard_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        gd_lay.addWidget(self._guard_title)
        gd_lay.addWidget(self._guard_desc)
        gd_lay.addSpacing(4)
        gd_lay.addWidget(self._guard_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        gd_lay.addStretch(1)

        row3.addWidget(pipe_card, 5)
        row3.addWidget(quick_card, 4)
        row3.addWidget(guard_card, 3)
        root.addLayout(row3)

        root.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)

    # ================= LIVE DATA UPDATES =================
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
        t = self.i18n.t
        out_dir = Path(self.config_store.settings.default_output_dir or ".")
        # Count real exported folders in output directory
        rom_count = 0
        if out_dir.exists() and out_dir.is_dir():
            try:
                rom_count = sum(1 for p in out_dir.iterdir() if p.is_dir())
            except OSError:
                rom_count = 0
        self._well_roms_val.setText(str(rom_count))
        short_out = str(out_dir)
        if len(short_out) > 36:
            short_out = f"...{short_out[-33:]}"
        self._well_roms_path.setText(short_out)

        # Real disk usage for the output drive
        probe = out_dir if out_dir.exists() else Path.cwd()
        try:
            usage = shutil.disk_usage(probe)
            used_ratio = (usage.used / float(usage.total)) if usage.total > 0 else 0.0
            free_txt = format_bytes(usage.free)
            used_txt = format_bytes(usage.used)
            total_txt = format_bytes(usage.total)
            drive_label = probe.drive or str(probe.anchor or "/")
            self._kpi_hero_val.setText(t("overview.hero_free", free=free_txt))
            self._kpi_hero_sub.setText(drive_label)
            self._hero_disk_bar.set_ratio(used_ratio)
            self._ws_disk_bar.set_ratio(used_ratio)
            self._cap_left_lbl.setText(t("overview.disk_usage_title", drive=drive_label))
            self._cap_right_lbl.setText(
                t("overview.disk_usage_val", used=used_txt, total=total_txt, free=free_txt)
            )
        except OSError:
            self._kpi_hero_val.setText("—")
            self._kpi_hero_sub.setText("")
            self._hero_disk_bar.set_ratio(0.0)
            self._ws_disk_bar.set_ratio(0.0)

    def _refresh_device_cards(self) -> None:
        t = self.i18n.t
        dev = self._device
        if not dev or not dev.is_connected:
            self._kpi_dev_val.setText(t("overview.not_connected"))
            self._kpi_dev_sub.setText(t("overview.tap_to_scan"))
            set_dynamic_prop(self._kpi_dev_icon, "iconBadge", "neutral")
            set_themed_pixmap(self._kpi_dev_icon, "smartphone", "text_secondary", size=20)

            self._kpi_bl_val.setText("—")
            self._kpi_bl_sub.setText(t("overview.bl_wait"))
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "neutral")
            set_themed_pixmap(self._kpi_bl_icon, "shield_check", "text_secondary", size=20)

            self._dev_avatar.setText("")
            set_themed_pixmap(self._dev_avatar, "smartphone", "accent_on", size=24)
            self._profile_name.setText(t("overview.no_device_title"))
            self._profile_sub.setText(t("overview.no_device_sub"))
            self._pstat_vals[0].setText("—")
            self._pstat_vals[1].setText("—")
            self._pstat_vals[2].setText("—")
            return

        name = dev.product or dev.model or dev.serial
        self._kpi_dev_val.setText(name)
        mode_str = "ADB" if dev.is_adb else "Fastboot"
        self._kpi_dev_sub.setText(f"{mode_str} · {dev.serial[:14]}")
        set_dynamic_prop(self._kpi_dev_icon, "iconBadge", "success")
        set_themed_pixmap(self._kpi_dev_icon, "smartphone", "success_fg", size=20)

        if dev.is_adb:
            self._kpi_bl_val.setText("ADB")
            self._kpi_bl_sub.setText(dev.adb_state or "device")
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "info")
            set_themed_pixmap(self._kpi_bl_icon, "smartphone", "info_fg", size=20)
        elif dev.unlocked is True:
            self._kpi_bl_val.setText(t("topbar.unlocked"))
            self._kpi_bl_sub.setText(t("overview.bl_ready"))
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "success")
            set_themed_pixmap(self._kpi_bl_icon, "unlock", "success_fg", size=20)
        elif dev.unlocked is False:
            self._kpi_bl_val.setText(t("topbar.locked"))
            self._kpi_bl_sub.setText(t("overview.bl_locked_hint"))
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "danger")
            set_themed_pixmap(self._kpi_bl_icon, "lock", "danger_fg", size=20)
        else:
            self._kpi_bl_val.setText(t("topbar.lock_unknown"))
            self._kpi_bl_sub.setText("Fastboot")
            set_dynamic_prop(self._kpi_bl_icon, "iconBadge", "warning")
            set_themed_pixmap(self._kpi_bl_icon, "shield_check", "warning_fg", size=20)

        # Profile card
        self._dev_avatar.setProperty("_themed_pixmap", None)
        self._dev_avatar.setPixmap(self._dev_avatar.pixmap())  # clear
        from PySide6.QtGui import QPixmap
        self._dev_avatar.setPixmap(QPixmap())
        self._dev_avatar.setText(name[0].upper() if name else "X")
        self._profile_name.setText(name)
        self._profile_sub.setText(dev.serial)
        self._pstat_vals[0].setText((dev.current_slot or "—").upper())
        self._pstat_vals[1].setText(dev.anti or "—")
        self._pstat_vals[2].setText("ADB" if dev.is_adb else "FB")

    def _refresh_tools_cards(self) -> None:
        t = self.i18n.t
        total = max(4, len(self._tool_statuses)) if self._tool_statuses else 4
        ready = sum(1 for st in self._tool_statuses.values() if st.found)
        pct = int(round((ready / float(total)) * 100.0)) if total else 0

        self._kpi_tools_val.setText(f"{ready}/{total}")
        self._status_ratio.setText(f"{ready}/{total}")
        self._readiness_gauge.set_value(pct, f"{pct}%")

        if ready >= total:
            self._kpi_tools_sub.setText(t("overview.tools_all_ready"))
            self._status_detail.setText(t("overview.tools_detail_ready"))
            self._ws_pill.set_state(t("common.ready"), "success", "check_circle")
            set_dynamic_prop(self._kpi_tools_icon, "iconBadge", "success")
            set_themed_pixmap(self._kpi_tools_icon, "check_circle", "success_fg", size=20)
        else:
            missing_n = total - ready
            self._kpi_tools_sub.setText(t("overview.tools_missing_n", n=missing_n))
            self._status_detail.setText(t("overview.tools_detail_missing", n=missing_n))
            self._ws_pill.set_state(t("overview.tools_missing_n", n=missing_n), "warning", "alert_triangle")
            set_dynamic_prop(self._kpi_tools_icon, "iconBadge", "warning")
            set_themed_pixmap(self._kpi_tools_icon, "tools", "warning_fg", size=20)

    def _refresh_driver_card(self) -> None:
        t = self.i18n.t
        res = self._driver_status
        if res is None:
            self._well_drv_val.setText(t("overview.drv_checking"))
            self._well_drv_sub.setText("Qualcomm / MediaTek")
            return
        if res.all_required_installed:
            self._well_drv_val.setText(t("common.ready"))
            self._well_drv_sub.setText("Qualcomm & MediaTek USB")
        else:
            self._well_drv_val.setText(t("common.missing"))
            self._well_drv_sub.setText(", ".join(res.missing_drivers))

    def _open_output_dir(self) -> None:
        out_dir = Path(self.config_store.settings.default_output_dir or ".")
        out_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_dir)))

    def retranslate(self) -> None:
        t = self.i18n.t
        self._kpi_dev_lbl.setText(t("overview.kpi_device"))
        self._kpi_bl_lbl.setText(t("overview.kpi_bootloader"))
        self._kpi_tools_lbl.setText(t("overview.kpi_tools"))
        self._kpi_hero_lbl.setText(t("overview.kpi_storage"))

        self._ws_title.setText(t("overview.workspace_title"))
        self._ws_open_out_btn.setText(t("common.open_folder"))
        self._well_roms_lbl.setText(t("overview.converted_roms"))
        self._well_drv_lbl.setText(t("overview.usb_drivers"))

        self._chip_convert.setText(escape_btn_text(t("nav.convert")))
        self._chip_cloud.setText(escape_btn_text(t("nav.cloud_extract")))
        self._chip_flash.setText(escape_btn_text(t("nav.flash")))
        self._chip_terminal.setText(escape_btn_text(t("nav.terminal")))

        self._status_title.setText(t("overview.status_title"))
        self._status_sub.setText(t("overview.status_sub"))

        self._pstat_labels[0].setText("Slot")
        self._pstat_labels[1].setText("Anti")
        self._pstat_labels[2].setText(t("overview.stat_mode"))

        self._pipe_title.setText(t("overview.pipeline_title"))
        self._pipe_desc.setText(t("overview.pipeline_desc"))
        self._pipe_cta_btn.setText(escape_btn_text(t("overview.pipeline_cta")))
        self._pipe_sec_btn.setText(escape_btn_text(t("nav.cloud_extract")))
        self._stack_graphic.set_labels(
            "RECOVERY ROM .ZIP",
            "HYBRID FASTBOOTD",
            t("overview.stack_front_title"),
            t("overview.stack_front_sub"),
        )

        self._qk_title.setText(t("overview.quick_title"))
        self._qk_all_btn.setText(t("overview.quick_all"))
        for idx, (_pk, _ic, _st, title_key, sub_key, _tag) in enumerate(self._quick_entries):
            self._qk_row_titles[idx].setText(t(title_key))
            self._qk_row_subs[idx].setText(t(sub_key))

        self._guard_title.setText(t("app.safety_rail_title"))
        self._guard_desc.setText(t("overview.guard_desc"))
        self._guard_btn.setText(escape_btn_text(t("overview.guard_cta")))

        self._refresh_device_cards()
        self._refresh_tools_cards()
        self._refresh_driver_card()
        self.refresh_workspace_metrics()
