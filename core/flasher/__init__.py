"""Gói Flasher: phân tích Fastboot ROM, kiểm tra an toàn tiền kiểm, Direct Flash và Quick .img Flash.

Tái xuất (re-export) toàn bộ biểu tượng cũ từ ``core.flasher`` để đảm bảo tương thích ngược 100%.
"""

from __future__ import annotations

from core.flasher.bat_parser import (
    BAT_CODENAME_RE,
    CRITICAL_PARTITIONS,
    FlashPlanError,
    _is_harmless_fastboot_warning,
    _parse_codenames_from_bat,
    _parse_official_flash_script,
    _parse_single_bat_fastboot_clause,
    classify_fastboot_log_level,
    format_fastboot_command_log,
    is_critical_partition,
    parse_codenames_from_script,
)
from core.flasher.direct_controller import DirectFlashController
from core.flasher.plan_builder import (
    evaluate_preflight_checks,
    inspect_fastboot_rom_folder,
)
from core.flasher.quick_flash import (
    PARTITION_NAME_RE,
    QUICK_FLASH_PARTITIONS,
    QuickImageFlashController,
    build_quick_flash_commands,
    guess_partition_from_filename,
)

__all__ = [
    "BAT_CODENAME_RE",
    "CRITICAL_PARTITIONS",
    "DirectFlashController",
    "FlashPlanError",
    "PARTITION_NAME_RE",
    "QUICK_FLASH_PARTITIONS",
    "QuickImageFlashController",
    "_is_harmless_fastboot_warning",
    "_parse_codenames_from_bat",
    "_parse_official_flash_script",
    "_parse_single_bat_fastboot_clause",
    "build_quick_flash_commands",
    "classify_fastboot_log_level",
    "evaluate_preflight_checks",
    "format_fastboot_command_log",
    "guess_partition_from_filename",
    "inspect_fastboot_rom_folder",
    "is_critical_partition",
    "parse_codenames_from_script",
]
