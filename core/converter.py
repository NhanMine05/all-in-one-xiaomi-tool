"""Quy trình chuyển đổi Recovery ROM sang Fastboot ROM (Hybrid fastbootd và MiFlash super.img)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from PySide6.QtCore import QThread, Signal

from core.log_sanitizer import IncrementalLineDecoder
from core.models import (
    ArchiveFormat,
    ConversionConfig,
    ConversionMode,
    LPMAKE_BLOCK_SIZE,
    SuperBuildConfig,
    align_up,
    format_bytes,
    get_subprocess_creation_flags,
    is_boot_partition,
    is_modem_partition,
    parse_strict_super_size,
)
from core.packager import PackagingCancelled, archive_output_folder, bundle_platform_tools
from core.script_generator import order_logical_partitions, write_conversion_scripts
from core.tool_manager import ToolManager
from core.vendor_boot_patcher import patch_vendor_boot_image


PROGRESS_PCT_RE = re.compile(r"(\d{1,3})\s*%")
MACHINE_PROGRESS_RE = re.compile(r"^([A-Za-z0-9_.\-]+):(\d{1,3})$")

DUMPER_HELP_TIMEOUT_SECONDS = 5
TERMINATE_WAIT_SECONDS = 1.5
TASKKILL_TIMEOUT_SECONDS = 4
SUBPROCESS_READ_CHUNK_BYTES = 4096
SUBPROCESS_FALLBACK_CHUNK_BYTES = 1024
EXTRACT_START_PCT = 8
MIFLASH_EXTRACT_END_PCT = 62
HYBRID_EXTRACT_END_PCT = 76
ARCHIVE_START_PCT = 88
ARCHIVE_PROGRESS_WEIGHT = 0.12


def supports_machine_readable_output(dumper_exe: Path) -> bool:
    """Kiểm tra payload-dumper-go có hỗ trợ cờ -m / -machine-readable hay không."""
    try:
        proc = subprocess.run(
            [str(dumper_exe), "-h"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=DUMPER_HELP_TIMEOUT_SECONDS,
            creationflags=get_subprocess_creation_flags(),
        )
        help_text = (proc.stdout or b"").decode("utf-8", errors="replace")
        return "-machine-readable" in help_text
    except Exception:
        return False


class ConversionError(RuntimeError):
    """Base error for conversion pipeline failures."""


class LowDiskSpaceError(ConversionError):
    """Raised when destination drive lacks sufficient free space."""


class SuperSizeOverflowError(ConversionError):
    """Raised when selected logical partition images exceed dynamic group size."""


class ConversionCancelled(RuntimeError):
    """Raised when conversion is cleanly cancelled by the user."""


def estimate_required_disk_bytes(
    zip_size_bytes: int,
    mode: ConversionMode,
    archive_format: ArchiveFormat = ArchiveFormat.NONE,
) -> int:
    """Estimate required free bytes on the destination drive before starting conversion."""
    base_multiplier = 3.5 if mode == ConversionMode.MIFLASH_SUPER else 2.5
    if archive_format != ArchiveFormat.NONE:
        base_multiplier += 1.0
    return int(zip_size_bytes * base_multiplier)


def check_disk_space(output_dir: Path, required_bytes: int) -> Tuple[bool, int, int]:
    """Return (has_enough, free_bytes, required_bytes) for the drive holding output_dir."""
    probe = Path(output_dir).resolve()
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    return usage.free >= required_bytes, usage.free, required_bytes


def validate_super_partition_budget(
    logical_sizes: Sequence[Tuple[str, int]],
    super_config: SuperBuildConfig,
) -> Tuple[int, int]:
    """Validate that total aligned logical image sizes fit within the dynamic group budget.

    Returns (aligned_total_bytes, group_size_bytes).
    Raises SuperSizeOverflowError if limits are invalid or exceeded.
    """
    if super_config.super_size_bytes <= 0:
        raise SuperSizeOverflowError("Super partition size must be greater than 0 bytes.")
    if not super_config.group_name or not super_config.group_name.strip():
        raise SuperSizeOverflowError("Dynamic partition group name must not be empty.")
    if not logical_sizes:
        raise SuperSizeOverflowError(
            "At least one logical partition must be selected to build super.img."
        )

    group_size = super_config.effective_group_size
    metadata_reserve = super_config.metadata_size * max(1, super_config.metadata_slots) * 2
    max_allowed_group = super_config.super_size_bytes - metadata_reserve

    if group_size <= 0:
        raise SuperSizeOverflowError(
            f"Dynamic group size ({group_size} bytes) is invalid for super size "
            f"{format_bytes(super_config.super_size_bytes)}."
        )
    if group_size > max_allowed_group:
        raise SuperSizeOverflowError(
            f"Dynamic group size ({format_bytes(group_size)} / {group_size:,} B) exceeds "
            f"maximum usable super capacity ({format_bytes(max_allowed_group)} / {max_allowed_group:,} B)."
        )

    aligned_total = sum(align_up(size, LPMAKE_BLOCK_SIZE) for _, size in logical_sizes)
    if aligned_total > group_size:
        overflow = aligned_total - group_size
        raise SuperSizeOverflowError(
            f"Logical partitions total {format_bytes(aligned_total)} ({aligned_total:,} B) "
            f"which exceeds dynamic group '{super_config.group_name}' limit of "
            f"{format_bytes(group_size)} ({group_size:,} B) by {format_bytes(overflow)} ({overflow:,} B). "
            f"Verify partition-size:super from the connected device or deselect unneeded logical partitions."
        )

    return aligned_total, group_size


def build_lpmake_args(
    lpmake_exe: Path,
    logical_images: Sequence[Tuple[str, Path, int]],
    super_output_path: Path,
    super_config: SuperBuildConfig,
) -> List[str]:
    """Construct validated CLI arguments for `lpmake.exe` to build a sparse `super.img`."""
    validate_super_partition_budget(
        [(name, size) for name, _, size in logical_images],
        super_config,
    )

    group_name = super_config.group_name.strip()
    group_size = super_config.effective_group_size
    slots = super_config.metadata_slots

    args: List[str] = [
        str(lpmake_exe),
        "--metadata-size",
        str(super_config.metadata_size),
        "--super-name",
        "super",
        "--metadata-slots",
        str(slots),
        "--device",
        f"super:{super_config.super_size_bytes}",
    ]

    if slots >= 2:
        args.extend(
            [
                "--group",
                f"{group_name}_a:{group_size}",
                "--group",
                f"{group_name}_b:{group_size}",
            ]
        )
        for part_name, img_path, part_size in logical_images:
            args.extend(
                [
                    "--partition",
                    f"{part_name}_a:readonly:{part_size}:{group_name}_a",
                    "--image",
                    f"{part_name}_a={img_path}",
                    "--partition",
                    f"{part_name}_b:readonly:0:{group_name}_b",
                ]
            )
    else:
        args.extend(["--group", f"{group_name}:{group_size}"])
        for part_name, img_path, part_size in logical_images:
            args.extend(
                [
                    "--partition",
                    f"{part_name}:readonly:{part_size}:{group_name}",
                    "--image",
                    f"{part_name}={img_path}",
                ]
            )

    args.extend(["--sparse", "--output", str(super_output_path)])
    return args


def terminate_process_tree(proc: Optional[subprocess.Popen]) -> None:
    """Kết thúc an toàn tiến trình con cùng toàn bộ tiến trình cháu (dùng taskkill /T trên Windows)."""
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=TERMINATE_WAIT_SECONDS)
        return
    except Exception:
        pass
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=get_subprocess_creation_flags(),
                timeout=TASKKILL_TIMEOUT_SECONDS,
            )
        else:
            proc.kill()
    except Exception:
        pass


class ConversionWorker(QThread):
    """Non-blocking Qt worker running the full Recovery-to-Fastboot conversion pipeline."""

    stage_changed = Signal(int, str)  # stage_index (0..3), stage_label
    progress_changed = Signal(int, str)  # 0..100, detail text
    log_message = Signal(str, str)  # level, message
    conversion_finished = Signal(str, str)  # output_dir, archive_path_or_empty
    conversion_failed = Signal(str)
    conversion_cancelled = Signal()

    def __init__(
        self,
        config: ConversionConfig,
        tool_manager: ToolManager,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.tool_manager = tool_manager
        self._cancel_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen] = None

    def cancel(self) -> None:
        self._cancel_event.set()
        with self._proc_lock:
            terminate_process_tree(self._active_proc)

    def _check_cancel(self) -> None:
        if self._cancel_event.is_set():
            raise ConversionCancelled("Conversion cancelled by user.")

    def _run_subprocess(
        self,
        cmd: List[str],
        on_line=None,
    ) -> int:
        self._check_cancel()
        self.log_message.emit("CMD", " ".join(f'"{c}"' if " " in c else c for c in cmd))
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=get_subprocess_creation_flags(),
        )
        with self._proc_lock:
            self._active_proc = proc

        decoder = IncrementalLineDecoder(filter_unknown_command=True)
        try:
            assert proc.stdout is not None
            while True:
                if self._cancel_event.is_set():
                    terminate_process_tree(proc)
                    raise ConversionCancelled("Conversion cancelled by user.")
                chunk = (
                    proc.stdout.read1(SUBPROCESS_READ_CHUNK_BYTES)
                    if hasattr(proc.stdout, "read1")
                    else proc.stdout.read(SUBPROCESS_FALLBACK_CHUNK_BYTES)
                )
                if not chunk:
                    if proc.poll() is not None:
                        break
                    continue
                for clean in decoder.feed(chunk):
                    if on_line:
                        on_line(clean)
            for clean in decoder.flush():
                if on_line:
                    on_line(clean)
            rc = proc.wait()
            if self._cancel_event.is_set():
                raise ConversionCancelled("Conversion cancelled by user.")
            return rc
        finally:
            with self._proc_lock:
                self._active_proc = None

    def run(self) -> None:
        try:
            self._execute_pipeline()
        except (ConversionCancelled, PackagingCancelled):
            self.log_message.emit("WARN", "Conversion cancelled. Active child processes terminated.")
            self.conversion_cancelled.emit()
        except Exception as exc:
            self.log_message.emit("ERROR", str(exc))
            self.conversion_failed.emit(str(exc))

    def _execute_pipeline(self) -> None:
        """Điều phối 4 giai đoạn chuyển đổi: tiền kiểm -> giải nén payload -> dựng super/script -> đóng gói."""
        dumper_exe, platform_tools_dir, lpmake_exe, selected_infos = self._validate_preflight()

        selected_physical = [info.name for info in selected_infos if not info.is_logical]
        selected_logical = [info.name for info in selected_infos if info.is_logical]

        output_dir = Path(self.config.output_dir)
        images_dir = output_dir / "images"
        images_dir.mkdir(parents=True, exist_ok=True)

        extract_end_pct = (
            MIFLASH_EXTRACT_END_PCT
            if self.config.mode == ConversionMode.MIFLASH_SUPER
            else HYBRID_EXTRACT_END_PCT
        )
        self._extract_partitions(dumper_exe, images_dir, selected_infos, extract_end_pct)
        self._build_post_extract_artifacts(
            output_dir=output_dir,
            images_dir=images_dir,
            lpmake_exe=lpmake_exe,
            selected_physical=selected_physical,
            selected_logical=selected_logical,
            extract_end_pct=extract_end_pct,
        )
        archive_path_str = self._package_output(platform_tools_dir, output_dir)

        self.progress_changed.emit(100, "Conversion complete.")
        self.conversion_finished.emit(str(output_dir), archive_path_str)

    def _validate_preflight(self) -> Tuple[Path, Path, Optional[Path], list]:
        """Giai đoạn 0: Kiểm tra công cụ bắt buộc, lọc skip_modem/skip_boot, ngân sách super và dung lượng ổ đĩa."""
        config = self.config
        rom = config.rom_info

        self.stage_changed.emit(0, "Pre-flight checks")
        self.progress_changed.emit(2, "Validating tools, partitions, and disk space...")

        dumper_exe, _ = self.tool_manager.resolve_payload_dumper()
        if not dumper_exe:
            raise ConversionError(
                "payload-dumper-go.exe is missing. Download it from the Tools tab first."
            )

        platform_tools_dir, _, missing_platform_files = self.tool_manager.resolve_platform_tools_dir()
        if not platform_tools_dir or missing_platform_files:
            raise ConversionError(
                "Android Platform-Tools is missing or incomplete. Download it in the Tools tab."
            )

        lpmake_exe: Optional[Path] = None
        if config.mode == ConversionMode.MIFLASH_SUPER:
            lpmake_exe, _ = self.tool_manager.resolve_lpmake()
            if not lpmake_exe:
                raise ConversionError(
                    "lpmake.exe is required for MiFlash super.img mode. "
                    "Download or configure lpmake.exe in the Tools tab."
                )
            if not config.super_config:
                raise ConversionError(
                    "Super partition size is required for MiFlash super.img (lpmake) mode."
                )
            if config.super_config.super_size_raw is not None:
                try:
                    parsed_super = parse_strict_super_size(config.super_config.super_size_raw)
                except ValueError as exc:
                    raise ConversionError(f"Invalid super partition size: {exc}") from exc
                config.super_config.super_size_bytes = parsed_super
            if config.super_config.super_size_bytes <= 0:
                raise ConversionError(
                    "Super partition size must be a positive integer in bytes or 0x hex."
                )

        selected_names = set(config.selected_partitions)
        selected_infos = [part for part in rom.partitions if part.name in selected_names]

        # Áp lại lọc skip_modem / skip_boot ngay trong core để chắc chắn không bao giờ trích xuất hay ghi vào script
        if config.skip_modem:
            skipped_modem = [part.name for part in selected_infos if is_modem_partition(part.name)]
            selected_infos = [part for part in selected_infos if not is_modem_partition(part.name)]
            if skipped_modem:
                self.log_message.emit(
                    "INFO",
                    f"Skipping modem/modemfirmware partitions by option: {', '.join(skipped_modem)}",
                )
        if config.skip_boot:
            skipped_boot = [part.name for part in selected_infos if is_boot_partition(part.name)]
            selected_infos = [part for part in selected_infos if not is_boot_partition(part.name)]
            if skipped_boot:
                self.log_message.emit(
                    "INFO",
                    f"Skipping boot partition by option: {', '.join(skipped_boot)}",
                )

        if not selected_infos:
            raise ConversionError("No partitions selected for conversion.")

        # Ước lượng ngân sách super từ metadata trước khi giải nén nhiều GB để phát hiện tràn sớm
        if config.mode == ConversionMode.MIFLASH_SUPER and config.super_config:
            estimated_logical = [(part.name, part.size_bytes) for part in selected_infos if part.is_logical]
            aligned_estimate, group_size = validate_super_partition_budget(
                estimated_logical, config.super_config
            )
            self.log_message.emit(
                "OK",
                f"Super pre-flight budget OK: {format_bytes(aligned_estimate)} / {format_bytes(group_size)} "
                f"(group: {config.super_config.group_name})",
            )

        if not config.skip_disk_check:
            required_bytes = estimate_required_disk_bytes(
                rom.zip_size_bytes, config.mode, config.archive_format
            )
            has_enough_space, free_bytes, _ = check_disk_space(config.output_dir, required_bytes)
            if not has_enough_space:
                raise LowDiskSpaceError(
                    f"Insufficient disk space on destination drive. "
                    f"Estimated required: {format_bytes(required_bytes)}, available: {format_bytes(free_bytes)}."
                )
            self.log_message.emit(
                "OK",
                f"Disk space OK: {format_bytes(free_bytes)} free (estimated required: {format_bytes(required_bytes)}).",
            )

        return dumper_exe, platform_tools_dir, lpmake_exe, selected_infos

    def _extract_partitions(
        self,
        dumper_exe: Path,
        images_dir: Path,
        selected_infos: list,
        extract_end_pct: int,
    ) -> None:
        """Giai đoạn 1: Chạy payload-dumper-go trích xuất phân vùng và xác nhận đầy đủ file .img đầu ra."""
        config = self.config
        rom = config.rom_info

        self.stage_changed.emit(1, "Extracting partitions")
        self.progress_changed.emit(
            EXTRACT_START_PCT,
            f"Extracting {len(selected_infos)} partitions from payload.bin...",
        )

        all_partition_names = [part.name for part in rom.partitions]
        use_machine_output = supports_machine_readable_output(dumper_exe)
        command = [
            str(dumper_exe),
            "-c",
            str(max(1, config.concurrency)),
            "-o",
            str(images_dir),
        ]
        if use_machine_output:
            command.append("-m")
        if len(selected_infos) < len(all_partition_names):
            command.extend(["-p", ",".join(part.name for part in selected_infos)])
        command.append(str(rom.zip_path))

        completed_parts = 0
        total_parts = max(1, len(selected_infos))
        part_progress: dict[str, int] = {}
        logged_started: set[str] = set()
        logged_done: set[str] = set()
        selected_name_set = {part.name for part in selected_infos}

        def update_overall_progress(active_label: str) -> None:
            if part_progress:
                overall_ratio = sum(part_progress.values()) / (total_parts * 100.0)
            else:
                existing_images = sum(
                    1 for part in selected_infos if (images_dir / f"{part.name}.img").is_file()
                )
                overall_ratio = existing_images / total_parts
            percent = EXTRACT_START_PCT + int(min(1.0, overall_ratio) * (extract_end_pct - EXTRACT_START_PCT))
            self.progress_changed.emit(percent, active_label)

        def on_extract_line(line: str) -> None:
            nonlocal completed_parts
            machine_match = MACHINE_PROGRESS_RE.match(line.strip())
            if machine_match and machine_match.group(1) in selected_name_set:
                part_name = machine_match.group(1)
                part_pct = min(100, int(machine_match.group(2)))
                prev_pct = part_progress.get(part_name, -1)
                part_progress[part_name] = max(prev_pct, part_pct)

                if part_pct >= 100 and part_name not in logged_done:
                    logged_done.add(part_name)
                    completed_parts = len(logged_done)
                    self.log_message.emit(
                        "OK",
                        f"Extracted {part_name}.img ({completed_parts}/{total_parts})",
                    )
                    update_overall_progress(f"Extracted {completed_parts}/{total_parts} partitions")
                elif part_name not in logged_started:
                    logged_started.add(part_name)
                    self.log_message.emit("INFO", f"Extracting {part_name}.img...")
                    update_overall_progress(f"Extracting {part_name} ({completed_parts}/{total_parts})...")
                elif part_pct != prev_pct:
                    update_overall_progress(
                        f"Extracting {part_name} ({part_pct}% · {completed_parts}/{total_parts})..."
                    )
                return

            self.log_message.emit("INFO", line)
            line_lower = line.lower()
            if "done" in line_lower or "verified" in line_lower or "extracted" in line_lower:
                completed_parts = min(total_parts, completed_parts + 1)
                ratio = completed_parts / total_parts
                percent = EXTRACT_START_PCT + int(ratio * (extract_end_pct - EXTRACT_START_PCT))
                self.progress_changed.emit(percent, f"Extracted {completed_parts}/{total_parts} partitions")
            else:
                pct_match = PROGRESS_PCT_RE.search(line)
                if pct_match:
                    inner_pct = min(100, int(pct_match.group(1)))
                    existing_images = sum(
                        1 for part in selected_infos if (images_dir / f"{part.name}.img").is_file()
                    )
                    ratio = max(existing_images / total_parts, inner_pct / (total_parts * 100.0))
                    percent = EXTRACT_START_PCT + int(min(1.0, ratio) * (extract_end_pct - EXTRACT_START_PCT))
                    self.progress_changed.emit(
                        percent,
                        f"Extracting partitions ({existing_images}/{total_parts})...",
                    )

        exit_code = self._run_subprocess(command, on_line=on_extract_line)
        if exit_code != 0:
            raise ConversionError(f"payload-dumper-go extraction failed with exit code {exit_code}.")

        missing_images = [
            part.name for part in selected_infos if not (images_dir / f"{part.name}.img").is_file()
        ]
        if missing_images:
            raise ConversionError(
                f"Extraction finished but expected image files were not found: {', '.join(missing_images[:8])}"
            )
        self.log_message.emit("OK", f"Extracted all {len(selected_infos)} partition images into {images_dir}")

    def _build_post_extract_artifacts(
        self,
        output_dir: Path,
        images_dir: Path,
        lpmake_exe: Optional[Path],
        selected_physical: List[str],
        selected_logical: List[str],
        extract_end_pct: int,
    ) -> None:
        """Giai đoạn 2: Vá vendor_boot (nếu bật), đóng gói super.img (MiFlash) và sinh bộ script flash an toàn."""
        config = self.config
        rom = config.rom_info

        self.stage_changed.emit(2, "Building super.img & flash scripts")
        self.progress_changed.emit(extract_end_pct + 2, "Preparing output structure...")

        if config.patch_vendor_boot_avb:
            vendor_boot_img = images_dir / "vendor_boot.img"
            if vendor_boot_img.is_file():
                self.progress_changed.emit(
                    extract_end_pct + 3,
                    "Patching vendor_boot.img to disable AVB in fstab...",
                )
                patch_vendor_boot_image(
                    vendor_boot_img,
                    vendor_boot_img,
                    log_cb=lambda level, message: self.log_message.emit(level, message),
                )
            else:
                self.log_message.emit(
                    "WARN",
                    "Patch vendor_boot AVB enabled, but images/vendor_boot.img was not selected or found.",
                )

        if config.mode == ConversionMode.MIFLASH_SUPER:
            assert lpmake_exe is not None and config.super_config is not None
            ordered_logical = order_logical_partitions(selected_logical)
            logical_images: List[Tuple[str, Path, int]] = []
            for name in ordered_logical:
                image_path = images_dir / f"{name}.img"
                logical_images.append((name, image_path, image_path.stat().st_size))

            # Kiểm tra lại ngân sách super trên dung lượng tệp thực tế sau giải nén trước khi gọi lpmake
            aligned_exact, group_size = validate_super_partition_budget(
                [(name, size) for name, _, size in logical_images],
                config.super_config,
            )
            self.log_message.emit(
                "INFO",
                f"Exact logical images size: {format_bytes(aligned_exact)} / {format_bytes(group_size)}. "
                f"Building sparse images/super.img with lpmake...",
            )
            self.progress_changed.emit(68, "Repacking logical partitions into sparse super.img...")

            super_img_path = images_dir / "super.img"
            lpmake_command = build_lpmake_args(
                lpmake_exe=lpmake_exe,
                logical_images=logical_images,
                super_output_path=super_img_path,
                super_config=config.super_config,
            )
            lpmake_exit_code = self._run_subprocess(
                lpmake_command,
                on_line=lambda line: self.log_message.emit("INFO", line),
            )
            if lpmake_exit_code != 0 or not super_img_path.is_file():
                raise ConversionError(
                    f"lpmake failed to build super.img (exit code {lpmake_exit_code}). Check logs above."
                )

            self.log_message.emit(
                "OK",
                f"Generated sparse super.img ({format_bytes(super_img_path.stat().st_size)})",
            )

            if config.super_config.cleanup_logical_images:
                for _, image_path, _ in logical_images:
                    image_path.unlink(missing_ok=True)
                self.log_message.emit(
                    "INFO",
                    f"Cleaned up {len(logical_images)} intermediate logical .img files.",
                )

        self._check_cancel()
        self.progress_changed.emit(80, "Generating safe flash_all.bat and flash_all_except_data.bat...")
        scripts = write_conversion_scripts(
            output_dir=output_dir,
            codename=rom.codename,
            allowed_codenames=rom.allowed_codenames,
            mode=config.mode,
            physical_partitions=selected_physical,
            logical_partitions=selected_logical,
            rom_version=rom.miui_or_hyperos_version,
            android_version=rom.android_version,
            rom_region=rom.rom_region,
        )
        self.log_message.emit(
            "OK",
            f"Generated {scripts['flash_all'].name} and {scripts['flash_all_except_data'].name} "
            f"(no bootloader relock script).",
        )

    def _package_output(self, platform_tools_dir: Path, output_dir: Path) -> str:
        """Giai đoạn 3: Đính kèm platform-tools và nén gói ROM nếu người dùng chọn xuất .zip / .tgz."""
        config = self.config
        self.stage_changed.emit(3, "Packaging output")
        self.progress_changed.emit(85, "Bundling platform-tools (fastboot.exe & DLLs)...")
        bundle_platform_tools(
            platform_tools_dir,
            output_dir,
            log_cb=lambda level, message: self.log_message.emit(level, message),
        )

        archive_path_str = ""
        if config.archive_format != ArchiveFormat.NONE:
            self.progress_changed.emit(
                ARCHIVE_START_PCT,
                f"Compressing Fastboot ROM to .{config.archive_format.value}...",
            )
            archive_path = archive_output_folder(
                output_dir,
                config.archive_format,
                progress_cb=lambda pct, detail: self.progress_changed.emit(
                    ARCHIVE_START_PCT + int(pct * ARCHIVE_PROGRESS_WEIGHT),
                    detail,
                ),
                log_cb=lambda level, message: self.log_message.emit(level, message),
                cancel_event=self._cancel_event,
            )
            if archive_path:
                archive_path_str = str(archive_path)
        return archive_path_str
