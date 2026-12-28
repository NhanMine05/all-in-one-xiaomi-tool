"""Bộ điều khiển DirectFlashController chạy tuần tự từng bước Fastboot qua QProcess không chặn UI."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from core.device_manager import list_fastboot_devices
from core.flasher.bat_parser import (
    classify_fastboot_log_level,
    format_fastboot_command_log,
    is_critical_partition,
)
from core.log_sanitizer import IncrementalLineDecoder
from core.models import FlashPlan, FlashStep

PROCESS_KILL_WAIT_MS = 2000
MAX_BUFFERED_STEP_LINES = 25
FAILURE_PREVIEW_LINES = 10
FASTBOOTD_MIN_SETTLE_POLLS = 2


class DirectFlashController(QObject):
    """Thực thi tuần tự FlashPlan bằng QProcess, hỗ trợ tạm dừng khi lỗi (Thử lại / Bỏ qua / Dừng) và chờ fastbootd."""

    step_started = Signal(int, int, str, str)  # current_idx (1-based), total, phase, label
    progress_changed = Signal(int, str)  # 0..100, status_text
    log_message = Signal(str, str)  # level, message
    step_failed_prompt = Signal(
        int, int, str, str, int, str, bool
    )  # idx, total, partition, label, exit_code, error_output, is_critical
    flash_finished = Signal(bool, str)  # success, summary_message

    FASTBOOTD_POLL_INTERVAL_MS = 1200
    FASTBOOTD_MAX_WAIT_POLLS = 50  # ~60 giây

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._plan: Optional[FlashPlan] = None
        self._serial: str = ""
        self._fastboot_exe: Optional[Path] = None
        self._step_cursor: int = 0
        self._aborted: bool = False
        self._running: bool = False
        self._awaiting_decision: bool = False
        self._current_step_lines: List[str] = []
        self._skipped_steps: List[str] = []
        self._line_decoder = IncrementalLineDecoder(filter_unknown_command=True)
        self._process: Optional[QProcess] = None
        self._wait_timer = QTimer(self)
        self._wait_timer.setInterval(self.FASTBOOTD_POLL_INTERVAL_MS)
        self._wait_timer.timeout.connect(self._poll_fastbootd_ready)
        self._wait_polls: int = 0

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def skipped_steps(self) -> List[str]:
        return list(self._skipped_steps)

    def start_flash(
        self,
        plan: FlashPlan,
        device_serial: str,
        fastboot_exe: Path,
    ) -> None:
        if self._running:
            return
        if not fastboot_exe or not fastboot_exe.is_file():
            self.flash_finished.emit(False, "fastboot.exe not found.")
            return
        if not plan.steps:
            self.flash_finished.emit(False, "Flash plan has no executable steps.")
            return

        self._plan = plan
        self._serial = device_serial
        self._fastboot_exe = fastboot_exe
        self._step_cursor = 0
        self._aborted = False
        self._running = True
        self._awaiting_decision = False
        self._current_step_lines = []
        self._skipped_steps = []

        self.log_message.emit(
            "INFO",
            f"Starting direct flash on {device_serial} "
            f"({len(plan.steps)} steps, mode={plan.conversion_mode.value}, "
            f"flash={plan.flash_mode.value})",
        )
        self._run_next_step()

    def abort(self) -> None:
        if not self._running:
            return
        self._aborted = True
        self._awaiting_decision = False
        self._wait_timer.stop()
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
            self._process.waitForFinished(PROCESS_KILL_WAIT_MS)
        self._running = False
        self.log_message.emit("WARN", "Direct flash aborted by user.")
        self.flash_finished.emit(False, "Aborted by user.")

    def retry_failed_step(self) -> None:
        """Chạy lại đúng bước đang tạm dừng do lỗi."""
        if not self._running or not self._awaiting_decision or not self._plan:
            return
        step = self._plan.steps[self._step_cursor]
        self._awaiting_decision = False
        self.log_message.emit("WARN", f"Retrying step {step.index}: {step.label}...")
        self._run_next_step()

    def skip_failed_step(self) -> None:
        """Bỏ qua bước lỗi hiện tại sau khi người dùng xác nhận và chạy tiếp các bước sau."""
        if not self._running or not self._awaiting_decision or not self._plan:
            return
        step = self._plan.steps[self._step_cursor]
        self._awaiting_decision = False
        skipped_name = step.partition_name or step.label
        self._skipped_steps.append(skipped_name)
        self.log_message.emit(
            "WARN",
            f"Skipped failed step {step.index} ({step.label}) by user confirmation. Continuing...",
        )
        self._step_cursor += 1
        self._run_next_step()

    def stop_after_failure(self) -> None:
        """Dừng quá trình flash an toàn khi người dùng không muốn thử lại hoặc bỏ qua bước lỗi."""
        if not self._running or not self._awaiting_decision or not self._plan:
            return
        step = self._plan.steps[self._step_cursor]
        self._awaiting_decision = False
        self._running = False
        message = f"Flashing stopped at step {step.index} ({step.label})."
        self.log_message.emit("ERROR", message)
        self.flash_finished.emit(False, message)

    def _run_next_step(self) -> None:
        if self._aborted or not self._plan or not self._fastboot_exe:
            return

        total_steps = len(self._plan.steps)
        if self._step_cursor >= total_steps:
            self._running = False
            if self._skipped_steps:
                skipped_summary = ", ".join(self._skipped_steps)
                summary = (
                    f"Flashing completed with {len(self._skipped_steps)} skipped step(s): "
                    f"{skipped_summary}"
                )
                self.progress_changed.emit(100, summary)
                self.log_message.emit("WARN", summary)
                self.flash_finished.emit(True, summary)
            else:
                self.progress_changed.emit(100, "Flashing completed.")
                self.log_message.emit("OK", "All fastboot steps completed successfully.")
                self.flash_finished.emit(True, "Flashing completed successfully.")
            return

        step = self._plan.steps[self._step_cursor]
        self._current_step_lines = []
        self._line_decoder = IncrementalLineDecoder(filter_unknown_command=True)

        full_args: List[str] = []
        if self._serial:
            full_args.extend(["-s", self._serial])
        full_args.extend(step.args)

        progress_pct = int((self._step_cursor / total_steps) * 100)
        self.step_started.emit(step.index, total_steps, step.phase, step.label)
        self.progress_changed.emit(progress_pct, f"[{step.index}/{total_steps}] {step.label}")
        self.log_message.emit("CMD", format_fastboot_command_log(full_args))

        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._on_process_output)
        process.finished.connect(self._on_process_finished)
        process.errorOccurred.connect(self._on_process_error)
        self._process = process
        process.start(str(self._fastboot_exe), full_args)

    def _emit_sanitized_lines(self, lines: List[str]) -> None:
        for clean_line in lines:
            self._current_step_lines.append(clean_line)
            if len(self._current_step_lines) > MAX_BUFFERED_STEP_LINES:
                self._current_step_lines = self._current_step_lines[-MAX_BUFFERED_STEP_LINES:]
            self.log_message.emit(classify_fastboot_log_level(clean_line), clean_line)

    def _on_process_output(self) -> None:
        if not self._process:
            return
        raw_bytes = bytes(self._process.readAllStandardOutput())
        self._emit_sanitized_lines(self._line_decoder.feed(raw_bytes))

    def _on_process_error(self, error: QProcess.ProcessError) -> None:
        if self._aborted or not self._running or not self._plan or self._awaiting_decision:
            return
        step = self._plan.steps[self._step_cursor]
        message = f"Failed to execute fastboot process ({error.name})."
        self.log_message.emit("ERROR", message)
        self._pause_for_step_failure(step, exit_code=-1, fallback_error=message)

    def _on_process_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        if self._aborted or not self._running or not self._plan or self._awaiting_decision:
            return

        # Xả sạch bộ đệm stdout/stderr còn sót lại trước khi đánh giá mã thoát
        if self._process:
            remaining_bytes = bytes(self._process.readAllStandardOutput())
            if remaining_bytes:
                self._emit_sanitized_lines(self._line_decoder.feed(remaining_bytes))
        self._emit_sanitized_lines(self._line_decoder.flush())

        step = self._plan.steps[self._step_cursor]
        if exit_status != QProcess.ExitStatus.NormalExit or exit_code != 0:
            message = (
                f"Step {step.index} ({step.label}) failed with exit code {exit_code}. "
                f"Awaiting user choice (Skip / Retry / Stop)."
            )
            self.log_message.emit("ERROR", message)
            self._pause_for_step_failure(step, exit_code=exit_code, fallback_error=message)
            return

        self._step_cursor += 1
        if step.wait_for_fastbootd:
            self._wait_polls = 0
            self.log_message.emit("INFO", "Waiting for device to re-enumerate in fastbootd mode...")
            self.progress_changed.emit(
                int((self._step_cursor / len(self._plan.steps)) * 100),
                "Waiting for fastbootd connection...",
            )
            self._wait_timer.start()
        else:
            self._run_next_step()

    def _pause_for_step_failure(
        self,
        step: FlashStep,
        exit_code: int,
        fallback_error: str,
    ) -> None:
        assert self._plan is not None
        self._awaiting_decision = True
        error_excerpt = "\n".join(self._current_step_lines[-FAILURE_PREVIEW_LINES:]).strip() or fallback_error
        partition_name = step.partition_name or step.label
        critical = is_critical_partition(step.partition_name) if step.partition_name else False
        self.step_failed_prompt.emit(
            step.index,
            len(self._plan.steps),
            partition_name,
            step.label,
            exit_code,
            error_excerpt,
            critical,
        )

    def _poll_fastbootd_ready(self) -> None:
        """Thăm dò định kỳ cho đến khi thiết bị tái kết nối ổn định ở chế độ fastbootd."""
        if self._aborted or not self._running or not self._fastboot_exe:
            self._wait_timer.stop()
            return

        self._wait_polls += 1
        try:
            devices = list_fastboot_devices(self._fastboot_exe)
        except Exception:
            devices = []

        device_ready = any(serial == self._serial or not self._serial for serial, _ in devices)
        # Chờ tối thiểu 2 nhịp thăm dò để tránh bắt nhầm kết nối bootloader cũ trước khi máy kịp khởi động sang fastbootd
        if device_ready and self._wait_polls >= FASTBOOTD_MIN_SETTLE_POLLS:
            self._wait_timer.stop()
            self.log_message.emit("OK", "Device reconnected in fastbootd. Continuing logical flashes...")
            self._run_next_step()
            return

        if self._wait_polls >= self.FASTBOOTD_MAX_WAIT_POLLS:
            self._wait_timer.stop()
            self._running = False
            message = (
                "Timed out waiting for device to enter fastbootd (60s). "
                "Verify USB drivers (Windows Device Manager) or udev permissions (Linux android-udev)."
            )
            self.log_message.emit("ERROR", message)
            self.flash_finished.emit(False, message)
