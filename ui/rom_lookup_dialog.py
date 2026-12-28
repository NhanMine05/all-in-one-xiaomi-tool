"""Hộp thoại tra cứu link Xiaomi Recovery ROM theo mã máy (codename) hoặc tên thiết bị đa nguồn."""

from __future__ import annotations

from collections import Counter
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.cloud_extractor import (
    CANONICAL_REGIONS,
    LOOKUP_SOURCES,
    RomLookupEntry,
    RomLookupWorker,
)
from core.i18n import I18nManager
from ui.theme import TOKENS as T
from ui.widgets import escape_btn_text, set_dynamic_prop, set_themed_icon, set_themed_pixmap

_LOOKUP_SOURCES: Tuple[str, ...] = LOOKUP_SOURCES
_EXAMPLE_CODENAMES: Tuple[str, ...] = ("songyuan", "myron", "fuxi", "houji")
_MAX_QUICK_REGION_CHIPS = 5


class XiaomiRomLookupDialog(QDialog):
    """Hộp thoại tra cứu link CDN Recovery ROM Xiaomi theo mã máy (vd: songyuan, myron, fuxi)."""

    _PAGE_TABLE = 0
    _PAGE_EMPTY = 1
    _PAGE_LOADING = 2

    def __init__(
        self,
        i18n: I18nManager,
        initial_codename: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.selected_entry: Optional[RomLookupEntry] = None
        self._entries: List[RomLookupEntry] = []
        self._filtered_entries: List[RomLookupEntry] = []
        self._worker: Optional[RomLookupWorker] = None
        self._has_searched: bool = False
        self._last_query: str = ""
        self._last_error: str = ""
        self._empty_primary_action: Optional[Callable[[], None]] = None
        self._empty_secondary_action: Optional[Callable[[], None]] = None

        self.setModal(True)
        self.resize(1040, 580)
        self.setMinimumSize(860, 460)
        self.setWindowTitle(i18n.t("cloud.lookup_title"))

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 16, 16, 16)
        root_layout.setSpacing(12)

        root_layout.addWidget(self._build_search_bar(initial_codename))

        self._status_lbl = QLabel(i18n.t("cloud.lookup_hint"))
        self._status_lbl.setProperty("role", "secondary")
        self._status_lbl.setWordWrap(True)
        root_layout.addWidget(self._status_lbl)

        # Vùng nội dung 3 trạng thái: Bảng kết quả | Thẻ trống/phục hồi | Thẻ đang tải
        self._content_stack = QStackedWidget()
        self._content_stack.addWidget(self._build_results_table())
        self._content_stack.addWidget(self._build_empty_card())
        self._content_stack.addWidget(self._build_loading_card())
        root_layout.addWidget(self._content_stack, 1)

        root_layout.addLayout(self._build_footer_buttons())

        self._show_idle_state()
        self._query_input.setFocus()
        if initial_codename.strip():
            self.start_lookup()

    def _build_search_bar(self, initial_codename: str) -> QFrame:
        translate = self.i18n.t
        top_panel = QFrame()
        top_panel.setProperty("panel", True)
        top_layout = QHBoxLayout(top_panel)
        top_layout.setContentsMargins(12, 10, 12, 10)
        top_layout.setSpacing(8)

        search_icon = QLabel()
        set_themed_pixmap(search_icon, "search", "accent", size=16)
        top_layout.addWidget(search_icon)

        prompt_label = QLabel(translate("cloud.lookup_prompt"))
        prompt_label.setProperty("role", "metaKey")
        top_layout.addWidget(prompt_label)

        self._query_input = QLineEdit(initial_codename)
        self._query_input.setProperty("mono", True)
        self._query_input.setMinimumWidth(200)
        self._query_input.setPlaceholderText(translate("cloud.lookup_placeholder"))
        self._query_input.returnPressed.connect(self.start_lookup)
        top_layout.addWidget(self._query_input, 1)

        self._region_combo = QComboBox()
        self._region_combo.setMinimumWidth(135)
        self._region_combo.setMaximumWidth(160)
        self._region_combo.addItem(translate("cloud.lookup_all_regions"), "")
        for region in CANONICAL_REGIONS:
            self._region_combo.addItem(region, region)
        self._region_combo.currentIndexChanged.connect(self._apply_region_filter)
        top_layout.addWidget(self._region_combo)

        self._source_combo = QComboBox()
        self._source_combo.setMinimumWidth(140)
        self._source_combo.setMaximumWidth(168)
        self._source_combo.addItem(translate("cloud.lookup_all_sources"), "")
        for source_name in _LOOKUP_SOURCES:
            self._source_combo.addItem(source_name, source_name)
        self._source_combo.currentIndexChanged.connect(self._apply_region_filter)
        top_layout.addWidget(self._source_combo)

        self._search_btn = QPushButton(escape_btn_text(translate("cloud.lookup_search_btn")))
        self._search_btn.setProperty("variant", "primary")
        self._search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._search_btn, "search", "accent_on", size=14)
        self._search_btn.clicked.connect(self.start_lookup)
        top_layout.addWidget(self._search_btn)
        return top_panel

    def _build_results_table(self) -> QTableWidget:
        translate = self.i18n.t
        self._table = QTableWidget(0, 5)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)
        self._table.setHorizontalHeaderLabels(
            [
                translate("cloud.lookup_col_region"),
                translate("cloud.lookup_col_source"),
                translate("cloud.lookup_col_version"),
                translate("cloud.lookup_col_android"),
                translate("cloud.lookup_col_file"),
            ]
        )
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self._table.itemDoubleClicked.connect(lambda _item: self._confirm_choice())
        return self._table

    def _build_empty_card(self) -> QFrame:
        self._empty_card = QFrame()
        self._empty_card.setProperty("panel", True)
        empty_layout = QVBoxLayout(self._empty_card)
        empty_layout.setContentsMargins(72, 28, 72, 28)
        empty_layout.setSpacing(12)
        empty_layout.addStretch(1)

        self._empty_icon = QLabel()
        self._empty_icon.setFixedSize(52, 52)
        self._empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_icon.setProperty("iconBadge", "accent")
        set_themed_pixmap(self._empty_icon, "search", "accent", size=24)
        empty_layout.addWidget(self._empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self._empty_title_lbl = QLabel()
        self._empty_title_lbl.setProperty("role", "sectionTitle")
        self._empty_title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_title_lbl.setWordWrap(True)
        empty_layout.addWidget(self._empty_title_lbl)

        self._empty_desc_lbl = QLabel()
        self._empty_desc_lbl.setProperty("role", "secondary")
        self._empty_desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_desc_lbl.setWordWrap(True)
        empty_layout.addWidget(self._empty_desc_lbl)

        self._chips_container = QWidget()
        self._chips_container.setStyleSheet("background: transparent;")
        self._chips_layout = QHBoxLayout(self._chips_container)
        self._chips_layout.setContentsMargins(0, 4, 0, 2)
        self._chips_layout.setSpacing(8)
        self._chips_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self._chips_container, 0, Qt.AlignmentFlag.AlignHCenter)

        button_row = QHBoxLayout()
        button_row.setContentsMargins(0, 6, 0, 0)
        button_row.setSpacing(10)
        button_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._empty_primary_btn = QPushButton()
        self._empty_primary_btn.setProperty("variant", "primary")
        self._empty_primary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._empty_primary_btn.clicked.connect(self._on_empty_primary_clicked)
        button_row.addWidget(self._empty_primary_btn)

        self._empty_secondary_btn = QPushButton()
        self._empty_secondary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._empty_secondary_btn.clicked.connect(self._on_empty_secondary_clicked)
        button_row.addWidget(self._empty_secondary_btn)

        empty_layout.addLayout(button_row)
        empty_layout.addStretch(1)
        return self._empty_card

    def _build_loading_card(self) -> QFrame:
        self._loading_card = QFrame()
        self._loading_card.setProperty("panel", True)
        loading_layout = QVBoxLayout(self._loading_card)
        loading_layout.setContentsMargins(32, 28, 32, 28)
        loading_layout.setSpacing(10)
        loading_layout.addStretch(1)

        self._loading_icon = QLabel()
        self._loading_icon.setFixedSize(52, 52)
        self._loading_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._loading_icon.setProperty("iconBadge", "accent")
        set_themed_pixmap(self._loading_icon, "cloud_download", "accent", size=24)
        loading_layout.addWidget(self._loading_icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self._loading_title_lbl = QLabel()
        self._loading_title_lbl.setProperty("role", "sectionTitle")
        self._loading_title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._loading_title_lbl.setWordWrap(True)
        loading_layout.addWidget(self._loading_title_lbl)

        self._loading_sub_lbl = QLabel(self.i18n.t("cloud.lookup_searching_sub"))
        self._loading_sub_lbl.setProperty("role", "secondary")
        self._loading_sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loading_layout.addWidget(self._loading_sub_lbl)

        self._loading_bar = QProgressBar()
        self._loading_bar.setRange(0, 0)
        self._loading_bar.setFixedWidth(280)
        loading_layout.addWidget(self._loading_bar, 0, Qt.AlignmentFlag.AlignHCenter)
        loading_layout.addStretch(1)
        return self._loading_card

    def _build_footer_buttons(self) -> QHBoxLayout:
        translate = self.i18n.t
        button_row = QHBoxLayout()
        button_row.setSpacing(8)

        self._copy_url_btn = QPushButton(escape_btn_text(translate("cloud.lookup_copy_url")))
        self._copy_url_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._copy_url_btn, "copy", "text_primary", size=14)
        self._copy_url_btn.setEnabled(False)
        self._copy_url_btn.clicked.connect(self._copy_selected_url)
        button_row.addWidget(self._copy_url_btn)

        button_row.addStretch(1)

        close_btn = QPushButton(escape_btn_text(translate("common.close")))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        button_row.addWidget(close_btn)

        self._pick_btn = QPushButton(escape_btn_text(translate("cloud.lookup_pick_btn")))
        self._pick_btn.setProperty("variant", "primary")
        self._pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._pick_btn, "cloud_download", "accent_on", size=15)
        self._pick_btn.setEnabled(False)
        self._pick_btn.clicked.connect(self._confirm_choice)
        button_row.addWidget(self._pick_btn)
        return button_row

    def done(self, result: int) -> None:
        # Tách worker đang chạy khỏi dialog khi người dùng đóng sớm để tránh Qt cảnh báo hủy QThread đang chạy
        if self._worker is not None and self._worker.isRunning():
            try:
                self._worker.finished_ok.disconnect(self._on_lookup_ok)
                self._worker.failed.disconnect(self._on_lookup_err)
            except Exception:
                pass
            self._worker.setParent(None)
            self._worker.finished.connect(self._worker.deleteLater)
            self._worker = None
        super().done(result)

    def apply_theme(self) -> None:
        """Vẽ lại màu chữ theo token mới trên các ô bảng sau khi đổi chế độ Sáng/Tối."""
        if self._filtered_entries:
            self._render_table_rows()

    def _clear_chips(self) -> None:
        while self._chips_layout.count():
            item = self._chips_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _set_chips(self, chips: List[Tuple[str, Callable]]) -> None:
        self._clear_chips()
        for label, callback in chips:
            chip_btn = QPushButton(escape_btn_text(label))
            chip_btn.setProperty("chip", True)
            chip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            chip_btn.clicked.connect(callback)
            self._chips_layout.addWidget(chip_btn)
        self._chips_container.setVisible(bool(chips))

    def _configure_empty_card(
        self,
        icon_name: str,
        badge_variant: str,
        icon_token: str,
        title: str,
        desc: str,
        primary: Optional[Tuple[str, str, Callable[[], None]]] = None,
        secondary: Optional[Tuple[str, str, Callable[[], None]]] = None,
        chips: Optional[List[Tuple[str, Callable]]] = None,
    ) -> None:
        set_dynamic_prop(self._empty_icon, "iconBadge", badge_variant)
        set_themed_pixmap(self._empty_icon, icon_name, icon_token, size=24)
        self._empty_title_lbl.setText(title)
        self._empty_desc_lbl.setText(desc)
        self._set_chips(chips or [])

        if primary is not None:
            primary_text, primary_icon, primary_cb = primary
            self._empty_primary_action = primary_cb
            self._empty_primary_btn.setText(escape_btn_text(primary_text))
            set_themed_icon(self._empty_primary_btn, primary_icon, "accent_on", size=14)
            self._empty_primary_btn.setVisible(True)
        else:
            self._empty_primary_action = None
            self._empty_primary_btn.setVisible(False)

        if secondary is not None:
            secondary_text, secondary_icon, secondary_cb = secondary
            self._empty_secondary_action = secondary_cb
            self._empty_secondary_btn.setText(escape_btn_text(secondary_text))
            set_themed_icon(self._empty_secondary_btn, secondary_icon, "text_primary", size=14)
            self._empty_secondary_btn.setVisible(True)
        else:
            self._empty_secondary_action = None
            self._empty_secondary_btn.setVisible(False)

        self._content_stack.setCurrentIndex(self._PAGE_EMPTY)

    def _on_empty_primary_clicked(self) -> None:
        if callable(self._empty_primary_action):
            self._empty_primary_action()

    def _on_empty_secondary_clicked(self) -> None:
        if callable(self._empty_secondary_action):
            self._empty_secondary_action()

    def _show_idle_state(self) -> None:
        translate = self.i18n.t
        chips = [
            (code, lambda _checked=False, target_code=code: self._quick_search_codename(target_code))
            for code in _EXAMPLE_CODENAMES
        ]
        self._configure_empty_card(
            icon_name="search",
            badge_variant="accent",
            icon_token="accent",
            title=translate("cloud.lookup_idle_title"),
            desc=translate("cloud.lookup_idle_desc"),
            primary=None,
            secondary=None,
            chips=chips,
        )

    def _quick_search_codename(self, codename: str) -> None:
        self._query_input.setText(codename)
        self.start_lookup()

    def _focus_query_input(self) -> None:
        self._query_input.setFocus()
        self._query_input.selectAll()

    def reset_filters_to_all(self) -> None:
        """Đặt lại bộ lọc khu vực và nguồn về Tất cả rồi cập nhật ngay bảng kết quả."""
        self._region_combo.blockSignals(True)
        self._source_combo.blockSignals(True)
        try:
            self._region_combo.setCurrentIndex(0)
            self._source_combo.setCurrentIndex(0)
        finally:
            self._region_combo.blockSignals(False)
            self._source_combo.blockSignals(False)
        self._apply_region_filter()

    def _select_region_filter(self, region: str) -> None:
        region_index = self._region_combo.findData(region)
        self._source_combo.blockSignals(True)
        self._region_combo.blockSignals(True)
        try:
            self._source_combo.setCurrentIndex(0)
            self._region_combo.setCurrentIndex(region_index if region_index >= 0 else 0)
        finally:
            self._source_combo.blockSignals(False)
            self._region_combo.blockSignals(False)
        self._apply_region_filter()

    def start_lookup(self) -> None:
        query = self._query_input.text().strip()
        if not query:
            self._focus_query_input()
            return
        if self._worker and self._worker.isRunning():
            return

        self._has_searched = True
        self._last_query = query
        self._last_error = ""
        self._search_btn.setEnabled(False)
        self._pick_btn.setEnabled(False)
        self._copy_url_btn.setEnabled(False)
        self._table.setRowCount(0)

        searching_text = self.i18n.t("cloud.lookup_searching", code=query)
        self._status_lbl.setText(searching_text)
        self._loading_title_lbl.setText(searching_text)
        self._loading_sub_lbl.setText(self.i18n.t("cloud.lookup_searching_sub"))
        self._content_stack.setCurrentIndex(self._PAGE_LOADING)

        worker = RomLookupWorker(query, parent=self)
        worker.finished_ok.connect(self._on_lookup_ok)
        worker.failed.connect(self._on_lookup_err)
        self._worker = worker
        worker.start()

    def _on_lookup_ok(self, entries: List[RomLookupEntry]) -> None:
        self._search_btn.setEnabled(True)
        self._has_searched = True
        self._last_error = ""
        self._entries = list(entries)
        self._apply_region_filter()

    def _on_lookup_err(self, message: str) -> None:
        translate = self.i18n.t
        self._search_btn.setEnabled(True)
        self._has_searched = True
        self._last_error = message
        self._entries = []
        self._filtered_entries = []
        self._pick_btn.setEnabled(False)
        self._copy_url_btn.setEnabled(False)
        self._status_lbl.setText(translate("cloud.lookup_error", detail=message))
        self._configure_empty_card(
            icon_name="x_circle",
            badge_variant="danger",
            icon_token="danger_fg",
            title=translate("cloud.lookup_error_title"),
            desc=message,
            primary=(translate("cloud.lookup_retry_btn"), "refresh", self.start_lookup),
            secondary=(translate("cloud.lookup_edit_query_btn"), "search", self._focus_query_input),
        )

    @staticmethod
    def _entry_sources(entry: RomLookupEntry) -> Tuple[str, ...]:
        if entry.sources:
            return entry.sources
        return (entry.source,) if entry.source else ()

    @classmethod
    def _format_source_counts(
        cls, entries: List[RomLookupEntry], active_source: str = ""
    ) -> str:
        if active_source:
            return f"{active_source}: {len(entries)}" if entries else "—"
        counts = Counter((entry.source or "unknown") for entry in entries)
        parts: List[str] = []
        for source_name in _LOOKUP_SOURCES:
            if counts.get(source_name):
                parts.append(f"{source_name}: {counts[source_name]}")
        for source_name, count in counts.items():
            if source_name not in _LOOKUP_SOURCES and count:
                parts.append(f"{source_name}: {count}")
        return ", ".join(parts) if parts else "—"

    @staticmethod
    def _source_fg_color(source: str) -> QColor:
        normalized = (source or "").lower()
        if normalized == "hyperos.fans":
            return QColor(T.info_fg)
        if normalized == "xiaomirom.com":
            return QColor(T.success_fg)
        if normalized == "mifirm.net":
            return QColor(T.accent_soft_fg)
        if normalized == "mirom.ezbox.idv.tw":
            return QColor(T.warning_fg)
        return QColor(T.text_secondary)

    def _render_table_rows(self) -> None:
        self._table.setRowCount(len(self._filtered_entries))
        mono_font = QFont("Consolas", 9)
        source_font = QFont(self.font())
        source_font.setWeight(QFont.Weight.DemiBold)

        active_source = str(self._source_combo.currentData() or "")
        for row_idx, entry in enumerate(self._filtered_entries):
            region_item = QTableWidgetItem(entry.region)
            region_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            all_sources = self._entry_sources(entry)
            display_source = active_source or entry.source or "—"
            source_item = QTableWidgetItem(display_source)
            source_item.setFont(source_font)
            source_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            source_item.setForeground(self._source_fg_color(display_source))
            sources_tip = " · ".join(all_sources) if all_sources else display_source
            source_item.setToolTip(f"{sources_tip}\n{entry.url}")

            version_item = QTableWidgetItem(entry.version)
            version_item.setFont(mono_font)
            version_item.setForeground(QColor(T.accent_soft_fg))

            android_text = (
                f"Android {entry.android_ver}"
                if entry.android_ver and entry.android_ver != "—"
                else "—"
            )
            android_item = QTableWidgetItem(android_text)
            android_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            file_item = QTableWidgetItem(entry.filename)
            file_item.setFont(mono_font)
            file_item.setToolTip(entry.url)

            self._table.setItem(row_idx, 0, region_item)
            self._table.setItem(row_idx, 1, source_item)
            self._table.setItem(row_idx, 2, version_item)
            self._table.setItem(row_idx, 3, android_item)
            self._table.setItem(row_idx, 4, file_item)

    def _apply_region_filter(self) -> None:
        translate = self.i18n.t
        region_filter = str(self._region_combo.currentData() or "")
        source_filter = str(self._source_combo.currentData() or "")

        self._filtered_entries = [
            entry
            for entry in self._entries
            if (not region_filter or entry.region.lower() == region_filter.lower())
            and (
                not source_filter
                or source_filter.lower() in {src.lower() for src in self._entry_sources(entry)}
            )
        ]
        self._render_table_rows()

        has_rows = len(self._filtered_entries) > 0
        self._pick_btn.setEnabled(has_rows)
        self._copy_url_btn.setEnabled(has_rows)

        if has_rows:
            self._content_stack.setCurrentIndex(self._PAGE_TABLE)
            self._table.selectRow(0)
            source_summary = self._format_source_counts(
                self._filtered_entries, active_source=source_filter
            )
            if region_filter or source_filter:
                filter_parts = [part for part in (region_filter, source_filter) if part]
                self._status_lbl.setText(
                    translate(
                        "cloud.lookup_found_filtered",
                        shown=len(self._filtered_entries),
                        total=len(self._entries),
                        filter_desc=" · ".join(filter_parts),
                        sources=source_summary,
                    )
                )
            else:
                self._status_lbl.setText(
                    translate(
                        "cloud.lookup_found",
                        count=len(self._filtered_entries),
                        sources=source_summary,
                    )
                )
            return

        # Không bao giờ để trống bảng: luôn hiển thị thẻ hướng dẫn hoặc thẻ gợi ý chuyển khu vực
        if not self._has_searched and not self._entries:
            self._show_idle_state()
            return

        query_display = self._last_query or self._query_input.text().strip() or "—"
        if self._entries:
            self._show_filter_mismatch_card(query_display, region_filter, source_filter)
        else:
            self._status_lbl.setText(translate("cloud.lookup_empty"))
            self._configure_empty_card(
                icon_name="search",
                badge_variant="neutral",
                icon_token="text_secondary",
                title=translate("cloud.lookup_empty_none_title", query=query_display),
                desc=translate("cloud.lookup_empty_none_desc"),
                primary=(translate("cloud.lookup_retry_btn"), "refresh", self.start_lookup),
                secondary=(translate("cloud.lookup_edit_query_btn"), "search", self._focus_query_input),
            )

    def _show_filter_mismatch_card(
        self,
        query_display: str,
        region_filter: str,
        source_filter: str,
    ) -> None:
        translate = self.i18n.t
        region_counts = Counter(entry.region for entry in self._entries)
        ordered_regions = sorted(
            region_counts.keys(),
            key=lambda reg: (
                CANONICAL_REGIONS.index(reg) if reg in CANONICAL_REGIONS else 99,
                reg,
            ),
        )
        regions_text = ", ".join(ordered_regions)
        sources_text = self._format_source_counts(self._entries)

        if region_filter and not source_filter:
            title = translate("cloud.lookup_empty_region_title", region=region_filter, query=query_display)
            desc = translate("cloud.lookup_empty_region_desc", total=len(self._entries), regions=regions_text)
            primary_label = translate("cloud.lookup_show_all_regions")
        elif source_filter and not region_filter:
            title = translate("cloud.lookup_empty_filter_title", filter_desc=source_filter, query=query_display)
            desc = translate("cloud.lookup_empty_source_desc", total=len(self._entries), sources=sources_text)
            primary_label = translate("cloud.lookup_reset_filters")
        else:
            filter_desc = " · ".join(part for part in (region_filter, source_filter) if part)
            title = translate("cloud.lookup_empty_filter_title", filter_desc=filter_desc, query=query_display)
            desc = translate("cloud.lookup_empty_region_desc", total=len(self._entries), regions=regions_text)
            primary_label = translate("cloud.lookup_show_all_regions")

        region_chips = [
            (
                f"{region} ({region_counts[region]})",
                lambda _checked=False, target_region=region: self._select_region_filter(target_region),
            )
            for region in ordered_regions[:_MAX_QUICK_REGION_CHIPS]
        ]
        self._status_lbl.setText(translate("cloud.lookup_empty"))
        self._configure_empty_card(
            icon_name="alert_triangle",
            badge_variant="warning",
            icon_token="warning_fg",
            title=title,
            desc=desc,
            primary=(primary_label, "layers", self.reset_filters_to_all),
            secondary=None,
            chips=region_chips,
        )

    def _current_entry(self) -> Optional[RomLookupEntry]:
        row = self._table.currentRow()
        if 0 <= row < len(self._filtered_entries):
            return self._filtered_entries[row]
        return None

    def _copy_selected_url(self) -> None:
        entry = self._current_entry()
        if entry is None:
            return
        clipboard = QApplication.clipboard()
        if clipboard:
            clipboard.setText(entry.url)
        self._status_lbl.setText(self.i18n.t("common.copied") + f": {entry.url}")

    def _confirm_choice(self) -> None:
        entry = self._current_entry()
        if entry is None:
            return
        self.selected_entry = entry
        self.accept()


RomLookupDialog = XiaomiRomLookupDialog
