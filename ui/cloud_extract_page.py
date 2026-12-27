"""Cloud / URL ROM & ZIP Partition Extractor page for Xiaomi Recovery-to-Fastboot Studio.

Allows inspecting and extracting individual partitions (boot.img, init_boot.img, vendor_boot.img,
vbmeta.img, etc.) or arbitrary files directly from multi-gigabyte cloud Recovery ROM .zip / payload.bin
links via HTTP Range (206 Partial Content) without downloading the entire ROM, plus built-in
Xiaomi Recovery ROM codename lookup and 1-click handoff to Quick Flash & Vendor Boot No-AVB.
"""

from __future__ import annotations

from collections import Counter
from multiprocessing import cpu_count
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.cloud_extractor import (
    CANONICAL_REGIONS,
    CloudExtractSummary,
    CloudExtractWorker,
    CloudInspectWorker,
    CloudItemInfo,
    CloudSession,
    CloudSourceInfo,
    RomLookupEntry,
    RomLookupWorker,
)
from core.device_manager import DeviceStateStore
from core.i18n import I18nManager
from core.models import format_bytes, get_app_root
from ui.theme import TOKENS as T
from ui.widgets import (
    AlertBanner,
    CheckableHeaderView,
    LogConsole,
    StatusPill,
    set_themed_icon,
    set_themed_pixmap,
    escape_btn_text,
    set_dynamic_prop,
)


class XiaomiRomLookupDialog(QDialog):
    """Modal dialog to search Xiaomi Recovery ROM CDN links by codename (e.g. songyuan, myron, fuxi)."""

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
        self._empty_primary_action = None
        self._empty_secondary_action = None

        self.setModal(True)
        self.resize(1040, 580)
        self.setMinimumSize(860, 460)
        self.setWindowTitle(i18n.t("cloud.lookup_title"))

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Search bar panel
        top_panel = QFrame()
        top_panel.setProperty("panel", True)
        top_lay = QHBoxLayout(top_panel)
        top_lay.setContentsMargins(12, 10, 12, 10)
        top_lay.setSpacing(8)

        ic = QLabel()
        set_themed_pixmap(ic, "search", "accent", size=16)
        top_lay.addWidget(ic)

        lbl = QLabel(i18n.t("cloud.lookup_prompt"))
        lbl.setProperty("role", "metaKey")
        top_lay.addWidget(lbl)

        self._query_input = QLineEdit(initial_codename)
        self._query_input.setProperty("mono", True)
        self._query_input.setMinimumWidth(200)
        self._query_input.setPlaceholderText(i18n.t("cloud.lookup_placeholder"))
        self._query_input.returnPressed.connect(self.start_lookup)
        top_lay.addWidget(self._query_input, 1)

        self._region_combo = QComboBox()
        self._region_combo.setMinimumWidth(135)
        self._region_combo.setMaximumWidth(160)
        self._region_combo.addItem(i18n.t("cloud.lookup_all_regions"), "")
        for reg in CANONICAL_REGIONS:
            self._region_combo.addItem(reg, reg)
        self._region_combo.currentIndexChanged.connect(self._apply_region_filter)
        top_lay.addWidget(self._region_combo)

        self._source_combo = QComboBox()
        self._source_combo.setMinimumWidth(140)
        self._source_combo.setMaximumWidth(168)
        self._source_combo.addItem(i18n.t("cloud.lookup_all_sources"), "")
        for src in ("hyperos.fans", "xiaomirom.com", "XiaomiFirmwareUpdater"):
            self._source_combo.addItem(src, src)
        self._source_combo.currentIndexChanged.connect(self._apply_region_filter)
        top_lay.addWidget(self._source_combo)

        self._search_btn = QPushButton(escape_btn_text(i18n.t("cloud.lookup_search_btn")))
        self._search_btn.setProperty("variant", "primary")
        self._search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._search_btn, "search", "accent_on", size=14)
        self._search_btn.clicked.connect(self.start_lookup)
        top_lay.addWidget(self._search_btn)

        root.addWidget(top_panel)

        # Status line
        self._status_lbl = QLabel(i18n.t("cloud.lookup_hint"))
        self._status_lbl.setProperty("role", "secondary")
        self._status_lbl.setWordWrap(True)
        root.addWidget(self._status_lbl)

        # Stacked content area: Results Table | Empty/Recovery Card | Loading Card
        self._content_stack = QStackedWidget()

        # Page 0: Results table
        self._table = QTableWidget(0, 5)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)
        self._table.setHorizontalHeaderLabels(
            [
                i18n.t("cloud.lookup_col_region"),
                i18n.t("cloud.lookup_col_source"),
                i18n.t("cloud.lookup_col_version"),
                i18n.t("cloud.lookup_col_android"),
                i18n.t("cloud.lookup_col_file"),
            ]
        )
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self._table.itemDoubleClicked.connect(lambda _it: self._confirm_choice())
        self._content_stack.addWidget(self._table)

        # Page 1: Centered empty / idle / region-mismatch / error card
        self._empty_card = QFrame()
        self._empty_card.setProperty("panel", True)
        empty_outer = QVBoxLayout(self._empty_card)
        empty_outer.setContentsMargins(72, 28, 72, 28)
        empty_outer.setSpacing(12)
        empty_outer.addStretch(1)

        self._empty_icon = QLabel()
        self._empty_icon.setFixedSize(52, 52)
        self._empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_icon.setProperty("iconBadge", "accent")
        set_themed_pixmap(self._empty_icon, "search", "accent", size=24)
        empty_outer.addWidget(self._empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self._empty_title_lbl = QLabel()
        self._empty_title_lbl.setProperty("role", "sectionTitle")
        self._empty_title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_title_lbl.setWordWrap(True)
        empty_outer.addWidget(self._empty_title_lbl)

        self._empty_desc_lbl = QLabel()
        self._empty_desc_lbl.setProperty("role", "secondary")
        self._empty_desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_desc_lbl.setWordWrap(True)
        empty_outer.addWidget(self._empty_desc_lbl)

        self._chips_container = QWidget()
        self._chips_container.setStyleSheet("background: transparent;")
        self._chips_layout = QHBoxLayout(self._chips_container)
        self._chips_layout.setContentsMargins(0, 4, 0, 2)
        self._chips_layout.setSpacing(8)
        self._chips_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_outer.addWidget(self._chips_container, 0, Qt.AlignmentFlag.AlignHCenter)

        empty_btn_row = QHBoxLayout()
        empty_btn_row.setContentsMargins(0, 6, 0, 0)
        empty_btn_row.setSpacing(10)
        empty_btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._empty_primary_btn = QPushButton()
        self._empty_primary_btn.setProperty("variant", "primary")
        self._empty_primary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._empty_primary_btn.clicked.connect(self._on_empty_primary_clicked)
        empty_btn_row.addWidget(self._empty_primary_btn)

        self._empty_secondary_btn = QPushButton()
        self._empty_secondary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._empty_secondary_btn.clicked.connect(self._on_empty_secondary_clicked)
        empty_btn_row.addWidget(self._empty_secondary_btn)

        empty_outer.addLayout(empty_btn_row)
        empty_outer.addStretch(1)
        self._content_stack.addWidget(self._empty_card)

        # Page 2: Centered loading card
        self._loading_card = QFrame()
        self._loading_card.setProperty("panel", True)
        load_lay = QVBoxLayout(self._loading_card)
        load_lay.setContentsMargins(32, 28, 32, 28)
        load_lay.setSpacing(10)
        load_lay.addStretch(1)

        self._loading_icon = QLabel()
        self._loading_icon.setFixedSize(52, 52)
        self._loading_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._loading_icon.setProperty("iconBadge", "accent")
        set_themed_pixmap(self._loading_icon, "cloud_download", "accent", size=24)
        load_lay.addWidget(self._loading_icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self._loading_title_lbl = QLabel()
        self._loading_title_lbl.setProperty("role", "sectionTitle")
        self._loading_title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._loading_title_lbl.setWordWrap(True)
        load_lay.addWidget(self._loading_title_lbl)

        self._loading_sub_lbl = QLabel(i18n.t("cloud.lookup_searching_sub"))
        self._loading_sub_lbl.setProperty("role", "secondary")
        self._loading_sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        load_lay.addWidget(self._loading_sub_lbl)

        self._loading_bar = QProgressBar()
        self._loading_bar.setRange(0, 0)
        self._loading_bar.setFixedWidth(280)
        load_lay.addWidget(self._loading_bar, 0, Qt.AlignmentFlag.AlignHCenter)
        load_lay.addStretch(1)
        self._content_stack.addWidget(self._loading_card)

        root.addWidget(self._content_stack, 1)

        # Footer action buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self._copy_url_btn = QPushButton(escape_btn_text(i18n.t("cloud.lookup_copy_url")))
        self._copy_url_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._copy_url_btn, "copy", "text_primary", size=14)
        self._copy_url_btn.setEnabled(False)
        self._copy_url_btn.clicked.connect(self._copy_selected_url)
        btn_row.addWidget(self._copy_url_btn)

        btn_row.addStretch(1)

        close_btn = QPushButton(escape_btn_text(i18n.t("common.close")))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(close_btn)

        self._pick_btn = QPushButton(escape_btn_text(i18n.t("cloud.lookup_pick_btn")))
        self._pick_btn.setProperty("variant", "primary")
        self._pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._pick_btn, "cloud_download", "accent_on", size=15)
        self._pick_btn.setEnabled(False)
        self._pick_btn.clicked.connect(self._confirm_choice)
        btn_row.addWidget(self._pick_btn)

        root.addLayout(btn_row)

        self._show_idle_state()
        self._query_input.setFocus()
        if initial_codename.strip():
            self.start_lookup()

    def done(self, result: int) -> None:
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
        """Refresh themed colors on table cells after a live Light/Dark switch."""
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

    def _set_chips(self, chips: List[Tuple[str, object]]) -> None:
        self._clear_chips()
        for label, cb in chips:
            btn = QPushButton(escape_btn_text(label))
            btn.setProperty("chip", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(cb)
            self._chips_layout.addWidget(btn)
        self._chips_container.setVisible(bool(chips))

    def _configure_empty_card(
        self,
        icon_name: str,
        badge_variant: str,
        icon_token: str,
        title: str,
        desc: str,
        primary: Optional[Tuple[str, str, object]] = None,
        secondary: Optional[Tuple[str, str, object]] = None,
        chips: Optional[List[Tuple[str, object]]] = None,
    ) -> None:
        set_dynamic_prop(self._empty_icon, "iconBadge", badge_variant)
        set_themed_pixmap(self._empty_icon, icon_name, icon_token, size=24)
        self._empty_title_lbl.setText(title)
        self._empty_desc_lbl.setText(desc)
        self._set_chips(chips or [])

        if primary is not None:
            p_text, p_icon, p_cb = primary
            self._empty_primary_action = p_cb
            self._empty_primary_btn.setText(escape_btn_text(p_text))
            set_themed_icon(self._empty_primary_btn, p_icon, "accent_on", size=14)
            self._empty_primary_btn.setVisible(True)
        else:
            self._empty_primary_action = None
            self._empty_primary_btn.setVisible(False)

        if secondary is not None:
            s_text, s_icon, s_cb = secondary
            self._empty_secondary_action = s_cb
            self._empty_secondary_btn.setText(escape_btn_text(s_text))
            set_themed_icon(self._empty_secondary_btn, s_icon, "text_primary", size=14)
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
        t = self.i18n.t
        example_codes = ["songyuan", "myron", "fuxi", "houji"]
        chips = [
            (code, lambda _chk=False, c=code: self._quick_search_codename(c))
            for code in example_codes
        ]
        self._configure_empty_card(
            icon_name="search",
            badge_variant="accent",
            icon_token="accent",
            title=t("cloud.lookup_idle_title"),
            desc=t("cloud.lookup_idle_desc"),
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
        """Reset region and source filters to All and refresh results immediately."""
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
        idx = self._region_combo.findData(region)
        self._source_combo.blockSignals(True)
        self._region_combo.blockSignals(True)
        try:
            self._source_combo.setCurrentIndex(0)
            if idx >= 0:
                self._region_combo.setCurrentIndex(idx)
            else:
                self._region_combo.setCurrentIndex(0)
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

        searching_txt = self.i18n.t("cloud.lookup_searching", code=query)
        self._status_lbl.setText(searching_txt)
        self._loading_title_lbl.setText(searching_txt)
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

    def _on_lookup_err(self, msg: str) -> None:
        t = self.i18n.t
        self._search_btn.setEnabled(True)
        self._has_searched = True
        self._last_error = msg
        self._entries = []
        self._filtered_entries = []
        self._pick_btn.setEnabled(False)
        self._copy_url_btn.setEnabled(False)
        self._status_lbl.setText(t("cloud.lookup_error", detail=msg))
        self._configure_empty_card(
            icon_name="x_circle",
            badge_variant="danger",
            icon_token="danger_fg",
            title=t("cloud.lookup_error_title"),
            desc=msg,
            primary=(t("cloud.lookup_retry_btn"), "refresh", self.start_lookup),
            secondary=(t("cloud.lookup_edit_query_btn"), "search", self._focus_query_input),
        )

    @staticmethod
    def _format_source_counts(entries: List[RomLookupEntry]) -> str:
        counts = Counter((e.source or "unknown") for e in entries)
        order = ("hyperos.fans", "xiaomirom.com", "XiaomiFirmwareUpdater")
        parts: List[str] = []
        for src in order:
            if counts.get(src):
                parts.append(f"{src}: {counts[src]}")
        for src, cnt in counts.items():
            if src not in order and cnt:
                parts.append(f"{src}: {cnt}")
        return ", ".join(parts) if parts else "—"

    @staticmethod
    def _source_fg_color(source: str) -> QColor:
        s = (source or "").lower()
        if s == "hyperos.fans":
            return QColor(T.info_fg)
        if s == "xiaomirom.com":
            return QColor(T.success_fg)
        return QColor(T.text_secondary)

    def _render_table_rows(self) -> None:
        self._table.setRowCount(len(self._filtered_entries))
        mono_font = QFont("Consolas", 9)
        src_font = QFont(self.font())
        src_font.setWeight(QFont.Weight.DemiBold)

        for row_idx, entry in enumerate(self._filtered_entries):
            reg_item = QTableWidgetItem(entry.region)
            reg_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            src_label = entry.source or "—"
            src_item = QTableWidgetItem(src_label)
            src_item.setFont(src_font)
            src_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            src_item.setForeground(self._source_fg_color(entry.source))
            src_item.setToolTip(f"{src_label}\n{entry.url}")

            ver_item = QTableWidgetItem(entry.version)
            ver_item.setFont(mono_font)
            ver_item.setForeground(QColor(T.accent_soft_fg))

            and_text = f"Android {entry.android_ver}" if entry.android_ver and entry.android_ver != "—" else "—"
            and_item = QTableWidgetItem(and_text)
            and_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            file_item = QTableWidgetItem(entry.filename)
            file_item.setFont(mono_font)
            file_item.setToolTip(entry.url)

            self._table.setItem(row_idx, 0, reg_item)
            self._table.setItem(row_idx, 1, src_item)
            self._table.setItem(row_idx, 2, ver_item)
            self._table.setItem(row_idx, 3, and_item)
            self._table.setItem(row_idx, 4, file_item)

    def _apply_region_filter(self) -> None:
        t = self.i18n.t
        reg_filter = str(self._region_combo.currentData() or "")
        src_filter = str(self._source_combo.currentData() or "")

        self._filtered_entries = [
            e
            for e in self._entries
            if (not reg_filter or e.region.lower() == reg_filter.lower())
            and (not src_filter or (e.source or "").lower() == src_filter.lower())
        ]
        self._render_table_rows()

        has_rows = len(self._filtered_entries) > 0
        self._pick_btn.setEnabled(has_rows)
        self._copy_url_btn.setEnabled(has_rows)

        if has_rows:
            self._content_stack.setCurrentIndex(self._PAGE_TABLE)
            self._table.selectRow(0)
            src_summary = self._format_source_counts(self._filtered_entries)
            if reg_filter or src_filter:
                filter_parts = [p for p in (reg_filter, src_filter) if p]
                self._status_lbl.setText(
                    t(
                        "cloud.lookup_found_filtered",
                        shown=len(self._filtered_entries),
                        total=len(self._entries),
                        filter_desc=" · ".join(filter_parts),
                        sources=src_summary,
                    )
                )
            else:
                self._status_lbl.setText(
                    t(
                        "cloud.lookup_found",
                        count=len(self._filtered_entries),
                        sources=src_summary,
                    )
                )
            return

        # 0 filtered rows — never leave a blank table!
        if not self._has_searched and not self._entries:
            self._show_idle_state()
            return

        query_disp = self._last_query or self._query_input.text().strip() or "—"

        if self._entries:
            # Entries exist in other regions and/or other sources!
            reg_counts = Counter(e.region for e in self._entries)
            ordered_regs = sorted(
                reg_counts.keys(),
                key=lambda r: (
                    CANONICAL_REGIONS.index(r) if r in CANONICAL_REGIONS else 99,
                    r,
                ),
            )
            regions_str = ", ".join(ordered_regs)
            sources_str = self._format_source_counts(self._entries)

            if reg_filter and not src_filter:
                title = t("cloud.lookup_empty_region_title", region=reg_filter, query=query_disp)
                desc = t(
                    "cloud.lookup_empty_region_desc",
                    total=len(self._entries),
                    regions=regions_str,
                )
                primary_label = t("cloud.lookup_show_all_regions")
            elif src_filter and not reg_filter:
                title = t("cloud.lookup_empty_filter_title", filter_desc=src_filter, query=query_disp)
                desc = t(
                    "cloud.lookup_empty_source_desc",
                    total=len(self._entries),
                    sources=sources_str,
                )
                primary_label = t("cloud.lookup_reset_filters")
            else:
                filter_desc = " · ".join(p for p in (reg_filter, src_filter) if p)
                title = t("cloud.lookup_empty_filter_title", filter_desc=filter_desc, query=query_disp)
                desc = t(
                    "cloud.lookup_empty_region_desc",
                    total=len(self._entries),
                    regions=regions_str,
                )
                primary_label = t("cloud.lookup_show_all_regions")

            region_chips = [
                (f"{r} ({reg_counts[r]})", lambda _chk=False, reg=r: self._select_region_filter(reg))
                for r in ordered_regs[:5]
            ]
            self._status_lbl.setText(t("cloud.lookup_empty"))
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
        else:
            # Truly 0 results across all sources
            self._status_lbl.setText(t("cloud.lookup_empty"))
            self._configure_empty_card(
                icon_name="search",
                badge_variant="neutral",
                icon_token="text_secondary",
                title=t("cloud.lookup_empty_none_title", query=query_disp),
                desc=t("cloud.lookup_empty_none_desc"),
                primary=(t("cloud.lookup_retry_btn"), "refresh", self.start_lookup),
                secondary=(t("cloud.lookup_edit_query_btn"), "search", self._focus_query_input),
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
        cb = QApplication.clipboard()
        if cb:
            cb.setText(entry.url)
        self._status_lbl.setText(self.i18n.t("common.copied") + f": {entry.url}")

    def _confirm_choice(self) -> None:
        entry = self._current_entry()
        if entry is None:
            return
        self.selected_entry = entry
        self.accept()


RomLookupDialog = XiaomiRomLookupDialog


class CloudExtractPage(QWidget):
    """Studio page for HTTP-Range cloud ROM / ZIP inspection and selective extraction."""

    open_in_quick_flash_requested = Signal(str)
    open_in_vendor_boot_requested = Signal(str)

    def __init__(
        self,
        i18n: I18nManager,
        device_store: Optional[DeviceStateStore] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.device_store = device_store
        self.setAcceptDrops(True)

        self._session: Optional[CloudSession] = None
        self._source_info: Optional[CloudSourceInfo] = None
        self._selection_map: Dict[int, bool] = {}
        self._status_map: Dict[int, Tuple[str, str]] = {}
        self._last_extracted_paths: List[Path] = []
        self._updating_table = False

        self._inspect_worker: Optional[CloudInspectWorker] = None
        self._extract_worker: Optional[CloudExtractWorker] = None

        self._build_ui()
        self.retranslate()

    # ------------------------------------------------------------------
    # UI Layout Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        top_widget = QWidget()
        top_lay = QVBoxLayout(top_widget)
        top_lay.setContentsMargins(0, 0, 0, 0)
        top_lay.setSpacing(10)

        # ================= 1. SOURCE & ROM LOOKUP PANEL =================
        src_panel = QFrame()
        src_panel.setProperty("panel", True)
        src_lay = QVBoxLayout(src_panel)
        src_lay.setContentsMargins(14, 12, 14, 12)
        src_lay.setSpacing(10)

        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(8)
        hdr_ic = QLabel()
        set_themed_pixmap(hdr_ic, "cloud_download", "accent", size=17)
        self._src_title_lbl = QLabel()
        self._src_title_lbl.setProperty("role", "sectionTitle")

        self._mode_pill = StatusPill("—", "neutral", "link")
        self._size_pill = StatusPill("—", "neutral", "hard_drive")
        self._size_pill.setVisible(False)
        self._patch_pill = StatusPill("—", "info", "shield_check")
        self._patch_pill.setVisible(False)

        hdr_row.addWidget(hdr_ic)
        hdr_row.addWidget(self._src_title_lbl, 1)
        hdr_row.addWidget(self._patch_pill)
        hdr_row.addWidget(self._size_pill)
        hdr_row.addWidget(self._mode_pill)
        src_lay.addLayout(hdr_row)

        # URL / Path input + quick action buttons
        url_row = QHBoxLayout()
        url_row.setSpacing(8)

        self._url_input = QLineEdit()
        self._url_input.setProperty("mono", True)
        self._url_input.returnPressed.connect(self.inspect_current_source)
        url_row.addWidget(self._url_input, 1)

        self._paste_btn = QPushButton()
        self._paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._paste_btn, "copy", "text_primary", size=14)
        self._paste_btn.clicked.connect(self._paste_and_inspect)
        url_row.addWidget(self._paste_btn)

        self._browse_file_btn = QPushButton()
        self._browse_file_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._browse_file_btn, "folder", "text_primary", size=14)
        self._browse_file_btn.clicked.connect(self._browse_local_archive)
        url_row.addWidget(self._browse_file_btn)

        self._lookup_btn = QPushButton()
        self._lookup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._lookup_btn, "search", "accent", size=14)
        self._lookup_btn.clicked.connect(self.open_rom_lookup_dialog)
        url_row.addWidget(self._lookup_btn)

        self._inspect_btn = QPushButton()
        self._inspect_btn.setProperty("variant", "primary")
        self._inspect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._inspect_btn, "play", "accent_on", size=13)
        self._inspect_btn.clicked.connect(self.inspect_current_source)
        url_row.addWidget(self._inspect_btn)

        src_lay.addLayout(url_row)

        self._src_hint_lbl = QLabel()
        self._src_hint_lbl.setProperty("role", "muted")
        self._src_hint_lbl.setWordWrap(True)
        src_lay.addWidget(self._src_hint_lbl)

        top_lay.addWidget(src_panel)

        self._err_banner = AlertBanner("danger", "", "")
        self._err_banner.setVisible(False)
        top_lay.addWidget(self._err_banner)

        # ================= 2. PARTITION / FILE TABLE PANEL =================
        tbl_panel = QFrame()
        tbl_panel.setProperty("panel", True)
        tbl_lay = QVBoxLayout(tbl_panel)
        tbl_lay.setContentsMargins(14, 12, 14, 12)
        tbl_lay.setSpacing(8)

        # Filter & Preset toolbar
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self._filter_input = QLineEdit()
        self._filter_input.setMaximumWidth(280)
        self._filter_input.textChanged.connect(self._populate_table)
        filter_row.addWidget(self._filter_input)

        self._sel_all_btn = QPushButton()
        self._sel_all_btn.setProperty("variant", "subtle")
        self._sel_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sel_all_btn.clicked.connect(lambda: self._set_visible_checked(True))
        filter_row.addWidget(self._sel_all_btn)

        self._sel_none_btn = QPushButton()
        self._sel_none_btn.setProperty("variant", "subtle")
        self._sel_none_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sel_none_btn.clicked.connect(self._clear_all_checked)
        filter_row.addWidget(self._sel_none_btn)

        self._meta_btn = QPushButton()
        self._meta_btn.setProperty("variant", "subtle")
        self._meta_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._meta_btn, "info", "info_fg", size=13)
        self._meta_btn.setEnabled(False)
        self._meta_btn.clicked.connect(self._show_metadata_dialog)
        filter_row.addWidget(self._meta_btn)

        filter_row.addStretch(1)

        self._sel_summary_lbl = QLabel()
        self._sel_summary_lbl.setProperty("role", "monoMuted")
        filter_row.addWidget(self._sel_summary_lbl)

        tbl_lay.addLayout(filter_row)

        # Checkable Table
        self._table = QTableWidget(0, 5)
        self._header_view = CheckableHeaderView(0, self._table)
        self._table.setHorizontalHeader(self._header_view)
        self._header_view.toggled_all.connect(self._on_master_header_toggled)

        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)

        self._header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(0, 74)
        self._header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

        self._table.itemChanged.connect(self._on_table_item_changed)
        self._table.cellClicked.connect(self._on_table_cell_clicked)
        tbl_lay.addWidget(self._table, 1)

        top_lay.addWidget(tbl_panel, 1)

        # ================= 3. OUTPUT, PROGRESS & HANDOFF PANEL =================
        act_panel = QFrame()
        act_panel.setProperty("panel", True)
        act_lay = QVBoxLayout(act_panel)
        act_lay.setContentsMargins(14, 10, 14, 12)
        act_lay.setSpacing(8)

        out_row = QHBoxLayout()
        out_row.setSpacing(8)

        self._out_lbl = QLabel()
        self._out_lbl.setProperty("role", "metaKey")
        out_row.addWidget(self._out_lbl)

        default_out = get_app_root() / "output" / "cloud_extracted"
        self._out_input = QLineEdit(str(default_out))
        self._out_input.setProperty("mono", True)
        out_row.addWidget(self._out_input, 1)

        self._browse_out_btn = QPushButton()
        self._browse_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._browse_out_btn, "folder", "text_primary", size=14)
        self._browse_out_btn.clicked.connect(self._browse_output_dir)
        out_row.addWidget(self._browse_out_btn)

        self._open_out_btn = QPushButton()
        self._open_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._open_out_btn, "external_link", "text_primary", size=14)
        self._open_out_btn.clicked.connect(self._open_output_dir)
        out_row.addWidget(self._open_out_btn)

        self._workers_lbl = QLabel()
        self._workers_lbl.setProperty("role", "metaKey")
        out_row.addWidget(self._workers_lbl)

        self._workers_spin = QSpinBox()
        self._workers_spin.setRange(1, 16)
        self._workers_spin.setValue(min(8, max(2, cpu_count())))
        out_row.addWidget(self._workers_spin)

        act_lay.addLayout(out_row)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 1000)
        self._progress_bar.setValue(0)
        act_lay.addWidget(self._progress_bar)

        run_row = QHBoxLayout()
        run_row.setSpacing(8)

        self._status_lbl = QLabel()
        self._status_lbl.setProperty("role", "secondary")
        run_row.addWidget(self._status_lbl, 1)

        self._send_quick_flash_btn = QPushButton()
        self._send_quick_flash_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._send_quick_flash_btn, "flash", "accent", size=14)
        self._send_quick_flash_btn.setVisible(False)
        self._send_quick_flash_btn.clicked.connect(self._handoff_to_quick_flash)
        run_row.addWidget(self._send_quick_flash_btn)

        self._send_vboot_btn = QPushButton()
        self._send_vboot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._send_vboot_btn, "shield_off", "info_fg", size=14)
        self._send_vboot_btn.setVisible(False)
        self._send_vboot_btn.clicked.connect(self._handoff_to_vendor_boot)
        run_row.addWidget(self._send_vboot_btn)

        self._cancel_btn = QPushButton()
        self._cancel_btn.setProperty("variant", "danger")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._cancel_btn, "square", "danger_btn_on", size=13)
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self.cancel_active_jobs)
        run_row.addWidget(self._cancel_btn)

        self._extract_btn = QPushButton()
        self._extract_btn.setProperty("variant", "primary")
        self._extract_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._extract_btn, "download", "accent_on", size=15)
        self._extract_btn.setEnabled(False)
        self._extract_btn.clicked.connect(self.start_extraction)
        run_row.addWidget(self._extract_btn)

        act_lay.addLayout(run_row)
        top_lay.addWidget(act_panel)

        # ================= 4. BOTTOM LOG CONSOLE =================
        self._log_console = LogConsole(self.i18n, "cloud.log_section")

        splitter.addWidget(top_widget)
        splitter.addWidget(self._log_console)
        splitter.setStretchFactor(0, 76)
        splitter.setStretchFactor(1, 24)
        root.addWidget(splitter, 1)

    # ------------------------------------------------------------------
    # Localization & Device Store Sync
    # ------------------------------------------------------------------

    def retranslate(self) -> None:
        t = self.i18n.t
        self._src_title_lbl.setText(t("cloud.source_section"))
        self._url_input.setPlaceholderText(t("cloud.url_placeholder"))
        self._paste_btn.setText(escape_btn_text(t("cloud.paste_btn")))
        self._browse_file_btn.setText(escape_btn_text(t("cloud.browse_file_btn")))
        self._lookup_btn.setText(escape_btn_text(t("cloud.lookup_btn")))
        self._inspect_btn.setText(escape_btn_text(t("cloud.inspect_btn")))
        self._src_hint_lbl.setText(t("cloud.source_hint"))

        self._filter_input.setPlaceholderText(t("cloud.filter_placeholder"))
        self._sel_all_btn.setText(escape_btn_text(t("convert.select_all")))
        self._sel_none_btn.setText(escape_btn_text(t("convert.select_none")))
        self._meta_btn.setText(escape_btn_text(t("cloud.metadata_btn")))

        self._table.setHorizontalHeaderLabels(
            [
                t("convert.col_use"),
                t("cloud.col_name"),
                t("cloud.col_orig_size"),
                t("cloud.col_comp_size"),
                t("cloud.col_status"),
            ]
        )

        self._out_lbl.setText(t("cloud.out_dir_label"))
        self._browse_out_btn.setText(escape_btn_text(t("common.browse")))
        self._open_out_btn.setText(escape_btn_text(t("common.open_folder")))
        self._workers_lbl.setText(t("cloud.workers_label"))
        self._cancel_btn.setText(escape_btn_text(t("common.cancel")))
        self._extract_btn.setText(escape_btn_text(t("cloud.extract_btn")))
        self._send_quick_flash_btn.setText(escape_btn_text(t("cloud.handoff_quick_flash")))
        self._send_vboot_btn.setText(escape_btn_text(t("cloud.handoff_vendor_boot")))

        self._log_console.retranslate()
        self._refresh_header_pills()
        self._populate_table()
        if not self.is_busy() and self._source_info is None:
            self._status_lbl.setText(t("cloud.status_idle"))

    def sync_from_device_store(self) -> None:
        pass

    def _connected_codename(self) -> str:
        if self.device_store and self.device_store.device_info:
            dev = self.device_store.device_info
            if dev.product:
                return dev.product.strip().lower()
        return ""

    # ------------------------------------------------------------------
    # Drag & Drop Support
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if not self.is_busy() and event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                if u.isLocalFile():
                    fp = Path(u.toLocalFile())
                    if fp.is_file() and fp.suffix.lower() in (".zip", ".bin", ".img"):
                        event.acceptProposedAction()
                        return
                elif u.scheme().lower() in ("http", "https"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if self.is_busy():
            event.ignore()
            return
        for u in event.mimeData().urls():
            if u.isLocalFile():
                self._url_input.setText(u.toLocalFile())
                self.inspect_current_source()
                event.acceptProposedAction()
                return
            if u.scheme().lower() in ("http", "https"):
                self._url_input.setText(u.toString())
                self.inspect_current_source()
                event.acceptProposedAction()
                return
        event.ignore()

    # ------------------------------------------------------------------
    # Source Actions & ROM Lookup
    # ------------------------------------------------------------------

    def _paste_and_inspect(self) -> None:
        if self.is_busy():
            return
        cb = QApplication.clipboard()
        if not cb:
            return
        txt = cb.text().strip()
        if txt:
            self._url_input.setText(txt)
            if txt.lower().startswith(("http://", "https://")) or Path(txt.strip('"')).is_file():
                self.inspect_current_source()

    def _browse_local_archive(self) -> None:
        if self.is_busy():
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.i18n.t("cloud.browse_file_btn"),
            "",
            "ROM / OTA Archive (*.zip *.bin *.img);;All Files (*.*)",
        )
        if file_path:
            self._url_input.setText(file_path)
            self.inspect_current_source()

    def _browse_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, self.i18n.t("cloud.out_dir_label"), self._out_input.text().strip()
        )
        if chosen:
            self._out_input.setText(chosen)

    def _open_output_dir(self) -> None:
        out_dir = Path(self._out_input.text().strip() or (get_app_root() / "output" / "cloud_extracted"))
        out_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_dir.resolve())))

    def open_rom_lookup_dialog(self) -> None:
        if self.is_busy():
            return
        dlg = XiaomiRomLookupDialog(
            self.i18n, initial_codename=self._connected_codename(), parent=self
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_entry is not None:
            entry = dlg.selected_entry
            self._url_input.setText(entry.url)
            base_out = get_app_root() / "output" / "cloud_extracted" / entry.filename.replace(".zip", "")
            self._out_input.setText(str(base_out))
            src_tag = f" · {entry.source}" if entry.source else ""
            self._log_console.append_log(
                "INFO",
                f"Selected ROM [{entry.region}{src_tag}] {entry.version} ({entry.filename})",
            )
            self.inspect_current_source()

    # ------------------------------------------------------------------
    # Inspect Remote URL / Local Archive
    # ------------------------------------------------------------------

    def is_busy(self) -> bool:
        return bool(
            (self._inspect_worker and self._inspect_worker.isRunning())
            or (self._extract_worker and self._extract_worker.isRunning())
        )

    def cancel_active_jobs(self) -> None:
        if self._extract_worker and self._extract_worker.isRunning():
            self._extract_worker.cancel()
            self._status_lbl.setText(self.i18n.t("cloud.status_cancelling"))
            self._log_console.append_log("WARN", self.i18n.t("cloud.status_cancelling"))

    def _set_controls_busy(self, busy: bool) -> None:
        self._inspect_btn.setEnabled(not busy)
        self._lookup_btn.setEnabled(not busy)
        self._paste_btn.setEnabled(not busy)
        self._browse_file_btn.setEnabled(not busy)
        self._url_input.setEnabled(not busy)
        self._sel_all_btn.setEnabled(not busy and self._source_info is not None)
        self._sel_none_btn.setEnabled(not busy and self._source_info is not None)
        self._header_view.set_check_enabled(not busy and self._source_info is not None)
        self._cancel_btn.setEnabled(busy and self._extract_worker is not None and self._extract_worker.isRunning())
        self._update_extract_btn_state()

    def _close_session(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None

    def inspect_current_source(self) -> None:
        src = self._url_input.text().strip().strip('"')
        if not src or self.is_busy():
            return

        self._err_banner.setVisible(False)
        self._send_quick_flash_btn.setVisible(False)
        self._send_vboot_btn.setVisible(False)
        self._close_session()
        self._source_info = None
        self._selection_map.clear()
        self._status_map.clear()
        self._table.setRowCount(0)
        self._progress_bar.setValue(0)
        set_dynamic_prop(self._progress_bar, "state", "")

        self._status_lbl.setText(self.i18n.t("cloud.status_inspecting"))
        self._log_console.append_log("INFO", f"{self.i18n.t('cloud.status_inspecting')} {src}")

        worker = CloudInspectWorker(src, parent=self)
        worker.finished_ok.connect(self._on_inspect_ok)
        worker.failed.connect(self._on_inspect_failed)
        self._inspect_worker = worker
        self._set_controls_busy(True)
        worker.start()

    def _on_inspect_ok(self, session: CloudSession, info: CloudSourceInfo) -> None:
        self._session = session
        self._source_info = info
        self._selection_map = {
            it.index: (info.mode == "direct") for it in info.items
        }
        self._status_map = {it.index: ("ready", "") for it in info.items}
        self._meta_btn.setEnabled(bool(info.metadata_text))

        self._refresh_header_pills()
        self._populate_table()
        self._set_controls_busy(False)

        meta_overhead = (
            f" ({self.i18n.t('cloud.meta_traffic', used=format_bytes(info.metadata_Read_bytes))})"
            if info.is_url and info.metadata_Read_bytes > 0
            else ""
        )
        msg = self.i18n.t("cloud.status_inspected", count=len(info.items)) + meta_overhead
        self._status_lbl.setText(msg)
        self._log_console.append_log("OK", msg)

    def _on_inspect_failed(self, detail: str) -> None:
        self._set_controls_busy(False)
        self._refresh_header_pills()
        self._err_banner.set_content("danger", self.i18n.t("cloud.err_inspect_title"), detail)
        self._err_banner.setVisible(True)
        self._status_lbl.setText(self.i18n.t("common.error"))
        self._log_console.append_log("ERROR", detail)

    def _refresh_header_pills(self) -> None:
        t = self.i18n.t
        if self._source_info is None:
            self._mode_pill.set_state(t("cloud.pill_no_source"), "neutral", "link")
            self._size_pill.setVisible(False)
            self._patch_pill.setVisible(False)
            return

        info = self._source_info
        mode_labels = {
            "zip_payload": t("cloud.mode_zip_payload"),
            "payload": t("cloud.mode_payload"),
            "zip": t("cloud.mode_zip"),
            "direct": t("cloud.mode_direct"),
        }
        self._mode_pill.set_state(mode_labels.get(info.mode, info.mode), "accent", "cloud_download")
        self._size_pill.set_state(format_bytes(info.total_size), "success", "hard_drive")
        self._size_pill.setVisible(True)

        if info.security_patch:
            self._patch_pill.set_state(info.security_patch, "info", "shield_check")
            self._patch_pill.setVisible(True)
        else:
            self._patch_pill.setVisible(False)

    # ------------------------------------------------------------------
    # Table Population & Checkbox Selection Logic
    # ------------------------------------------------------------------

    def _format_row_status(self, code: str, detail: str) -> Tuple[str, str]:
        t = self.i18n.t
        mapping = {
            "ready": (t("common.ready"), T.text_muted),
            "downloading": (t("cloud.row_downloading"), T.info_fg),
            "done": (t("common.success"), T.success_fg),
            "done_sha_ok": (t("cloud.row_sha_ok"), T.success_fg),
            "done_sha_warn": (t("cloud.row_sha_warn"), T.warning_fg),
            "cancelled": (t("cloud.row_cancelled"), T.warning_fg),
            "error": (f"{t('common.error')}: {detail}" if detail else t("common.error"), T.danger_fg),
        }
        return mapping.get(code, (code, T.text_secondary))

    def _populate_table(self) -> None:
        self._updating_table = True
        try:
            if self._source_info is None:
                self._table.setRowCount(0)
                self._header_view.set_check_state(Qt.CheckState.Unchecked)
                self._update_selection_summary()
                return

            kw = self._filter_input.text().strip().lower()
            visible_items = [
                it for it in self._source_info.items if not kw or kw in it.name.lower()
            ]
            self._table.setRowCount(len(visible_items))
            mono_font = QFont("Consolas", 9)

            for r_idx, it in enumerate(visible_items):
                chk_item = QTableWidgetItem()
                chk_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                chk_item.setData(Qt.ItemDataRole.UserRole, it.index)
                chk_item.setCheckState(
                    Qt.CheckState.Checked
                    if self._selection_map.get(it.index, False)
                    else Qt.CheckState.Unchecked
                )

                name_item = QTableWidgetItem(it.name)
                name_item.setFont(mono_font)

                orig_item = QTableWidgetItem(format_bytes(it.orig_size))
                orig_item.setFont(mono_font)
                orig_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                comp_item = QTableWidgetItem(format_bytes(it.comp_size))
                comp_item.setFont(mono_font)
                comp_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                comp_item.setForeground(QColor(T.text_secondary))

                st_code, st_detail = self._status_map.get(it.index, ("ready", ""))
                st_text, st_color = self._format_row_status(st_code, st_detail)
                st_item = QTableWidgetItem(st_text)
                st_item.setForeground(QColor(st_color))

                self._table.setItem(r_idx, 0, chk_item)
                self._table.setItem(r_idx, 1, name_item)
                self._table.setItem(r_idx, 2, orig_item)
                self._table.setItem(r_idx, 3, comp_item)
                self._table.setItem(r_idx, 4, st_item)

            self._sync_header_check_state()
            self._update_selection_summary()
        finally:
            self._updating_table = False

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_table or item.column() != 0:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(idx, int):
            self._selection_map[idx] = item.checkState() == Qt.CheckState.Checked
            self._sync_header_check_state()
            self._update_selection_summary()

    def _on_table_cell_clicked(self, row: int, col: int) -> None:
        if self.is_busy() or col == 0:
            return
        chk_item = self._table.item(row, 0)
        if chk_item is not None:
            new_state = (
                Qt.CheckState.Unchecked
                if chk_item.checkState() == Qt.CheckState.Checked
                else Qt.CheckState.Checked
            )
            chk_item.setCheckState(new_state)

    def _on_master_header_toggled(self, checked: bool) -> None:
        if self.is_busy():
            return
        self._set_visible_checked(checked)

    def _set_visible_checked(self, checked: bool) -> None:
        if self.is_busy() or self._source_info is None:
            return
        for row in range(self._table.rowCount()):
            chk_item = self._table.item(row, 0)
            if chk_item is not None:
                idx = chk_item.data(Qt.ItemDataRole.UserRole)
                if isinstance(idx, int):
                    self._selection_map[idx] = checked
        self._populate_table()

    def _clear_all_checked(self) -> None:
        if self.is_busy() or self._source_info is None:
            return
        for k in list(self._selection_map.keys()):
            self._selection_map[k] = False
        self._populate_table()

    def _sync_header_check_state(self) -> None:
        if self._source_info is None or not self._source_info.items:
            self._header_view.set_check_state(Qt.CheckState.Unchecked)
            return
        total = len(self._source_info.items)
        sel = sum(1 for v in self._selection_map.values() if v)
        if sel == 0:
            self._header_view.set_check_state(Qt.CheckState.Unchecked)
        elif sel == total:
            self._header_view.set_check_state(Qt.CheckState.Checked)
        else:
            self._header_view.set_check_state(Qt.CheckState.PartiallyChecked)

    def _update_selection_summary(self) -> None:
        if self._source_info is None:
            self._sel_summary_lbl.setText("")
            self._update_extract_btn_state()
            return
        selected = [it for it in self._source_info.items if self._selection_map.get(it.index, False)]
        dl_bytes = sum(it.comp_size for it in selected)
        orig_bytes = sum(it.orig_size for it in selected)
        self._sel_summary_lbl.setText(
            self.i18n.t(
                "cloud.selection_summary",
                selected=len(selected),
                total=len(self._source_info.items),
                dl=format_bytes(dl_bytes),
                orig=format_bytes(orig_bytes),
            )
        )
        self._update_extract_btn_state()

    def _update_extract_btn_state(self) -> None:
        has_sel = any(self._selection_map.values())
        self._extract_btn.setEnabled((not self.is_busy()) and self._session is not None and has_sel)

    def _show_metadata_dialog(self) -> None:
        if self._source_info is None or not self._source_info.metadata_text:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(self.i18n.t("cloud.metadata_btn"))
        dlg.resize(640, 400)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(14, 14, 14, 14)
        box = QPlainTextEdit()
        box.setObjectName("LogConsole")
        box.setReadOnly(True)
        box.setPlainText(self._source_info.metadata_text)
        lay.addWidget(box, 1)
        close_btn = QPushButton(escape_btn_text(self.i18n.t("common.close")))
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    # ------------------------------------------------------------------
    # Parallel HTTP-Range Extraction & Studio Tab Handoff
    # ------------------------------------------------------------------

    def start_extraction(self) -> None:
        if self.is_busy() or self._session is None or self._source_info is None:
            return
        chosen = [it for it in self._source_info.items if self._selection_map.get(it.index, False)]
        if not chosen:
            return

        out_dir = Path(self._out_input.text().strip() or (get_app_root() / "output" / "cloud_extracted"))
        workers = int(self._workers_spin.value())

        self._err_banner.setVisible(False)
        self._send_quick_flash_btn.setVisible(False)
        self._send_vboot_btn.setVisible(False)
        self._progress_bar.setValue(0)
        set_dynamic_prop(self._progress_bar, "state", "")

        self._log_console.append_log(
            "INFO",
            self.i18n.t("cloud.log_extract_start", count=len(chosen), out=str(out_dir)),
        )

        worker = CloudExtractWorker(
            session=self._session,
            items=chosen,
            output_dir=out_dir,
            workers=workers,
            parent=self,
        )
        worker.progress_changed.connect(self._on_extract_progress)
        worker.item_status_changed.connect(self._on_item_status_changed)
        worker.log_message.connect(self._log_console.append_log)
        worker.finished_summary.connect(self._on_extract_finished)
        self._extract_worker = worker
        self._set_controls_busy(True)
        worker.start()

    def _on_extract_progress(
        self, pct: float, speed_bps: float, done_bytes: int, total_bytes: int, label: str
    ) -> None:
        self._progress_bar.setValue(int(max(0.0, min(100.0, pct)) * 10))
        self._status_lbl.setText(
            self.i18n.t(
                "cloud.status_extracting",
                name=label,
                pct=f"{pct:.1f}",
                done=format_bytes(done_bytes),
                total=format_bytes(total_bytes),
                speed=format_bytes(int(speed_bps)),
            )
        )

    def _on_item_status_changed(self, item_index: int, status_code: str, detail: str) -> None:
        self._status_map[item_index] = (status_code, detail)
        st_text, st_color = self._format_row_status(status_code, detail)
        for row in range(self._table.rowCount()):
            chk = self._table.item(row, 0)
            if chk and chk.data(Qt.ItemDataRole.UserRole) == item_index:
                st_item = self._table.item(row, 4)
                if st_item is not None:
                    st_item.setText(st_text)
                    st_item.setForeground(QColor(st_color))
                break

    def _on_extract_finished(self, summary: CloudExtractSummary) -> None:
        self._extract_worker = None
        self._set_controls_busy(False)
        self._last_extracted_paths = summary.extracted_paths

        if summary.cancelled:
            set_dynamic_prop(self._progress_bar, "state", "danger")
            msg = self.i18n.t("cloud.status_cancelled", ok=summary.succeeded, total=summary.total)
            self._status_lbl.setText(msg)
            self._log_console.append_log("WARN", msg)
            return

        self._progress_bar.setValue(1000)
        set_dynamic_prop(self._progress_bar, "state", "success" if summary.succeeded == summary.total else "danger")

        saved_note = ""
        if summary.downloaded_bytes > 0 and summary.source_total_bytes > summary.downloaded_bytes:
            saved_bytes = summary.source_total_bytes - summary.downloaded_bytes
            saved_note = " · " + self.i18n.t(
                "cloud.bandwidth_saved",
                used=format_bytes(summary.downloaded_bytes),
                saved=format_bytes(saved_bytes),
            )

        msg = (
            self.i18n.t(
                "cloud.status_done",
                ok=summary.succeeded,
                total=summary.total,
                sec=f"{summary.elapsed_sec:.1f}",
            )
            + saved_note
        )
        self._status_lbl.setText(msg)
        self._log_console.append_log("OK", msg)

        # Reveal 1-click Studio handoff buttons when relevant .img files were extracted
        img_paths = [p for p in summary.extracted_paths if p.is_file() and p.suffix.lower() == ".img"]
        vboot_paths = [p for p in img_paths if p.name.lower() == "vendor_boot.img"]
        self._send_quick_flash_btn.setVisible(len(img_paths) > 0)
        self._send_vboot_btn.setVisible(len(vboot_paths) > 0)

    def _handoff_to_quick_flash(self) -> None:
        imgs = [p for p in self._last_extracted_paths if p.is_file() and p.suffix.lower() == ".img"]
        if imgs:
            # Prefer boot.img / init_boot.img if among extracted files
            preferred = next(
                (p for p in imgs if p.name.lower() in ("boot.img", "init_boot.img", "vendor_boot.img")),
                imgs[0],
            )
            self.open_in_quick_flash_requested.emit(str(preferred))

    def _handoff_to_vendor_boot(self) -> None:
        vboot = next(
            (p for p in self._last_extracted_paths if p.is_file() and p.name.lower() == "vendor_boot.img"),
            None,
        )
        if vboot is not None:
            self.open_in_vendor_boot_requested.emit(str(vboot))
