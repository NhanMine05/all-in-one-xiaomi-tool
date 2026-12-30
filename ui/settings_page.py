"""Trang Cài đặt ứng dụng & Chính sách an toàn chống Brick."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.config_store import ConfigStore
from core.i18n import I18nManager
from core.models import APP_NAME, APP_VERSION
from ui.theme import TOKENS as T, apply_card_shadow
from ui.widgets import StatusPill, WrappedCheckBox, set_themed_icon, set_themed_pixmap

SETTINGS_CONTAINER_MAX_WIDTH = 880
CONCURRENCY_MIN = 1
CONCURRENCY_MAX = 32
SAVED_TOAST_DURATION_MS = 2500
SAFETY_BULLET_COUNT = 3


class SettingsPage(QWidget):
    """Cấu hình giao diện Sáng/Tối, ngôn ngữ, thư mục xuất mặc định, số luồng giải nén và URL công cụ."""

    language_changed = Signal(str)
    theme_changed = Signal(str)
    settings_saved = Signal()
    owner_lock_requested = Signal()

    def __init__(
        self,
        i18n: I18nManager,
        config_store: ConfigStore,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.config_store = config_store

        self._build_ui()
        self.retranslate()

    def _build_ui(self) -> None:
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        container.setMaximumWidth(SETTINGS_CONTAINER_MAX_WIDTH)
        content_layout = QVBoxLayout(container)
        content_layout.setContentsMargins(20, 16, 20, 20)
        content_layout.setSpacing(14)

        content_layout.addWidget(self._build_general_panel())
        content_layout.addWidget(self._build_urls_panel())
        content_layout.addWidget(self._build_safety_panel())
        content_layout.addWidget(self._build_owner_panel())

        version_label = QLabel(f"{APP_NAME} v{APP_VERSION} · Python / PySide6 Qt6")
        version_label.setProperty("role", "muted")
        content_layout.addWidget(version_label)
        content_layout.addStretch(1)

        wrapper = QWidget()
        wrapper_layout = QHBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.addWidget(container, 1)
        wrapper_layout.addStretch(0)
        scroll_area.setWidget(wrapper)
        outer_layout.addWidget(scroll_area)

    def _build_general_panel(self) -> QFrame:
        """Dựng mục Cài đặt chung: Giao diện Sáng/Tối, Ngôn ngữ, Thư mục xuất và Số luồng."""
        general_panel = QFrame()
        general_panel.setProperty("panel", True)
        apply_card_shadow(general_panel, blur=18, y_offset=4)
        panel_layout = QVBoxLayout(general_panel)
        panel_layout.setContentsMargins(18, 16, 18, 16)
        panel_layout.setSpacing(10)

        self._gen_title_lbl = QLabel()
        self._gen_title_lbl.setProperty("role", "sectionTitle")
        panel_layout.addWidget(self._gen_title_lbl)

        # Giao diện Sáng / Tối
        theme_row = QHBoxLayout()
        self._theme_lbl = QLabel()
        self._theme_lbl.setProperty("role", "secondary")
        self._theme_combo = QComboBox()
        self._theme_combo.addItem("", "light")
        self._theme_combo.addItem("", "dark")
        theme_idx = self._theme_combo.findData(
            getattr(self.config_store.settings, "theme", "light")
        )
        if theme_idx >= 0:
            self._theme_combo.setCurrentIndex(theme_idx)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        theme_row.addWidget(self._theme_lbl, 1)
        theme_row.addWidget(self._theme_combo)
        panel_layout.addLayout(theme_row)

        # Ngôn ngữ giao diện
        lang_row = QHBoxLayout()
        self._lang_lbl = QLabel()
        self._lang_lbl.setProperty("role", "secondary")
        self._lang_combo = QComboBox()
        self._lang_combo.addItem("Tiếng Việt (Mặc định)", "vi")
        self._lang_combo.addItem("English", "en")
        lang_idx = self._lang_combo.findData(self.i18n.language)
        if lang_idx >= 0:
            self._lang_combo.setCurrentIndex(lang_idx)
        self._lang_combo.currentIndexChanged.connect(self._on_lang_combo_changed)
        lang_row.addWidget(self._lang_lbl, 1)
        lang_row.addWidget(self._lang_combo)
        panel_layout.addLayout(lang_row)

        # Thư mục xuất mặc định
        self._out_lbl = QLabel()
        self._out_lbl.setProperty("role", "metaKey")
        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        self._out_edit = QLineEdit(self.config_store.settings.default_output_dir)
        self._out_edit.setProperty("mono", True)
        self._out_browse_btn = QPushButton()
        self._out_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._out_browse_btn, "folder", "text_primary", size=14)
        self._out_browse_btn.clicked.connect(self._browse_default_output)
        output_row.addWidget(self._out_edit, 1)
        output_row.addWidget(self._out_browse_btn)
        panel_layout.addWidget(self._out_lbl)
        panel_layout.addLayout(output_row)

        # Số luồng giải nén payload.bin song song
        concurrency_row = QHBoxLayout()
        self._conc_lbl = QLabel()
        self._conc_lbl.setProperty("role", "secondary")
        self._conc_spin = QSpinBox()
        self._conc_spin.setRange(CONCURRENCY_MIN, CONCURRENCY_MAX)
        self._conc_spin.setValue(self.config_store.settings.extraction_concurrency)
        concurrency_row.addWidget(self._conc_lbl, 1)
        concurrency_row.addWidget(self._conc_spin)
        panel_layout.addLayout(concurrency_row)

        self._cleanup_chk = WrappedCheckBox()
        self._cleanup_chk.setChecked(self.config_store.settings.cleanup_logical_after_super)
        panel_layout.addWidget(self._cleanup_chk)
        return general_panel

    def _build_urls_panel(self) -> QFrame:
        """Dựng mục cấu hình URL tải nguồn mở của payload-dumper, Platform-Tools, lpmake và Scrcpy."""
        urls_panel = QFrame()
        urls_panel.setProperty("panel", True)
        apply_card_shadow(urls_panel, blur=18, y_offset=4)
        panel_layout = QVBoxLayout(urls_panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(8)

        self._urls_title_lbl = QLabel()
        self._urls_title_lbl.setProperty("role", "sectionTitle")
        panel_layout.addWidget(self._urls_title_lbl)

        settings = self.config_store.settings
        self._url_pd_lbl = QLabel()
        self._url_pd_lbl.setProperty("role", "metaKey")
        self._url_pd_edit = QLineEdit(settings.payload_dumper_api_url)
        self._url_pd_edit.setProperty("mono", True)

        self._url_pt_lbl = QLabel()
        self._url_pt_lbl.setProperty("role", "metaKey")
        self._url_pt_edit = QLineEdit(settings.platform_tools_url)
        self._url_pt_edit.setProperty("mono", True)

        self._url_lp_lbl = QLabel()
        self._url_lp_lbl.setProperty("role", "metaKey")
        self._url_lp_edit = QLineEdit(settings.lpmake_download_url)
        self._url_lp_edit.setProperty("mono", True)

        self._url_scrcpy_lbl = QLabel()
        self._url_scrcpy_lbl.setProperty("role", "metaKey")
        self._url_scrcpy_edit = QLineEdit(settings.scrcpy_api_url)
        self._url_scrcpy_edit.setProperty("mono", True)

        for widget in (
            self._url_pd_lbl,
            self._url_pd_edit,
            self._url_pt_lbl,
            self._url_pt_edit,
            self._url_lp_lbl,
            self._url_lp_edit,
            self._url_scrcpy_lbl,
            self._url_scrcpy_edit,
        ):
            panel_layout.addWidget(widget)

        save_row = QHBoxLayout()
        self._save_btn = QPushButton()
        self._save_btn.setProperty("variant", "primary")
        self._save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_btn.clicked.connect(self._save_settings)
        self._saved_pill = StatusPill("", "success", "check_circle")
        self._saved_pill.setVisible(False)
        save_row.addWidget(self._save_btn)
        save_row.addWidget(self._saved_pill)
        save_row.addStretch(1)
        panel_layout.addLayout(save_row)
        return urls_panel

    def _build_safety_panel(self) -> QFrame:
        """Dựng khung cam kết an toàn chống Brick (không bao giờ tạo lệnh khóa bootloader)."""
        safety_panel = QFrame()
        safety_panel.setProperty("banner", "success")
        panel_layout = QVBoxLayout(safety_panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(8)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        shield_icon = QLabel()
        set_themed_pixmap(shield_icon, "shield_check", "success_fg", size=18)
        self._safety_title_lbl = QLabel()
        self._safety_title_lbl.setProperty("role", "success")
        header_row.addWidget(shield_icon)
        header_row.addWidget(self._safety_title_lbl, 1)
        panel_layout.addLayout(header_row)

        self._safety_bullets: list[QLabel] = []
        for _ in range(SAFETY_BULLET_COUNT):
            bullet_label = QLabel()
            bullet_label.setWordWrap(True)
            bullet_label.setStyleSheet(
                f"background: transparent; border: none; color: {T.text_primary}; font-size: 12px;"
            )
            panel_layout.addWidget(bullet_label)
            self._safety_bullets.append(bullet_label)
        return safety_panel

    def _build_owner_panel(self) -> QFrame:
        """Khối tắt mở khóa tính năng riêng — ẩn hoàn toàn khi chưa có tệp khóa hợp lệ."""
        self._owner_panel = QFrame()
        self._owner_panel.setProperty("panel", True)
        self._owner_panel.setVisible(False)
        lay = QHBoxLayout(self._owner_panel)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self._owner_title_lbl = QLabel()
        self._owner_title_lbl.setProperty("role", "sectionTitle")
        self._owner_desc_lbl = QLabel()
        self._owner_desc_lbl.setProperty("role", "secondary")
        self._owner_desc_lbl.setWordWrap(True)
        text_col.addWidget(self._owner_title_lbl)
        text_col.addWidget(self._owner_desc_lbl)

        self._owner_lock_btn = QPushButton()
        self._owner_lock_btn.setProperty("variant", "danger")
        self._owner_lock_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._owner_lock_btn.clicked.connect(self.owner_lock_requested.emit)

        lay.addLayout(text_col, 1)
        lay.addWidget(self._owner_lock_btn)
        return self._owner_panel

    def set_owner_unlocked(self, unlocked: bool) -> None:
        self._owner_panel.setVisible(bool(unlocked))

    def apply_theme(self) -> None:
        for bullet_label in self._safety_bullets:
            bullet_label.setStyleSheet(
                f"background: transparent; border: none; color: {T.text_primary}; font-size: 12px;"
            )

    def sync_theme_combo(self, mode: str) -> None:
        self._theme_combo.blockSignals(True)
        idx = self._theme_combo.findData(mode)
        if idx >= 0:
            self._theme_combo.setCurrentIndex(idx)
        self._theme_combo.blockSignals(False)

    def sync_language_combo(self, lang: str) -> None:
        self._lang_combo.blockSignals(True)
        idx = self._lang_combo.findData(lang)
        if idx >= 0:
            self._lang_combo.setCurrentIndex(idx)
        self._lang_combo.blockSignals(False)

    def sync_urls_from_settings(self) -> None:
        self._url_lp_edit.setText(self.config_store.settings.lpmake_download_url)

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._gen_title_lbl.setText(translate("settings.general_section"))
        self._theme_lbl.setText(translate("settings.theme_label"))
        self._theme_combo.setItemText(0, translate("settings.theme_light"))
        self._theme_combo.setItemText(1, translate("settings.theme_dark"))
        self._lang_lbl.setText(translate("settings.language_label"))
        self._out_lbl.setText(translate("settings.default_output_label"))
        self._out_browse_btn.setText(translate("common.browse"))
        self._conc_lbl.setText(translate("settings.concurrency_label"))
        self._cleanup_chk.setText(translate("settings.cleanup_logical_label"))

        self._urls_title_lbl.setText(translate("settings.urls_section"))
        self._url_pd_lbl.setText(translate("settings.url_pd_label"))
        self._url_pt_lbl.setText(translate("settings.url_pt_label"))
        self._url_lp_lbl.setText(translate("settings.url_lp_label"))
        self._url_scrcpy_lbl.setText(translate("settings.url_scrcpy_label"))
        self._save_btn.setText(translate("settings.save_btn"))
        self._saved_pill.set_state(translate("settings.saved_toast"), "success", "check_circle")

        self._safety_title_lbl.setText(translate("settings.safety_section"))
        self._safety_bullets[0].setText(f"• {translate('settings.safety_p1')}")
        self._safety_bullets[1].setText(f"• {translate('settings.safety_p2')}")
        self._safety_bullets[2].setText(f"• {translate('settings.safety_p3')}")

        self._owner_title_lbl.setText(translate("settings.owner_unlocked_title"))
        self._owner_desc_lbl.setText(translate("settings.owner_unlocked_desc"))
        self._owner_lock_btn.setText(translate("settings.owner_lock_btn"))

    def _on_theme_combo_changed(self) -> None:
        mode = self._theme_combo.currentData()
        if mode:
            self.theme_changed.emit(mode)

    def _on_lang_combo_changed(self) -> None:
        lang = self._lang_combo.currentData()
        if lang:
            self.language_changed.emit(lang)

    def _browse_default_output(self) -> None:
        selected_folder = QFileDialog.getExistingDirectory(
            self, self.i18n.t("settings.default_output_label"), self._out_edit.text().strip()
        )
        if selected_folder:
            self._out_edit.setText(selected_folder)

    def _save_settings(self) -> None:
        settings = self.config_store.settings
        settings.default_output_dir = self._out_edit.text().strip()
        settings.extraction_concurrency = self._conc_spin.value()
        settings.cleanup_logical_after_super = self._cleanup_chk.isChecked()
        settings.payload_dumper_api_url = self._url_pd_edit.text().strip()
        settings.platform_tools_url = self._url_pt_edit.text().strip()
        settings.lpmake_download_url = self._url_lp_edit.text().strip()
        settings.scrcpy_api_url = self._url_scrcpy_edit.text().strip()
        self.config_store.save()
        self.settings_saved.emit()

        self._saved_pill.setVisible(True)
        QTimer.singleShot(
            SAVED_TOAST_DURATION_MS, lambda: self._saved_pill.setVisible(False)
        )
