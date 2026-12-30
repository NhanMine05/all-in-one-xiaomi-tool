"""Bộ dựng giao diện (panel builders) cho trang Chuyển đổi ROM (`ConvertPage`).

Tách riêng phần khởi tạo layout/widget khỏi `ui/convert_page.py` để giữ logic điều phối
và trạng thái gọn gàng, dễ đọc, đồng thời giữ nguyên 100% tên thuộc tính widget trên
`ConvertPage` để tương thích tuyệt đối với test và các trang khác.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from core.models import (
    ArchiveFormat,
    DEFAULT_SUPER_METADATA_SIZE,
    DEFAULT_SUPER_METADATA_SLOTS,
)
from ui.theme import apply_card_shadow
from ui.widgets import (
    AlertBanner,
    CheckableHeaderView,
    LogConsole,
    PartitionStorageBar,
    PipelineStepper,
    RomDropZone,
    StatusPill,
    WrappedCheckBox,
    set_themed_icon,
    set_themed_pixmap,
)

if TYPE_CHECKING:
    from ui.convert_page import ConvertPage

DEFAULT_DYNAMIC_GROUP_NAME = "qti_dynamic_partitions"
PARTITION_TABLE_ROW_HEIGHT = 32
PARTITION_COL_WIDTHS = (78, None, 146, 98)  # Cột 1 (tên phân vùng) giãn tự động
LEFT_PANEL_STRETCH = 56
RIGHT_PANEL_STRETCH = 44
OPTIONS_AREA_STRETCH = 73
EXECUTION_AREA_STRETCH = 27

# Cấu hình 6 ô metadata ROM: (khóa, hàng, cột, dùng font monospace)
METADATA_FIELD_SPECS = (
    ("codename", 0, 0, True),
    ("version", 0, 1, True),
    ("android", 0, 2, False),
    ("patch", 1, 0, True),
    ("group", 1, 1, True),
    ("vab", 1, 2, False),
)


def build_convert_page_layout(page: ConvertPage) -> None:
    """Dựng toàn bộ bố cục 2 cột (trái: ROM & phân vùng, phải: cấu hình & log)."""
    root_layout = QVBoxLayout(page)
    root_layout.setContentsMargins(16, 14, 16, 14)
    root_layout.setSpacing(12)

    main_splitter = QSplitter(Qt.Orientation.Horizontal)
    main_splitter.setChildrenCollapsible(False)

    left_area = _build_left_work_area(page)
    right_area = _build_right_work_area(page)

    main_splitter.addWidget(left_area)
    main_splitter.addWidget(right_area)
    main_splitter.setStretchFactor(0, LEFT_PANEL_STRETCH)
    main_splitter.setStretchFactor(1, RIGHT_PANEL_STRETCH)

    root_layout.addWidget(main_splitter, 1)


def _build_left_work_area(page: ConvertPage) -> QWidget:
    """Dựng cột trái: vùng kéo-thả ROM, banner cảnh báo, metadata và bảng phân vùng."""
    left_widget = QWidget()
    left_layout = QVBoxLayout(left_widget)
    left_layout.setContentsMargins(0, 0, 4, 0)
    left_layout.setSpacing(10)

    page._drop_zone = RomDropZone(page.i18n)
    page._drop_zone.file_selected.connect(page.load_rom_zip)
    left_layout.addWidget(page._drop_zone)

    # Banner cảnh báo lệch codename giữa máy đang cắm và file ROM (ẩn mặc định)
    page._mismatch_banner = AlertBanner("warning", "", "")
    page._mismatch_banner.setVisible(False)
    left_layout.addWidget(page._mismatch_banner)

    # Banner báo lỗi ROM trực tiếp (thiếu payload.bin hoặc thiếu tool giải nén)
    page._error_banner = AlertBanner("danger", "", "")
    page._error_banner.setVisible(False)
    left_layout.addWidget(page._error_banner)

    left_layout.addWidget(_build_metadata_panel(page))
    left_layout.addWidget(_build_partitions_panel(page), 1)
    return left_widget


def _build_metadata_panel(page: ConvertPage) -> QFrame:
    """Dựng thẻ hiển thị thông tin tổng quan của Recovery ROM sau khi phân tích."""
    page._meta_panel = QFrame()
    page._meta_panel.setProperty("panel", True)
    apply_card_shadow(page._meta_panel, blur=16, y_offset=4)

    panel_layout = QVBoxLayout(page._meta_panel)
    panel_layout.setContentsMargins(16, 14, 16, 14)
    panel_layout.setSpacing(10)

    header_row = QHBoxLayout()
    meta_icon = QLabel()
    set_themed_pixmap(meta_icon, "layers", "accent", size=16)
    page._meta_title_lbl = QLabel()
    page._meta_title_lbl.setProperty("role", "sectionTitle")
    page._region_pill = StatusPill("", "info", "info")
    page._region_pill.setVisible(False)
    page._inspect_pill = StatusPill("", "neutral", "info")
    page._inspect_pill.setVisible(False)
    header_row.addWidget(meta_icon)
    header_row.addWidget(page._meta_title_lbl, 1)
    header_row.addWidget(page._region_pill)
    header_row.addWidget(page._inspect_pill)
    panel_layout.addLayout(header_row)

    meta_grid = QGridLayout()
    meta_grid.setHorizontalSpacing(18)
    meta_grid.setVerticalSpacing(8)

    page._meta_keys = {}
    page._meta_vals = {}
    for field_key, row_idx, col_idx, is_mono in METADATA_FIELD_SPECS:
        cell_layout = QVBoxLayout()
        cell_layout.setSpacing(2)
        key_label = QLabel()
        key_label.setProperty("role", "metaKey")
        value_label = QLabel("—")
        value_label.setProperty("role", "mono" if is_mono else "metaVal")
        value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        cell_layout.addWidget(key_label)
        cell_layout.addWidget(value_label)
        meta_grid.addLayout(cell_layout, row_idx, col_idx)
        page._meta_keys[field_key] = key_label
        page._meta_vals[field_key] = value_label

    meta_grid.setColumnStretch(0, 1)
    meta_grid.setColumnStretch(1, 2)
    meta_grid.setColumnStretch(2, 1)
    panel_layout.addLayout(meta_grid)
    return page._meta_panel


def _build_partitions_panel(page: ConvertPage) -> QFrame:
    """Dựng thẻ chọn phân vùng kèm ô lọc, thanh dung lượng super và bảng checkbox 3 trạng thái."""
    page._parts_panel = QFrame()
    page._parts_panel.setProperty("panel", True)
    panel_layout = QVBoxLayout(page._parts_panel)
    panel_layout.setContentsMargins(14, 12, 14, 12)
    panel_layout.setSpacing(8)

    # Tiêu đề + nút chọn nhanh chỉ các phân vùng logical
    header_row = QHBoxLayout()
    header_row.setSpacing(8)
    page._parts_title_lbl = QLabel()
    page._parts_title_lbl.setProperty("role", "sectionTitle")

    page._sel_logical_btn = QPushButton()
    page._sel_logical_btn.setProperty("variant", "subtle")
    page._sel_logical_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page._sel_logical_btn.clicked.connect(page._select_logical_only)

    header_row.addWidget(page._parts_title_lbl, 1)
    header_row.addWidget(page._sel_logical_btn)
    panel_layout.addLayout(header_row)

    # Thanh tìm kiếm + các chip lọc loại phân vùng
    filter_row = QHBoxLayout()
    filter_row.setSpacing(6)
    page._search_input = QLineEdit()
    page._search_input.setClearButtonEnabled(True)
    page._search_input.textChanged.connect(page._refresh_table_visibility)

    page._chip_all = QPushButton()
    page._chip_logical = QPushButton()
    page._chip_physical = QPushButton()
    for chip_button, filter_mode in (
        (page._chip_all, "all"),
        (page._chip_logical, "logical"),
        (page._chip_physical, "physical"),
    ):
        chip_button.setProperty("chip", True)
        chip_button.setCursor(Qt.CursorShape.PointingHandCursor)
        chip_button.clicked.connect(
            lambda _checked=False, mode=filter_mode: page._set_filter_mode(mode)
        )

    filter_row.addWidget(page._search_input, 1)
    filter_row.addWidget(page._chip_all)
    filter_row.addWidget(page._chip_logical)
    filter_row.addWidget(page._chip_physical)
    panel_layout.addLayout(filter_row)

    # Thông báo khi phải dùng danh sách phân vùng logical dự phòng (không có dynamic_partitions_info.txt)
    page._fallback_lbl = QLabel()
    page._fallback_lbl.setProperty("role", "warning")
    page._fallback_lbl.setWordWrap(True)
    page._fallback_lbl.setVisible(False)
    panel_layout.addWidget(page._fallback_lbl)

    # Thanh phân bổ dung lượng phân vùng & giới hạn super.img
    page._storage_bar = PartitionStorageBar()
    page._storage_summary_lbl = QLabel()
    page._storage_summary_lbl.setProperty("role", "monoMuted")
    page._storage_summary_lbl.setWordWrap(True)
    page._super_budget_lbl = QLabel()
    page._super_budget_lbl.setProperty("role", "monoMuted")
    page._super_budget_lbl.setVisible(False)

    page._sel_all_btn = QPushButton()
    page._sel_all_btn.setProperty("variant", "subtle")
    page._sel_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page._sel_all_btn.clicked.connect(page._select_all_partitions)

    page._sel_none_btn = QPushButton()
    page._sel_none_btn.setProperty("variant", "subtle")
    page._sel_none_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page._sel_none_btn.clicked.connect(page._select_no_partitions)

    summary_column = QVBoxLayout()
    summary_column.setContentsMargins(0, 0, 0, 0)
    summary_column.setSpacing(2)
    summary_column.addWidget(page._storage_summary_lbl)
    summary_column.addWidget(page._super_budget_lbl)

    bar_meta_row = QHBoxLayout()
    bar_meta_row.setSpacing(6)
    bar_meta_row.addLayout(summary_column, 1)
    bar_meta_row.addWidget(page._sel_all_btn, 0, Qt.AlignmentFlag.AlignVCenter)
    bar_meta_row.addWidget(page._sel_none_btn, 0, Qt.AlignmentFlag.AlignVCenter)
    panel_layout.addWidget(page._storage_bar)
    panel_layout.addLayout(bar_meta_row)

    # Bảng phân vùng với checkbox tổng 3 trạng thái ở header cột 0
    page._table = QTableWidget(0, 4)
    page._table.setAlternatingRowColors(True)
    page._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    page._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    page._table.verticalHeader().setVisible(False)
    page._table.verticalHeader().setDefaultSectionSize(PARTITION_TABLE_ROW_HEIGHT)
    page._table.setShowGrid(False)
    page._table.itemChanged.connect(page._on_table_item_changed)

    page._header_view = CheckableHeaderView(0, page._table)
    page._header_view.toggled_all.connect(page._on_header_toggle_all)
    page._table.setHorizontalHeader(page._header_view)

    for col_idx, fixed_width in enumerate(PARTITION_COL_WIDTHS):
        if fixed_width is None:
            page._header_view.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Stretch)
        else:
            page._header_view.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Fixed)
            page._table.setColumnWidth(col_idx, fixed_width)

    panel_layout.addWidget(page._table, 1)
    return page._parts_panel


def _build_right_work_area(page: ConvertPage) -> QSplitter:
    """Dựng cột phải chia dọc: cấu hình + thanh CTA ghim cố định ở trên, tiến trình & log ở dưới."""
    right_splitter = QSplitter(Qt.Orientation.Vertical)
    right_splitter.setChildrenCollapsible(False)

    options_scroll = QScrollArea()
    options_scroll.setWidgetResizable(True)
    options_scroll.setFrameShape(QFrame.Shape.NoFrame)
    options_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    options_container = QWidget()
    options_container.setMinimumWidth(0)
    options_layout = QVBoxLayout(options_container)
    options_layout.setContentsMargins(4, 0, 4, 0)
    options_layout.setSpacing(10)
    options_layout.addWidget(_build_mode_panel(page))
    options_layout.addWidget(_build_output_panel(page))
    options_layout.addStretch(1)
    options_scroll.setWidget(options_container)

    # Ghim thanh nút hành động ngay dưới vùng cuộn cấu hình để nút Bắt đầu luôn hiển thị
    top_right_column = QWidget()
    top_right_layout = QVBoxLayout(top_right_column)
    top_right_layout.setContentsMargins(0, 0, 0, 0)
    top_right_layout.setSpacing(8)
    top_right_layout.addWidget(options_scroll, 1)
    top_right_layout.addWidget(_build_cta_bar(page))

    right_splitter.addWidget(top_right_column)
    right_splitter.addWidget(_build_execution_panel(page))
    right_splitter.setStretchFactor(0, OPTIONS_AREA_STRETCH)
    right_splitter.setStretchFactor(1, EXECUTION_AREA_STRETCH)
    return right_splitter


def _build_mode_panel(page: ConvertPage) -> QFrame:
    """Dựng thẻ chọn chế độ xuất ROM (Hybrid Fastbootd / MiFlash super.img) và tham số lpmake."""
    mode_panel = QFrame()
    mode_panel.setProperty("panel", True)
    mode_layout = QVBoxLayout(mode_panel)
    mode_layout.setContentsMargins(12, 10, 12, 10)
    mode_layout.setSpacing(6)

    page._mode_section_lbl = QLabel()
    page._mode_section_lbl.setProperty("role", "sectionTitle")
    mode_layout.addWidget(page._mode_section_lbl)

    # Thẻ chế độ Hybrid Fastbootd (mặc định)
    page._hybrid_card, page._radio_hybrid, page._hybrid_badge, page._hybrid_desc_lbl = (
        _create_mode_option_card(badge_tone="accent", checked=True)
    )
    # Thẻ chế độ MiFlash super.img
    page._super_card, page._radio_super, page._super_badge, page._super_desc_lbl = (
        _create_mode_option_card(badge_tone="info", checked=False)
    )

    page._mode_group = QButtonGroup(page)
    page._mode_group.setExclusive(True)
    page._mode_group.addButton(page._radio_hybrid)
    page._mode_group.addButton(page._radio_super)

    page._radio_hybrid.toggled.connect(page._on_mode_changed)
    page._radio_super.toggled.connect(page._on_mode_changed)

    mode_layout.addWidget(page._hybrid_card)
    mode_layout.addWidget(page._super_card)
    mode_layout.addWidget(_build_super_params_box(page))
    return mode_panel


def _create_mode_option_card(
    badge_tone: str, checked: bool
) -> tuple[QFrame, QRadioButton, StatusPill, QLabel]:
    """Tạo một thẻ lựa chọn chế độ có thể bấm vào toàn thẻ để chọn radio tương ứng."""
    card = QFrame()
    card.setProperty("modeOption", True)
    card.setCursor(Qt.CursorShape.PointingHandCursor)

    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(10, 7, 10, 7)
    card_layout.setSpacing(3)

    top_row = QHBoxLayout()
    radio = QRadioButton()
    radio.setChecked(checked)
    radio.setStyleSheet("font-weight: 600;")
    badge = StatusPill("", badge_tone)
    top_row.addWidget(radio, 1)
    top_row.addWidget(badge)

    desc_label = QLabel()
    desc_label.setProperty("role", "secondary")
    desc_label.setWordWrap(True)

    card_layout.addLayout(top_row)
    card_layout.addWidget(desc_label)
    card.mousePressEvent = lambda _event: radio.setChecked(True)
    return card, radio, badge, desc_label


def _build_super_params_box(page: ConvertPage) -> QWidget:
    """Dựng cụm tham số lpmake (ẩn mặc định, chỉ mở khi chọn chế độ MiFlash super.img)."""
    page._super_params_box = QWidget()
    page._super_params_box.setVisible(False)
    params_layout = QGridLayout(page._super_params_box)
    params_layout.setContentsMargins(2, 8, 2, 2)
    params_layout.setHorizontalSpacing(10)
    params_layout.setVerticalSpacing(6)

    divider = QFrame()
    divider.setProperty("divider", "horizontal")
    params_layout.addWidget(divider, 0, 0, 1, 2)

    page._sp_header_lbl = QLabel()
    page._sp_header_lbl.setProperty("role", "sectionTitle")
    page._fill_device_btn = QPushButton()
    page._fill_device_btn.setProperty("variant", "subtle")
    page._fill_device_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    set_themed_icon(page._fill_device_btn, "smartphone", "accent", size=14)
    page._fill_device_btn.clicked.connect(page._on_fill_from_device_clicked)

    header_row = QHBoxLayout()
    header_row.addWidget(page._sp_header_lbl, 1)
    header_row.addWidget(page._fill_device_btn)
    params_layout.addLayout(header_row, 1, 0, 1, 2)

    page._super_size_lbl = QLabel()
    page._super_size_lbl.setProperty("role", "metaKey")
    page._super_size_input = QLineEdit()
    page._super_size_input.setProperty("mono", True)
    page._super_size_input.setMinimumWidth(0)
    page._super_size_input.textChanged.connect(page._on_super_size_changed)

    page._super_size_err_lbl = QLabel()
    page._super_size_err_lbl.setWordWrap(True)
    page._super_size_err_lbl.setProperty("role", "danger")
    page._super_size_err_lbl.setVisible(False)

    page._group_name_lbl = QLabel()
    page._group_name_lbl.setProperty("role", "metaKey")
    page._group_name_input = QLineEdit(DEFAULT_DYNAMIC_GROUP_NAME)
    page._group_name_input.setProperty("mono", True)
    page._group_name_input.setMinimumWidth(0)

    page._group_size_lbl = QLabel()
    page._group_size_lbl.setProperty("role", "metaKey")
    page._group_size_input = QLineEdit()
    page._group_size_input.setProperty("mono", True)
    page._group_size_input.setMinimumWidth(0)
    page._group_size_input.textChanged.connect(page._update_storage_and_budget)

    page._slots_lbl = QLabel()
    page._slots_lbl.setProperty("role", "metaKey")
    page._slots_spin = QSpinBox()
    page._slots_spin.setRange(1, 2)
    page._slots_spin.setValue(DEFAULT_SUPER_METADATA_SLOTS)

    page._meta_size_lbl = QLabel()
    page._meta_size_lbl.setProperty("role", "metaKey")
    page._meta_size_input = QLineEdit(str(DEFAULT_SUPER_METADATA_SIZE))
    page._meta_size_input.setProperty("mono", True)
    page._meta_size_input.setMinimumWidth(0)

    page._cleanup_logical_chk = WrappedCheckBox()
    page._cleanup_logical_chk.setChecked(
        page.config_store.settings.cleanup_logical_after_super
    )

    params_layout.addWidget(page._super_size_lbl, 2, 0, 1, 2)
    params_layout.addWidget(page._super_size_input, 3, 0, 1, 2)
    params_layout.addWidget(page._super_size_err_lbl, 4, 0, 1, 2)
    params_layout.addWidget(page._group_name_lbl, 5, 0)
    params_layout.addWidget(page._group_size_lbl, 5, 1)
    params_layout.addWidget(page._group_name_input, 6, 0)
    params_layout.addWidget(page._group_size_input, 6, 1)
    params_layout.addWidget(page._slots_lbl, 7, 0)
    params_layout.addWidget(page._meta_size_lbl, 7, 1)
    params_layout.addWidget(page._slots_spin, 8, 0)
    params_layout.addWidget(page._meta_size_input, 8, 1)
    params_layout.addWidget(page._cleanup_logical_chk, 9, 0, 1, 2)
    params_layout.setColumnStretch(0, 1)
    params_layout.setColumnStretch(1, 1)
    return page._super_params_box


def _build_output_panel(page: ConvertPage) -> QFrame:
    """Dựng thẻ thư mục xuất, chỉ báo dung lượng ổ đĩa, định dạng nén và cam kết không khóa BL."""
    output_panel = QFrame()
    output_panel.setProperty("panel", True)
    output_layout = QVBoxLayout(output_panel)
    output_layout.setContentsMargins(14, 10, 14, 10)
    output_layout.setSpacing(7)

    page._out_section_lbl = QLabel()
    page._out_section_lbl.setProperty("role", "sectionTitle")
    output_layout.addWidget(page._out_section_lbl)

    page._out_dir_lbl = QLabel()
    page._out_dir_lbl.setProperty("role", "metaKey")
    output_dir_row = QHBoxLayout()
    output_dir_row.setSpacing(8)
    page._out_dir_input = QLineEdit(page.config_store.settings.default_output_dir)
    page._out_dir_input.setProperty("mono", True)
    page._out_dir_input.textChanged.connect(page._update_disk_space_indicator)
    page._out_browse_btn = QPushButton()
    page._out_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    set_themed_icon(page._out_browse_btn, "folder", "text_primary", size=14)
    page._out_browse_btn.clicked.connect(page._browse_output_dir)
    output_dir_row.addWidget(page._out_dir_input, 1)
    output_dir_row.addWidget(page._out_browse_btn)
    output_layout.addWidget(page._out_dir_lbl)
    output_layout.addLayout(output_dir_row)

    # Chỉ báo kiểm tra trước dung lượng trống trên ổ đĩa đích
    page._disk_pill = StatusPill("", "neutral", "hard_drive")
    page._disk_pill.setVisible(False)
    output_layout.addWidget(page._disk_pill)

    # Tùy chọn đóng gói tệp nén sau chuyển đổi
    archive_row = QHBoxLayout()
    archive_row.setSpacing(10)
    page._archive_lbl = QLabel()
    page._archive_lbl.setProperty("role", "metaKey")
    page._archive_combo = QComboBox()
    page._archive_combo.addItem("", ArchiveFormat.NONE.value)
    page._archive_combo.addItem("", ArchiveFormat.ZIP.value)
    page._archive_combo.addItem("", ArchiveFormat.TGZ.value)
    page._archive_combo.currentIndexChanged.connect(page._update_disk_space_indicator)
    archive_row.addWidget(page._archive_lbl)
    archive_row.addWidget(page._archive_combo, 1)
    output_layout.addLayout(archive_row)

    # Dòng cam kết an toàn cố định: tuyệt đối không sinh lệnh relock bootloader
    safety_row = QHBoxLayout()
    safety_row.setSpacing(6)
    shield_label = QLabel()
    set_themed_pixmap(shield_label, "shield_check", "success_fg", size=15)
    page._no_relock_lbl = QLabel()
    page._no_relock_lbl.setProperty("role", "success")
    page._no_relock_lbl.setWordWrap(True)
    safety_row.addWidget(shield_label, 0, Qt.AlignmentFlag.AlignTop)
    safety_row.addWidget(page._no_relock_lbl, 1)
    output_layout.addLayout(safety_row)
    return output_panel


def _build_cta_bar(page: ConvertPage) -> QFrame:
    """Dựng thanh hành động chính (Bắt đầu / Hủy / Mở sang Flash / Mở thư mục)."""
    cta_bar = QFrame()
    cta_bar.setProperty("panel", True)
    cta_bar_layout = QVBoxLayout(cta_bar)
    cta_bar_layout.setContentsMargins(12, 10, 12, 10)
    cta_bar_layout.setSpacing(6)

    primary_row = QHBoxLayout()
    primary_row.setSpacing(8)
    page._start_btn = QPushButton()
    page._start_btn.setProperty("variant", "primary")
    page._start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    set_themed_icon(page._start_btn, "play", "accent_on", size=15)
    page._start_btn.clicked.connect(page._start_conversion)

    page._cancel_btn = QPushButton()
    page._cancel_btn.setProperty("variant", "danger")
    page._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    set_themed_icon(page._cancel_btn, "square", "danger_btn_on", size=14)
    page._cancel_btn.setVisible(False)
    page._cancel_btn.clicked.connect(page._cancel_conversion)

    page._open_flash_btn = QPushButton()
    page._open_flash_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    set_themed_icon(page._open_flash_btn, "arrow_right", "accent", size=15)
    page._open_flash_btn.setVisible(False)
    page._open_flash_btn.clicked.connect(page._on_open_in_flash)

    page._open_folder_btn = QPushButton()
    page._open_folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    set_themed_icon(page._open_folder_btn, "folder", "text_primary", size=14)
    page._open_folder_btn.setVisible(False)
    page._open_folder_btn.clicked.connect(page._on_open_output_folder)

    primary_row.addWidget(page._start_btn, 1)
    primary_row.addWidget(page._cancel_btn)
    cta_bar_layout.addLayout(primary_row)

    page._post_actions_widget = QWidget()
    page._post_actions_widget.setVisible(False)
    post_row = QHBoxLayout(page._post_actions_widget)
    post_row.setContentsMargins(0, 0, 0, 0)
    post_row.setSpacing(8)
    post_row.addWidget(page._open_flash_btn, 1)
    post_row.addWidget(page._open_folder_btn)
    cta_bar_layout.addWidget(page._post_actions_widget)
    return cta_bar


def _build_execution_panel(page: ConvertPage) -> QWidget:
    """Dựng khu vực tiến trình 4 bước và bảng log trực tiếp ở nửa dưới cột phải."""
    execution_container = QWidget()
    execution_layout = QVBoxLayout(execution_container)
    execution_layout.setContentsMargins(4, 4, 4, 0)
    execution_layout.setSpacing(8)

    progress_panel = QFrame()
    progress_panel.setProperty("panel", True)
    progress_layout = QVBoxLayout(progress_panel)
    progress_layout.setContentsMargins(12, 10, 12, 10)
    progress_layout.setSpacing(8)

    page._stepper = PipelineStepper(["1", "2", "3", "4"])
    progress_layout.addWidget(page._stepper)

    meta_row = QHBoxLayout()
    page._status_lbl = QLabel()
    page._status_lbl.setProperty("role", "secondary")
    page._pct_lbl = QLabel("0%")
    page._pct_lbl.setProperty("role", "mono")
    meta_row.addWidget(page._status_lbl, 1)
    meta_row.addWidget(page._pct_lbl)
    progress_layout.addLayout(meta_row)

    page._progress_bar = QProgressBar()
    page._progress_bar.setRange(0, 100)
    page._progress_bar.setValue(0)
    progress_layout.addWidget(page._progress_bar)

    execution_layout.addWidget(progress_panel)

    page._log_console = LogConsole(page.i18n, "convert.log_section")
    execution_layout.addWidget(page._log_console, 1)
    return execution_container
