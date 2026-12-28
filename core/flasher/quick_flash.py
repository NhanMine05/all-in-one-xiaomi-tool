"""Công cụ Flash lẻ từng ảnh .img (nhận diện phân vùng từ tên tệp, tạo lệnh theo slot, và QProcess runner)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import QObject, QProcess, Signal

from core.flasher.bat_parser import (
    FlashPlanError,
    classify_fastboot_log_level,
    format_fastboot_command_log,
)
from core.flasher.direct_controller import PROCESS_KILL_WAIT_MS
from core.log_sanitizer import IncrementalLineDecoder
from core.models import SlotTarget, normalize_partition_base_name
from core.script_generator import FORBIDDEN_LOCK_PATTERNS

QUICK_FLASH_PARTITIONS: Tuple[str, ...] = (
    "boot",
    "init_boot",
    "vendor_boot",
    "recovery",
    "dtbo",
    "vbmeta",
    "vbmeta_system",
    "vbmeta_vendor",
    "super",
    "system",
    "system_ext",
    "product",
    "vendor",
    "odm",
    "modem",
    "modemfirmware",
    "dsp",
    "abl",
    "cust",
    "misc",
    "userdata",
)

PARTITION_NAME_RE = re.compile(r"^[a-zA-Z0-9_\-]+$")

# Xếp tên dài/cụ thể lên trước để vendor_boot & init_boot được ưu tiên khớp trước boot
_ORDERED_PARTITION_HINTS: Tuple[str, ...] = (
    "vendor_kernel_boot",
    "vendor_boot",
    "init_boot",
    "vbmeta_system",
    "vbmeta_vendor",
    "modemfirmware",
    "system_ext",
    "system_dlkm",
    "vendor_dlkm",
    "odm_dlkm",
    "recovery",
    "vbmeta",
    "super",
    "dtbo",
    "modem",
    "system",
    "vendor",
    "product",
    "boot",
    "odm",
    "dsp",
    "abl",
    "cust",
)
_RECOVERY_BRAND_TOKENS: Tuple[str, ...] = ("twrp", "orangefox", "ofox", "pbrp", "shrp")
_ROOT_PATCH_TOKENS: Tuple[str, ...] = ("magisk", "kernelsu", "ksu", "apatch")


def guess_partition_from_filename(img_path: Path) -> str:
    """Đoán tên phân vùng Fastboot đích dựa trên tên tệp `.img` (kể cả ảnh TWRP/Magisk/KSU)."""
    stem = Path(img_path).stem.strip().lower()
    if not stem:
        return "boot"

    # Bỏ hậu tố slot (_a, _b, _ab) để khớp chính xác tên phân vùng phổ biến
    base_name = normalize_partition_base_name(stem)
    if base_name in QUICK_FLASH_PARTITIONS:
        return base_name

    for hint in _ORDERED_PARTITION_HINTS:
        if hint in stem:
            return hint

    if any(token in stem for token in _RECOVERY_BRAND_TOKENS):
        return "recovery"
    if any(token in stem for token in _ROOT_PATCH_TOKENS):
        return "init_boot"

    return ""


def build_quick_flash_commands(
    partition: str,
    img_path: Path,
    slot_target: SlotTarget = SlotTarget.DEFAULT,
    auto_reboot: bool = False,
    serial: str = "",
) -> List[Tuple[str, List[str]]]:
    """Kiểm tra đầu vào và dựng danh sách lệnh [(nhãn, tham_số_fastboot), ...] để flash nhanh ảnh .img."""
    clean_partition = partition.strip()
    if not clean_partition or not PARTITION_NAME_RE.match(clean_partition):
        raise FlashPlanError(
            f"Invalid target partition name '{clean_partition}'. Use letters, digits, '_' or '-' only."
        )

    img_path = Path(img_path)
    if not img_path.is_file():
        raise FlashPlanError(f"Image file not found: {img_path}")

    # Gỡ _a/_b sẵn có khi người dùng chọn slot tường minh để tránh bị trùng hậu tố (vd: boot_a_a)
    base_partition = clean_partition
    if slot_target in (SlotTarget.SLOT_A, SlotTarget.SLOT_B, SlotTarget.BOTH):
        for suffix in ("_a", "_b"):
            if base_partition.lower().endswith(suffix):
                base_partition = base_partition[:-2]
                break

    if slot_target == SlotTarget.SLOT_A:
        targets = [f"{base_partition}_a"]
    elif slot_target == SlotTarget.SLOT_B:
        targets = [f"{base_partition}_b"]
    elif slot_target == SlotTarget.BOTH:
        targets = [f"{base_partition}_a", f"{base_partition}_b"]
    else:
        targets = [clean_partition]

    serial_prefix = ["-s", serial] if serial else []
    commands: List[Tuple[str, List[str]]] = []
    for target_partition in targets:
        args = [*serial_prefix, "flash", target_partition, str(img_path)]
        joined_command = " ".join(args).lower()
        for forbidden in FORBIDDEN_LOCK_PATTERNS:
            if forbidden in joined_command:
                raise FlashPlanError(f"Blocked forbidden command: {joined_command}")
        commands.append((f"Flash {target_partition}", args))

    if auto_reboot:
        commands.append(("Reboot system", [*serial_prefix, "reboot"]))

    return commands


class QuickImageFlashController(QObject):
    """Bộ chạy QProcess tuần tự cho chế độ Flash nhanh 1 hoặc 2 slot `.img` với log đã lọc sạch."""

    step_started = Signal(int, int, str)  # current_idx (1-based), total, label
    log_message = Signal(str, str)  # level, message
    finished_result = Signal(bool, str)  # ok, summary

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._fastboot_exe: Optional[Path] = None
        self._commands: List[Tuple[str, List[str]]] = []
        self._cursor: int = 0
        self._running: bool = False
        self._aborted: bool = False
        self._process: Optional[QProcess] = None
        self._line_decoder = IncrementalLineDecoder(filter_unknown_command=True)

    @property
    def is_running(self) -> bool:
        return self._running

    def start_flash(
        self,
        fastboot_exe: Path,
        commands: List[Tuple[str, List[str]]],
    ) -> None:
        if self._running:
            return
        if not fastboot_exe or not fastboot_exe.is_file():
            self.finished_result.emit(False, "fastboot.exe not found.")
            return
        if not commands:
            self.finished_result.emit(False, "No flash commands queued.")
            return

        self._fastboot_exe = fastboot_exe
        self._commands = list(commands)
        self._cursor = 0
        self._running = True
        self._aborted = False
        self._run_next()

    def abort(self) -> None:
        if not self._running:
            return
        self._aborted = True
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
            self._process.waitForFinished(PROCESS_KILL_WAIT_MS)
        self._running = False
        self.log_message.emit("WARN", "Quick image flash aborted by user.")
        self.finished_result.emit(False, "Aborted by user.")

    def _run_next(self) -> None:
        if self._aborted or not self._fastboot_exe:
            return
        total_commands = len(self._commands)
        if self._cursor >= total_commands:
            self._running = False
            message = "Quick image flash completed successfully."
            self.log_message.emit("OK", message)
            self.finished_result.emit(True, message)
            return

        label, args = self._commands[self._cursor]
        self._line_decoder = IncrementalLineDecoder(filter_unknown_command=True)
        self.step_started.emit(self._cursor + 1, total_commands, label)
        self.log_message.emit("CMD", format_fastboot_command_log(args))

        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._on_output)
        process.finished.connect(self._on_finished)
        process.errorOccurred.connect(self._on_error)
        self._process = process
        process.start(str(self._fastboot_exe), args)

    def _emit_lines(self, lines: List[str]) -> None:
        for clean_line in lines:
            self.log_message.emit(classify_fastboot_log_level(clean_line), clean_line)

    def _on_output(self) -> None:
        if not self._process:
            return
        raw_bytes = bytes(self._process.readAllStandardOutput())
        self._emit_lines(self._line_decoder.feed(raw_bytes))

    def _on_error(self, error: QProcess.ProcessError) -> None:
        if self._aborted or not self._running:
            return
        self._running = False
        message = f"Failed to start fastboot process ({error.name})."
        self.log_message.emit("ERROR", message)
        self.finished_result.emit(False, message)

    def _on_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        if self._aborted or not self._running:
            return
        if self._process:
            remaining_bytes = bytes(self._process.readAllStandardOutput())
            if remaining_bytes:
                self._emit_lines(self._line_decoder.feed(remaining_bytes))
        self._emit_lines(self._line_decoder.flush())

        label, _ = self._commands[self._cursor]
        if exit_status != QProcess.ExitStatus.NormalExit or exit_code != 0:
            self._running = False
            message = f"{label} failed with exit code {exit_code}."
            self.log_message.emit("ERROR", message)
            self.finished_result.emit(False, message)
            return

        self._cursor += 1
        self._run_next()
