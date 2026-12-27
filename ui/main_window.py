"""Main application window with detached Cobalt brand tile, floating collapsible icon rail,
borderless top header (quick jump, live device pill, Light/Dark toggle, VI/EN pill), and 12 pages."""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Dict, List, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices, QKeyEvent, QMouseEvent, QPixmap, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.config_store import ConfigStore
from core.device_manager import DeviceStateStore
from core.driver_manager import (
    DRIVER_UPDATE_URL,
    DriverCheckResult,
    DriverCheckWorker,
    DriverInstallResult,
    DriverInstallStatus,
    DriverInstallWorker,
    discover_local_driver_packages,
)
from core.i18n import I18nManager
from core.models import APP_NAME, DeviceInfo, IS_WINDOWS, RebootTarget, ToolStatus
from core.tool_manager import ToolManager
from ui.cloud_extract_page import CloudExtractPage
from ui.convert_page import ConvertPage
from ui.debloat_page import DebloatPage
from ui.flash_page import FlashPage
from ui.icons import svg_icon, svg_pixmap
from ui.overview_page import OverviewPage
from ui.quick_tools_page import QuickToolsPage
from ui.scrcpy_page import ScrcpyPage
from ui.settings_page import SettingsPage
from ui.styles import build_stylesheet
from ui.terminal_page import TerminalPage
from ui.theme import TOKENS as T, apply_card_shadow
from ui.toolkit_page import ToolkitPage
from ui.tools_page import ToolsPage
from ui.vendor_boot_page import VendorBootPage
from ui.widgets import (
    BlockWheelOnInputsFilter,
    DriverAlertBanner,
    StatusPill,
    escape_btn_text,
    refresh_widget_tree_theme,
    set_dynamic_prop,
    set_themed_icon,
    set_themed_pixmap,
)


def normalize_search_text(text: str) -> str:
    """Case-fold and strip Vietnamese / Unicode diacritics (including đ/Đ -> d)."""
    if not text:
        return ""
    folded = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", folded)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.lower().split())


@dataclass(frozen=True)
class QuickSearchMatch:
    """Single matched destination item rendered in the live quick-jump dropdown."""

    page_index: int
    icon_name: str
    title: str
    subtitle: str
    keywords: str


class _ElidedLabel(QLabel):
    """Single-line QLabel that smoothly elides overflowing text without forcing horizontal growth."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        super().setText(text)

    def minimumSizeHint(self) -> QSize:
        sh = super().minimumSizeHint()
        return QSize(0, sh.height())

    def sizeHint(self) -> QSize:
        sh = super().sizeHint()
        return QSize(min(sh.width(), 120), sh.height())

    def full_text(self) -> str:
        return self._full_text

    def set_full_text(self, text: str) -> None:
        self._full_text = text
        self._update_elided()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_elided()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._update_elided()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._update_elided()

    def _update_elided(self) -> None:
        avail = self.contentsRect().width()
        if avail <= 20:
            super().setText(self._full_text)
            return
        elided = self.fontMetrics().elidedText(
            self._full_text, Qt.TextElideMode.ElideRight, avail
        )
        if self.text() != elided:
            super().setText(elided)


class _QuickSearchRow(QFrame):
    """Single clickable & keyboard-highlightable row in QuickSearchPopup."""

    activated = Signal(int)
    hovered = Signal(int)

    ROW_HEIGHT = 52

    def __init__(
        self,
        row_index: int,
        match: QuickSearchMatch,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.row_index = row_index
        self.match = match
        self._highlighted = False

        self.setProperty("quickSearchRow", True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(self.ROW_HEIGHT)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(10)

        self._icon_badge = QLabel()
        self._icon_badge.setFixedSize(32, 32)
        self._icon_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_badge.setProperty("quickSearchIcon", True)
        self._icon_badge.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)

        self._title_lbl = _ElidedLabel(match.title)
        self._title_lbl.setProperty("quickSearchTitle", True)
        self._title_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._sub_lbl = _ElidedLabel(match.subtitle)
        self._sub_lbl.setProperty("quickSearchSub", True)
        self._sub_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        text_col.addWidget(self._title_lbl)
        text_col.addWidget(self._sub_lbl)

        self._arrow_lbl = QLabel()
        self._arrow_lbl.setFixedSize(16, 16)
        self._arrow_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._arrow_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        lay.addWidget(self._icon_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(text_col, 1)
        lay.addWidget(self._arrow_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        self.set_highlighted(False)

    def set_highlighted(self, highlighted: bool) -> None:
        self._highlighted = bool(highlighted)
        set_dynamic_prop(self, "highlighted", self._highlighted)
        set_dynamic_prop(self._icon_badge, "highlighted", self._highlighted)
        set_dynamic_prop(self._title_lbl, "highlighted", self._highlighted)
        set_dynamic_prop(self._sub_lbl, "highlighted", self._highlighted)

        icon_color = T.accent_on if self._highlighted else T.accent_soft_fg
        self._icon_badge.setPixmap(svg_pixmap(self.match.icon_name, icon_color, size=16))
        if self._highlighted:
            self._arrow_lbl.setPixmap(svg_pixmap("arrow_right", T.accent_soft_fg, size=14))
        else:
            self._arrow_lbl.setPixmap(QPixmap())

    def apply_theme(self) -> None:
        self.set_highlighted(self._highlighted)

    def enterEvent(self, event: QEvent) -> None:
        self.hovered.emit(self.row_index)
        super().enterEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.activated.emit(self.match.page_index)
            return
        super().mousePressEvent(event)


class QuickSearchPopup(QFrame):
    """Floating non-activating live autocomplete dropdown anchored beneath QuickSearchBox."""

    item_activated = Signal(int)

    MIN_WIDTH = 280
    PREFERRED_WIDTH = 344
    MAX_HEIGHT = 396

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("QuickSearchPopup")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMinimumWidth(self.MIN_WIDTH)
        apply_card_shadow(self, blur=26, y_offset=8)

        self._matches: List[QuickSearchMatch] = []
        self._rows: List[_QuickSearchRow] = []
        self._highlighted_idx: int = -1

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.viewport().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.verticalScrollBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._list_host = QWidget()
        self._list_host.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list_lay = QVBoxLayout(self._list_host)
        self._list_lay.setContentsMargins(0, 0, 0, 0)
        self._list_lay.setSpacing(3)
        self._list_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._scroll.setWidget(self._list_host)

        # Clean empty-state row when query matches nothing
        self._empty_row = QFrame()
        self._empty_row.setObjectName("QuickSearchEmpty")
        self._empty_row.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        empty_lay = QHBoxLayout(self._empty_row)
        empty_lay.setContentsMargins(10, 12, 10, 12)
        empty_lay.setSpacing(10)

        self._empty_icon = QLabel()
        self._empty_icon.setObjectName("QuickSearchEmptyIcon")
        self._empty_icon.setFixedSize(32, 32)
        self._empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        set_themed_pixmap(self._empty_icon, "search", "text_muted", size=15)

        self._empty_lbl = QLabel()
        self._empty_lbl.setObjectName("QuickSearchEmptyText")
        self._empty_lbl.setWordWrap(True)
        self._empty_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        empty_lay.addWidget(self._empty_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        empty_lay.addWidget(self._empty_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        self._empty_row.setVisible(False)

        outer.addWidget(self._scroll)
        outer.addWidget(self._empty_row)
        self.hide()

    def is_open(self) -> bool:
        return not self.isHidden()

    def matches(self) -> List[QuickSearchMatch]:
        return list(self._matches)

    def rows(self) -> List[_QuickSearchRow]:
        return list(self._rows)

    def highlighted_index(self) -> int:
        return self._highlighted_idx

    def highlighted_page_index(self) -> Optional[int]:
        if 0 <= self._highlighted_idx < len(self._matches):
            return self._matches[self._highlighted_idx].page_index
        if self._matches:
            return self._matches[0].page_index
        return None

    def set_results(self, matches: List[QuickSearchMatch], empty_text: str) -> None:
        while self._list_lay.count():
            item = self._list_lay.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

        self._rows.clear()
        self._matches = list(matches)

        if not self._matches:
            self._highlighted_idx = -1
            self._empty_lbl.setText(empty_text)
            self._scroll.setVisible(False)
            self._empty_row.setVisible(True)
            return

        self._empty_row.setVisible(False)
        self._scroll.setVisible(True)

        for row_idx, match in enumerate(self._matches):
            row = _QuickSearchRow(row_idx, match, self._list_host)
            row.activated.connect(self.item_activated.emit)
            row.hovered.connect(self.set_highlighted_index)
            self._list_lay.addWidget(row)
            self._rows.append(row)

        self.set_highlighted_index(0)

    def set_highlighted_index(self, index: int) -> None:
        if not self._rows or index < 0 or index >= len(self._rows):
            self._highlighted_idx = -1
            return
        self._highlighted_idx = index
        for idx, row in enumerate(self._rows):
            row.set_highlighted(idx == index)
        self._scroll.ensureWidgetVisible(self._rows[index], 0, 6)

    def move_highlight(self, delta: int) -> None:
        if not self._rows:
            return
        if self._highlighted_idx < 0:
            next_idx = 0 if delta >= 0 else len(self._rows) - 1
        else:
            next_idx = (self._highlighted_idx + delta) % len(self._rows)
        self.set_highlighted_index(next_idx)

    def preferred_height(self) -> int:
        if not self._matches:
            return 72
        n = len(self._matches)
        content_h = n * _QuickSearchRow.ROW_HEIGHT + max(0, n - 1) * 3 + 16
        return min(content_h, self.MAX_HEIGHT)

    def apply_theme(self) -> None:
        apply_card_shadow(self, blur=26, y_offset=8)
        self._empty_icon.setPixmap(svg_pixmap("search", T.text_muted, size=15))
        for row in self._rows:
            row.apply_theme()
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()


class _QuickSearchEventFilter(QObject):
    """Handles keyboard navigation inside _search_input and outside-click dismissal."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self._window = window

    @staticmethod
    def _is_descendant_of(widget: Optional[QWidget], ancestor: QWidget) -> bool:
        cur = widget
        while cur is not None:
            if cur is ancestor:
                return True
            cur = cur.parentWidget()
        return False

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        win = self._window
        etype = event.type()

        if obj is win._search_input:
            if etype == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
                key = event.key()
                if key == Qt.Key.Key_Down:
                    if not win._search_popup.is_open():
                        win._open_search_popup(win._search_input.text(), show_when_empty=True)
                    else:
                        win._search_popup.move_highlight(1)
                    return True
                if key == Qt.Key.Key_Up:
                    if not win._search_popup.is_open():
                        win._open_search_popup(win._search_input.text(), show_when_empty=True)
                        matches = win._search_popup.matches()
                        if matches:
                            win._search_popup.set_highlighted_index(len(matches) - 1)
                    else:
                        win._search_popup.move_highlight(-1)
                    return True
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    win._activate_quick_search_selection()
                    return True
                if key == Qt.Key.Key_Escape:
                    if win._search_popup.is_open():
                        win._hide_search_popup()
                        return True
            elif etype == QEvent.Type.FocusIn:
                set_dynamic_prop(win._search_box, "focused", True)
            elif etype == QEvent.Type.FocusOut:
                set_dynamic_prop(win._search_box, "focused", False)
                focus_w = QApplication.focusWidget()
                if not (
                    self._is_descendant_of(focus_w, win._search_box)
                    or self._is_descendant_of(focus_w, win._search_popup)
                ):
                    win._hide_search_popup()
            return False

        if win._search_popup.is_open():
            if etype == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget):
                if not (
                    self._is_descendant_of(obj, win._search_box)
                    or self._is_descendant_of(obj, win._search_popup)
                ):
                    win._hide_search_popup()
            elif etype == QEvent.Type.WindowDeactivate and obj is win:
                win._hide_search_popup()

        return False


class MainWindow(QMainWindow):
    """App Shell for Xiaomi Recovery-to-Fastboot Studio (Cobalt Bento Light & Dark)."""

    PAGE_OVERVIEW = 0
    PAGE_CONVERT = 1
    PAGE_CLOUD_EXTRACT = 2
    PAGE_FLASH = 3
    PAGE_QUICK_TOOLS = 4
    PAGE_DEBLOAT = 5
    PAGE_SCRCPY = 6
    PAGE_VENDOR_BOOT = 7
    PAGE_TOOLKIT = 8
    PAGE_TERMINAL = 9
    PAGE_TOOLS = 10
    PAGE_SETTINGS = 11

    PAGE_TITLES = (
        "overview.page_title",
        "convert.page_title",
        "cloud.page_title",
        "flash.page_title",
        "quick.page_title",
        "debloat.page_title",
        "scrcpy.page_title",
        "vendor_boot.page_title",
        "toolkit.page_title",
        "terminal.page_title",
        "tools.page_title",
        "settings.page_title",
    )

    PAGE_SUBTITLES = (
        "overview.page_subtitle",
        "convert.drop_subtitle",
        "nav.cloud_extract",
        "app.safety_rail_desc",
        "overview.qk_quick_sub",
        "overview.qk_debloat_sub",
        "overview.qk_scrcpy_sub",
        "overview.qk_vboot_sub",
        "toolkit.page_title",
        "terminal.page_title",
        "overview.tools_detail_ready",
        "app.subtitle",
    )

    NAV_DEFS = (
        ("grid", "nav.overview"),
        ("convert", "nav.convert"),
        ("cloud_download", "nav.cloud_extract"),
        ("flash", "nav.flash"),
        ("power", "nav.quick_tools"),
        ("sparkles", "nav.debloat"),
        ("monitor", "nav.scrcpy"),
        ("shield_off", "nav.vendor_boot"),
        ("key", "nav.toolkit"),
        ("terminal", "nav.terminal"),
        ("tools", "nav.tools"),
        ("settings", "nav.settings"),
    )

    _PAGE_KEY_MAP = {
        "overview": PAGE_OVERVIEW,
        "convert": PAGE_CONVERT,
        "cloud_extract": PAGE_CLOUD_EXTRACT,
        "flash": PAGE_FLASH,
        "quick_tools": PAGE_QUICK_TOOLS,
        "debloat": PAGE_DEBLOAT,
        "scrcpy": PAGE_SCRCPY,
        "vendor_boot": PAGE_VENDOR_BOOT,
        "toolkit": PAGE_TOOLKIT,
        "terminal": PAGE_TERMINAL,
        "tools": PAGE_TOOLS,
        "settings": PAGE_SETTINGS,
    }

    _PAGE_SEARCH_KEYWORDS = (
        # 0: PAGE_OVERVIEW
        "overview dashboard home status device storage disk telemetry tong quan trang chu",
        # 1: PAGE_CONVERT
        "convert rom recovery fastboot payload payload.bin super.img super miflash hybrid fastbootd zip partition logical physical chuyen doi",
        # 2: PAGE_CLOUD_EXTRACT
        "cloud link url ota http range extract download remote rom payload hyperos xiaomirom lookup trich xuat tai",
        # 3: PAGE_FLASH
        "flash fastboot rom direct clean update wipe slot bootloader anti-brick flash_all truc tiep",
        # 4: PAGE_QUICK_TOOLS
        "flash quick img boot init_boot recovery vbmeta reboot edl fastboot fastbootd bootloader sideload adb khoi dong",
        # 5: PAGE_DEBLOAT
        "debloat debloater adb bloatware app remove uninstall disable package xiaomi miui xoa go app rac",
        # 6: PAGE_SCRCPY
        "scrcpy screen mirror display control record cast usb adb chieu man hinh dieu khien",
        # 7: PAGE_VENDOR_BOOT
        "vendor_boot vendor boot noavb no-avb avb avb0 dm-verity verity fstab patch ramdisk lz4 diff va",
        # 8: PAGE_TOOLKIT
        "k100 k100pm pro max tool toolkit unlock bootloader root kernelsu magisk apk zip module mo khoa",
        # 9: PAGE_TERMINAL
        "cmd terminal shell console command cli adb fastboot powershell dong lenh",
        # 10: PAGE_TOOLS
        "tools binary binaries payload-dumper fastboot adb lpmake scrcpy driver drivers usb qualcomm mediatek qcom mtk install download cong cu",
        # 11: PAGE_SETTINGS
        "settings config preferences language theme dark light appearance output folder url cai dat ngon ngu giao dien toi sang",
    )

    RAIL_COLLAPSED_W = 64
    RAIL_EXPANDED_W = 228

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config_store = ConfigStore()
        # Synchronize live theme token state before constructing UI widgets
        saved_theme = getattr(self.config_store.settings, "theme", "light") or "light"
        T.set_mode(saved_theme, notify=False)

        self.i18n = I18nManager(initial_lang=self.config_store.settings.language)
        self.tool_manager = ToolManager(self.config_store.settings)
        self.device_store = DeviceStateStore(self)

        self._active_page_idx: int = self.PAGE_OVERVIEW
        self._sidebar_expanded: bool = bool(
            getattr(self.config_store.settings, "sidebar_expanded", False)
        )
        self._missing_core_tools: bool = False
        self._driver_status: Optional[DriverCheckResult] = None
        self._driver_check_worker: Optional[DriverCheckWorker] = None
        self._driver_install_worker: Optional[DriverInstallWorker] = None
        self._driver_banner_dismissed: bool = False

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(svg_icon("brand", T.accent, size=24))
        self.resize(1360, 860)
        self.setMinimumSize(1120, 700)

        self._build_ui()
        self._wheel_filter = BlockWheelOnInputsFilter(self)
        self._quick_search_filter = _QuickSearchEventFilter(self)
        self._search_input.installEventFilter(self._quick_search_filter)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._wheel_filter)
            app.installEventFilter(self._quick_search_filter)
            if not app.styleSheet():
                app.setStyleSheet(build_stylesheet())
        self._wire_device_store()
        self.i18n.subscribe(self._on_language_switched)
        self._apply_sidebar_mode(self._sidebar_expanded, persist=False)
        self._retranslate_all()
        self._apply_theme_visuals()
        self._tools_page.refresh_statuses(probe_versions=False)

        # Run non-blocking Qualcomm & MediaTek USB driver check shortly after startup (Windows only)
        self._startup_driver_timer = QTimer(self)
        self._startup_driver_timer.setSingleShot(True)
        self._startup_driver_timer.setInterval(350)
        self._startup_driver_timer.timeout.connect(self._run_driver_check)
        if IS_WINDOWS:
            self._startup_driver_timer.start()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)

        root = QHBoxLayout(central)
        root.setContentsMargins(16, 14, 14, 16)
        root.setSpacing(14)

        # ================= LEFT FLOATING SIDEBAR COLUMN =================
        self._sidebar_col_wrap = QWidget()
        self._sidebar_col_wrap.setFixedWidth(self.RAIL_COLLAPSED_W)
        side_col = QVBoxLayout(self._sidebar_col_wrap)
        side_col.setContentsMargins(0, 0, 0, 0)
        side_col.setSpacing(14)

        # Detached Brand Header (Cobalt square above floating rail)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(0, 4, 0, 0)
        brand_row.setSpacing(10)

        self._brand_tile = QFrame()
        self._brand_tile.setObjectName("BrandTile")
        self._brand_tile.setFixedSize(44, 44)
        self._brand_tile.setCursor(Qt.CursorShape.PointingHandCursor)
        self._brand_tile.mouseReleaseEvent = lambda _e: self.switch_page(self.PAGE_OVERVIEW)
        bt_lay = QHBoxLayout(self._brand_tile)
        bt_lay.setContentsMargins(0, 0, 0, 0)
        self._brand_icon_lbl = QLabel()
        self._brand_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_themed_pixmap(self._brand_icon_lbl, "brand", "brand_fg", size=22)
        bt_lay.addWidget(self._brand_icon_lbl)
        apply_card_shadow(self._brand_tile, blur=16, y_offset=4)

        self._brand_text_wrap = QWidget()
        brand_text = QVBoxLayout(self._brand_text_wrap)
        brand_text.setContentsMargins(0, 0, 0, 0)
        brand_text.setSpacing(1)
        self._brand_title = QLabel()
        self._brand_title.setObjectName("BrandTitle")
        self._brand_subtitle = QLabel()
        self._brand_subtitle.setObjectName("BrandSubtitle")
        brand_text.addWidget(self._brand_title)
        brand_text.addWidget(self._brand_subtitle)

        brand_row.addWidget(self._brand_tile, 0, Qt.AlignmentFlag.AlignHCenter)
        brand_row.addWidget(self._brand_text_wrap, 1)
        side_col.addLayout(brand_row)

        # Floating Rounded Navigation Rail Capsule
        self._rail = QFrame()
        self._rail.setObjectName("NavRail")
        apply_card_shadow(self._rail, blur=22, y_offset=6)

        self._rail_lay = QVBoxLayout(self._rail)
        self._rail_lay.setContentsMargins(10, 12, 10, 12)
        self._rail_lay.setSpacing(6)

        # Scrollable upper navigation icons (Overview through Tools)
        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        nav_inner = QWidget()
        self._nav_list_lay = QVBoxLayout(nav_inner)
        self._nav_list_lay.setContentsMargins(0, 0, 0, 0)
        self._nav_list_lay.setSpacing(5)

        self._nav_buttons: list[QPushButton] = []
        self._nav_icon_names = [d[0] for d in self.NAV_DEFS]

        # Indices 0..10 in primary list; Settings (11) pinned cleanly at bottom
        for idx, (icon_name, _key) in enumerate(self.NAV_DEFS):
            btn = QPushButton()
            btn.setProperty("navItem", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIconSize(QSize(18, 18))
            btn.clicked.connect(lambda _=False, i=idx: self.switch_page(i))
            self._nav_buttons.append(btn)
            if idx < self.PAGE_SETTINGS:
                self._nav_list_lay.addWidget(btn)

        self._nav_list_lay.addStretch(1)
        nav_scroll.setWidget(nav_inner)
        self._rail_lay.addWidget(nav_scroll, 1)

        # Hairline divider above bottom utility group
        rail_div = QFrame()
        rail_div.setProperty("divider", "horizontal")
        self._rail_lay.addWidget(rail_div)

        # Settings button pinned near bottom
        self._rail_lay.addWidget(self._nav_buttons[self.PAGE_SETTINGS])

        # Expand / Collapse Sidebar Toggle Button
        self._rail_toggle_btn = QPushButton()
        self._rail_toggle_btn.setObjectName("RailToggleBtn")
        self._rail_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rail_toggle_btn.setIconSize(QSize(17, 17))
        self._rail_toggle_btn.clicked.connect(self._toggle_sidebar)
        self._rail_lay.addWidget(self._rail_toggle_btn)

        side_col.addWidget(self._rail, 1)
        root.addWidget(self._sidebar_col_wrap)

        # ================= RIGHT CONTENT COLUMN =================
        content_col = QVBoxLayout()
        content_col.setContentsMargins(0, 0, 0, 0)
        content_col.setSpacing(6)

        # Borderless Top Header floating directly on the canvas
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        topbar.setMinimumHeight(58)
        tb_lay = QHBoxLayout(topbar)
        tb_lay.setContentsMargins(16, 2, 18, 6)
        tb_lay.setSpacing(10)

        # Left: Title + 1-line subtitle
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)
        self._page_title_lbl = QLabel()
        self._page_title_lbl.setObjectName("PageTitle")
        self._page_subtitle_lbl = QLabel()
        self._page_subtitle_lbl.setObjectName("PageSubtitle")
        title_col.addWidget(self._page_title_lbl)
        title_col.addWidget(self._page_subtitle_lbl)
        tb_lay.addLayout(title_col, 1)

        # Live Device Status Pill
        self._device_pill = StatusPill("", "neutral", "smartphone")
        self._device_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._device_pill.mouseReleaseEvent = lambda _e: self.read_connected_device()
        tb_lay.addWidget(self._device_pill)

        # Quick Jump Search Pill (matches reference screenshot's search bar + dark icon button)
        self._search_box = QFrame()
        self._search_box.setObjectName("QuickSearchBox")
        self._search_box.setFixedHeight(40)
        self._search_box.setMinimumWidth(210)
        self._search_box.setMaximumWidth(260)
        apply_card_shadow(self._search_box, blur=14, y_offset=3)
        sb_lay = QHBoxLayout(self._search_box)
        sb_lay.setContentsMargins(4, 3, 4, 3)
        sb_lay.setSpacing(4)

        self._search_input = QLineEdit()
        self._search_input.setObjectName("QuickSearchInput")
        self._search_input.textChanged.connect(self._on_search_text_changed)

        self._search_btn = QPushButton()
        self._search_btn.setObjectName("QuickSearchBtn")
        self._search_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._search_btn, "search", "rail_active_fg", size=15)
        self._search_btn.clicked.connect(self._on_search_btn_clicked)

        sb_lay.addWidget(self._search_input, 1)
        sb_lay.addWidget(self._search_btn)
        tb_lay.addWidget(self._search_box)

        # Floating non-activating live autocomplete dropdown anchored below _search_box
        self._search_popup = QuickSearchPopup(self)
        self._search_popup.item_activated.connect(self._jump_from_search)

        # Circular Refresh Device Button
        self._read_device_btn = QPushButton()
        self._read_device_btn.setProperty("topIconBtn", True)
        self._read_device_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._read_device_btn, "refresh", "text_primary", size=16)
        self._read_device_btn.clicked.connect(self.read_connected_device)
        apply_card_shadow(self._read_device_btn, blur=14, y_offset=3)
        tb_lay.addWidget(self._read_device_btn)

        # Light / Dark Mode Toggle Button
        self._theme_toggle_btn = QPushButton()
        self._theme_toggle_btn.setObjectName("ThemeToggleBtn")
        self._theme_toggle_btn.setProperty("topIconBtn", True)
        self._theme_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_toggle_btn.clicked.connect(self.toggle_theme)
        apply_card_shadow(self._theme_toggle_btn, blur=14, y_offset=3)
        tb_lay.addWidget(self._theme_toggle_btn)

        # Segmented VI / EN Language Pill Switcher
        lang_switch = QFrame()
        lang_switch.setObjectName("LangSwitch")
        lang_switch.setFixedHeight(40)
        apply_card_shadow(lang_switch, blur=14, y_offset=3)
        ls_lay = QHBoxLayout(lang_switch)
        ls_lay.setContentsMargins(4, 4, 4, 4)
        ls_lay.setSpacing(2)

        self._btn_vi = QPushButton("VI")
        self._btn_vi.setProperty("langBtn", True)
        self._btn_vi.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_vi.clicked.connect(lambda: self._set_language("vi"))

        self._btn_en = QPushButton("EN")
        self._btn_en.setProperty("langBtn", True)
        self._btn_en.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_en.clicked.connect(lambda: self._set_language("en"))

        ls_lay.addWidget(self._btn_vi)
        ls_lay.addWidget(self._btn_en)
        tb_lay.addWidget(lang_switch)

        content_col.addWidget(topbar)

        # Non-intrusive dismissible Qualcomm & MediaTek USB driver prompt banner
        self._driver_banner_wrap = QWidget()
        banner_wrap_lay = QVBoxLayout(self._driver_banner_wrap)
        banner_wrap_lay.setContentsMargins(16, 2, 18, 4)
        banner_wrap_lay.setSpacing(0)
        self._driver_banner = DriverAlertBanner(self.i18n)
        self._driver_banner.install_clicked.connect(self._on_install_drivers_requested)
        self._driver_banner.update_link_clicked.connect(self._open_driver_update_url)
        self._driver_banner.dismiss_clicked.connect(self._dismiss_driver_banner)
        banner_wrap_lay.addWidget(self._driver_banner)
        self._driver_banner_wrap.setVisible(False)
        content_col.addWidget(self._driver_banner_wrap)

        # Stacked Workspace Pages (12 pages)
        self._stack = QStackedWidget()

        self._overview_page = OverviewPage(self.i18n, self.config_store)
        self._convert_page = ConvertPage(
            self.i18n, self.config_store, self.tool_manager, device_store=self.device_store
        )
        self._cloud_extract_page = CloudExtractPage(
            self.i18n, device_store=self.device_store
        )
        self._flash_page = FlashPage(
            self.i18n, self.tool_manager, device_store=self.device_store
        )
        self._quick_tools_page = QuickToolsPage(
            self.i18n, self.tool_manager, device_store=self.device_store
        )
        self._debloat_page = DebloatPage(
            self.i18n, self.tool_manager, device_store=self.device_store
        )
        self._scrcpy_page = ScrcpyPage(
            self.i18n, self.tool_manager, device_store=self.device_store
        )
        self._vendor_boot_page = VendorBootPage(self.i18n)
        self._toolkit_page = ToolkitPage(
            self.i18n, self.tool_manager, device_store=self.device_store
        )
        self._terminal_page = TerminalPage(self.i18n, self.tool_manager)
        self._tools_page = ToolsPage(self.i18n, self.config_store, self.tool_manager)
        self._settings_page = SettingsPage(self.i18n, self.config_store)

        self._stack.addWidget(self._overview_page)
        self._stack.addWidget(self._convert_page)
        self._stack.addWidget(self._cloud_extract_page)
        self._stack.addWidget(self._flash_page)
        self._stack.addWidget(self._quick_tools_page)
        self._stack.addWidget(self._debloat_page)
        self._stack.addWidget(self._scrcpy_page)
        self._stack.addWidget(self._vendor_boot_page)
        self._stack.addWidget(self._toolkit_page)
        self._stack.addWidget(self._terminal_page)
        self._stack.addWidget(self._tools_page)
        self._stack.addWidget(self._settings_page)

        # Wire cross-page signals
        self._overview_page.navigate_requested.connect(self._navigate_by_key)
        self._overview_page.read_device_requested.connect(self.read_connected_device)
        self._overview_page.check_drivers_requested.connect(self._run_driver_check)

        self._convert_page.open_in_flash_requested.connect(self._open_converted_in_flash)
        self._cloud_extract_page.open_in_quick_flash_requested.connect(self._open_img_in_quick_flash)
        self._cloud_extract_page.open_in_vendor_boot_requested.connect(self._open_img_in_vendor_boot)
        self._convert_page.open_tools_requested.connect(
            lambda: self.switch_page(self.PAGE_TOOLS)
        )
        self._convert_page.request_device_read.connect(self.read_connected_device)
        self._flash_page.request_device_read.connect(self.read_connected_device)
        self._flash_page.request_reboot_to_fastboot.connect(
            lambda: self._quick_tools_page.trigger_reboot(RebootTarget.BOOTLOADER)
        )
        self._quick_tools_page.request_device_read.connect(self.read_connected_device)
        self._debloat_page.request_device_read.connect(self.read_connected_device)
        self._debloat_page.request_reboot_to_system.connect(
            lambda: self._quick_tools_page.trigger_reboot(RebootTarget.SYSTEM)
        )
        self._scrcpy_page.request_device_read.connect(self.read_connected_device)
        self._scrcpy_page.request_reboot_to_system.connect(
            lambda: self._quick_tools_page.trigger_reboot(RebootTarget.SYSTEM)
        )
        self._scrcpy_page.scrcpy_downloaded.connect(
            lambda: self._tools_page.refresh_statuses(probe_versions=True)
        )
        self._tools_page.tools_updated.connect(self._on_tools_updated)
        self._tools_page.check_drivers_requested.connect(self._run_driver_check)
        self._tools_page.install_drivers_requested.connect(self._on_install_drivers_requested)
        self._tools_page.open_driver_url_requested.connect(self._open_driver_update_url)
        self._settings_page.language_changed.connect(self._set_language)
        if hasattr(self._settings_page, "theme_changed"):
            self._settings_page.theme_changed.connect(self.set_theme_mode)
        self._settings_page.settings_saved.connect(self._on_settings_saved)

        content_col.addWidget(self._stack, 1)
        root.addLayout(content_col, 1)

        self.switch_page(self.PAGE_OVERVIEW)

    # ================= LIVE LIGHT / DARK THEME ENGINE =================
    def toggle_theme(self) -> None:
        next_mode = "light" if T.is_dark else "dark"
        self.set_theme_mode(next_mode)

    def set_theme_mode(self, mode: str) -> None:
        normalized = "dark" if str(mode).strip().lower() == "dark" else "light"
        T.set_mode(normalized, notify=True)
        self.config_store.settings.theme = normalized
        self.config_store.save()

        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet())

        self._apply_theme_visuals()
        if hasattr(self._settings_page, "sync_theme_combo"):
            self._settings_page.sync_theme_combo(normalized)

    def _apply_theme_visuals(self) -> None:
        self.setWindowIcon(svg_icon("brand", T.accent, size=24))
        refresh_widget_tree_theme(self)
        self._refresh_nav_icons()
        self._refresh_theme_toggle_icon()
        self._refresh_rail_toggle_icon()

    def _refresh_theme_toggle_icon(self) -> None:
        t = self.i18n.t
        if T.is_dark:
            self._theme_toggle_btn.setIcon(svg_icon("sun", T.warning_fg, size=17))
            self._theme_toggle_btn.setToolTip(t("topbar.switch_light"))
        else:
            self._theme_toggle_btn.setIcon(svg_icon("moon", T.text_primary, size=16))
            self._theme_toggle_btn.setToolTip(t("topbar.switch_dark"))

    def _refresh_rail_toggle_icon(self) -> None:
        t = self.i18n.t
        icon_name = "panel_left_close" if self._sidebar_expanded else "panel_left_open"
        self._rail_toggle_btn.setIcon(svg_icon(icon_name, T.rail_icon_muted, size=17))
        tip = t("nav.collapse_sidebar") if self._sidebar_expanded else t("nav.expand_sidebar")
        self._rail_toggle_btn.setToolTip(tip)

    def _refresh_nav_icons(self) -> None:
        for idx, btn in enumerate(self._nav_buttons):
            active = idx == self._active_page_idx
            set_dynamic_prop(btn, "active", active)
            color = T.rail_active_fg if active else T.rail_icon_muted
            btn.setIcon(svg_icon(self._nav_icon_names[idx], color, size=18))

    # ================= COLLAPSIBLE FLOATING SIDEBAR =================
    def _toggle_sidebar(self) -> None:
        self._apply_sidebar_mode(not self._sidebar_expanded, persist=True)

    def _apply_sidebar_mode(self, expanded: bool, persist: bool = True) -> None:
        self._sidebar_expanded = bool(expanded)
        if persist:
            self.config_store.settings.sidebar_expanded = self._sidebar_expanded
            self.config_store.save()

        self._sidebar_col_wrap.setFixedWidth(
            self.RAIL_EXPANDED_W if self._sidebar_expanded else self.RAIL_COLLAPSED_W
        )
        self._brand_text_wrap.setVisible(self._sidebar_expanded)

        align = Qt.AlignmentFlag(0) if self._sidebar_expanded else Qt.AlignmentFlag.AlignHCenter
        for idx, btn in enumerate(self._nav_buttons):
            set_dynamic_prop(btn, "compact", not self._sidebar_expanded)
            if idx < self.PAGE_SETTINGS:
                self._nav_list_lay.setAlignment(btn, align)
            else:
                self._rail_lay.setAlignment(btn, align)
        self._rail_lay.setAlignment(self._rail_toggle_btn, align)

        self._update_nav_labels()
        self._refresh_rail_toggle_icon()

    def _update_nav_labels(self) -> None:
        t = self.i18n.t
        for idx, (_icon, key) in enumerate(self.NAV_DEFS):
            full_label = t(key)
            if idx == self.PAGE_TOOLS and self._missing_core_tools:
                display = f"{escape_btn_text(full_label)}  •"
                tip = f"{full_label} ({t('common.missing')})"
            else:
                display = escape_btn_text(full_label)
                tip = full_label
            self._nav_buttons[idx].setToolTip(tip)
            self._nav_buttons[idx].setText(display if self._sidebar_expanded else "")

    # ================= QUICK JUMP SEARCH =================
    def _quick_search_subtitle(self, index: int) -> str:
        t = self.i18n.t
        if index == self.PAGE_OVERVIEW:
            return t("overview.page_subtitle")
        if index == self.PAGE_CONVERT:
            return f"{t('convert.page_title')} · payload.bin · super.img"
        if index == self.PAGE_CLOUD_EXTRACT:
            return t("cloud.page_title")
        if index == self.PAGE_FLASH:
            return t("flash.page_title")
        if index == self.PAGE_QUICK_TOOLS:
            return f"{t('overview.qk_quick_sub')} · recovery · edl"
        if index == self.PAGE_DEBLOAT:
            return t("overview.qk_debloat_sub")
        if index == self.PAGE_SCRCPY:
            return t("overview.qk_scrcpy_sub")
        if index == self.PAGE_VENDOR_BOOT:
            return t("overview.qk_vboot_sub")
        if index == self.PAGE_TOOLKIT:
            return t("toolkit.page_title")
        if index == self.PAGE_TERMINAL:
            return t("terminal.page_title")
        if index == self.PAGE_TOOLS:
            return t("tools.page_title")
        if index == self.PAGE_SETTINGS:
            return f"{t('settings.page_title')} · Light / Dark · VI / EN"
        return t(self.PAGE_SUBTITLES[index])

    def _match_quick_search(self, raw_query: str) -> List[QuickSearchMatch]:
        t = self.i18n.t
        norm_query = normalize_search_text(raw_query)
        tokens = norm_query.split() if norm_query else []

        translations = getattr(self.i18n, "_translations", {})
        vi_map = translations.get("vi", {}) if isinstance(translations, dict) else {}
        en_map = translations.get("en", {}) if isinstance(translations, dict) else {}

        scored: List[tuple[int, int, QuickSearchMatch]] = []
        for idx, (icon_name, nav_key) in enumerate(self.NAV_DEFS):
            title = t(nav_key)
            subtitle = self._quick_search_subtitle(idx)
            keywords = self._PAGE_SEARCH_KEYWORDS[idx]
            match = QuickSearchMatch(
                page_index=idx,
                icon_name=icon_name,
                title=title,
                subtitle=subtitle,
                keywords=keywords,
            )

            if not tokens:
                scored.append((0, idx, match))
                continue

            page_title_key = self.PAGE_TITLES[idx]
            nav_texts = (
                normalize_search_text(title),
                normalize_search_text(vi_map.get(nav_key, "")),
                normalize_search_text(en_map.get(nav_key, "")),
            )
            page_texts = (
                normalize_search_text(t(page_title_key)),
                normalize_search_text(vi_map.get(page_title_key, "")),
                normalize_search_text(en_map.get(page_title_key, "")),
            )
            sub_norm = normalize_search_text(subtitle)
            kw_norm = normalize_search_text(keywords)
            kw_words = kw_norm.split()
            kw_subwords = [w for w in re.split(r"[\s._/\-·]+", f"{kw_norm} {sub_norm}") if w]

            worst_tier = 0
            all_matched = True
            for tok in tokens:
                if any(
                    txt.startswith(tok)
                    or any(w.startswith(tok) for w in re.split(r"[\s._/\-·]+", txt))
                    for txt in nav_texts
                    if txt
                ):
                    tok_tier = 0
                elif any(tok in txt for txt in nav_texts if txt):
                    tok_tier = 1
                elif any(tok in txt for txt in page_texts if txt):
                    tok_tier = 2
                elif any(w.startswith(tok) for w in kw_words) or any(
                    w.startswith(tok) for w in kw_subwords
                ):
                    tok_tier = 3
                else:
                    all_matched = False
                    break
                worst_tier = max(worst_tier, tok_tier)

            if not all_matched:
                continue

            rank = worst_tier * 10
            if any(txt.startswith(norm_query) for txt in nav_texts if txt):
                rank -= 5
            elif any(norm_query in txt for txt in nav_texts if txt):
                rank -= 2

            scored.append((rank, idx, match))

        scored.sort(key=lambda entry: (entry[0], entry[1]))
        return [entry[2] for entry in scored]

    def _position_search_popup(self) -> None:
        popup_w = max(self._search_box.width(), QuickSearchPopup.PREFERRED_WIDTH, QuickSearchPopup.MIN_WIDTH)
        origin = self._search_box.mapTo(self, QPoint(0, self._search_box.height() + 6))
        win_w = self.width()
        win_h = self.height()
        if win_w > 0:
            x = max(12, min(origin.x(), win_w - popup_w - 14))
        else:
            x = origin.x()
        if win_h > 0:
            avail_h = max(120, win_h - origin.y() - 16)
            popup_h = min(self._search_popup.preferred_height(), avail_h)
        else:
            popup_h = self._search_popup.preferred_height()
        self._search_popup.setGeometry(x, origin.y(), popup_w, popup_h)
        self._search_popup.raise_()

    def _open_search_popup(self, query: str, show_when_empty: bool = False) -> None:
        if not query.strip() and not show_when_empty:
            self._hide_search_popup()
            return
        matches = self._match_quick_search(query)
        self._search_popup.set_results(matches, self.i18n.t("topbar.search_no_results"))
        self._position_search_popup()
        self._search_popup.show()
        self._search_popup.raise_()

    def _hide_search_popup(self) -> None:
        if hasattr(self, "_search_popup") and self._search_popup.is_open():
            self._search_popup.hide()

    def _reposition_search_popup_if_open(self) -> None:
        if hasattr(self, "_search_popup") and self._search_popup.is_open():
            self._position_search_popup()

    def _on_search_text_changed(self, text: str) -> None:
        if text.strip():
            self._open_search_popup(text, show_when_empty=False)
        else:
            self._hide_search_popup()

    def _on_search_btn_clicked(self) -> None:
        query = self._search_input.text()
        if self._search_popup.is_open() and not query.strip():
            self._hide_search_popup()
            return
        self._search_input.setFocus(Qt.FocusReason.MouseFocusReason)
        self._open_search_popup(query, show_when_empty=True)

    def _activate_quick_search_selection(self) -> None:
        query = self._search_input.text().strip()
        if not self._search_popup.is_open():
            if not query:
                self._open_search_popup("", show_when_empty=True)
                return
            matches = self._match_quick_search(query)
            if not matches:
                self._open_search_popup(query, show_when_empty=False)
                return
            self._jump_from_search(matches[0].page_index)
            return

        target_idx = self._search_popup.highlighted_page_index()
        if target_idx is not None:
            self._jump_from_search(target_idx)

    def _run_quick_jump(self) -> None:
        self._activate_quick_search_selection()

    def _jump_from_search(self, index: int) -> None:
        self._hide_search_popup()
        self._search_input.blockSignals(True)
        self._search_input.clear()
        self._search_input.blockSignals(False)
        self.switch_page(index)

    def _jump_from_menu(self, index: int) -> None:
        self._jump_from_search(index)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._reposition_search_popup_if_open()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if hasattr(self, "_search_popup") and self._search_popup.is_open():
            QTimer.singleShot(0, self._reposition_search_popup_if_open)

    def _navigate_by_key(self, page_key: str) -> None:
        idx = self._PAGE_KEY_MAP.get(page_key)
        if idx is not None:
            self.switch_page(idx)

    # ================= NAVIGATION & DEVICE STORE =================
    def _wire_device_store(self) -> None:
        self.device_store.device_changed.connect(self._on_device_changed)
        self.device_store.reading_changed.connect(self._on_device_reading_changed)
        self.device_store.read_failed.connect(self._on_device_read_failed)

    def switch_page(self, index: int) -> None:
        if hasattr(self, "_search_popup") and self._search_popup.is_open():
            self._hide_search_popup()
        self._active_page_idx = index
        self._stack.setCurrentIndex(index)
        self._refresh_nav_icons()
        self._nav_buttons[index].setFocus(Qt.FocusReason.OtherFocusReason)
        self._page_title_lbl.setText(self.i18n.t(self.PAGE_TITLES[index]))
        self._page_subtitle_lbl.setText(self.i18n.t(self.PAGE_SUBTITLES[index]))

        if index == self.PAGE_OVERVIEW:
            self._overview_page.refresh_workspace_metrics()
            self._overview_page.set_device_info(self.device_store.device_info)
        elif index == self.PAGE_FLASH:
            self._flash_page.sync_from_device_store()
            dev = self.device_store.device_info
            if dev and dev.is_fastboot and not dev.current_slot and not self.device_store.is_reading:
                self.device_store.refresh(
                    self.tool_manager.resolve_fastboot_exe(),
                    silent=True,
                    adb_exe=self.tool_manager.resolve_adb_exe(),
                )
            else:
                self.device_store.ensure_loaded(
                    self.tool_manager.resolve_fastboot_exe(),
                    adb_exe=self.tool_manager.resolve_adb_exe(),
                )
        elif index == self.PAGE_QUICK_TOOLS:
            self._quick_tools_page.sync_from_device_store()
            self.device_store.ensure_loaded(
                self.tool_manager.resolve_fastboot_exe(),
                adb_exe=self.tool_manager.resolve_adb_exe(),
            )
        elif index == self.PAGE_DEBLOAT:
            self._debloat_page.sync_from_device_store(auto_scan_if_empty=True)
            self.device_store.ensure_loaded(
                self.tool_manager.resolve_fastboot_exe(),
                adb_exe=self.tool_manager.resolve_adb_exe(),
            )
        elif index == self.PAGE_SCRCPY:
            self._scrcpy_page.sync_from_device_store()
            self.device_store.ensure_loaded(
                self.tool_manager.resolve_fastboot_exe(),
                adb_exe=self.tool_manager.resolve_adb_exe(),
            )
        elif index == self.PAGE_TOOLKIT:
            self._toolkit_page.sync_from_device_store()
            self.device_store.ensure_loaded(
                self.tool_manager.resolve_fastboot_exe(),
                adb_exe=self.tool_manager.resolve_adb_exe(),
            )
        elif index == self.PAGE_TERMINAL:
            self._terminal_page.ensure_started()

    def _set_language(self, lang: str) -> None:
        self.config_store.settings.language = lang
        self.config_store.save()
        self.i18n.set_language(lang)

    def _on_language_switched(self, lang: str) -> None:
        self._settings_page.sync_language_combo(lang)
        self._retranslate_all()

    def _on_settings_saved(self) -> None:
        self._tools_page.sync_urls_from_settings()
        self._overview_page.refresh_workspace_metrics()

    def _retranslate_all(self) -> None:
        t = self.i18n.t
        self._brand_title.setText(t("app.short_title"))
        self._brand_subtitle.setText(t("app.subtitle"))
        self._brand_tile.setToolTip(f"{t('app.short_title')} — {t('nav.overview')}")

        self._update_nav_labels()
        self._refresh_rail_toggle_icon()
        self._refresh_theme_toggle_icon()

        self._page_title_lbl.setText(t(self.PAGE_TITLES[self._active_page_idx]))
        self._page_subtitle_lbl.setText(t(self.PAGE_SUBTITLES[self._active_page_idx]))
        self._search_input.setPlaceholderText(t("topbar.search_placeholder"))
        if hasattr(self, "_search_popup") and self._search_popup.is_open():
            self._open_search_popup(self._search_input.text(), show_when_empty=True)
        self._read_device_btn.setToolTip(
            t("topbar.reading_device")
            if self.device_store.is_reading
            else t("topbar.read_device")
        )

        is_vi = self.i18n.language == "vi"
        set_dynamic_prop(self._btn_vi, "active", is_vi)
        set_dynamic_prop(self._btn_en, "active", not is_vi)

        self._refresh_device_pill()
        self._driver_banner.retranslate()
        self._overview_page.retranslate()
        self._convert_page.retranslate()
        self._cloud_extract_page.retranslate()
        self._flash_page.retranslate()
        self._quick_tools_page.retranslate()
        self._debloat_page.retranslate()
        self._scrcpy_page.retranslate()
        self._vendor_boot_page.retranslate()
        self._toolkit_page.retranslate()
        self._terminal_page.retranslate()
        self._tools_page.retranslate()
        self._settings_page.retranslate()

    def _on_tools_updated(self, statuses: Dict[str, ToolStatus]) -> None:
        core_ok = (
            statuses.get("payload_dumper", ToolStatus("payload_dumper", "", False)).found
            and statuses.get("platform_tools", ToolStatus("platform_tools", "", False)).found
        )
        self._missing_core_tools = not core_ok
        self._update_nav_labels()
        self._overview_page.set_tool_statuses(statuses)
        self._scrcpy_page.refresh_tool_status()
        self._settings_page.sync_urls_from_settings()

    def _open_converted_in_flash(self, output_dir: str) -> None:
        self._flash_page.load_rom_folder(output_dir)
        self.switch_page(self.PAGE_FLASH)

    def _open_img_in_quick_flash(self, img_path: str) -> None:
        self._quick_tools_page.load_image_file(img_path)
        self.switch_page(self.PAGE_QUICK_TOOLS)

    def _open_img_in_vendor_boot(self, img_path: str) -> None:
        self._vendor_boot_page.load_image(img_path)
        self.switch_page(self.PAGE_VENDOR_BOOT)

    # ================= SHARED DEVICE STATE =================
    def read_connected_device(self) -> None:
        fastboot_exe = self.tool_manager.resolve_fastboot_exe()
        adb_exe = self.tool_manager.resolve_adb_exe()
        self.device_store.refresh(fastboot_exe, silent=False, adb_exe=adb_exe)

    def _on_device_reading_changed(self, reading: bool) -> None:
        t = self.i18n.t
        self._read_device_btn.setEnabled(not reading)
        self._read_device_btn.setToolTip(
            t("topbar.reading_device") if reading else t("topbar.read_device")
        )

    def _on_device_changed(self, info: Optional[DeviceInfo]) -> None:
        self._refresh_device_pill()
        self._overview_page.set_device_info(info)
        self._toolkit_page.set_connected_device(info)
        if IS_WINDOWS and (info is None or not info.is_connected) and not self._driver_banner_dismissed:
            if self._driver_status is None:
                self._run_driver_check()
            elif not self._driver_status.all_required_installed:
                self._driver_banner.set_missing_drivers(self._driver_status.missing_drivers)
                self._driver_banner_wrap.setVisible(True)

    def _on_device_read_failed(self, msg: str, is_silent: bool) -> None:
        self._device_pill.set_state(
            self.i18n.t("topbar.no_device"), "warning", "alert_triangle"
        )
        if not is_silent:
            QMessageBox.warning(self, self.i18n.t("common.warning"), msg)

    def _refresh_device_pill(self) -> None:
        t = self.i18n.t
        dev = self.device_store.device_info
        if not dev or not dev.is_connected:
            self._device_pill.set_state(t("topbar.no_device"), "neutral", "smartphone")
            return

        if dev.is_adb:
            state_key_map = {
                "device": "topbar.adb_state_device",
                "recovery": "topbar.adb_state_recovery",
                "sideload": "topbar.adb_state_sideload",
                "unauthorized": "topbar.adb_state_unauthorized",
                "offline": "topbar.adb_state_offline",
            }
            state_lbl = t(state_key_map.get(dev.adb_state, "topbar.adb_state_device"))
            unauth = dev.adb_state in ("unauthorized", "offline")
            self._device_pill.set_state(
                t(
                    "topbar.adb_connected",
                    product=dev.product or dev.model or dev.serial,
                    state=state_lbl,
                ),
                "warning" if unauth else "info",
                "alert_triangle" if unauth else "smartphone",
            )
            return

        if dev.unlocked is True:
            lock_state = t("topbar.unlocked")
            variant = "success"
        elif dev.unlocked is False:
            lock_state = t("topbar.locked")
            variant = "danger"
        else:
            lock_state = t("topbar.lock_unknown")
            variant = "info"

        self._device_pill.set_state(
            t(
                "topbar.device_connected",
                product=dev.product or dev.serial,
                slot=(dev.current_slot or "—").upper(),
                lock_state=lock_state,
            ),
            variant,
            "smartphone",
        )

    # ================= QUALCOMM & MEDIATEK USB DRIVERS =================
    def _run_driver_check(self) -> None:
        if self._driver_check_worker and self._driver_check_worker.isRunning():
            return
        self._tools_page.set_driver_status(None)
        self._overview_page.set_driver_status(None)
        worker = DriverCheckWorker(parent=self)
        worker.checked.connect(self._on_driver_checked)
        self._driver_check_worker = worker
        worker.start()

    def _on_driver_checked(self, result: DriverCheckResult) -> None:
        self._driver_status = result
        self._tools_page.set_driver_status(result)
        self._overview_page.set_driver_status(result)
        if result.all_required_installed:
            self._driver_banner_wrap.setVisible(False)
            self._tools_page.append_log("OK", self.i18n.t("drivers.status_already"))
        else:
            missing_str = ", ".join(result.missing_drivers)
            self._tools_page.append_log("WARN", f"Missing USB drivers: {missing_str}")
            self._driver_banner.set_missing_drivers(result.missing_drivers)
            if not self._driver_banner_dismissed:
                self._driver_banner_wrap.setVisible(True)

    def _dismiss_driver_banner(self) -> None:
        self._driver_banner_dismissed = True
        self._driver_banner_wrap.setVisible(False)

    def _open_driver_update_url(self) -> None:
        QDesktopServices.openUrl(QUrl(DRIVER_UPDATE_URL))
        self._tools_page.append_log("INFO", f"Opened driver download/update link: {DRIVER_UPDATE_URL}")

    def _on_install_drivers_requested(self) -> None:
        if self._driver_install_worker and self._driver_install_worker.isRunning():
            return
        t = self.i18n.t

        drv_dir, inf_files, installers = discover_local_driver_packages()
        if self._driver_status and self._driver_status.all_required_installed:
            self._tools_page.append_log("OK", t("drivers.status_already"))
            QMessageBox.information(self, t("common.success"), t("drivers.status_already"))
            return

        if not inf_files and not installers:
            msg = t("drivers.status_not_found")
            self._tools_page.append_log("WARN", msg)
            ans = QMessageBox.question(
                self,
                t("drivers.section_title"),
                f"{msg}\n\n{t('drivers.open_link_prompt')}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._open_driver_update_url()
            return

        confirm = QMessageBox.question(
            self,
            t("drivers.confirm_title"),
            t("drivers.confirm_body", path=str(drv_dir)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            self._tools_page.append_log("WARN", t("drivers.status_cancelled"))
            return

        self._tools_page.set_driver_busy(True)
        self._driver_banner.set_busy(True)

        worker = DriverInstallWorker(drivers_dir=drv_dir, parent=self)
        worker.log_message.connect(self._tools_page.append_log)
        worker.finished_result.connect(self._on_driver_install_finished)
        self._driver_install_worker = worker
        worker.start()

    def _on_driver_install_finished(self, res: DriverInstallResult) -> None:
        self._tools_page.set_driver_busy(False)
        self._driver_banner.set_busy(False)
        t = self.i18n.t

        if res.status == DriverInstallStatus.ALREADY_INSTALLED:
            QMessageBox.information(self, t("common.success"), t("drivers.status_already"))
        elif res.status == DriverInstallStatus.INSTALLED:
            QMessageBox.information(self, t("common.success"), t("drivers.status_installed"))
            self._run_driver_check()
        elif res.status == DriverInstallStatus.CANCELLED:
            QMessageBox.warning(self, t("common.warning"), t("drivers.status_cancelled"))
        elif res.status == DriverInstallStatus.PACKAGE_NOT_FOUND:
            QMessageBox.warning(self, t("common.warning"), t("drivers.status_not_found"))
        else:
            QMessageBox.critical(
                self,
                t("common.error"),
                t("drivers.status_failed", code=res.exit_code),
            )

    def closeEvent(self, event: QCloseEvent) -> None:
        self._startup_driver_timer.stop()
        busy = (
            self._convert_page.is_busy()
            or self._cloud_extract_page.is_busy()
            or self._flash_page.is_busy()
            or self._quick_tools_page.is_busy()
            or self._debloat_page.is_busy()
            or self._scrcpy_page.is_busy()
            or self._vendor_boot_page.is_busy()
            or self._toolkit_page.is_busy()
            or self._tools_page.is_busy()
        )
        if busy:
            ans = QMessageBox.warning(
                self,
                APP_NAME,
                "A background operation is currently running. Stop active tasks and exit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._convert_page.cancel_active_jobs()
            self._cloud_extract_page.cancel_active_jobs()
            self._debloat_page.cancel_active_jobs()
            self._scrcpy_page.cancel_active_jobs()
            self._toolkit_page.cancel_active_jobs()
            self._tools_page.cancel_active_jobs()
        self._terminal_page.shutdown()
        app = QApplication.instance()
        if app is not None:
            if hasattr(self, "_wheel_filter"):
                app.removeEventFilter(self._wheel_filter)
            if hasattr(self, "_quick_search_filter"):
                app.removeEventFilter(self._quick_search_filter)
        if self._driver_check_worker and self._driver_check_worker.isRunning():
            self._driver_check_worker.wait(1500)
        event.accept()
