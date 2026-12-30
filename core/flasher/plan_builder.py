"""Phân tích thư mục Fastboot ROM thành FlashPlan an toàn và kiểm tra 3 điều kiện tiền kiểm (preflight)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional, Tuple

from core.flasher.bat_parser import (
    FlashPlanError,
    ParsedBatStep,
    _parse_official_flash_script,
    parse_codenames_from_script,
)
from core.models import (
    ConversionMode,
    DEFAULT_LOGICAL_PARTITIONS,
    DeviceInfo,
    EXE_SUFFIX,
    FlashMode,
    FlashPlan,
    FlashStep,
    normalize_partition_base_name,
)
from core.rom_inspector import detect_rom_region
from core.script_generator import (
    DATA_WIPE_PARTITIONS,
    FORBIDDEN_LOCK_PATTERNS,
    SKIP_AUTO_FLASH_PARTITIONS,
    ab_target_name,
    order_logical_partitions,
    order_physical_partitions,
    split_physical_partitions,
)

# Thứ tự ưu tiên file script khi trích codename từ thư mục Fastboot ROM bên ngoài
_CODENAME_SCRIPT_CANDIDATES: Tuple[str, ...] = (
    "flash_all_except_storage.bat",
    "flash_all_except_data.bat",
    "flash_all.bat",
    "flash_all_except_data.sh",
    "flash_all.sh",
)


def _load_rom_manifest(
    manifest_path: Path,
    images_dir: Path,
    warnings: List[str],
) -> Tuple[str, List[str], ConversionMode, List[str], List[str], str]:
    """Đọc siêu dữ liệu từ rom_manifest.json do ứng dụng tự sinh ra (nếu tồn tại)."""
    codename = ""
    allowed_codenames: List[str] = []
    mode = ConversionMode.HYBRID_FASTBOOTD
    physical_parts: List[str] = []
    logical_parts: List[str] = []
    rom_region = ""

    if not manifest_path.is_file():
        return codename, allowed_codenames, mode, physical_parts, logical_parts, rom_region

    try:
        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        codename = str(manifest_data.get("codename", "")).strip()
        rom_region = str(manifest_data.get("rom_region", "")).strip()
        if not rom_region:
            rom_region, _ = detect_rom_region(
                version=str(manifest_data.get("rom_version", "")),
                filename=manifest_path.parent.name,
                codename=codename,
            )
        allowed_codenames = [
            str(code).strip() for code in manifest_data.get("allowed_codenames", []) if str(code).strip()
        ]
        if codename and codename not in allowed_codenames:
            allowed_codenames.insert(0, codename)

        mode_value = str(manifest_data.get("conversion_mode", ConversionMode.HYBRID_FASTBOOTD.value))
        mode = (
            ConversionMode.MIFLASH_SUPER
            if mode_value == ConversionMode.MIFLASH_SUPER.value
            else ConversionMode.HYBRID_FASTBOOTD
        )
        # Bỏ qua có chủ đích khóa "disable_avb" cũ trong các bản rom_manifest.json đời trước
        physical_parts = [
            str(name)
            for name in manifest_data.get("physical_partitions", [])
            if (images_dir / f"{name}.img").is_file()
        ]
        logical_parts = [
            str(name)
            for name in manifest_data.get("logical_partitions", [])
            if (images_dir / f"{name}.img").is_file()
        ]
    except Exception as exc:
        warnings.append(f"Could not parse rom_manifest.json ({exc}); scanning folder instead.")

    return codename, allowed_codenames, mode, physical_parts, logical_parts, rom_region


def _extract_codenames_from_folder_scripts(rom_dir: Path) -> Tuple[str, List[str]]:
    """Quét các script flash trong thư mục ROM bên ngoài để lấy danh sách codename cho phép."""
    for script_name in _CODENAME_SCRIPT_CANDIDATES:
        script_candidate = rom_dir / script_name
        if not script_candidate.is_file():
            continue
        script_text = script_candidate.read_text(encoding="utf-8", errors="replace")
        allowed_codenames = parse_codenames_from_script(script_text)
        if allowed_codenames:
            return allowed_codenames[0], allowed_codenames
    return "", []


def _try_parse_official_bat_steps(
    rom_dir: Path,
    images_dir: Path,
    flash_mode: FlashMode,
    skip_set: set[str],
    warnings: List[str],
) -> Tuple[List[ParsedBatStep], List[str], Optional[ConversionMode]]:
    """Ưu tiên đọc nguyên bản file .bat MiFlash để giữ đúng hậu tố _ab / single-slot và thứ tự wipe."""
    preferred_bats = (
        ("flash_all.bat",)
        if flash_mode == FlashMode.CLEAN_WIPE_DATA
        else ("flash_all_except_storage.bat", "flash_all_except_data.bat", "flash_all.bat")
    )
    skipped_by_option: List[str] = []

    for bat_name in preferred_bats:
        bat_candidate = rom_dir / bat_name
        if not bat_candidate.is_file():
            continue
        candidate_steps = _parse_official_flash_script(
            bat_candidate,
            images_dir,
            wipe_data=(flash_mode == FlashMode.CLEAN_WIPE_DATA),
            skip_set=skip_set,
            skipped_by_option=skipped_by_option,
            warnings=warnings,
        )
        if any(step[2] and step[2][0] == "flash" for step in candidate_steps):
            has_fastbootd = any(step[5] for step in candidate_steps)
            detected_mode = (
                ConversionMode.HYBRID_FASTBOOTD if has_fastbootd else ConversionMode.MIFLASH_SUPER
            )
            return candidate_steps, skipped_by_option, detected_mode
    return [], skipped_by_option, None


def _scan_images_fallback(images_dir: Path) -> Tuple[ConversionMode, List[str], List[str]]:
    """Dự phòng quét trực tiếp images/*.img khi thư mục ROM không có rom_manifest.json và không có .bat hợp lệ."""
    image_stems = sorted(path.stem for path in images_dir.glob("*.img"))
    if not image_stems:
        raise FlashPlanError(f"No .img files found in '{images_dir}'.")

    if "super" in image_stems:
        physical_parts = order_physical_partitions(
            [stem for stem in image_stems if stem != "super" and stem not in DEFAULT_LOGICAL_PARTITIONS]
        )
        return ConversionMode.MIFLASH_SUPER, physical_parts, []

    logical_parts = order_logical_partitions(
        [stem for stem in image_stems if stem in DEFAULT_LOGICAL_PARTITIONS]
    )
    physical_parts = order_physical_partitions(
        [stem for stem in image_stems if stem not in DEFAULT_LOGICAL_PARTITIONS]
    )
    return ConversionMode.HYBRID_FASTBOOTD, physical_parts, logical_parts


def _filter_physical_partitions(
    partitions: List[str],
    images_dir: Path,
    skip_set: set[str],
    skipped_by_option: List[str],
    warnings: List[str],
) -> List[str]:
    """Lọc bỏ phân vùng wipe, phân vùng bảo vệ/placeholder (dummy, persist) và các mục người dùng chọn bỏ qua."""
    filtered: List[str] = []
    for part_name in partitions:
        base_name = normalize_partition_base_name(part_name)
        if base_name in DATA_WIPE_PARTITIONS:
            continue
        if base_name in SKIP_AUTO_FLASH_PARTITIONS:
            warnings.append(
                f"Skipped '{part_name}' automatically (placeholder or write-protected in standard Fastboot)."
            )
            continue
        if base_name in skip_set:
            skipped_by_option.append(part_name)
            continue
        if (images_dir / f"{part_name}.img").is_file():
            filtered.append(part_name)
    return filtered


def inspect_fastboot_rom_folder(
    rom_dir: Path,
    flash_mode: FlashMode = FlashMode.UPDATE_KEEP_DATA,
    fallback_fastboot_exe: Optional[Path] = None,
    skip_partitions: Optional[List[str]] = None,
    auto_reboot: bool = True,
) -> FlashPlan:
    """Kiểm tra thư mục Fastboot ROM (do tool tạo hoặc ROM MiFlash chính hãng) và dựng FlashPlan an toàn."""
    rom_dir = Path(rom_dir)
    if not rom_dir.is_dir():
        raise FlashPlanError(f"Fastboot ROM folder does not exist: {rom_dir}")

    images_dir = rom_dir / "images"
    if not images_dir.is_dir():
        raise FlashPlanError(
            f"Folder '{rom_dir.name}' is not a valid Fastboot ROM (missing 'images/' directory)."
        )

    bundled_fastboot = rom_dir / "platform-tools" / f"fastboot{EXE_SUFFIX}"
    fastboot_exe = bundled_fastboot if bundled_fastboot.is_file() else fallback_fastboot_exe

    warnings: List[str] = []
    skip_set = {
        normalize_partition_base_name(name) for name in (skip_partitions or []) if name and name.strip()
    }

    codename, allowed_codenames, mode, physical_parts, logical_parts, rom_region = _load_rom_manifest(
        rom_dir / "rom_manifest.json",
        images_dir,
        warnings,
    )

    # Nếu không có danh sách phân vùng trong rom_manifest.json, dò từ script hoặc thư mục images/
    official_script_steps: List[ParsedBatStep] = []
    official_skipped: List[str] = []
    if not physical_parts and not logical_parts:
        if not allowed_codenames:
            codename, allowed_codenames = _extract_codenames_from_folder_scripts(rom_dir)

        official_script_steps, official_skipped, bat_mode = _try_parse_official_bat_steps(
            rom_dir,
            images_dir,
            flash_mode,
            skip_set,
            warnings,
        )
        if bat_mode is not None:
            mode = bat_mode
        elif not official_script_steps:
            mode, physical_parts, logical_parts = _scan_images_fallback(images_dir)

    if not rom_region:
        rom_region, _ = detect_rom_region(filename=rom_dir.name, codename=codename)

    steps: List[FlashStep] = []
    step_index = 0
    skipped_by_option: List[str] = []

    def add_step(
        phase: str,
        label: str,
        args: List[str],
        partition_name: str = "",
        is_destructive: bool = False,
        wait_for_fastbootd: bool = False,
    ) -> None:
        nonlocal step_index
        # Chốt chặn cuối cùng: tuyệt đối không cho bất kỳ lệnh khóa bootloader nào lọt vào FlashPlan
        joined_command = " ".join(args).lower()
        for forbidden in FORBIDDEN_LOCK_PATTERNS:
            if forbidden in joined_command:
                raise FlashPlanError(
                    f"Blocked unsafe bootloader lock command in flash plan: {joined_command}"
                )
        step_index += 1
        steps.append(
            FlashStep(
                index=step_index,
                phase=phase,
                label=label,
                args=args,
                partition_name=partition_name,
                is_destructive=is_destructive,
                wait_for_fastbootd=wait_for_fastbootd,
            )
        )

    if official_script_steps:
        skipped_by_option = official_skipped
        for phase, label, args, part_name, is_destructive, wait_fastbootd in official_script_steps:
            add_step(
                phase,
                label,
                args,
                partition_name=part_name,
                is_destructive=is_destructive,
                wait_for_fastbootd=wait_fastbootd,
            )
        if auto_reboot:
            add_step("finalize", "Reboot system", ["reboot"])
        return FlashPlan(
            rom_dir=rom_dir,
            codename=codename,
            allowed_codenames=allowed_codenames,
            conversion_mode=mode,
            flash_mode=flash_mode,
            steps=steps,
            fastboot_exe=fastboot_exe,
            warnings=warnings,
            skipped_by_option=skipped_by_option,
            auto_reboot=auto_reboot,
            rom_region=rom_region,
        )

    # Tách phân vùng vật lý theo đúng thứ tự chuẩn của Xiaomi: firmware trước -> super/logical -> wipe -> boot/vbmeta
    early_physical, late_physical = split_physical_partitions(physical_parts)
    filtered_early = _filter_physical_partitions(
        early_physical, images_dir, skip_set, skipped_by_option, warnings
    )
    filtered_late = _filter_physical_partitions(
        late_physical, images_dir, skip_set, skipped_by_option, warnings
    )

    # Xóa trước boot_ab khi có flash boot (khớp script chuẩn Xiaomi tránh sót ảnh boot cũ)
    if any(normalize_partition_base_name(part) == "boot" for part in filtered_early + filtered_late):
        add_step("bootloader", "Erase boot_ab", ["erase", "boot_ab"], partition_name="boot_ab")

    def emit_physical_steps(part_list: List[str]) -> None:
        for part_name in part_list:
            image_file = images_dir / f"{part_name}.img"
            target_name = ab_target_name(part_name)
            if normalize_partition_base_name(part_name) == "imagefv":
                add_step(
                    "bootloader",
                    "Erase imagefv_ab",
                    ["erase", "imagefv_ab"],
                    partition_name="imagefv_ab",
                )
            add_step(
                "bootloader",
                f"Flash {target_name}",
                ["flash", target_name, str(image_file)],
                partition_name=target_name,
            )

    # Giai đoạn 1: Các phân vùng firmware ở chế độ bootloader
    emit_physical_steps(filtered_early)

    # Giai đoạn 2: super.img (MiFlash) HOẶC các phân vùng động trong fastbootd (Hybrid)
    if mode == ConversionMode.MIFLASH_SUPER:
        super_img = images_dir / "super.img"
        if not super_img.is_file():
            raise FlashPlanError("MiFlash mode detected but images/super.img is missing.")
        add_step("bootloader", "Flash super.img", ["flash", "super", str(super_img)], partition_name="super")
        if flash_mode == FlashMode.CLEAN_WIPE_DATA:
            add_step(
                "finalize",
                "Erase metadata",
                ["erase", "metadata"],
                partition_name="metadata",
                is_destructive=True,
            )
            metadata_img = images_dir / "metadata.img"
            if metadata_img.is_file():
                add_step(
                    "finalize",
                    "Flash metadata.img",
                    ["flash", "metadata", str(metadata_img)],
                    partition_name="metadata",
                    is_destructive=True,
                )
            userdata_img = images_dir / "userdata.img"
            if userdata_img.is_file():
                add_step(
                    "finalize",
                    "Flash userdata.img",
                    ["flash", "userdata", str(userdata_img)],
                    partition_name="userdata",
                    is_destructive=True,
                )
            else:
                add_step(
                    "finalize",
                    "Erase userdata (Factory Reset)",
                    ["erase", "userdata"],
                    partition_name="userdata",
                    is_destructive=True,
                )
        emit_physical_steps(filtered_late)
    else:
        emit_physical_steps(filtered_late)
        filtered_logical: List[str] = []
        for part_name in order_logical_partitions(logical_parts):
            if normalize_partition_base_name(part_name) in skip_set:
                skipped_by_option.append(part_name)
                continue
            filtered_logical.append(part_name)

        if filtered_logical:
            add_step(
                "transition",
                "Reboot to fastbootd",
                ["reboot", "fastboot"],
                wait_for_fastbootd=True,
            )
            for part_name in filtered_logical:
                image_file = images_dir / f"{part_name}.img"
                if not image_file.is_file():
                    continue
                for slot in ("a", "b"):
                    target_name = f"{part_name}_{slot}"
                    add_step(
                        "fastbootd",
                        f"Flash {target_name} (fastbootd)",
                        ["flash", target_name, str(image_file)],
                        partition_name=target_name,
                    )

    # Giai đoạn 3: Chốt slot hoạt động A, xóa dữ liệu (chế độ Hybrid Clean) và tự khởi động lại nếu bật
    add_step("finalize", "Set active slot A", ["set_active", "a"])

    if flash_mode == FlashMode.CLEAN_WIPE_DATA and mode == ConversionMode.HYBRID_FASTBOOTD:
        add_step(
            "finalize",
            "Erase metadata",
            ["erase", "metadata"],
            partition_name="metadata",
            is_destructive=True,
        )
        add_step(
            "finalize",
            "Erase userdata (Factory Reset)",
            ["erase", "userdata"],
            partition_name="userdata",
            is_destructive=True,
        )

    if auto_reboot:
        add_step("finalize", "Reboot system", ["reboot"])

    return FlashPlan(
        rom_dir=rom_dir,
        codename=codename,
        allowed_codenames=allowed_codenames,
        conversion_mode=mode,
        flash_mode=flash_mode,
        steps=steps,
        fastboot_exe=fastboot_exe,
        warnings=warnings,
        skipped_by_option=skipped_by_option,
        auto_reboot=auto_reboot,
        rom_region=rom_region,
    )


def evaluate_preflight_checks(
    device: Optional[DeviceInfo],
    plan: Optional[FlashPlan],
) -> Tuple[bool, bool, bool]:
    """Kiểm tra 3 lớp an toàn trước khi flash: (đang ở Fastboot, đã mở khóa Bootloader, khớp codename)."""
    is_fastboot_connected = bool(device and device.is_fastboot)
    is_bootloader_unlocked = bool(device and device.is_fastboot and device.unlocked is True)

    codename_matches = False
    if is_fastboot_connected and device and plan:
        device_product = device.product.strip().lower()
        allowed_codes = [code.strip().lower() for code in plan.allowed_codenames if code.strip()]
        if plan.codename and plan.codename.strip().lower() not in allowed_codes:
            allowed_codes.append(plan.codename.strip().lower())
        if device_product and allowed_codes:
            codename_matches = device_product in allowed_codes

    return is_fastboot_connected, is_bootloader_unlocked, codename_matches
