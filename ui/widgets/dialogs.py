"""Các hộp thoại xác nhận an toàn khi Flash trực tiếp: xác nhận trước khi flash và xử lý khi một bước flash bị lỗi."""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.i18n import I18nManager
from ui.widgets.status import AlertBanner, WrappedCheckBox
from ui.widgets.theme_helpers import escape_btn_text, set_themed_icon


class DoubleConfirmFlashDialog(QDialog):
    """Hộp thoại xác nhận bắt buộc trước khi chạy Direct Fastboot Flash (đặc biệt cảnh báo rõ khi Wipe Data)."""

    def __init__(
        self,
        i18n: I18nManager,
        codename: str,
        serial: str,
        rom_dir: str,
        pkg_mode_label: str,
        flash_mode_label: str,
        step_count: int,
        is_clean_flash: bool,
        skipped_partitions: Optional[List[str]] = None,
        auto_reboot: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self._codename = codename.strip()
        self._is_clean = is_clean_flash

        self.setModal(True)
        self.setMinimumWidth(520)
        self.setWindowTitle(
            i18n.t("flash.confirm_title_clean" if is_clean_flash else "flash.confirm_title_update")
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        if is_clean_flash:
            danger_banner = AlertBanner(
                "danger",
                i18n.t("flash.confirm_title_clean"),
                i18n.t("flash.confirm_clean_banner"),
            )
            layout.addWidget(danger_banner)

        summary_frame = QFrame()
        summary_frame.setProperty("recessed", True)
        summary_layout = QVBoxLayout(summary_frame)
        summary_layout.setContentsMargins(14, 12, 14, 12)
        skipped_text = (
            ", ".join(skipped_partitions)
            if skipped_partitions
            else i18n.t("flash.confirm_skip_none")
        )
        reboot_text = i18n.t("common.yes") if auto_reboot else i18n.t("common.no")
        summary_label = QLabel(
            i18n.t(
                "flash.confirm_summary",
                device=codename or "unknown",
                serial=serial,
                rom_dir=rom_dir,
                pkg_mode=pkg_mode_label,
                flash_mode=flash_mode_label,
                skipped_opts=skipped_text,
                auto_reboot=reboot_text,
                steps=step_count,
            )
        )
        summary_label.setWordWrap(True)
        summary_label.setProperty("role", "mono")
        summary_layout.addWidget(summary_label)
        layout.addWidget(summary_frame)

        self._ack_check = WrappedCheckBox(i18n.t("flash.confirm_check_understand"))
        self._ack_check.toggled.connect(self._update_confirm_state)
        layout.addWidget(self._ack_check)

        button_row = QHBoxLayout()
        button_row.addStretch(1)

        cancel_btn = QPushButton(i18n.t("common.cancel"))
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)

        self._proceed_btn = QPushButton(escape_btn_text(i18n.t("flash.confirm_btn_proceed")))
        self._proceed_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._proceed_btn.setProperty("variant", "danger" if is_clean_flash else "primary")
        self._proceed_btn.setEnabled(False)
        self._proceed_btn.clicked.connect(self.accept)

        button_row.addWidget(cancel_btn)
        button_row.addWidget(self._proceed_btn)
        layout.addLayout(button_row)

        self._ack_check.setFocus()

    def _update_confirm_state(self) -> None:
        self._proceed_btn.setEnabled(self._ack_check.isChecked())


class FlashStepErrorDialog(QDialog):
    """Hộp thoại tương tác khi một bước flash thất bại, cho phép chọn Dừng / Thử lại / Bỏ qua."""

    ACTION_STOP = 0
    ACTION_RETRY = 1
    ACTION_SKIP = 2

    def __init__(
        self,
        i18n: I18nManager,
        step_index: int,
        total_steps: int,
        partition_name: str,
        step_label: str,
        exit_code: int,
        error_output: str,
        is_critical: bool,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.chosen_action: int = self.ACTION_STOP

        self.setModal(True)
        self.setMinimumWidth(560)
        self.setWindowTitle(i18n.t("flash.step_err_title"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        error_banner = AlertBanner(
            "danger",
            i18n.t(
                "flash.step_err_header",
                index=step_index,
                total=total_steps,
                label=step_label,
                code=exit_code,
            ),
            i18n.t("flash.step_err_question", partition=partition_name),
        )
        layout.addWidget(error_banner)

        if is_critical:
            critical_banner = AlertBanner(
                "warning",
                i18n.t("flash.step_err_critical_title"),
                i18n.t("flash.step_err_critical_body", partition=partition_name),
            )
            layout.addWidget(critical_banner)

        output_label = QLabel(i18n.t("flash.step_err_output_label"))
        output_label.setProperty("role", "metaKey")
        layout.addWidget(output_label)

        error_box = QPlainTextEdit()
        error_box.setObjectName("LogConsole")
        error_box.setReadOnly(True)
        error_box.setMaximumHeight(130)
        error_box.setPlainText(error_output or i18n.t("flash.step_err_no_output"))
        layout.addWidget(error_box)

        button_row = QHBoxLayout()
        button_row.setSpacing(8)

        stop_btn = QPushButton(escape_btn_text(i18n.t("flash.step_err_stop")))
        stop_btn.setProperty("variant", "danger")
        stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(stop_btn, "square", "danger_btn_on", size=13)
        stop_btn.clicked.connect(self._choose_stop)

        retry_btn = QPushButton(escape_btn_text(i18n.t("flash.step_err_retry")))
        retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(retry_btn, "refresh", "text_primary", size=14)
        retry_btn.clicked.connect(self._choose_retry)

        skip_btn = QPushButton(escape_btn_text(i18n.t("flash.step_err_skip")))
        skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if not is_critical:
            skip_btn.setProperty("variant", "primary")
            set_themed_icon(skip_btn, "arrow_right", "accent_on", size=14)
        else:
            set_themed_icon(skip_btn, "arrow_right", "warning_fg", size=14)
        skip_btn.clicked.connect(self._choose_skip)

        button_row.addWidget(stop_btn)
        button_row.addStretch(1)
        button_row.addWidget(retry_btn)
        button_row.addWidget(skip_btn)
        layout.addLayout(button_row)

        retry_btn.setFocus()

    def _choose_stop(self) -> None:
        self.chosen_action = self.ACTION_STOP
        self.accept()

    def _choose_retry(self) -> None:
        self.chosen_action = self.ACTION_RETRY
        self.accept()

    def _choose_skip(self) -> None:
        self.chosen_action = self.ACTION_SKIP
        self.accept()
