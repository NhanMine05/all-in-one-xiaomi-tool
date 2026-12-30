"""Cửa sổ chính của Xiaomi Recovery-to-Fastboot Studio (Cobalt Bento Sáng/Tối, thanh điều hướng nổi và 12 trang)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, FrozenSet, List, Optional

from PySide6.QtCore import QPoint, QSize, QTimer, QUrl, Qt
from PySide6.QtGui import QCloseEvent, QDesktopServices, QDragEnterEvent, QDropEvent, QResizeEvent, QShowEvent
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
from core.feature_gate import (
    GATED_PAGE_KEYS,
    activate_owner_key_file,
    deactivate_owner_key,
    is_owner_unlocked,
)
from core.i18n import I18nManager
from core.models import APP_NAME, DeviceInfo, IS_WINDOWS, RebootTarget, ToolStatus
from core.tool_manager import ToolManager
from ui.abl_patcher_page import AblPatcherPage
from ui.cloud_extract_page import CloudExtractPage
from ui.convert_page import ConvertPage
from ui.debloat_page import DebloatPage
from ui.flash_page import FlashPage
from ui.icons import app_icon, svg_icon
from ui.navigation_spec import (
    NAV_DEFS,
    PAGE_ABL_PATCHER,
    PAGE_CLOUD_EXTRACT,
    PAGE_CONVERT,
    PAGE_DEBLOAT,
    PAGE_FLASH,
    PAGE_KEY_MAP,
    PAGE_OVERVIEW,
    PAGE_QUICK_TOOLS,
    PAGE_SCRCPY,
    PAGE_SEARCH_KEYWORDS,
    PAGE_SETTINGS,
    PAGE_SUBTITLES,
    PAGE_TERMINAL,
    PAGE_TITLES,
    PAGE_TOOLKIT,
    PAGE_TOOLS,
    PAGE_VENDOR_BOOT,
    build_quick_search_subtitle,
)
from ui.overview_page import OverviewPage
from ui.quick_search import (
    QuickSearchMatch,
    QuickSearchPopup,
    _ElidedLabel,
    _QuickSearchEventFilter,
    _QuickSearchRow,
    match_quick_search_pages,
    normalize_search_text,
)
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

STARTUP_DRIVER_CHECK_DELAY_MS = 350
DRIVER_WORKER_CLOSE_WAIT_MS = 1500


class MainWindow(QMainWindow):
    """Khung cửa sổ chính điều phối 12 trang chức năng, chuyển theme trực tiếp, tìm nhanh và trạng thái thiết bị chung."""

    PAGE_OVERVIEW = PAGE_OVERVIEW
    PAGE_CONVERT = PAGE_CONVERT
    PAGE_CLOUD_EXTRACT = PAGE_CLOUD_EXTRACT
    PAGE_FLASH = PAGE_FLASH
    PAGE_QUICK_TOOLS = PAGE_QUICK_TOOLS
    PAGE_DEBLOAT = PAGE_DEBLOAT
    PAGE_SCRCPY = PAGE_SCRCPY
    PAGE_VENDOR_BOOT = PAGE_VENDOR_BOOT
    PAGE_ABL_PATCHER = PAGE_ABL_PATCHER
    PAGE_TOOLKIT = PAGE_TOOLKIT
    PAGE_TERMINAL = PAGE_TERMINAL
    PAGE_TOOLS = PAGE_TOOLS
    PAGE_SETTINGS = PAGE_SETTINGS

    PAGE_TITLES = PAGE_TITLES
    PAGE_SUBTITLES = PAGE_SUBTITLES
    NAV_DEFS = NAV_DEFS
    _PAGE_KEY_MAP = PAGE_KEY_MAP
    _PAGE_SEARCH_KEYWORDS = PAGE_SEARCH_KEYWORDS

    RAIL_COLLAPSED_W = 64
    RAIL_EXPANDED_W = 228

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config_store = ConfigStore()
        # Đồng bộ chế độ theme đã lưu trước khi khởi tạo widget để các màu token khớp ngay từ đầu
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
        self._owner_unlocked: bool = is_owner_unlocked()

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)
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
        self._apply_feature_gate_visibility()
        self._retranslate_all()
        self._apply_theme_visuals()
        self._tools_page.refresh_statuses(probe_versions=False)

        # Kiểm tra driver USB Qualcomm/MediaTek không chặn giao diện ngay sau khi cửa sổ hiện lên (chỉ Windows)
        self._startup_driver_timer = QTimer(self)
        self._startup_driver_timer.setSingleShot(True)
        self._startup_driver_timer.setInterval(STARTUP_DRIVER_CHECK_DELAY_MS)
        self._startup_driver_timer.timeout.connect(self._run_driver_check)
        if IS_WINDOWS:
            self._startup_driver_timer.start()

    # ================= DỰNG KHUNG GIAO DIỆN CHÍNH =================
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)

        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(16, 14, 14, 16)
        root_layout.setSpacing(14)

        root_layout.addWidget(self._build_sidebar())

        content_col = QVBoxLayout()
        content_col.setContentsMargins(0, 0, 0, 0)
        content_col.setSpacing(6)
        content_col.addWidget(self._build_topbar())
        content_col.addWidget(self._build_driver_banner())
        content_col.addWidget(self._build_workspace_stack(), 1)

        root_layout.addLayout(content_col, 1)
        self.switch_page(self.PAGE_OVERVIEW)

    def _build_sidebar(self) -> QWidget:
        """Dựng cột bên trái gồm ô logo thương hiệu tách rời và thanh điều hướng nổi có thể thu gọn."""
        self._sidebar_col_wrap = QWidget()
        self._sidebar_col_wrap.setFixedWidth(self.RAIL_COLLAPSED_W)
        side_col = QVBoxLayout(self._sidebar_col_wrap)
        side_col.setContentsMargins(0, 0, 0, 0)
        side_col.setSpacing(14)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(0, 4, 0, 0)
        brand_row.setSpacing(10)

        self._brand_tile = QFrame()
        self._brand_tile.setObjectName("BrandTile")
        self._brand_tile.setFixedSize(44, 44)
        self._brand_tile.setCursor(Qt.CursorShape.PointingHandCursor)
        self._brand_tile.mouseReleaseEvent = lambda _event: self.switch_page(self.PAGE_OVERVIEW)
        brand_tile_layout = QHBoxLayout(self._brand_tile)
        brand_tile_layout.setContentsMargins(0, 0, 0, 0)
        self._brand_icon_lbl = QLabel()
        self._brand_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_themed_pixmap(self._brand_icon_lbl, "brand", "brand_fg", size=22)
        brand_tile_layout.addWidget(self._brand_icon_lbl)
        apply_card_shadow(self._brand_tile, blur=16, y_offset=4)

        self._brand_text_wrap = QWidget()
        brand_text_layout = QVBoxLayout(self._brand_text_wrap)
        brand_text_layout.setContentsMargins(0, 0, 0, 0)
        brand_text_layout.setSpacing(1)
        self._brand_title = QLabel()
        self._brand_title.setObjectName("BrandTitle")
        self._brand_subtitle = QLabel()
        self._brand_subtitle.setObjectName("BrandSubtitle")
        brand_text_layout.addWidget(self._brand_title)
        brand_text_layout.addWidget(self._brand_subtitle)

        brand_row.addWidget(self._brand_tile, 0, Qt.AlignmentFlag.AlignHCenter)
        brand_row.addWidget(self._brand_text_wrap, 1)
        side_col.addLayout(brand_row)

        self._rail = QFrame()
        self._rail.setObjectName("NavRail")
        apply_card_shadow(self._rail, blur=22, y_offset=6)

        self._rail_lay = QVBoxLayout(self._rail)
        self._rail_lay.setContentsMargins(10, 12, 10, 12)
        self._rail_lay.setSpacing(6)

        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        nav_inner = QWidget()
        self._nav_list_lay = QVBoxLayout(nav_inner)
        self._nav_list_lay.setContentsMargins(0, 0, 0, 0)
        self._nav_list_lay.setSpacing(5)

        self._nav_buttons: List[QPushButton] = []
        self._nav_icon_names = [nav_def[0] for nav_def in self.NAV_DEFS]

        # Các trang 0..10 nằm trong vùng cuộn; Cài đặt (11) ghim cố định ở đáy thanh điều hướng
        for idx, (_icon_name, _key) in enumerate(self.NAV_DEFS):
            nav_btn = QPushButton()
            nav_btn.setProperty("navItem", True)
            nav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            nav_btn.setIconSize(QSize(18, 18))
            nav_btn.clicked.connect(lambda _checked=False, target_idx=idx: self.switch_page(target_idx))
            self._nav_buttons.append(nav_btn)
            if idx < self.PAGE_SETTINGS:
                self._nav_list_lay.addWidget(nav_btn)

        self._nav_list_lay.addStretch(1)
        nav_scroll.setWidget(nav_inner)
        self._rail_lay.addWidget(nav_scroll, 1)

        rail_divider = QFrame()
        rail_divider.setProperty("divider", "horizontal")
        self._rail_lay.addWidget(rail_divider)

        self._rail_lay.addWidget(self._nav_buttons[self.PAGE_SETTINGS])

        self._rail_toggle_btn = QPushButton()
        self._rail_toggle_btn.setObjectName("RailToggleBtn")
        self._rail_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rail_toggle_btn.setIconSize(QSize(17, 17))
        self._rail_toggle_btn.clicked.connect(self._toggle_sidebar)
        self._rail_lay.addWidget(self._rail_toggle_btn)

        side_col.addWidget(self._rail, 1)
        return self._sidebar_col_wrap

    def _build_topbar(self) -> QFrame:
        """Dựng thanh tiêu đề phía trên gồm tiêu đề trang, trạng thái thiết bị, tìm nhanh, đổi theme và VI/EN."""
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        topbar.setMinimumHeight(58)
        topbar_layout = QHBoxLayout(topbar)
        topbar_layout.setContentsMargins(16, 2, 18, 6)
        topbar_layout.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)
        self._page_title_lbl = QLabel()
        self._page_title_lbl.setObjectName("PageTitle")
        self._page_subtitle_lbl = QLabel()
        self._page_subtitle_lbl.setObjectName("PageSubtitle")
        title_col.addWidget(self._page_title_lbl)
        title_col.addWidget(self._page_subtitle_lbl)
        topbar_layout.addLayout(title_col, 1)

        self._device_pill = StatusPill("", "neutral", "smartphone")
        self._device_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._device_pill.mouseReleaseEvent = lambda _event: self.read_connected_device()
        topbar_layout.addWidget(self._device_pill)

        self._search_box = QFrame()
        self._search_box.setObjectName("QuickSearchBox")
        self._search_box.setFixedHeight(40)
        self._search_box.setMinimumWidth(210)
        self._search_box.setMaximumWidth(260)
        apply_card_shadow(self._search_box, blur=14, y_offset=3)
        search_box_layout = QHBoxLayout(self._search_box)
        search_box_layout.setContentsMargins(4, 3, 4, 3)
        search_box_layout.setSpacing(4)

        self._search_input = QLineEdit()
        self._search_input.setObjectName("QuickSearchInput")
        self._search_input.textChanged.connect(self._on_search_text_changed)

        self._search_btn = QPushButton()
        self._search_btn.setObjectName("QuickSearchBtn")
        self._search_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._search_btn, "search", "rail_active_fg", size=15)
        self._search_btn.clicked.connect(self._on_search_btn_clicked)

        search_box_layout.addWidget(self._search_input, 1)
        search_box_layout.addWidget(self._search_btn)
        topbar_layout.addWidget(self._search_box)

        self._search_popup = QuickSearchPopup(self)
        self._search_popup.item_activated.connect(self._jump_from_search)

        self._read_device_btn = QPushButton()
        self._read_device_btn.setProperty("topIconBtn", True)
        self._read_device_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._read_device_btn, "refresh", "text_primary", size=16)
        self._read_device_btn.clicked.connect(self.read_connected_device)
        apply_card_shadow(self._read_device_btn, blur=14, y_offset=3)
        topbar_layout.addWidget(self._read_device_btn)

        self._theme_toggle_btn = QPushButton()
        self._theme_toggle_btn.setObjectName("ThemeToggleBtn")
        self._theme_toggle_btn.setProperty("topIconBtn", True)
        self._theme_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_toggle_btn.clicked.connect(self.toggle_theme)
        apply_card_shadow(self._theme_toggle_btn, blur=14, y_offset=3)
        topbar_layout.addWidget(self._theme_toggle_btn)

        lang_switch = QFrame()
        lang_switch.setObjectName("LangSwitch")
        lang_switch.setFixedHeight(40)
        apply_card_shadow(lang_switch, blur=14, y_offset=3)
        lang_layout = QHBoxLayout(lang_switch)
        lang_layout.setContentsMargins(4, 4, 4, 4)
        lang_layout.setSpacing(2)

        self._btn_vi = QPushButton("VI")
        self._btn_vi.setProperty("langBtn", True)
        self._btn_vi.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_vi.clicked.connect(lambda: self._set_language("vi"))

        self._btn_en = QPushButton("EN")
        self._btn_en.setProperty("langBtn", True)
        self._btn_en.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_en.clicked.connect(lambda: self._set_language("en"))

        lang_layout.addWidget(self._btn_vi)
        lang_layout.addWidget(self._btn_en)
        topbar_layout.addWidget(lang_switch)
        return topbar

    def _build_driver_banner(self) -> QWidget:
        self._driver_banner_wrap = QWidget()
        banner_layout = QVBoxLayout(self._driver_banner_wrap)
        banner_layout.setContentsMargins(16, 2, 18, 4)
        banner_layout.setSpacing(0)
        self._driver_banner = DriverAlertBanner(self.i18n)
        self._driver_banner.install_clicked.connect(self._on_install_drivers_requested)
        self._driver_banner.update_link_clicked.connect(self._open_driver_update_url)
        self._driver_banner.dismiss_clicked.connect(self._dismiss_driver_banner)
        banner_layout.addWidget(self._driver_banner)
        self._driver_banner_wrap.setVisible(False)
        return self._driver_banner_wrap

    def _build_workspace_stack(self) -> QStackedWidget:
        """Khởi tạo 12 trang chức năng và nối toàn bộ signal chuyển trang / đọc thiết bị giữa các trang."""
        self._stack = QStackedWidget()

        self._overview_page = OverviewPage(self.i18n, self.config_store)
        self._convert_page = ConvertPage(
            self.i18n, self.config_store, self.tool_manager, device_store=self.device_store
        )
        self._cloud_extract_page = CloudExtractPage(self.i18n, device_store=self.device_store)
        self._flash_page = FlashPage(self.i18n, self.tool_manager, device_store=self.device_store)
        self._quick_tools_page = QuickToolsPage(
            self.i18n, self.tool_manager, device_store=self.device_store
        )
        self._debloat_page = DebloatPage(self.i18n, self.tool_manager, device_store=self.device_store)
        self._scrcpy_page = ScrcpyPage(self.i18n, self.tool_manager, device_store=self.device_store)
        self._vendor_boot_page = VendorBootPage(self.i18n)
        self._abl_patcher_page = AblPatcherPage(self.i18n)
        self._toolkit_page = ToolkitPage(self.i18n, self.tool_manager, device_store=self.device_store)
        self._terminal_page = TerminalPage(self.i18n, self.tool_manager)
        self._tools_page = ToolsPage(self.i18n, self.config_store, self.tool_manager)
        self._settings_page = SettingsPage(self.i18n, self.config_store)

        for page in (
            self._overview_page,
            self._convert_page,
            self._cloud_extract_page,
            self._flash_page,
            self._quick_tools_page,
            self._debloat_page,
            self._scrcpy_page,
            self._vendor_boot_page,
            self._abl_patcher_page,
            self._toolkit_page,
            self._terminal_page,
            self._tools_page,
            self._settings_page,
        ):
            self._stack.addWidget(page)

        self._overview_page.navigate_requested.connect(self._navigate_by_key)
        self._overview_page.read_device_requested.connect(self.read_connected_device)
        self._overview_page.check_drivers_requested.connect(self._run_driver_check)

        self._convert_page.open_in_flash_requested.connect(self._open_converted_in_flash)
        self._cloud_extract_page.open_in_quick_flash_requested.connect(self._open_img_in_quick_flash)
        self._cloud_extract_page.open_in_vendor_boot_requested.connect(self._open_img_in_vendor_boot)
        self._cloud_extract_page.open_in_abl_patcher_requested.connect(self._open_img_in_abl_patcher)
        self._convert_page.open_tools_requested.connect(lambda: self.switch_page(self.PAGE_TOOLS))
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
        self._settings_page.owner_lock_requested.connect(self.deactivate_owner_unlock)
        return self._stack

    # ================= CHUYỂN ĐỔI THEME SÁNG / TỐI TRỰC TIẾP =================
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
        self.setWindowIcon(app_icon())
        refresh_widget_tree_theme(self)
        self._refresh_nav_icons()
        self._refresh_theme_toggle_icon()
        self._refresh_rail_toggle_icon()

    def _refresh_theme_toggle_icon(self) -> None:
        translate = self.i18n.t
        if T.is_dark:
            self._theme_toggle_btn.setIcon(svg_icon("sun", T.warning_fg, size=17))
            self._theme_toggle_btn.setToolTip(translate("topbar.switch_light"))
        else:
            self._theme_toggle_btn.setIcon(svg_icon("moon", T.text_primary, size=16))
            self._theme_toggle_btn.setToolTip(translate("topbar.switch_dark"))

    def _refresh_rail_toggle_icon(self) -> None:
        translate = self.i18n.t
        icon_name = "panel_left_close" if self._sidebar_expanded else "panel_left_open"
        self._rail_toggle_btn.setIcon(svg_icon(icon_name, T.rail_icon_muted, size=17))
        tooltip = translate("nav.collapse_sidebar") if self._sidebar_expanded else translate("nav.expand_sidebar")
        self._rail_toggle_btn.setToolTip(tooltip)

    def _refresh_nav_icons(self) -> None:
        for idx, nav_btn in enumerate(self._nav_buttons):
            active = idx == self._active_page_idx
            set_dynamic_prop(nav_btn, "active", active)
            color = T.rail_active_fg if active else T.rail_icon_muted
            nav_btn.setIcon(svg_icon(self._nav_icon_names[idx], color, size=18))

    # ================= THANH ĐIỀU HƯỚNG NỔI THU GỌN / MỞ RỘNG =================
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

        alignment = Qt.AlignmentFlag(0) if self._sidebar_expanded else Qt.AlignmentFlag.AlignHCenter
        for idx, nav_btn in enumerate(self._nav_buttons):
            set_dynamic_prop(nav_btn, "compact", not self._sidebar_expanded)
            if idx < self.PAGE_SETTINGS:
                self._nav_list_lay.setAlignment(nav_btn, alignment)
            else:
                self._rail_lay.setAlignment(nav_btn, alignment)
        self._rail_lay.setAlignment(self._rail_toggle_btn, alignment)

        self._update_nav_labels()
        self._refresh_rail_toggle_icon()

    def _update_nav_labels(self) -> None:
        translate = self.i18n.t
        for idx, (_icon, nav_key) in enumerate(self.NAV_DEFS):
            full_label = translate(nav_key)
            if idx == self.PAGE_TOOLS and self._missing_core_tools:
                display_text = f"{escape_btn_text(full_label)}  •"
                tooltip = f"{full_label} ({translate('common.missing')})"
            else:
                display_text = escape_btn_text(full_label)
                tooltip = full_label
            self._nav_buttons[idx].setToolTip(tooltip)
            self._nav_buttons[idx].setText(display_text if self._sidebar_expanded else "")

    # ================= TÌM NHANH (QUICK JUMP SEARCH) =================
    def _quick_search_subtitle(self, index: int) -> str:
        return build_quick_search_subtitle(self.i18n, index)

    def _match_quick_search(self, raw_query: str) -> List[QuickSearchMatch]:
        return match_quick_search_pages(
            self.i18n,
            raw_query,
            nav_defs=self.NAV_DEFS,
            page_titles=self.PAGE_TITLES,
            page_keywords=self._PAGE_SEARCH_KEYWORDS,
            hidden_pages=self.hidden_page_indices(),
        )

    def _position_search_popup(self) -> None:
        popup_width = max(
            self._search_box.width(),
            QuickSearchPopup.PREFERRED_WIDTH,
            QuickSearchPopup.MIN_WIDTH,
        )
        origin = self._search_box.mapTo(self, QPoint(0, self._search_box.height() + 6))
        window_width = self.width()
        window_height = self.height()
        popup_x = (
            max(12, min(origin.x(), window_width - popup_width - 14))
            if window_width > 0
            else origin.x()
        )
        if window_height > 0:
            available_height = max(120, window_height - origin.y() - 16)
            popup_height = min(self._search_popup.preferred_height(), available_height)
        else:
            popup_height = self._search_popup.preferred_height()
        self._search_popup.setGeometry(popup_x, origin.y(), popup_width, popup_height)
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

    # ================= CỔNG ẨN / MỞ KHÓA TÍNH NĂNG RIÊNG (SHA-256) =================
    def hidden_page_keys(self) -> FrozenSet[str]:
        return frozenset() if self._owner_unlocked else GATED_PAGE_KEYS

    def hidden_page_indices(self) -> FrozenSet[int]:
        if self._owner_unlocked:
            return frozenset()
        return frozenset(
            self._PAGE_KEY_MAP[key] for key in GATED_PAGE_KEYS if key in self._PAGE_KEY_MAP
        )

    def _apply_feature_gate_visibility(self) -> None:
        hidden_indices = self.hidden_page_indices()
        hidden_keys = self.hidden_page_keys()
        for idx, nav_btn in enumerate(self._nav_buttons):
            nav_btn.setVisible(idx not in hidden_indices)
        self._overview_page.set_hidden_page_keys(hidden_keys)
        self._cloud_extract_page.set_hidden_page_keys(hidden_keys)
        self._settings_page.set_owner_unlocked(self._owner_unlocked)
        if self._active_page_idx in hidden_indices:
            self.switch_page(self.PAGE_OVERVIEW)

    def set_owner_unlocked(self, unlocked: bool) -> None:
        self._owner_unlocked = bool(unlocked)
        self._apply_feature_gate_visibility()
        self._hide_search_popup()

    def deactivate_owner_unlock(self) -> None:
        deactivate_owner_key()
        self.set_owner_unlocked(False)
        QMessageBox.information(
            self, APP_NAME, self.i18n.t("settings.owner_locked_msg")
        )

    @staticmethod
    def _extract_dropped_key_file(event: QDragEnterEvent | QDropEvent) -> Optional[Path]:
        mime = event.mimeData()
        if not mime or not mime.hasUrls():
            return None
        urls = mime.urls()
        if len(urls) != 1 or not urls[0].isLocalFile():
            return None
        candidate = Path(urls[0].toLocalFile())
        if candidate.is_file() and candidate.suffix.lower() == ".key":
            return candidate
        return None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._extract_dropped_key_file(event) is not None:
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        key_file = self._extract_dropped_key_file(event)
        if key_file is None:
            super().dropEvent(event)
            return
        event.acceptProposedAction()
        if activate_owner_key_file(key_file):
            self.set_owner_unlocked(True)
            QMessageBox.information(
                self, APP_NAME, self.i18n.t("settings.owner_unlocked_msg")
            )
        else:
            QMessageBox.warning(
                self, APP_NAME, self.i18n.t("settings.owner_invalid_key_msg")
            )

    def _navigate_by_key(self, page_key: str) -> None:
        page_index = self._PAGE_KEY_MAP.get(page_key)
        if page_index is not None:
            self.switch_page(page_index)

    # ================= ĐIỀU HƯỚNG & ĐỒNG BỘ TRẠNG THÁI THIẾT BỊ =================
    def _wire_device_store(self) -> None:
        self.device_store.device_changed.connect(self._on_device_changed)
        self.device_store.reading_changed.connect(self._on_device_reading_changed)
        self.device_store.read_failed.connect(self._on_device_read_failed)

    def _ensure_device_store_loaded(self) -> None:
        self.device_store.ensure_loaded(
            self.tool_manager.resolve_fastboot_exe(),
            adb_exe=self.tool_manager.resolve_adb_exe(),
        )

    def switch_page(self, index: int) -> None:
        if index in self.hidden_page_indices():
            index = self.PAGE_OVERVIEW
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
            device = self.device_store.device_info
            if device and device.is_fastboot and not device.current_slot and not self.device_store.is_reading:
                self.device_store.refresh(
                    self.tool_manager.resolve_fastboot_exe(),
                    silent=True,
                    adb_exe=self.tool_manager.resolve_adb_exe(),
                )
            else:
                self._ensure_device_store_loaded()
        elif index == self.PAGE_QUICK_TOOLS:
            self._quick_tools_page.sync_from_device_store()
            self._ensure_device_store_loaded()
        elif index == self.PAGE_DEBLOAT:
            self._debloat_page.sync_from_device_store(auto_scan_if_empty=True)
            self._ensure_device_store_loaded()
        elif index == self.PAGE_SCRCPY:
            self._scrcpy_page.sync_from_device_store()
            self._ensure_device_store_loaded()
        elif index == self.PAGE_TOOLKIT:
            self._toolkit_page.sync_from_device_store()
            self._ensure_device_store_loaded()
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
        translate = self.i18n.t
        self._brand_title.setText(translate("app.short_title"))
        self._brand_subtitle.setText(translate("app.subtitle"))
        self._brand_tile.setToolTip(f"{translate('app.short_title')} — {translate('nav.overview')}")

        self._update_nav_labels()
        self._refresh_rail_toggle_icon()
        self._refresh_theme_toggle_icon()

        self._page_title_lbl.setText(translate(self.PAGE_TITLES[self._active_page_idx]))
        self._page_subtitle_lbl.setText(translate(self.PAGE_SUBTITLES[self._active_page_idx]))
        self._search_input.setPlaceholderText(translate("topbar.search_placeholder"))
        if hasattr(self, "_search_popup") and self._search_popup.is_open():
            self._open_search_popup(self._search_input.text(), show_when_empty=True)
        self._read_device_btn.setToolTip(
            translate("topbar.reading_device")
            if self.device_store.is_reading
            else translate("topbar.read_device")
        )

        is_vietnamese = self.i18n.language == "vi"
        set_dynamic_prop(self._btn_vi, "active", is_vietnamese)
        set_dynamic_prop(self._btn_en, "active", not is_vietnamese)

        self._refresh_device_pill()
        self._driver_banner.retranslate()
        for page in (
            self._overview_page,
            self._convert_page,
            self._cloud_extract_page,
            self._flash_page,
            self._quick_tools_page,
            self._debloat_page,
            self._scrcpy_page,
            self._vendor_boot_page,
            self._abl_patcher_page,
            self._toolkit_page,
            self._terminal_page,
            self._tools_page,
            self._settings_page,
        ):
            page.retranslate()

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

    def _open_img_in_abl_patcher(self, img_path: str) -> None:
        self._abl_patcher_page.load_image(img_path)
        self.switch_page(self.PAGE_ABL_PATCHER)

    # ================= TRẠNG THÁI THIẾT BỊ CHUNG =================
    def read_connected_device(self) -> None:
        fastboot_exe = self.tool_manager.resolve_fastboot_exe()
        adb_exe = self.tool_manager.resolve_adb_exe()
        self.device_store.refresh(fastboot_exe, silent=False, adb_exe=adb_exe)

    def _on_device_reading_changed(self, reading: bool) -> None:
        translate = self.i18n.t
        self._read_device_btn.setEnabled(not reading)
        self._read_device_btn.setToolTip(
            translate("topbar.reading_device") if reading else translate("topbar.read_device")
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

    def _on_device_read_failed(self, message: str, is_silent: bool) -> None:
        self._device_pill.set_state(
            self.i18n.t("topbar.no_device"), "warning", "alert_triangle"
        )
        if not is_silent:
            QMessageBox.warning(self, self.i18n.t("common.warning"), message)

    def _refresh_device_pill(self) -> None:
        translate = self.i18n.t
        device = self.device_store.device_info
        if not device or not device.is_connected:
            self._device_pill.set_state(translate("topbar.no_device"), "neutral", "smartphone")
            return

        if device.is_adb:
            state_key_map = {
                "device": "topbar.adb_state_device",
                "recovery": "topbar.adb_state_recovery",
                "sideload": "topbar.adb_state_sideload",
                "unauthorized": "topbar.adb_state_unauthorized",
                "offline": "topbar.adb_state_offline",
            }
            state_label = translate(state_key_map.get(device.adb_state, "topbar.adb_state_device"))
            is_attention_needed = device.adb_state in ("unauthorized", "offline")
            self._device_pill.set_state(
                translate(
                    "topbar.adb_connected",
                    product=device.product or device.model or device.serial,
                    state=state_label,
                ),
                "warning" if is_attention_needed else "info",
                "alert_triangle" if is_attention_needed else "smartphone",
            )
            return

        if device.unlocked is True:
            lock_state = translate("topbar.unlocked")
            variant = "success"
        elif device.unlocked is False:
            lock_state = translate("topbar.locked")
            variant = "danger"
        else:
            lock_state = translate("topbar.lock_unknown")
            variant = "info"

        self._device_pill.set_state(
            translate(
                "topbar.device_connected",
                product=device.product or device.serial,
                slot=(device.current_slot or "—").upper(),
                lock_state=lock_state,
            ),
            variant,
            "smartphone",
        )

    # ================= KIỂM TRA & CÀI DRIVER USB QUALCOMM / MEDIATEK =================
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
            missing_text = ", ".join(result.missing_drivers)
            self._tools_page.append_log("WARN", f"Missing USB drivers: {missing_text}")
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
        translate = self.i18n.t

        drivers_dir, inf_files, installers = discover_local_driver_packages()
        if self._driver_status and self._driver_status.all_required_installed:
            self._tools_page.append_log("OK", translate("drivers.status_already"))
            QMessageBox.information(self, translate("common.success"), translate("drivers.status_already"))
            return

        if not inf_files and not installers:
            message = translate("drivers.status_not_found")
            self._tools_page.append_log("WARN", message)
            answer = QMessageBox.question(
                self,
                translate("drivers.section_title"),
                f"{message}\n\n{translate('drivers.open_link_prompt')}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._open_driver_update_url()
            return

        confirm = QMessageBox.question(
            self,
            translate("drivers.confirm_title"),
            translate("drivers.confirm_body", path=str(drivers_dir)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            self._tools_page.append_log("WARN", translate("drivers.status_cancelled"))
            return

        self._tools_page.set_driver_busy(True)
        self._driver_banner.set_busy(True)

        worker = DriverInstallWorker(drivers_dir=drivers_dir, parent=self)
        worker.log_message.connect(self._tools_page.append_log)
        worker.finished_result.connect(self._on_driver_install_finished)
        self._driver_install_worker = worker
        worker.start()

    def _on_driver_install_finished(self, result: DriverInstallResult) -> None:
        self._tools_page.set_driver_busy(False)
        self._driver_banner.set_busy(False)
        translate = self.i18n.t

        if result.status == DriverInstallStatus.ALREADY_INSTALLED:
            QMessageBox.information(self, translate("common.success"), translate("drivers.status_already"))
        elif result.status == DriverInstallStatus.INSTALLED:
            QMessageBox.information(self, translate("common.success"), translate("drivers.status_installed"))
            self._run_driver_check()
        elif result.status == DriverInstallStatus.CANCELLED:
            QMessageBox.warning(self, translate("common.warning"), translate("drivers.status_cancelled"))
        elif result.status == DriverInstallStatus.PACKAGE_NOT_FOUND:
            QMessageBox.warning(self, translate("common.warning"), translate("drivers.status_not_found"))
        else:
            QMessageBox.critical(
                self,
                translate("common.error"),
                translate("drivers.status_failed", code=result.exit_code),
            )

    def closeEvent(self, event: QCloseEvent) -> None:
        self._startup_driver_timer.stop()
        busy_pages = (
            self._convert_page,
            self._cloud_extract_page,
            self._flash_page,
            self._quick_tools_page,
            self._debloat_page,
            self._scrcpy_page,
            self._vendor_boot_page,
            self._abl_patcher_page,
            self._toolkit_page,
            self._tools_page,
        )
        if any(page.is_busy() for page in busy_pages):
            answer = QMessageBox.warning(
                self,
                APP_NAME,
                "A background operation is currently running. Stop active tasks and exit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            for cancellable_page in (
                self._convert_page,
                self._cloud_extract_page,
                self._debloat_page,
                self._scrcpy_page,
                self._abl_patcher_page,
                self._toolkit_page,
                self._tools_page,
            ):
                cancellable_page.cancel_active_jobs()

        self._terminal_page.shutdown()
        app = QApplication.instance()
        if app is not None:
            if hasattr(self, "_wheel_filter"):
                app.removeEventFilter(self._wheel_filter)
            if hasattr(self, "_quick_search_filter"):
                app.removeEventFilter(self._quick_search_filter)
        if self._driver_check_worker and self._driver_check_worker.isRunning():
            self._driver_check_worker.wait(DRIVER_WORKER_CLOSE_WAIT_MS)
        event.accept()


__all__ = [
    "MainWindow",
    "QuickSearchMatch",
    "QuickSearchPopup",
    "_ElidedLabel",
    "_QuickSearchEventFilter",
    "_QuickSearchRow",
    "normalize_search_text",
]
