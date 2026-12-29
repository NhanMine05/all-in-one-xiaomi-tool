"""Lõi điều phối Qualcomm/Xiaomi ABL Patcher (tích hợp từ toolkit-windows-cu).

Giữ nguyên 100% nhị phân gốc (`extractfv.exe`, `patch_abl.exe`, `elf_inject.exe`,
`GenFw.exe`, `loader.elf`) và chuỗi xử lý 6 bước tạo `ABL_with_superfastboot.efi`
cùng `efisp_fakelock_global.efi`, nhưng tương thích hoàn toàn với PyInstaller `_MEIPASS`.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import struct
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

from PySide6.QtCore import QThread, Signal

from core.abl_hwc_patcher import patch_hwc_global_file
from core.models import IS_WINDOWS, format_bytes, get_app_root, get_resource_path

LOADER_PLACEHOLDER_MARKER = b"ABL_PLACEHOLDER!"

# Danh sách cố định các tệp/thư mục đầu ra khớp với clean.bat (chặn xóa nhầm ngoài phạm vi)
GENERATED_ARTIFACT_NAMES: Tuple[str, ...] = (
    "extracted",
    "ABL_original.efi",
    "ABL.efi",
    "patch_log.txt",
    "ABL_with_superfastboot.dll",
    "ABL_with_superfastboot.efi",
    "ABL_with_superfastboot.txt",
    "efisp_fakelock_global.efi",
)

STEP_IDS: Tuple[str, ...] = (
    "extract",
    "stage",
    "patch_abl",
    "elf_inject",
    "genfw",
    "hwc_global",
)

LogCallback = Callable[[str, str], None]  # (level, message)
StepCallback = Callable[[str, str, str, int], None]  # (step_id, state, detail, elapsed_ms)


@dataclass
class AblAssetStatus:
    """Trạng thái sẵn sàng của từng tệp nhị phân/tài nguyên lõi ABL Patcher."""

    key: str
    rel_path: str
    full_path: Path
    exists: bool
    size_bytes: int = 0
    note: str = ""


@dataclass
class AblInputDiagnostic:
    """Chẩn đoán nhanh tệp đầu vào (`abl.img` UEFI FV/ELF hoặc `LinuxLoader.efi` PE32+)."""

    path: Path
    exists: bool
    size_bytes: int = 0
    sha256_short: str = ""
    detected_kind: str = "unknown"  # "abl_fv_img", "pe_efi", "unknown"
    markers: List[str] = field(default_factory=list)
    extractfv_info: str = ""
    pe_count: int = 0
    bmp_count: int = 0


@dataclass
class AblPatchLogSummary:
    """Thông số kỹ thuật bóc tách từ `patch_log.txt` do `patch_abl.exe` tạo ra."""

    anchor_offset: str = "—"
    lock_register: str = "—"
    boot_patches: int = 0
    sink_patched: bool = False
    adrl_patches: int = 0
    warning_disabled: bool = False
    warning_cbz_offset: str = "—"
    global_var_offset: str = "—"
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    raw_text: str = ""


@dataclass
class AblOutputArtifact:
    """Thông tin một tệp hoặc thư mục đầu ra trong thư mục xuất ABL."""

    name: str
    path: Path
    exists: bool
    size_bytes: int = 0
    sha256_short: str = ""
    is_dir: bool = False


@dataclass
class AblPipelineConfig:
    """Cấu hình chạy quy trình vá ABL 6 bước."""

    input_path: Path
    output_dir: Path
    loader_elf_path: Optional[Path] = None
    build_superfastboot: bool = True
    build_hwc_global: bool = True
    extract_bmp_assets: bool = False
    keep_intermediate_dll: bool = False
    skip_extract_if_pe: bool = True


@dataclass
class AblPipelineResult:
    """Kết quả tổng hợp sau khi chạy quy trình 6 bước."""

    success: bool
    cancelled: bool = False
    error_message: str = ""
    recovery_hint: str = ""
    elapsed_ms: int = 0
    patch_summary: Optional[AblPatchLogSummary] = None
    hwc_log: str = ""
    outputs: List[AblOutputArtifact] = field(default_factory=list)
    patch_log_path: Optional[Path] = None


def get_abl_vendor_dir() -> Path:
    """Trả về đường dẫn `vendor/abl_patcher` (an toàn cả từ mã nguồn lẫn PyInstaller `_MEIPASS`)."""
    return get_resource_path("vendor", "abl_patcher")


def get_default_abl_output_dir() -> Path:
    """Thư mục xuất mặc định cho ảnh ABL đã vá (luôn ghi được, không chạm thư mục vendor)."""
    return get_app_root() / "output" / "abl_patched"


def compute_sha256_short(path: Path, length: int = 12) -> str:
    """Tính mã băm SHA-256 rút gọn (chữ hoa) cho một tệp tin."""
    if not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()[:length].upper()


def _get_dir_size(folder: Path) -> int:
    total = 0
    if not folder.exists():
        return 0
    for root, _, files in os.walk(folder):
        for fname in files:
            try:
                total += (Path(root) / fname).stat().st_size
            except OSError:
                pass
    return total


def _hidden_creationflags() -> int:
    return subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0


def run_abl_subprocess(
    cmd: List[str],
    cwd: Path,
    log_cb: Optional[LogCallback] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Tuple[int, str]:
    """Chạy tiến trình nhị phân ABL, stream nhật ký theo dòng và cho phép hủy tức thì."""
    cmd_display = " ".join(f'"{part}"' if " " in part else part for part in cmd)
    if log_cb:
        log_cb("CMD", f"$ {cmd_display}")

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_hidden_creationflags(),
        )
    except OSError as exc:
        err_msg = f"Failed to launch {cmd[0]}: {exc}"
        if log_cb:
            log_cb("ERROR", err_msg)
        return -1, err_msg

    output_lines: List[str] = []
    assert proc.stdout is not None
    while True:
        if cancel_check and cancel_check():
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
            if log_cb:
                log_cb("WARN", "Cancelled by user.")
            return -2, "\n".join(output_lines)

        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                break
            time.sleep(0.02)
            continue

        clean_line = line.rstrip("\r\n")
        output_lines.append(clean_line)
        if log_cb and clean_line.strip():
            lowered = clean_line.lower()
            if "error:" in lowered or ("failed" in lowered and "warning:" not in lowered):
                log_cb("ERROR", clean_line)
            elif "warning:" in lowered or "warrning:" in lowered:
                log_cb("WARN", clean_line)
            elif any(tok in lowered for tok in ("saved to", "created ", "[+]", "successfully")):
                log_cb("OK", clean_line)
            else:
                log_cb("INFO", clean_line)

    return proc.wait(), "\n".join(output_lines)


def check_abl_environment(vendor_dir: Optional[Path] = None) -> List[AblAssetStatus]:
    """Kiểm tra đủ 5 nhị phân/tài nguyên gốc trong `vendor/abl_patcher` + mô-đun HWC tích hợp."""
    root = vendor_dir or get_abl_vendor_dir()
    file_specs = (
        ("extractfv", "bin/extractfv.exe"),
        ("patch_abl", "bin/patch_abl.exe"),
        ("elf_inject", "bin/elf_inject.exe"),
        ("genfw", "bin/GenFw.exe"),
        ("loader", "loader.elf"),
    )
    statuses: List[AblAssetStatus] = []
    for key, rel in file_specs:
        full_path = root / rel
        exists = full_path.is_file()
        size = full_path.stat().st_size if exists else 0
        note = "OK" if exists else "Missing"
        if key == "loader" and exists:
            try:
                marker_off = full_path.read_bytes().find(LOADER_PLACEHOLDER_MARKER)
                note = f"Placeholder @ 0x{marker_off:X}" if marker_off >= 0 else "Missing ABL_PLACEHOLDER!"
            except OSError:
                note = "Unreadable"
        statuses.append(AblAssetStatus(key=key, rel_path=rel, full_path=full_path, exists=exists, size_bytes=size, note=note))

    hwc_module_path = Path(__file__).resolve().parent / "abl_hwc_patcher.py"
    statuses.append(
        AblAssetStatus(
            key="hwc_patcher",
            rel_path="core/abl_hwc_patcher.py",
            full_path=hwc_module_path,
            exists=True,
            size_bytes=hwc_module_path.stat().st_size if hwc_module_path.is_file() else 0,
            note="Built-in ARM64",
        )
    )
    return statuses


def inspect_abl_input(
    input_path: Path,
    vendor_dir: Optional[Path] = None,
    run_extractfv_probe: bool = True,
) -> AblInputDiagnostic:
    """Nhận dạng loại tệp đầu vào (PE32+ `.efi` hay ảnh ABL `_FVH`/ELF) và quét các dấu chuỗi đặc trưng."""
    if not input_path.is_file():
        return AblInputDiagnostic(path=input_path, exists=False)

    root = vendor_dir or get_abl_vendor_dir()
    size = input_path.stat().st_size
    sha_short = compute_sha256_short(input_path)
    data = input_path.read_bytes()

    if data[:2] == b"MZ":
        detected_kind = "pe_efi"
    elif b"_FVH" in data or data[:4] == b"\x7fELF":
        detected_kind = "abl_fv_img"
    else:
        detected_kind = "unknown"

    marker_checks = (
        (b"is not allowed in Lock State", "BootState anchor"),
        (b"androidboot.vbmeta.device_state", "vbmeta.device_state"),
        (b"Orange State", "Orange State warning"),
        (b" androidboot.hwc=", "androidboot.hwc"),
        (b"<!>global\x00", "HWC Global cave"),
        (LOADER_PLACEHOLDER_MARKER, "ABL_PLACEHOLDER!"),
        (b"_FVH", "UEFI _FVH"),
    )
    markers = [tag for needle, tag in marker_checks if needle in data]

    extractfv_info = ""
    pe_count = 0
    bmp_count = 0
    extractfv_exe = root / "bin" / "extractfv.exe"
    if run_extractfv_probe and IS_WINDOWS and extractfv_exe.is_file() and detected_kind != "pe_efi":
        rc, out = run_abl_subprocess([str(extractfv_exe), "-i", str(input_path)], cwd=input_path.parent)
        extractfv_info = out
        if rc == 0:
            match_pe = re.search(r"Total PE Files Found:\s*(\d+)", out)
            match_bmp = re.search(r"Total BMP Images Found:\s*(\d+)", out)
            pe_count = int(match_pe.group(1)) if match_pe else 0
            bmp_count = int(match_bmp.group(1)) if match_bmp else 0

    return AblInputDiagnostic(
        path=input_path,
        exists=True,
        size_bytes=size,
        sha256_short=sha_short,
        detected_kind=detected_kind,
        markers=markers,
        extractfv_info=extractfv_info,
        pe_count=pe_count,
        bmp_count=bmp_count,
    )


def parse_patch_log(raw_text: str) -> AblPatchLogSummary:
    """Bóc tách các chỉ số BootState / ADRL / Orange State từ nhật ký của `patch_abl.exe`."""
    summary = AblPatchLogSummary(raw_text=raw_text)
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("Anchor offset"):
            summary.anchor_offset = stripped.split(":", 1)[-1].strip()
        elif stripped.startswith("Lock register"):
            summary.lock_register = stripped.split(":", 1)[-1].strip()
        elif stripped.startswith("Boot patches:"):
            match = re.search(r"(\d+)", stripped)
            if match:
                summary.boot_patches = int(match.group(1))
        elif "Sink patched successfully" in stripped:
            summary.sink_patched = True
        elif stripped.startswith("ADRL patch applied:"):
            match = re.search(r"(\d+)", stripped)
            if match:
                summary.adrl_patches = int(match.group(1))
        elif "Patched CBZ at" in stripped and "warning disabled" in stripped:
            summary.warning_disabled = True
            match = re.search(r"0x[0-9A-Fa-f]+", stripped)
            if match:
                summary.warning_cbz_offset = match.group(0)
        elif stripped.startswith("Global variable offset"):
            summary.global_var_offset = stripped.split(":", 1)[-1].strip()
        elif stripped.lower().startswith(("warning:", "warrning:")):
            summary.warnings.append(stripped)
        elif stripped.lower().startswith("error:") or stripped == "Patching failed":
            summary.errors.append(stripped)
    return summary


def scan_abl_outputs(output_dir: Path) -> List[AblOutputArtifact]:
    """Liệt kê trạng thái 8 tệp/thư mục chuẩn trong thư mục xuất ABL."""
    items: List[AblOutputArtifact] = []
    for name in GENERATED_ARTIFACT_NAMES:
        fpath = output_dir / name
        exists = fpath.exists()
        is_dir = fpath.is_dir() if exists else (name == "extracted")
        size = _get_dir_size(fpath) if (exists and is_dir) else (fpath.stat().st_size if exists else 0)
        sha = compute_sha256_short(fpath) if (exists and not is_dir) else ""
        items.append(AblOutputArtifact(name=name, path=fpath, exists=exists, size_bytes=size, sha256_short=sha, is_dir=is_dir))
    return items


def clean_abl_outputs(
    paths: List[Path],
    output_dir: Path,
    log_cb: Optional[LogCallback] = None,
) -> Tuple[int, List[str]]:
    """Chỉ xóa các tệp/thư mục nằm trong danh sách trắng `GENERATED_ARTIFACT_NAMES` thuộc `output_dir`."""
    resolved_root = output_dir.resolve()
    removed = 0
    errors: List[str] = []
    for target in paths:
        resolved = target.resolve()
        # Chặn tuyệt đối xóa tệp ngoài output_dir hoặc ngoài danh sách đầu ra chuẩn
        if resolved.parent != resolved_root or resolved.name not in GENERATED_ARTIFACT_NAMES:
            msg = f"Protected path skipped: {target.name}"
            errors.append(msg)
            if log_cb:
                log_cb("WARN", msg)
            continue
        if not target.exists():
            continue
        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
            removed += 1
            if log_cb:
                log_cb("OK", f"Deleted: {target.name}")
        except OSError as exc:
            msg = f"Failed to delete {target.name}: {exc}"
            errors.append(msg)
            if log_cb:
                log_cb("ERROR", msg)
    return removed, errors


def run_extractfv(
    input_path: Path,
    output_dir: Path,
    mode: str = "default",
    info_only: bool = False,
    verbose: bool = True,
    vendor_dir: Optional[Path] = None,
    log_cb: Optional[LogCallback] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, str]:
    """Chạy `extractfv.exe` để kiểm tra (`-i`) hoặc trích xuất `LinuxLoader.efi` / BMP."""
    root = vendor_dir or get_abl_vendor_dir()
    exe = root / "bin" / "extractfv.exe"
    if not IS_WINDOWS:
        return False, "extractfv.exe requires Windows."
    if not exe.is_file():
        return False, f"Missing binary: {exe}"
    if not input_path.is_file():
        return False, f"Input file not found: {input_path}"

    cmd = [str(exe)]
    work_dir = input_path.parent
    if info_only:
        cmd.append("-i")
    else:
        output_dir.mkdir(parents=True, exist_ok=True)
        work_dir = output_dir
        cmd.extend(["-o", str(output_dir)])
        if mode in {"pe32", "bmp", "all"}:
            cmd.extend(["-e", mode])
    if verbose:
        cmd.append("-v")
    cmd.append(str(input_path))

    rc, out = run_abl_subprocess(cmd, cwd=work_dir, log_cb=log_cb, cancel_check=cancel_check)
    return rc == 0, out


def run_patch_abl(
    input_efi: Path,
    output_efi: Path,
    patch_log_path: Optional[Path] = None,
    vendor_dir: Optional[Path] = None,
    log_cb: Optional[LogCallback] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, AblPatchLogSummary]:
    """Chạy `patch_abl.exe` để vá BootState, ADRL Fake-Lock và tắt cảnh báo Orange State."""
    root = vendor_dir or get_abl_vendor_dir()
    exe = root / "bin" / "patch_abl.exe"
    if not IS_WINDOWS:
        return False, AblPatchLogSummary(errors=["patch_abl.exe requires Windows."])
    if not exe.is_file():
        return False, AblPatchLogSummary(errors=[f"Missing binary: {exe}"])
    if not input_efi.is_file():
        return False, AblPatchLogSummary(errors=[f"Input file not found: {input_efi}"])

    output_efi.parent.mkdir(parents=True, exist_ok=True)
    rc, out = run_abl_subprocess(
        [str(exe), str(input_efi), str(output_efi)],
        cwd=output_efi.parent,
        log_cb=log_cb,
        cancel_check=cancel_check,
    )
    if patch_log_path is not None:
        patch_log_path.parent.mkdir(parents=True, exist_ok=True)
        patch_log_path.write_text(out + "\n", encoding="utf-8")

    summary = parse_patch_log(out)
    ok = (rc == 0) and output_efi.is_file() and output_efi.stat().st_size > 0
    return ok, summary


def run_superfastboot_inject(
    loader_elf: Path,
    abl_efi: Path,
    output_efi: Path,
    keep_temp_dll: bool = False,
    vendor_dir: Optional[Path] = None,
    log_cb: Optional[LogCallback] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, str]:
    """Chạy cặp `elf_inject.exe` + `GenFw.exe` để tạo `ABL_with_superfastboot.efi`."""
    root = vendor_dir or get_abl_vendor_dir()
    if not IS_WINDOWS:
        return False, "elf_inject.exe and GenFw.exe require Windows."
    elf_inject_exe = root / "bin" / "elf_inject.exe"
    genfw_exe = root / "bin" / "GenFw.exe"
    for req in (elf_inject_exe, genfw_exe, loader_elf, abl_efi):
        if not req.is_file():
            return False, f"Missing required file: {req}"

    output_efi.parent.mkdir(parents=True, exist_ok=True)
    temp_dll = output_efi.with_suffix(".dll")

    rc1, out1 = run_abl_subprocess(
        [str(elf_inject_exe), str(loader_elf), str(abl_efi), str(temp_dll)],
        cwd=output_efi.parent,
        log_cb=log_cb,
        cancel_check=cancel_check,
    )
    if rc1 != 0 or not temp_dll.is_file():
        return False, f"elf_inject failed (code {rc1}):\n{out1}"

    rc2, out2 = run_abl_subprocess(
        [str(genfw_exe), "-e", "UEFI_APPLICATION", "-o", str(output_efi), str(temp_dll)],
        cwd=output_efi.parent,
        log_cb=log_cb,
        cancel_check=cancel_check,
    )
    if not keep_temp_dll and temp_dll.exists():
        try:
            temp_dll.unlink()
            if log_cb:
                log_cb("INFO", f"Cleaned intermediate file: {temp_dll.name}")
        except OSError:
            pass

    combined = f"{out1}\n{out2}".strip()
    ok = (rc2 == 0) and output_efi.is_file() and output_efi.stat().st_size > 0
    return ok, combined


def run_hwc_global(
    input_abl_efi: Path,
    output_efi: Path,
    log_cb: Optional[LogCallback] = None,
) -> Tuple[bool, str]:
    """Chạy vá `androidboot.hwc=global` trực tiếp bằng `core.abl_hwc_patcher` (đa nền tảng & frozen-safe)."""
    if log_cb:
        log_cb("CMD", f"$ patch_hwc_global {input_abl_efi.name} -> {output_efi.name}")

    def _forward(line: str) -> None:
        if not log_cb:
            return
        lowered = line.lower()
        if "saved to" in lowered or "applied:" in lowered:
            log_cb("OK", line)
        elif "not found" in lowered or "not applied" in lowered or "multiple" in lowered:
            log_cb("ERROR", line)
        else:
            log_cb("INFO", line)

    return patch_hwc_global_file(input_abl_efi, output_efi, log_cb=_forward)


def run_abl_pipeline(
    config: AblPipelineConfig,
    vendor_dir: Optional[Path] = None,
    step_cb: Optional[StepCallback] = None,
    log_cb: Optional[LogCallback] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> AblPipelineResult:
    """Thực thi trọn vẹn 6 bước giống `build.bat` (extractfv -> stage -> patch_abl -> elf_inject -> GenFw -> HWC Global)."""
    root = vendor_dir or get_abl_vendor_dir()
    t_total = time.perf_counter()

    def emit_step(step_id: str, state: str, detail: str, elapsed_ms: int = 0) -> None:
        if step_cb:
            step_cb(step_id, state, detail, elapsed_ms)

    def emit_log(level: str, msg: str) -> None:
        if log_cb:
            log_cb(level, msg)

    def is_cancelled() -> bool:
        return bool(cancel_check and cancel_check())

    if not IS_WINDOWS:
        return AblPipelineResult(
            success=False,
            error_message="Windows binaries (extractfv.exe, patch_abl.exe, elf_inject.exe, GenFw.exe) require Windows.",
        )

    missing = [item.rel_path for item in check_abl_environment(root) if not item.exists]
    if missing:
        return AblPipelineResult(
            success=False,
            error_message=f"Missing required assets: {', '.join(missing)}",
            recovery_hint="Verify vendor/abl_patcher/bin/ and loader.elf are intact.",
        )

    if not config.input_path.is_file():
        return AblPipelineResult(
            success=False,
            error_message=f"Input file not found: {config.input_path}",
        )

    out_dir = config.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    loader_path = config.loader_elf_path or (root / "loader.elf")
    extracted_dir = out_dir / "extracted"
    abl_original_path = out_dir / "ABL_original.efi"
    abl_patched_path = out_dir / "ABL.efi"
    patch_log_path = out_dir / "patch_log.txt"
    superfastboot_dll_path = out_dir / "ABL_with_superfastboot.dll"
    superfastboot_efi_path = out_dir / "ABL_with_superfastboot.efi"
    hwc_global_efi_path = out_dir / "efisp_fakelock_global.efi"

    for sid in STEP_IDS:
        emit_step(sid, "pending", "", 0)

    is_direct_pe = config.skip_extract_if_pe and (config.input_path.read_bytes()[:2] == b"MZ")

    # Bước 1: extractfv.exe
    if is_cancelled():
        return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")

    if is_direct_pe:
        emit_step("extract", "skipped", "PE32+ (.efi)", 0)
        emit_log("INFO", "Detected PE32+ (MZ) input -> skipping extractfv step.")
        staged_source = config.input_path
    else:
        t0 = time.perf_counter()
        emit_step("extract", "running", "", 0)
        extract_mode = "all" if config.extract_bmp_assets else "default"
        ok_ext, _ = run_extractfv(
            input_path=config.input_path,
            output_dir=extracted_dir,
            mode=extract_mode,
            info_only=False,
            verbose=True,
            vendor_dir=root,
            log_cb=log_cb,
            cancel_check=cancel_check,
        )
        dt = int((time.perf_counter() - t0) * 1000)
        if is_cancelled():
            emit_step("extract", "error", "Cancelled", dt)
            return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")

        candidate_loader = extracted_dir / "LinuxLoader.efi"
        if not ok_ext or not candidate_loader.is_file():
            efi_files = (
                sorted(extracted_dir.glob("*.efi"), key=lambda p: p.stat().st_size, reverse=True)
                if extracted_dir.is_dir()
                else []
            )
            if efi_files:
                candidate_loader = efi_files[0]
            else:
                emit_step("extract", "error", "No LinuxLoader.efi", dt)
                return AblPipelineResult(
                    success=False,
                    error_message="extractfv.exe did not produce LinuxLoader.efi from the input image.",
                    elapsed_ms=int((time.perf_counter() - t_total) * 1000),
                )
        staged_source = candidate_loader
        emit_step("extract", "done", f"{candidate_loader.name} ({format_bytes(candidate_loader.stat().st_size)})", dt)

    # Bước 2: Lưu ABL_original.efi (copy thay vì move để bảo toàn bản trích trong extracted/)
    if is_cancelled():
        return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")
    t0 = time.perf_counter()
    emit_step("stage", "running", "", 0)
    try:
        if staged_source.resolve() != abl_original_path.resolve():
            shutil.copy2(staged_source, abl_original_path)
        dt = int((time.perf_counter() - t0) * 1000)
        emit_step("stage", "done", format_bytes(abl_original_path.stat().st_size), dt)
        emit_log("OK", f"Staged: {abl_original_path}")
    except OSError as exc:
        dt = int((time.perf_counter() - t0) * 1000)
        emit_step("stage", "error", str(exc), dt)
        return AblPipelineResult(success=False, error_message=f"Failed to stage ABL_original.efi: {exc}")

    # Bước 3: patch_abl.exe
    if is_cancelled():
        return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")
    t0 = time.perf_counter()
    emit_step("patch_abl", "running", "", 0)
    ok_patch, patch_summary = run_patch_abl(
        input_efi=abl_original_path,
        output_efi=abl_patched_path,
        patch_log_path=patch_log_path,
        vendor_dir=root,
        log_cb=log_cb,
        cancel_check=cancel_check,
    )
    dt = int((time.perf_counter() - t0) * 1000)
    if is_cancelled():
        emit_step("patch_abl", "error", "Cancelled", dt)
        return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")
    if not ok_patch:
        emit_step("patch_abl", "error", "patch_abl failed", dt)
        err_detail = "; ".join(patch_summary.errors) if patch_summary.errors else "patch_abl.exe failed."
        return AblPipelineResult(
            success=False,
            error_message=err_detail,
            elapsed_ms=int((time.perf_counter() - t_total) * 1000),
            patch_summary=patch_summary,
            patch_log_path=patch_log_path if patch_log_path.is_file() else None,
        )
    emit_step(
        "patch_abl",
        "done",
        f"Boot:{patch_summary.boot_patches} · ADRL:{patch_summary.adrl_patches}",
        dt,
    )

    # Bước 4 & 5: elf_inject.exe + GenFw.exe
    if config.build_superfastboot:
        if is_cancelled():
            return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")
        t0 = time.perf_counter()
        emit_step("elf_inject", "running", "", 0)
        rc_inj, out_inj = run_abl_subprocess(
            [str(root / "bin" / "elf_inject.exe"), str(loader_path), str(abl_patched_path), str(superfastboot_dll_path)],
            cwd=out_dir,
            log_cb=log_cb,
            cancel_check=cancel_check,
        )
        dt = int((time.perf_counter() - t0) * 1000)
        if is_cancelled():
            emit_step("elf_inject", "error", "Cancelled", dt)
            return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")
        if rc_inj != 0 or not superfastboot_dll_path.is_file():
            emit_step("elf_inject", "error", "elf_inject failed", dt)
            return AblPipelineResult(
                success=False,
                error_message=f"elf_inject.exe failed: {out_inj}",
                elapsed_ms=int((time.perf_counter() - t_total) * 1000),
                patch_summary=patch_summary,
                patch_log_path=patch_log_path,
            )
        emit_step("elf_inject", "done", format_bytes(superfastboot_dll_path.stat().st_size), dt)

        if is_cancelled():
            return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")
        t0 = time.perf_counter()
        emit_step("genfw", "running", "", 0)
        rc_fw, out_fw = run_abl_subprocess(
            [str(root / "bin" / "GenFw.exe"), "-e", "UEFI_APPLICATION", "-o", str(superfastboot_efi_path), str(superfastboot_dll_path)],
            cwd=out_dir,
            log_cb=log_cb,
            cancel_check=cancel_check,
        )
        if not config.keep_intermediate_dll and superfastboot_dll_path.exists():
            try:
                superfastboot_dll_path.unlink()
                emit_log("INFO", "Deleted intermediate file: ABL_with_superfastboot.dll")
            except OSError:
                pass
        dt = int((time.perf_counter() - t0) * 1000)
        if is_cancelled():
            emit_step("genfw", "error", "Cancelled", dt)
            return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")
        if rc_fw != 0 or not superfastboot_efi_path.is_file():
            emit_step("genfw", "error", "GenFw failed", dt)
            return AblPipelineResult(
                success=False,
                error_message=f"GenFw.exe failed: {out_fw}",
                elapsed_ms=int((time.perf_counter() - t_total) * 1000),
                patch_summary=patch_summary,
                patch_log_path=patch_log_path,
            )
        emit_step("genfw", "done", format_bytes(superfastboot_efi_path.stat().st_size), dt)
    else:
        emit_step("elf_inject", "skipped", "", 0)
        emit_step("genfw", "skipped", "", 0)

    # Bước 6: Vá androidboot.hwc=global trực tiếp trong Python
    hwc_log = ""
    if config.build_hwc_global:
        if is_cancelled():
            return AblPipelineResult(success=False, cancelled=True, error_message="Cancelled.")
        t0 = time.perf_counter()
        emit_step("hwc_global", "running", "", 0)
        ok_hwc, hwc_log = run_hwc_global(
            input_abl_efi=abl_patched_path,
            output_efi=hwc_global_efi_path,
            log_cb=log_cb,
        )
        dt = int((time.perf_counter() - t0) * 1000)
        if not ok_hwc:
            emit_step("hwc_global", "error", "HWC site not matched", dt)
            return AblPipelineResult(
                success=False,
                error_message=f"HWC global patch failed:\n{hwc_log}",
                elapsed_ms=int((time.perf_counter() - t_total) * 1000),
                patch_summary=patch_summary,
                hwc_log=hwc_log,
                outputs=scan_abl_outputs(out_dir),
                patch_log_path=patch_log_path,
            )
        emit_step("hwc_global", "done", format_bytes(hwc_global_efi_path.stat().st_size), dt)
    else:
        emit_step("hwc_global", "skipped", "", 0)

    total_ms = int((time.perf_counter() - t_total) * 1000)
    emit_log("OK", f"ABL pipeline finished in {total_ms} ms.")
    return AblPipelineResult(
        success=True,
        elapsed_ms=total_ms,
        patch_summary=patch_summary,
        hwc_log=hwc_log,
        outputs=scan_abl_outputs(out_dir),
        patch_log_path=patch_log_path if patch_log_path.is_file() else None,
    )


@dataclass
class AblDiffRegion:
    """Một vùng byte liên tiếp khác nhau giữa hai tệp ABL / EFISP."""

    offset: int
    length: int
    bytes_a: bytes
    bytes_b: bytes


@dataclass
class AblFileSummary:
    """Bản tóm tắt cấu trúc nhị phân của một tệp ABL hoặc EFISP phục vụ so sánh."""

    path: Path
    size_bytes: int
    sha256: str
    detected_kind: str  # "pe_efi", "abl_fv_img", "efisp_fat_img", "elf_raw", "unknown"
    pe_info: str = ""
    markers: List[str] = field(default_factory=list)
    cmdline_tokens: List[str] = field(default_factory=list)
    efi_entries: List[str] = field(default_factory=list)


@dataclass
class AblCompareResult:
    """Kết quả đối chiếu chi tiết giữa hai tệp ABL / EFISP."""

    file_a: AblFileSummary
    file_b: AblFileSummary
    identical: bool
    size_delta: int
    changed_bytes: int
    diff_regions: List[AblDiffRegion] = field(default_factory=list)
    total_diff_regions: int = 0
    markers_only_a: List[str] = field(default_factory=list)
    markers_only_b: List[str] = field(default_factory=list)
    tokens_only_a: List[str] = field(default_factory=list)
    tokens_only_b: List[str] = field(default_factory=list)


_COMPARE_CHUNK_SIZE = 4096
_MAX_DIFF_REGIONS = 64
_DIFF_PREVIEW_BYTES = 16
_CMDLINE_TOKEN_RE = re.compile(rb"androidboot\.[A-Za-z0-9_.-]{1,48}(?:=[A-Za-z0-9_.,:/-]{0,48})?")
_EFI_NAME_RE = re.compile(rb"[A-Za-z0-9_.-]{2,48}\.efi", re.IGNORECASE)
_COMPARE_MARKER_CHECKS: Tuple[Tuple[bytes, str], ...] = (
    (b"_FVH", "UEFI _FVH"),
    (b"is not allowed in Lock State", "BootState anchor"),
    (b"androidboot.vbmeta.device_state", "vbmeta.device_state"),
    (b"Orange State", "Orange State warning"),
    (b" androidboot.hwc=", "androidboot.hwc="),
    (b"<!>global\x00", "HWC Global cave"),
    (LOADER_PLACEHOLDER_MARKER, "ABL_PLACEHOLDER!"),
    (b"flashing unlock", "SuperFastboot / Fastboot"),
)


def _safe_ascii_preview(chunk: bytes) -> str:
    return "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk)


def _parse_pe_summary(data: bytes) -> str:
    """Đọc nhanh header PE32+ (kiến trúc, entry point và danh sách section) không cần thư viện ngoài."""
    if len(data) < 0x40 or data[:2] != b"MZ":
        return ""
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset + 24 > len(data) or data[pe_offset : pe_offset + 4] != b"PE\x00\x00":
        return ""
    machine, num_sections, _, _, _, opt_size, _ = struct.unpack_from("<HHIIIHH", data, pe_offset + 4)
    arch_map = {0xAA64: "AArch64", 0x01C4: "ARMv7", 0x8664: "x86_64", 0x014C: "x86"}
    arch = arch_map.get(machine, f"0x{machine:04X}")
    entry_rva = 0
    if opt_size >= 20 and pe_offset + 24 + 20 <= len(data):
        entry_rva = struct.unpack_from("<I", data, pe_offset + 24 + 16)[0]
    sec_start = pe_offset + 24 + opt_size
    sec_names: List[str] = []
    for idx in range(min(num_sections, 16)):
        off = sec_start + idx * 40
        if off + 8 > len(data):
            break
        raw_name = data[off : off + 8].split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()
        if raw_name:
            sec_names.append(raw_name)
    sec_text = f" ({', '.join(sec_names)})" if sec_names else ""
    return f"{arch} · EP 0x{entry_rva:X} · {num_sections} sec{sec_text}"


def _detect_fat_efisp(data: bytes) -> bool:
    """Nhận diện ảnh phân vùng FAT12/16/32 (EFISP) qua boot sector hoặc chữ ký FAT."""
    if len(data) < 512:
        return False
    has_boot_sig = data[510:512] == b"\x55\xAA"
    fat_markers = (data[54:62], data[82:90])
    if any(m.startswith((b"FAT12", b"FAT16", b"FAT32")) for m in fat_markers):
        return True
    return has_boot_sig and (b"FAT32" in data[:1024] or b"FAT16" in data[:1024] or b"EFI" in data[:4096])


def _summarize_abl_or_efisp_bytes(path: Path, data: bytes) -> AblFileSummary:
    sha_full = hashlib.sha256(data).hexdigest().upper()
    pe_info = _parse_pe_summary(data)
    is_fat = _detect_fat_efisp(data)

    if pe_info:
        kind = "pe_efi"
    elif is_fat:
        kind = "efisp_fat_img"
    elif b"_FVH" in data:
        kind = "abl_fv_img"
    elif data[:4] == b"\x7fELF":
        kind = "elf_raw"
    else:
        kind = "unknown"

    markers: List[str] = []
    if pe_info:
        markers.append("PE32+ UEFI")
    if is_fat:
        markers.append("FAT / EFISP")
    for needle, label in _COMPARE_MARKER_CHECKS:
        if needle in data:
            markers.append(label)

    tokens = sorted({m.group(0).decode("ascii", errors="ignore") for m in _CMDLINE_TOKEN_RE.finditer(data)})
    efi_entries = sorted({m.group(0).decode("ascii", errors="ignore") for m in _EFI_NAME_RE.finditer(data)})

    return AblFileSummary(
        path=path,
        size_bytes=len(data),
        sha256=sha_full,
        detected_kind=kind,
        pe_info=pe_info,
        markers=markers,
        cmdline_tokens=tokens,
        efi_entries=efi_entries,
    )


def _scan_byte_diff_regions(
    data_a: bytes,
    data_b: bytes,
    max_regions: int = _MAX_DIFF_REGIONS,
) -> Tuple[int, int, List[AblDiffRegion]]:
    """Quét nhanh theo khối 4 KB để đếm byte khác biệt và gom các vùng offset liên tiếp."""
    common_len = min(len(data_a), len(data_b))
    changed_bytes = abs(len(data_b) - len(data_a))
    regions: List[AblDiffRegion] = []
    total_regions = 0

    in_diff = False
    region_start = 0

    def _close_region(end_offset: int) -> None:
        nonlocal total_regions
        total_regions += 1
        if len(regions) < max_regions:
            length = end_offset - region_start
            preview_end = min(end_offset, region_start + _DIFF_PREVIEW_BYTES)
            regions.append(
                AblDiffRegion(
                    offset=region_start,
                    length=length,
                    bytes_a=data_a[region_start:preview_end],
                    bytes_b=data_b[region_start:preview_end],
                )
            )

    for chunk_start in range(0, common_len, _COMPARE_CHUNK_SIZE):
        chunk_end = min(chunk_start + _COMPARE_CHUNK_SIZE, common_len)
        if data_a[chunk_start:chunk_end] == data_b[chunk_start:chunk_end]:
            if in_diff:
                _close_region(chunk_start)
                in_diff = False
            continue
        for pos in range(chunk_start, chunk_end):
            if data_a[pos] != data_b[pos]:
                changed_bytes += 1
                if not in_diff:
                    region_start = pos
                    in_diff = True
            elif in_diff:
                _close_region(pos)
                in_diff = False

    if in_diff:
        _close_region(common_len)

    return changed_bytes, total_regions, regions


def compare_abl_files(path_a: Path, path_b: Path) -> AblCompareResult:
    """So sánh toàn diện 2 tệp ABL / EFISP (SHA-256, PE32+/FAT, cờ patch, chuỗi androidboot và offset byte)."""
    if not path_a.is_file():
        raise FileNotFoundError(f"File A not found: {path_a}")
    if not path_b.is_file():
        raise FileNotFoundError(f"File B not found: {path_b}")

    data_a = path_a.read_bytes()
    data_b = path_b.read_bytes()
    summary_a = _summarize_abl_or_efisp_bytes(path_a, data_a)
    summary_b = _summarize_abl_or_efisp_bytes(path_b, data_b)
    size_delta = len(data_b) - len(data_a)

    if data_a == data_b:
        return AblCompareResult(
            file_a=summary_a,
            file_b=summary_b,
            identical=True,
            size_delta=0,
            changed_bytes=0,
        )

    changed_bytes, total_regions, regions = _scan_byte_diff_regions(data_a, data_b)
    set_markers_a, set_markers_b = set(summary_a.markers), set(summary_b.markers)
    set_tokens_a, set_tokens_b = set(summary_a.cmdline_tokens), set(summary_b.cmdline_tokens)
    markers_only_a = [m for m in summary_a.markers if m not in set_markers_b]
    markers_only_b = [m for m in summary_b.markers if m not in set_markers_a]
    tokens_only_a = sorted(set_tokens_a - set_tokens_b)
    tokens_only_b = sorted(set_tokens_b - set_tokens_a)

    return AblCompareResult(
        file_a=summary_a,
        file_b=summary_b,
        identical=False,
        size_delta=size_delta,
        changed_bytes=changed_bytes,
        diff_regions=regions,
        total_diff_regions=total_regions,
        markers_only_a=markers_only_a,
        markers_only_b=markers_only_b,
        tokens_only_a=tokens_only_a,
        tokens_only_b=tokens_only_b,
    )


def format_abl_diff_report(result: AblCompareResult) -> str:
    """Định dạng báo cáo đối chiếu byte & chuỗi dạng monospace gọn để hiển thị trên UI."""
    lines: List[str] = []
    if result.identical:
        lines.append(f"[IDENTICAL] SHA-256 = {result.file_a.sha256}")
        return "\n".join(lines)

    delta_sign = "+" if result.size_delta > 0 else ""
    lines.append(
        f"Changed bytes: {result.changed_bytes:,} | Size delta (B - A): {delta_sign}{result.size_delta:,} B "
        f"| Modified regions: {result.total_diff_regions}"
    )

    if result.markers_only_a or result.markers_only_b:
        lines.append("")
        lines.append("=== Marker Differences ===")
        for item in result.markers_only_a:
            lines.append(f"  - [A only] {item}")
        for item in result.markers_only_b:
            lines.append(f"  + [B only] {item}")

    if result.tokens_only_a or result.tokens_only_b:
        lines.append("")
        lines.append("=== androidboot.* String Differences ===")
        for tok in result.tokens_only_a[:30]:
            lines.append(f"  - {tok}")
        for tok in result.tokens_only_b[:30]:
            lines.append(f"  + {tok}")

    if result.file_a.efi_entries or result.file_b.efi_entries:
        set_a, set_b = set(result.file_a.efi_entries), set(result.file_b.efi_entries)
        if set_a != set_b:
            lines.append("")
            lines.append("=== Embedded .efi Name Differences ===")
            for name in sorted(set_a - set_b):
                lines.append(f"  - {name}")
            for name in sorted(set_b - set_a):
                lines.append(f"  + {name}")

    if result.diff_regions:
        lines.append("")
        shown = len(result.diff_regions)
        suffix = f" (showing first {shown}/{result.total_diff_regions})" if result.total_diff_regions > shown else ""
        lines.append(f"=== Modified Byte Offsets{suffix} ===")
        for region in result.diff_regions:
            hex_a = region.bytes_a.hex(" ").upper()
            hex_b = region.bytes_b.hex(" ").upper()
            ellipsis = " ..." if region.length > len(region.bytes_a) else ""
            ascii_a = _safe_ascii_preview(region.bytes_a)
            ascii_b = _safe_ascii_preview(region.bytes_b)
            lines.append(
                f"  0x{region.offset:08X} (+{region.length} B): {hex_a}{ellipsis}  ->  {hex_b}{ellipsis}"
            )
            if ascii_a.strip(".") or ascii_b.strip("."):
                lines.append(f"               ASCII: \"{ascii_a}\"  ->  \"{ascii_b}\"")

    if result.size_delta != 0:
        min_len = min(result.file_a.size_bytes, result.file_b.size_bytes)
        extra_owner = "B" if result.size_delta > 0 else "A"
        lines.append("")
        lines.append(f"=== Trailing Bytes ===\n  File {extra_owner} has {abs(result.size_delta):,} extra byte(s) starting at 0x{min_len:08X}")

    return "\n".join(lines)


class AblTaskWorker(QThread):
    """Luồng nền gọn dùng chung cho quy trình 6 bước, kiểm tra nhanh và 4 công cụ lẻ ABL."""

    log_message = Signal(str, str)
    step_changed = Signal(str, str, str, int)
    finished_result = Signal(object)
    failed = Signal(str)

    def __init__(self, task_fn: Callable[..., Any], parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self._task_fn = task_fn
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        try:
            result = self._task_fn(
                lambda lvl, msg: self.log_message.emit(lvl, msg),
                lambda sid, st, det, ms: self.step_changed.emit(sid, st, det, ms),
                self.is_cancelled,
            )
            self.finished_result.emit(result)
        except Exception as exc:  # pragma: no cover - lớp bảo vệ dự phòng
            self.failed.emit(str(exc))
