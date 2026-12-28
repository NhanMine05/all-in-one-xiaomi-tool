"""Bộ phân tích script MiFlash chính thức (.bat/.sh), phân loại log Fastboot và cảnh báo phân vùng cốt lõi."""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from core.models import normalize_partition_base_name
from core.script_generator import DATA_WIPE_PARTITIONS, FORBIDDEN_LOCK_PATTERNS

BAT_CODENAME_RE = re.compile(
    r'ACTUAL_DEVICE"\s*==\s*"([a-zA-Z0-9_\-]+)"|product[^a-zA-Z0-9_\-]+([a-zA-Z0-9_\-]+)',
    re.IGNORECASE,
)
_BAT_IF_ELSE_RE = re.compile(
    r'if\s+exist\s+"?([^"]+)"?\s*\((.+?)\)\s*else\s*\((.+?)\)',
    re.IGNORECASE,
)
_SHELL_CODENAME_RE = re.compile(
    r'ACTUAL_DEVICE"\s*=\s*"([a-zA-Z0-9_\-]+)"|product:\s*([a-zA-Z0-9_\-]+)',
    re.IGNORECASE,
)

# Các phân vùng khởi động/hệ thống/firmware quan trọng: nếu lỗi cần cảnh báo kỹ trước khi cho phép bỏ qua.
CRITICAL_PARTITIONS: frozenset[str] = frozenset(
    {
        "boot",
        "init_boot",
        "vendor_boot",
        "dtbo",
        "vbmeta",
        "vbmeta_system",
        "vbmeta_vendor",
        "super",
        "system",
        "system_ext",
        "vendor",
        "product",
        "odm",
        "xbl",
        "xbl_config",
        "abl",
        "preloader",
        "lk",
        "tz",
        "hyp",
    }
)

# Các phân vùng kiểm tra CRC của MiFlash không cần và không nên flash lại qua Direct Flash
_IGNORED_MIFLASH_TARGETS: frozenset[str] = frozenset({"crclist", "sparsecrclist"})

# Kiểu tuple trung gian cho một bước flash trích từ .bat:
# (phase, label, args, partition_name, is_destructive, wait_for_fastbootd)
ParsedBatStep = Tuple[str, str, List[str], str, bool, bool]


class FlashPlanError(RuntimeError):
    """Ngoại lệ khi thư mục Fastboot ROM không hợp lệ hoặc không thể dựng kế hoạch flash an toàn."""


def is_critical_partition(partition_name: str) -> bool:
    """Trả về True nếu phân vùng (có hoặc không có hậu tố _a/_b/_ab) là phân vùng cốt lõi."""
    base_name = partition_name.strip().lower()
    for suffix in ("_a", "_b", "_ab"):
        if base_name.endswith(suffix):
            base_name = base_name[: -len(suffix)]
            break
    return base_name in CRITICAL_PARTITIONS


def _is_harmless_fastboot_warning(line: str) -> bool:
    """Nhận diện các cảnh báo vô hại từ fastboot (AVB/super fetch) để không tô đỏ thành ERROR."""
    line_lower = line.lower()
    return (
        ("failed to fetch first" in line_lower and "of super partition" in line_lower)
        or line_lower.startswith("warning: skip copying")
    )


def classify_fastboot_log_level(clean_line: str) -> str:
    """Phân loại mức log (INFO / OK / WARN / ERROR) cho một dòng đầu ra sạch từ fastboot."""
    if _is_harmless_fastboot_warning(clean_line):
        return "INFO"
    line_lower = clean_line.lower()
    if "failed" in line_lower or "error" in line_lower:
        return "ERROR"
    if "okay" in line_lower or "finished." in line_lower:
        return "OK"
    if "waiting for" in line_lower:
        return "WARN"
    return "INFO"


def format_fastboot_command_log(args: List[str]) -> str:
    """Định dạng dòng lệnh fastboot để hiển thị gọn gàng trên console nhật ký."""
    quoted_args = " ".join(f'"{arg}"' if " " in arg else arg for arg in args)
    return f"fastboot {quoted_args}"


def _parse_codenames_from_bat(bat_text: str) -> List[str]:
    """Trích danh sách mã máy (codename) được cho phép từ điều kiện kiểm tra product trong file .bat."""
    found_codenames: List[str] = []
    for line in bat_text.splitlines():
        line_lower = line.lower()
        if "getvar product" in line_lower and "findstr" in line_lower:
            # Mẫu MiFlash cổ điển: fastboot getvar product 2>&1 | findstr /r /c:"^product: *corot"
            match = re.search(r"product:\s*\*?([a-zA-Z0-9_\-]+)", line, re.IGNORECASE)
            if match and match.group(1) not in found_codenames:
                found_codenames.append(match.group(1))
        else:
            match = re.search(r'ACTUAL_DEVICE%"\s*==\s*"([a-zA-Z0-9_\-]+)"', line, re.IGNORECASE)
            if match and match.group(1) not in found_codenames:
                found_codenames.append(match.group(1))
    return found_codenames


def parse_codenames_from_script(script_text: str) -> List[str]:
    """Trích codename từ script Windows (.bat) hoặc dự phòng cú pháp Linux shell (.sh)."""
    found_codenames = _parse_codenames_from_bat(script_text)
    if found_codenames:
        return found_codenames

    for match in _SHELL_CODENAME_RE.finditer(script_text):
        candidate = match.group(1) or match.group(2)
        if candidate and candidate not in found_codenames:
            found_codenames.append(candidate)
    return found_codenames


def _parse_single_bat_fastboot_clause(
    clause: str,
    script_name: str,
    images_dir: Path,
    wipe_data: bool,
    skip_set: set[str],
    skipped_by_option: List[str],
    warnings: List[str],
    in_fastbootd: bool,
) -> Optional[ParsedBatStep]:
    """Phân tích một mệnh đề lệnh `fastboot ...` trong file .bat chính thức của Xiaomi MiFlash."""
    # Chính sách chống brick: luôn bỏ qua bất kỳ lệnh nào chứa mẫu khóa bootloader
    if any(forbidden in clause.lower() for forbidden in FORBIDDEN_LOCK_PATTERNS):
        return None

    fastboot_match = re.search(r'\bfastboot(?:\.exe)?"?\s+(?:%\*\s+)?(.+)', clause, re.IGNORECASE)
    if not fastboot_match:
        return None

    # Cắt bỏ toán tử chuyển hướng / kiểm tra lỗi phía sau (||, &&, |, 2>&1, >)
    command_tail = re.split(r"\s*(?:\|\||&&|\||2>&1|>>|>)\s*", fastboot_match.group(1), maxsplit=1)[0].strip()
    command_tail = command_tail.rstrip(")").strip()
    if not command_tail:
        return None

    tokens = [token.strip('"') for token in re.findall(r'"[^"]*"|\S+', command_tail)]
    if not tokens:
        return None

    verb = tokens[0].lower()
    if verb == "getvar":
        return None
    if verb == "reboot":
        if len(tokens) >= 2 and tokens[1].lower() == "fastboot":
            return ("transition", "Reboot to fastbootd", ["reboot", "fastboot"], "", False, True)
        return None
    if verb == "set_active" and len(tokens) >= 2:
        slot = tokens[1].lower()
        return ("finalize", f"Set active slot {slot.upper()}", ["set_active", slot], "", False, False)
    if verb == "erase" and len(tokens) >= 2:
        target_partition = tokens[1]
        base_name = normalize_partition_base_name(target_partition)
        if base_name in DATA_WIPE_PARTITIONS and not wipe_data:
            return None
        if base_name in skip_set:
            return None
        phase = "finalize" if base_name in DATA_WIPE_PARTITIONS else "bootloader"
        return (
            phase,
            f"Erase {target_partition}",
            ["erase", target_partition],
            target_partition,
            base_name in DATA_WIPE_PARTITIONS,
            False,
        )
    if verb == "flash" and len(tokens) >= 3:
        target_partition = tokens[1]
        raw_image_ref = tokens[2]
        base_name = normalize_partition_base_name(target_partition)
        if base_name in _IGNORED_MIFLASH_TARGETS:
            return None
        if base_name in DATA_WIPE_PARTITIONS and not wipe_data:
            return None
        if base_name in skip_set:
            already_skipped = {normalize_partition_base_name(name) for name in skipped_by_option}
            if base_name not in already_skipped:
                skipped_by_option.append(target_partition)
            return None

        relative_image_name = re.split(r"images[\\/]+", raw_image_ref, maxsplit=1, flags=re.IGNORECASE)[-1]
        image_file = images_dir / relative_image_name
        if not image_file.is_file():
            warnings.append(f"Skipped missing image referenced by {script_name}: {relative_image_name}")
            return None

        if base_name in DATA_WIPE_PARTITIONS:
            phase = "finalize"
        elif in_fastbootd:
            phase = "fastbootd"
        else:
            phase = "bootloader"
        return (
            phase,
            f"Flash {target_partition}",
            ["flash", target_partition, str(image_file)],
            target_partition,
            base_name in DATA_WIPE_PARTITIONS,
            False,
        )
    return None


def _parse_official_flash_script(
    script_path: Path,
    images_dir: Path,
    wipe_data: bool,
    skip_set: set[str],
    skipped_by_option: List[str],
    warnings: List[str],
) -> List[ParsedBatStep]:
    """Đọc nguyên vẹn thứ tự các bước flash/erase/set_active từ script MiFlash .bat chính thức."""
    parsed_steps: List[ParsedBatStep] = []
    in_fastbootd = False
    script_text = script_path.read_text(encoding="utf-8", errors="replace")

    for raw_line in script_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("::") or line.lower().startswith("rem "):
            continue

        # Xử lý câu lệnh rẽ nhánh dạng `if exist %~dp0images\foo.img (...) else (...)`
        if_else_match = _BAT_IF_ELSE_RE.search(line)
        if if_else_match:
            cond_path, then_clause, else_clause = (
                if_else_match.group(1),
                if_else_match.group(2),
                if_else_match.group(3),
            )
            relative_cond_path = re.split(r"images[\\/]+", cond_path, maxsplit=1, flags=re.IGNORECASE)[-1]
            chosen_clause = then_clause if (images_dir / relative_cond_path).is_file() else else_clause
        else:
            chosen_clause = line

        step = _parse_single_bat_fastboot_clause(
            chosen_clause,
            script_path.name,
            images_dir,
            wipe_data,
            skip_set,
            skipped_by_option,
            warnings,
            in_fastbootd,
        )
        if step is not None:
            if step[5]:  # wait_for_fastbootd
                in_fastbootd = True
            elif step[0] == "finalize":
                in_fastbootd = False
            parsed_steps.append(step)
    return parsed_steps
