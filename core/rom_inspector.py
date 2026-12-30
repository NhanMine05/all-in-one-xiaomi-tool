"""Fast pre-extraction Recovery ROM (.zip) metadata and payload.bin partition inspector."""

from __future__ import annotations

import re
import subprocess
import threading
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QThread, Signal

from core.log_sanitizer import decode_subprocess_bytes
from core.models import (
    DEFAULT_LOGICAL_PARTITIONS,
    DynamicPartitionInfo,
    PartitionInfo,
    PartitionType,
    RomInfo,
    SDK_TO_ANDROID_VERSION,
    get_subprocess_creation_flags,
    parse_size_bytes,
)


ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
ANDROID_FINGERPRINT_RE = re.compile(r"^[^/]+/[^/]+/[^:]+:(\d+(?:\.\d+)?)/[^/]+/([^:]+)")
# Mã bản phát hành chuẩn của Xiaomi HyperOS / MIUI (vd: OS4.0.4.0.XPMMIXM, V14.0.6.0.TMCEUXM)
XIAOMI_RELEASE_VERSION_RE = re.compile(
    r"(?<![A-Za-z0-9])((?:OS|V)\d+(?:\.\d+){1,4}\.([A-Z]{3})([A-Z]{2})([A-Z]{2}))(?![A-Za-z0-9])",
    re.IGNORECASE,
)
BUILD_VARIANT_RE = re.compile(r"(?:^|[:\-_])(userdebug|user|eng)(?=[/\-_.]|$)", re.IGNORECASE)
FILENAME_ANDROID_VER_RE = re.compile(r"-(?:userdebug|user|eng)-(\d+(?:\.\d+)?)(?=-|\.|$)", re.IGNORECASE)
DATE_TOKEN_RE = re.compile(
    r"(?:^|[\-_.\s])(?:20\d{2}[-_.]?[01]\d[-_.]?[0-3]\d|[0-3]\d[01]\d20\d{2}|2[0-9][01]\d[0-3]\d)(?=$|[\-_.\s])"
)
TRAILING_HASH_RE = re.compile(r"[-_][0-9a-fA-F]{8,16}$")

# Ánh xạ mã vùng 2 ký tự (vị trí 4-5 trong mã 7 chữ cái) -> (Tên hiển thị, hậu tố tên gói Fastboot)
XIAOMI_REGION_CODE_MAP: Dict[str, Tuple[str, str]] = {
    "CN": ("China", "cn"),
    "MI": ("Global", "global"),
    "EU": ("EEA", "eea_global"),
    "IN": ("India", "in_global"),
    "ID": ("Indonesia", "id_global"),
    "RU": ("Russia", "ru_global"),
    "TW": ("Taiwan", "tw_global"),
    "TR": ("Turkey", "tr_global"),
    "JP": ("Japan", "jp_global"),
    "KR": ("Korea", "kr_global"),
    "LM": ("Latin America", "lm_global"),
    "ZA": ("South Africa", "za_global"),
}

# Các dấu hiệu vùng trong tên product (post-build) hoặc tên tệp ROM (ưu tiên cụm cụ thể trước _global chung)
_REGION_KEYWORD_RULES: Tuple[Tuple[Tuple[str, ...], str, str], ...] = (
    (("_eea_global", "_eea", "-eea-", "eea_global"), "EEA", "eea_global"),
    (("_tw_global", "_taiwan", "tw_global", "taiwan"), "Taiwan", "tw_global"),
    (("_in_global", "_india", "in_global", "india"), "India", "in_global"),
    (("_id_global", "_indonesia", "id_global", "indonesia"), "Indonesia", "id_global"),
    (("_ru_global", "_russia", "ru_global", "russia"), "Russia", "ru_global"),
    (("_tr_global", "_turkey", "tr_global", "turkey"), "Turkey", "tr_global"),
    (("_jp_global", "_japan", "jp_global", "japan"), "Japan", "jp_global"),
    (("_kr_global", "_korea", "kr_global", "korea"), "Korea", "kr_global"),
    (("_lm_global", "lm_global"), "Latin America", "lm_global"),
    (("_za_global", "za_global"), "South Africa", "za_global"),
    (("_china", "_cn_", "_cn-", "-cn-", "china"), "China", "cn"),
    (("_global", "-global-", "global"), "Global", "global"),
)
_XIAOMI_BRANDS = frozenset({"xiaomi", "redmi", "poco"})
PAREN_PART_RE = re.compile(
    r"([a-zA-Z0-9_.\-]+)\s*\(\s*([0-9][0-9.,]*\s*(?:TiB|GiB|MiB|KiB|TB|GB|MB|KB|B|bytes)?)\s*\)",
    re.IGNORECASE,
)
COLON_PART_RE = re.compile(
    r"^\s*([a-zA-Z0-9_.\-]+)\s*:\s*([0-9][0-9.,]*\s*(?:TiB|GiB|MiB|KiB|TB|GB|MB|KB|B|bytes)?)\s*$",
    re.IGNORECASE,
)
SPACE_PART_RE = re.compile(
    r"^\s*([a-zA-Z0-9_.\-]+)\s{2,}([0-9][0-9.,]*\s*(?:TiB|GiB|MiB|KiB|TB|GB|MB|KB|B|bytes)?)\s*$",
    re.IGNORECASE,
)

DUMPER_TERMINATE_WAIT_SECONDS = 2
DUMPER_READ_CHUNK_BYTES = 4096
DUMPER_ERROR_EXCERPT_LIMIT = 300
_IGNORED_DUMPER_TOKENS = frozenset({"payload.bin", "found", "partitions", "total"})


class RomInspectionError(RuntimeError):
    """Base error for ROM inspection failures."""


class InvalidRomError(RomInspectionError):
    """Raised when the ZIP is invalid or does not contain payload.bin."""


class MissingDumperError(RomInspectionError):
    """Raised when payload-dumper-go.exe is missing."""


def parse_key_value_text(text: str) -> Dict[str, str]:
    """Parse Android key=value metadata files safely."""
    result: Dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.strip()] = value.strip()
    return result


def parse_dynamic_partitions_info(text: str) -> DynamicPartitionInfo:
    """Parse dynamic_partitions_info.txt from an Android A/B or VAB Recovery ROM."""
    kv = parse_key_value_text(text)
    groups_raw = kv.get("super_partition_groups", "").strip()
    group_names = [g for g in re.split(r"[\s,]+", groups_raw) if g]

    primary_group = group_names[0] if group_names else "qti_dynamic_partitions"
    all_groups: Dict[str, int] = {}
    partitions: List[str] = []
    seen: set[str] = set()

    for grp in group_names:
        size_raw = kv.get(f"super_{grp}_group_size", "")
        if size_raw:
            try:
                all_groups[grp] = parse_size_bytes(size_raw)
            except ValueError:
                pass
        plist_raw = kv.get(f"super_{grp}_partition_list", "")
        for part in re.split(r"[\s,]+", plist_raw.strip()):
            if part and part not in seen:
                seen.add(part)
                partitions.append(part)

    # Also catch any super_*_partition_list keys even if super_partition_groups was omitted
    if not group_names:
        for key, value in kv.items():
            m = re.match(r"^super_(.+)_partition_list$", key)
            if m:
                grp = m.group(1)
                primary_group = grp
                for part in re.split(r"[\s,]+", value.strip()):
                    if part and part not in seen:
                        seen.add(part)
                        partitions.append(part)
            m_sz = re.match(r"^super_(.+)_group_size$", key)
            if m_sz:
                try:
                    all_groups[m_sz.group(1)] = parse_size_bytes(value)
                except ValueError:
                    pass

    group_size = all_groups.get(primary_group)
    super_dev_size: Optional[int] = None
    for dev_key in ("super_super_device_size", "super_block_device_size"):
        if dev_key in kv:
            try:
                super_dev_size = parse_size_bytes(kv[dev_key])
                break
            except ValueError:
                pass

    return DynamicPartitionInfo(
        group_name=primary_group,
        group_size=group_size,
        super_device_size=super_dev_size,
        partition_list=partitions,
        virtual_ab=kv.get("virtual_ab", "").lower() == "true",
        virtual_ab_compression=kv.get("virtual_ab_compression", "").lower() == "true",
        all_groups=all_groups,
    )


def extract_metadata_summary(meta: Dict[str, str]) -> Tuple[str, List[str], str, str, str, str]:
    """Return (codename, allowed_codenames, miui_ver, android_ver, sdk_level, security_patch)."""
    pre_device_raw = meta.get("pre-device", "").strip()
    allowed_codenames = [
        tok.strip() for tok in re.split(r"[,|;/\s]+", pre_device_raw) if tok.strip()
    ]
    codename = allowed_codenames[0] if allowed_codenames else ""

    post_build = meta.get("post-build", "").strip()
    incremental = meta.get("post-build-incremental", "").strip()
    sdk_level = meta.get("post-sdk-level", "").strip()
    security_patch = meta.get("post-security-patch-level", "").strip()

    android_ver = ""
    if post_build:
        m = ANDROID_FINGERPRINT_RE.match(post_build)
        if m:
            android_ver = m.group(1)
            if not incremental:
                incremental = m.group(2)
        if not codename:
            # Extract device from Brand/Product/Device:Android/...
            parts = post_build.split("/")
            if len(parts) >= 3:
                dev = parts[2].split(":")[0].strip()
                if dev:
                    codename = dev
                    allowed_codenames = [dev]

    if not android_ver and sdk_level in SDK_TO_ANDROID_VERSION:
        android_ver = SDK_TO_ANDROID_VERSION[sdk_level]

    return codename, allowed_codenames, incremental, android_ver, sdk_level, security_patch


def extract_release_version(
    miui_version: str = "",
    post_build: str = "",
    filename: str = "",
) -> str:
    """Trích mã bản ROM phát hành sạch (vd: `OS4.0.4.0.XPMMIXM`) thay cho chuỗi build nội bộ có ngày tháng."""
    for source in (miui_version, post_build, filename):
        if not source:
            continue
        match = XIAOMI_RELEASE_VERSION_RE.search(source)
        if match:
            return match.group(1).upper()
    return ""


def extract_build_variant(post_build: str = "", filename: str = "") -> str:
    """Lấy loại bản dựng (`user`, `userdebug`, `eng`) từ post-build hoặc tên tệp ROM."""
    for source in (post_build, filename):
        if not source:
            continue
        match = BUILD_VARIANT_RE.search(source)
        if match:
            return match.group(1).lower()
    return ""


def detect_rom_region(
    version: str = "",
    post_build: str = "",
    filename: str = "",
    codename: str = "",
) -> Tuple[str, str]:
    """Tự nhận diện khu vực ROM Xiaomi (China, Global, EEA, India, Taiwan, Russia...).

    Trả về `(tên_hiển_thị, slug_vùng)` như `("Global", "global")`, `("EEA", "eea_global")`, `("China", "cn")`.
    """
    # Ưu tiên 1: mã vùng 2 ký tự trong mã bản ROM 7 chữ cái (XPMMIXM -> MI, XPMCNXM -> CN, VMCEUXM -> EU...)
    for source in (version, post_build, filename):
        if not source:
            continue
        match = XIAOMI_RELEASE_VERSION_RE.search(source)
        if match:
            region_code = match.group(3).upper()
            if region_code in XIAOMI_REGION_CODE_MAP:
                return XIAOMI_REGION_CODE_MAP[region_code]

    # Ưu tiên 2: product trong post-build (`Xiaomi/myron_eea_global/myron:...`) hoặc tên tệp ROM
    product_token = ""
    brand_token = ""
    device_token = ""
    if post_build and "/" in post_build:
        parts = post_build.split("/")
        if len(parts) >= 3:
            brand_token = parts[0].strip().lower()
            product_token = parts[1].strip().lower()
            device_token = parts[2].split(":")[0].strip().lower()

    haystacks = [tok for tok in (product_token, (filename or "").strip().lower()) if tok]
    for haystack in haystacks:
        for keywords, display_name, slug in _REGION_KEYWORD_RULES:
            if any(kw in haystack for kw in keywords):
                return display_name, slug
        if re.search(r"(?:^|[_\-])cn(?:$|[_\-.])", haystack):
            return "China", "cn"

    # Ưu tiên 3: ROM Xiaomi nội địa China dùng product trần không có hậu tố `_global`
    bare_codename = (codename or device_token).strip().lower()
    if brand_token in _XIAOMI_BRANDS and product_token and product_token == device_token and "_" not in product_token:
        return "China", "cn"
    if filename:
        fname_low = Path(filename).name.lower()
        if bare_codename and fname_low.startswith(f"{bare_codename}-ota_full-"):
            return "China", "cn"

    return "", ""


def _strip_dates_and_hash(text: str) -> str:
    """Loại bỏ ngày tháng (YYYYMMDD / DDMMYYYY / YYMMDD), `-ota_full-` và mã băm cuối tên tệp."""
    cleaned = re.sub(r"-?ota_full-?", "-", text, flags=re.IGNORECASE)
    cleaned = TRAILING_HASH_RE.sub("", cleaned)
    cleaned = DATE_TOKEN_RE.sub("-", cleaned)
    cleaned = re.sub(r"[^a-zA-Z0-9._\-]+", "_", cleaned)
    cleaned = re.sub(r"[-_]{2,}", lambda m: m.group(0)[0], cleaned)
    return cleaned.strip("-_.")


def _format_android_tag(android_version: str, filename: str = "") -> str:
    ver = (android_version or "").strip()
    if not ver and filename:
        match = FILENAME_ANDROID_VER_RE.search(filename)
        if match:
            ver = match.group(1)
    if not ver:
        return ""
    # Chuẩn hóa số nguyên Android sang dạng X.0 giống tên ROM Xiaomi (17 -> 17.0, 15 -> 15.0)
    if ver.isdigit():
        return f"{ver}.0"
    return ver


def build_fastboot_rom_name(rom_info: RomInfo) -> str:
    """Tạo tên thư mục / gói nén Fastboot ROM sạch kèm vùng + phiên bản ROM, không chứa ngày tháng hay mã băm.

    Ví dụ: `myron_global-OS4.0.4.0.XPMMIXM-user-17.0` (khi nén thành `.zip` -> `myron_global-OS4.0.4.0.XPMMIXM-user-17.0.zip`).
    """
    filename = rom_info.zip_path.name if rom_info.zip_path else ""
    codename = re.sub(r"[^a-zA-Z0-9_]+", "", (rom_info.codename or "").strip().lower())
    if not codename and filename:
        stem_head = re.split(r"[-_](?:ota|global|eea|in|id|ru|tw|tr|jp|kr|cn|os\d|v\d)", Path(filename).stem, maxsplit=1, flags=re.IGNORECASE)[0]
        codename = re.sub(r"[^a-zA-Z0-9_]+", "", stem_head.lower())
    codename = codename or "xiaomi"

    region_slug = rom_info.rom_region_slug
    if not region_slug:
        _, region_slug = detect_rom_region(
            version=rom_info.miui_or_hyperos_version,
            post_build=rom_info.post_build,
            filename=filename,
            codename=codename,
        )

    if region_slug and not codename.endswith(f"_{region_slug}"):
        prefix = f"{codename}_{region_slug}"
    else:
        prefix = codename

    release_ver = extract_release_version(
        rom_info.miui_or_hyperos_version, rom_info.post_build, filename
    )
    version_part = release_ver or _strip_dates_and_hash(
        rom_info.miui_or_hyperos_version or (rom_info.zip_path.stem if rom_info.zip_path else "")
    )

    android_tag = _format_android_tag(rom_info.android_version, filename)
    variant = rom_info.build_variant or extract_build_variant(rom_info.post_build, filename) or ("user" if android_tag else "")

    parts = [prefix]
    if version_part and version_part.lower() != prefix.lower():
        parts.append(version_part)
    if variant and android_tag:
        parts.extend((variant, android_tag))
    elif android_tag:
        parts.append(android_tag)

    return "-".join(parts)


def _parse_dumper_size(raw: str) -> int:
    cleaned = raw.strip().replace(",", "")
    if cleaned.lower().endswith("bytes"):
        cleaned = cleaned[:-5].strip()
    try:
        return parse_size_bytes(cleaned)
    except ValueError:
        return 0


def parse_payload_dumper_list_output(output: str) -> List[Tuple[str, int]]:
    """Parse stdout/stderr of `payload-dumper-go -l <rom_zip>` into [(name, size_bytes)]."""
    cleaned = ANSI_ESCAPE_RE.sub("", output)
    results: List[Tuple[str, int]] = []
    seen: set[str] = set()

    def _add(name: str, size_str: str) -> None:
        key = name.strip()
        if not key or key.lower() in _IGNORED_DUMPER_TOKENS:
            return
        if key not in seen:
            seen.add(key)
            results.append((key, _parse_dumper_size(size_str)))

    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("payload version") or low.startswith("file ") or low.startswith("please"):
            continue
        if low.startswith("found partitions"):
            # Handle inline list after "Found partitions: boot (100 MB), ..."
            after = line.split(":", 1)[1] if ":" in line else ""
            for m in PAREN_PART_RE.finditer(after):
                _add(m.group(1), m.group(2))
            continue

        paren_matches = list(PAREN_PART_RE.finditer(line))
        if paren_matches:
            for m in paren_matches:
                _add(m.group(1), m.group(2))
            continue

        m_colon = COLON_PART_RE.match(line)
        if m_colon:
            _add(m_colon.group(1), m_colon.group(2))
            continue

        m_space = SPACE_PART_RE.match(line)
        if m_space:
            _add(m_space.group(1), m_space.group(2))
            continue

    return results


def classify_partitions(
    raw_partitions: List[Tuple[str, int]],
    dynamic_info: DynamicPartitionInfo,
) -> Tuple[List[PartitionInfo], bool]:
    """Classify each partition as Logical or Physical.

    Uses dynamic_partitions_info.txt partition_list primarily; falls back to
    DEFAULT_LOGICAL_PARTITIONS if the dynamic partition list is empty.
    """
    if dynamic_info.partition_list:
        logical_set = set(dynamic_info.partition_list)
        used_fallback = False
    else:
        logical_set = set(DEFAULT_LOGICAL_PARTITIONS)
        used_fallback = True

    classified: List[PartitionInfo] = []
    for name, size_bytes in raw_partitions:
        ptype = PartitionType.LOGICAL if name in logical_set else PartitionType.PHYSICAL
        classified.append(
            PartitionInfo(
                name=name,
                size_bytes=size_bytes,
                partition_type=ptype,
                selected=True,
            )
        )
    return classified, used_fallback


def _read_zip_text_entry(zf: zipfile.ZipFile, candidates: Tuple[str, ...]) -> Optional[str]:
    names_map = {n.lower(): n for n in zf.namelist()}
    for candidate in candidates:
        real = names_map.get(candidate.lower())
        if real:
            try:
                return zf.read(real).decode("utf-8", errors="replace")
            except Exception:
                return None
    return None


def _run_payload_dumper_list(
    payload_dumper_exe: Path,
    zip_path: Path,
    cancel_event: Optional[threading.Event] = None,
) -> str:
    """Chạy `payload-dumper-go -l <zip_path>` để liệt kê phân vùng mà không giải nén file .zip."""
    command = [str(payload_dumper_exe), "-l", str(zip_path)]
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=get_subprocess_creation_flags(),
        )
        output_chunks: List[bytes] = []
        assert process.stdout is not None
        while True:
            if cancel_event and cancel_event.is_set():
                process.terminate()
                try:
                    process.wait(timeout=DUMPER_TERMINATE_WAIT_SECONDS)
                except subprocess.TimeoutExpired:
                    process.kill()
                raise RomInspectionError("Inspection cancelled.")
            chunk = process.stdout.read(DUMPER_READ_CHUNK_BYTES)
            if not chunk and process.poll() is not None:
                break
            if chunk:
                output_chunks.append(chunk)
        exit_code = process.wait()
        combined_output = decode_subprocess_bytes(b"".join(output_chunks))
    except RomInspectionError:
        raise
    except OSError as exc:
        raise RomInspectionError(f"Failed to execute payload-dumper-go.exe: {exc}") from exc

    if exit_code != 0:
        raise RomInspectionError(
            f"payload-dumper-go -l failed (exit {exit_code}): "
            f"{combined_output.strip()[:DUMPER_ERROR_EXCERPT_LIMIT]}"
        )
    return combined_output


def inspect_rom_zip(
    zip_path: Path,
    payload_dumper_exe: Optional[Path],
    cancel_event: Optional[threading.Event] = None,
) -> RomInfo:
    """Kiểm tra Recovery ROM .zip trước khi giải nén: xác nhận payload.bin, đọc metadata và liệt kê phân vùng."""
    zip_path = Path(zip_path)
    if not zip_path.is_file():
        raise InvalidRomError(f"ROM file not found: {zip_path}")

    zip_size = zip_path.stat().st_size
    warnings: List[str] = []

    try:
        with zipfile.ZipFile(zip_path, "r") as zip_archive:
            entries_by_name = {info.filename.lower(): info for info in zip_archive.infolist()}
            payload_entry = entries_by_name.get("payload.bin")
            if payload_entry is None:
                raise InvalidRomError(
                    "Invalid Recovery ROM: 'payload.bin' was not found inside this .zip archive. "
                    "Only payload.bin-based Recovery ROMs (MIUI 13-14+ / HyperOS A/B & VAB) are supported."
                )
            payload_size = payload_entry.file_size

            meta_text = _read_zip_text_entry(
                zip_archive, ("META-INF/com/android/metadata", "metadata")
            )
            props_text = _read_zip_text_entry(zip_archive, ("payload_properties.txt",))
            dynamic_text = _read_zip_text_entry(zip_archive, ("dynamic_partitions_info.txt",))
    except InvalidRomError:
        raise
    except zipfile.BadZipFile as exc:
        raise InvalidRomError(
            f"Corrupt or unreadable .zip archive: {zip_path.name}"
        ) from exc
    except OSError as exc:
        raise InvalidRomError(f"Unable to open {zip_path.name}: {exc}") from exc

    metadata = parse_key_value_text(meta_text) if meta_text else {}
    if not meta_text:
        warnings.append("META-INF/com/android/metadata not found; codename may require manual check.")

    payload_props = parse_key_value_text(props_text) if props_text else {}
    if dynamic_text:
        dynamic_info = parse_dynamic_partitions_info(dynamic_text)
    else:
        dynamic_info = DynamicPartitionInfo()
        warnings.append(
            "dynamic_partitions_info.txt not found; using built-in logical partition fallback list."
        )

    codename, allowed_codenames, miui_version, android_version, sdk_level, security_patch = (
        extract_metadata_summary(metadata)
    )
    post_build = metadata.get("post-build", "")
    # Ưu tiên mã phiên bản phát hành chuẩn (vd: OS4.0.4.0.XPMMIXM) thay cho chuỗi build nội bộ có ngày tháng
    release_version = extract_release_version(miui_version, post_build, zip_path.name)
    display_version = release_version or miui_version
    rom_region, rom_region_slug = detect_rom_region(
        version=display_version,
        post_build=post_build,
        filename=zip_path.name,
        codename=codename,
    )
    build_variant = extract_build_variant(post_build, zip_path.name)
    if not android_version:
        android_match = FILENAME_ANDROID_VER_RE.search(zip_path.name)
        if android_match:
            android_version = android_match.group(1)

    if not payload_dumper_exe or not payload_dumper_exe.is_file():
        raise MissingDumperError(
            "payload-dumper-go.exe is missing. Open the Tools tab to download it automatically."
        )

    if cancel_event and cancel_event.is_set():
        raise RomInspectionError("Inspection cancelled.")

    combined_output = _run_payload_dumper_list(payload_dumper_exe, zip_path, cancel_event)
    raw_partitions = parse_payload_dumper_list_output(combined_output)
    if not raw_partitions:
        raise RomInspectionError(
            "payload-dumper-go succeeded but no partitions could be parsed from its output."
        )

    partitions, used_fallback = classify_partitions(raw_partitions, dynamic_info)

    return RomInfo(
        zip_path=zip_path,
        zip_size_bytes=zip_size,
        codename=codename,
        allowed_codenames=allowed_codenames,
        miui_or_hyperos_version=display_version,
        android_version=android_version,
        sdk_level=sdk_level,
        security_patch=security_patch,
        post_build=post_build,
        ota_type=metadata.get("ota-type", ""),
        rom_region=rom_region,
        rom_region_slug=rom_region_slug,
        build_variant=build_variant,
        payload_size_bytes=payload_size,
        payload_properties=payload_props,
        dynamic_info=dynamic_info,
        partitions=partitions,
        used_logical_fallback=used_fallback,
        inspection_warnings=warnings,
    )


class RomInspectorWorker(QThread):
    """Non-blocking Qt worker running ROM inspection off the main UI thread."""

    finished_ok = Signal(object)  # RomInfo
    failed = Signal(str, str)  # error_type, message
    log_message = Signal(str, str)

    def __init__(
        self,
        zip_path: Path,
        payload_dumper_exe: Optional[Path],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.zip_path = Path(zip_path)
        self.payload_dumper_exe = payload_dumper_exe
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        self.log_message.emit("INFO", f"Inspecting Recovery ROM: {self.zip_path.name}")
        try:
            info = inspect_rom_zip(
                self.zip_path,
                self.payload_dumper_exe,
                cancel_event=self._cancel_event,
            )
            region_part = f", region={info.rom_region}" if info.rom_region else ""
            self.log_message.emit(
                "OK",
                f"Detected device={info.codename or 'unknown'}{region_part}, "
                f"{len(info.partitions)} partitions "
                f"({len(info.logical_partitions)} logical, {len(info.physical_partitions)} physical).",
            )
            self.finished_ok.emit(info)
        except InvalidRomError as exc:
            self.log_message.emit("ERROR", str(exc))
            self.failed.emit("invalid_rom", str(exc))
        except MissingDumperError as exc:
            self.log_message.emit("ERROR", str(exc))
            self.failed.emit("missing_tool", str(exc))
        except RomInspectionError as exc:
            self.log_message.emit("WARN", str(exc))
            self.failed.emit("inspection_error", str(exc))
        except Exception as exc:
            self.log_message.emit("ERROR", f"Unexpected inspection error: {exc}")
            self.failed.emit("unexpected", str(exc))
