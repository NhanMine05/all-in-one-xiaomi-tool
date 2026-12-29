"""Kiểm thử tích hợp lõi & giao diện ABL / SuperFastboot Patcher."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from core import abl_hwc_patcher, abl_patcher
from core.i18n import I18nManager
from ui.abl_patcher_page import AblPatcherPage


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_bundled_abl_assets_present_and_loader_has_placeholder() -> None:
    statuses = abl_patcher.check_abl_environment()
    assert len(statuses) == 6
    missing = [item.rel_path for item in statuses if not item.exists]
    assert missing == [], f"Thiếu tệp lõi ABL Patcher: {missing}"
    loader = next(item for item in statuses if item.key == "loader")
    assert "0x2DAD4" in loader.note


def test_parse_patch_log_extracts_bootstate_adrl_and_orange_metrics() -> None:
    sample = """
Anchor offset : 0x1A2B0
Lock register : W8
Sink patched successfully.
Boot patches: 2
ADRL patch applied: 1 location(s)
Global variable offset (for warning patch): 0x99880
Patched CBZ at 0x33120 to use WZR, warning disabled
Warning: Failed to patch ABL GBL
Saved to ABL.efi
"""
    summary = abl_patcher.parse_patch_log(sample)
    assert summary.anchor_offset == "0x1A2B0"
    assert summary.lock_register == "W8"
    assert summary.boot_patches == 2
    assert summary.sink_patched is True
    assert summary.adrl_patches == 1
    assert summary.warning_disabled is True
    assert summary.warning_cbz_offset == "0x33120"
    assert summary.global_var_offset == "0x99880"
    assert len(summary.warnings) == 1
    assert summary.errors == []


def test_inspect_abl_input_detects_pe_and_fv_markers(tmp_path: Path) -> None:
    fake_efi = tmp_path / "LinuxLoader.efi"
    fake_efi.write_bytes(b"MZ\x90\x00" + b"is not allowed in Lock State" + b" androidboot.hwc=" + b"Orange State")
    diag_pe = abl_patcher.inspect_abl_input(fake_efi, run_extractfv_probe=False)
    assert diag_pe.exists is True
    assert diag_pe.detected_kind == "pe_efi"
    assert "BootState anchor" in diag_pe.markers
    assert "androidboot.hwc" in diag_pe.markers
    assert "Orange State warning" in diag_pe.markers

    fake_fv = tmp_path / "abl.img"
    fake_fv.write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 32 + b"_FVH" + b"\x00" * 32)
    diag_fv = abl_patcher.inspect_abl_input(fake_fv, run_extractfv_probe=False)
    assert diag_fv.detected_kind == "abl_fv_img"
    assert "UEFI _FVH" in diag_fv.markers


def test_clean_abl_outputs_blocks_protected_or_outside_paths(tmp_path: Path) -> None:
    out_dir = tmp_path / "abl_out"
    out_dir.mkdir()
    outside = tmp_path / "ABL.efi"
    outside.write_bytes(b"OUTSIDE")
    unlisted = out_dir / "keep_me.bin"
    unlisted.write_bytes(b"KEEP")
    gen_log = out_dir / "patch_log.txt"
    gen_log.write_text("ok", encoding="utf-8")
    gen_dir = out_dir / "extracted"
    gen_dir.mkdir()
    (gen_dir / "LinuxLoader.efi").write_bytes(b"MZ")

    removed, errors = abl_patcher.clean_abl_outputs([outside, unlisted, gen_log, gen_dir], out_dir)
    assert removed == 2
    assert len(errors) == 2
    assert outside.exists()
    assert unlisted.exists()
    assert not gen_log.exists()
    assert not gen_dir.exists()


def test_hwc_global_patcher_patches_synthetic_entry_site(tmp_path: Path) -> None:
    # Dựng bộ đệm ARM64 tối thiểu khớp chiến lược 1 (_patch_hwc_entry_value) để kiểm tra độ chính xác byte
    buf = bytearray(0x2000)
    hwc_off = 0x1000
    buf[hwc_off : hwc_off + len(b" androidboot.hwc=\0")] = b" androidboot.hwc=\0"

    code_off = 0x100
    abl_hwc_patcher._write_instr(buf, code_off, abl_hwc_patcher._encode_adrp(1, code_off, hwc_off))
    abl_hwc_patcher._write_instr(buf, code_off + 4, abl_hwc_patcher._encode_add_x_imm(1, 1, hwc_off & 0xFFF))
    abl_hwc_patcher._write_instr(buf, code_off + 8, abl_hwc_patcher._encode_add_x_imm(2, 31, 0x20))
    abl_hwc_patcher._write_instr(buf, code_off + 12, abl_hwc_patcher._encode_movz_w(0, 1))
    abl_hwc_patcher._write_instr(buf, code_off + 16, 0xAA1403E3)  # MOV X3, X20
    abl_hwc_patcher._write_instr(buf, code_off + 20, 0x2A1503E4)  # MOV W4, W21
    abl_hwc_patcher._write_instr(buf, code_off + 24, abl_hwc_patcher._encode_movz_w(5, 2))
    abl_hwc_patcher._write_instr(buf, code_off + 28, abl_hwc_patcher._encode_bl(code_off + 28, 0x400))

    in_efi = tmp_path / "ABL.efi"
    out_efi = tmp_path / "efisp_fakelock_global.efi"
    in_efi.write_bytes(buf)

    ok, log_text = abl_patcher.run_hwc_global(in_efi, out_efi)
    assert ok is True, log_text
    assert out_efi.is_file()
    patched_bytes = out_efi.read_bytes()
    assert b"<!>global\0" in patched_bytes
    # Lệnh MOVZ W5, #6 (độ dài "global") phải được ghi tại code_off + 24
    len_inst = abl_hwc_patcher.decode_inst(abl_hwc_patcher._read_instr(bytearray(patched_bytes), code_off + 24))
    assert len_inst.type == abl_hwc_patcher.INST_MOVZ_W and len_inst.rt == 5 and len_inst.imm == 6


def test_abl_patcher_page_renders_loads_image_and_retranslates(qapp: QApplication, tmp_path: Path) -> None:
    i18n = I18nManager(initial_lang="vi")
    page = AblPatcherPage(i18n)
    try:
        assert page._tabs.count() == 4
        assert "6/6" in page._env_pill._text

        sample_abl = tmp_path / "abl.img"
        sample_abl.write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"_FVH" + b"Orange State")
        page.load_image(str(sample_abl))
        assert page._dropzone.loaded_path == sample_abl
        assert page._t1_in.text() == str(sample_abl)

        i18n.set_language("en")
        page.retranslate()
        assert "6/6" in page._env_pill._text
        assert page._tabs.tabText(0) == i18n.t("abl_patcher.tab_pipeline")
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_cloud_extract_page_shows_abl_handoff_when_abl_img_extracted(
    qapp: QApplication, tmp_path: Path
) -> None:
    from core.cloud_extractor import CloudExtractSummary
    from ui.cloud_extract_page import CloudExtractPage

    i18n = I18nManager(initial_lang="vi")
    page = CloudExtractPage(i18n)
    received: list[str] = []
    page.open_in_abl_patcher_requested.connect(received.append)
    try:
        abl_img = tmp_path / "abl.img"
        abl_img.write_bytes(b"\x7fELF" + b"_FVH")
        summary = CloudExtractSummary(
            succeeded=1,
            total=1,
            elapsed_sec=0.1,
            downloaded_bytes=12,
            source_total_bytes=12,
            cancelled=False,
            output_dir=tmp_path,
            extracted_paths=[abl_img],
        )
        page._on_extract_finished(summary)
        assert not page._send_abl_btn.isHidden()
        page._handoff_to_abl_patcher()
        assert received == [str(abl_img)]
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def _make_minimal_pe64(payload: bytes) -> bytearray:
    """Tạo header PE32+ AArch64 tối thiểu hợp lệ để kiểm thử so sánh .efi."""
    import struct

    buf = bytearray(0x200)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, 0x80)
    buf[0x80:0x84] = b"PE\x00\x00"
    struct.pack_into("<HHIIIHH", buf, 0x84, 0xAA64, 1, 0, 0, 0, 0x20, 0)
    struct.pack_into("<I", buf, 0x98 + 16, 0x1000)  # EntryPoint RVA
    sec_off = 0x98 + 0x20
    buf[sec_off : sec_off + 5] = b".text"
    buf.extend(payload)
    return buf


def test_compare_abl_and_efisp_files_reports_exact_offsets_markers_and_fat(tmp_path: Path) -> None:
    # 1. So sánh 2 tệp .efi giống nhau
    efi_a = tmp_path / "ABL_original.efi"
    efi_b = tmp_path / "efisp_fakelock_global.efi"
    base_bytes = _make_minimal_pe64(
        b"\x00" * 32 + b"is not allowed in Lock State\x00 androidboot.hwc=CN\x00" + b"\x00" * 64
    )
    efi_a.write_bytes(base_bytes)
    efi_b.write_bytes(base_bytes)

    same = abl_patcher.compare_abl_files(efi_a, efi_b)
    assert same.identical is True
    assert same.changed_bytes == 0
    assert "AArch64" in same.file_a.pe_info
    assert "[IDENTICAL]" in abl_patcher.format_abl_diff_report(same)

    # 2. Thay đổi vùng byte + thêm dấu <!>global\0 để kiểm tra offset & marker diff
    patched = bytearray(base_bytes)
    cave_off = len(patched) - 16
    patched[cave_off : cave_off + 10] = b"<!>global\x00"
    efi_b.write_bytes(patched)

    diff = abl_patcher.compare_abl_files(efi_a, efi_b)
    assert diff.identical is False
    assert diff.changed_bytes == 9  # 9 byte khác 0x00 (byte '\0' cuối trùng 0x00)
    assert diff.total_diff_regions == 1
    assert diff.diff_regions[0].offset == cave_off
    assert "HWC Global cave" in diff.markers_only_b
    report = abl_patcher.format_abl_diff_report(diff)
    assert f"0x{cave_off:08X}" in report
    assert "<!>global" in report

    # 3. So sánh 2 ảnh phân vùng EFISP (FAT32) có tệp bootaa64.efi & androidboot.* khác nhau
    fat_a = bytearray(2048)
    fat_a[54:62] = b"FAT32   "
    fat_a[510:512] = b"\x55\xAA"
    fat_a[600:640] = b"bootaa64.efi\x00androidboot.hwc=CN\x00".ljust(40, b"\x00")
    fat_b = bytearray(fat_a)
    fat_b[600:640] = b"bootaa64.efi\x00androidboot.hwc=global\x00".ljust(40, b"\x00")
    img_a = tmp_path / "efisp_cn.img"
    img_b = tmp_path / "efisp_global.img"
    img_a.write_bytes(fat_a)
    img_b.write_bytes(fat_b)

    efisp_diff = abl_patcher.compare_abl_files(img_a, img_b)
    assert efisp_diff.file_a.detected_kind == "efisp_fat_img"
    assert "FAT / EFISP" in efisp_diff.file_a.markers
    assert "bootaa64.efi" in efisp_diff.file_a.efi_entries
    assert "androidboot.hwc=CN" in efisp_diff.tokens_only_a
    assert "androidboot.hwc=global" in efisp_diff.tokens_only_b


def test_abl_patcher_compare_tab_presets_swap_and_render(qapp: QApplication, tmp_path: Path) -> None:
    i18n = I18nManager(initial_lang="vi")
    page = AblPatcherPage(i18n)
    try:
        page._out_dir_edit.setText(str(tmp_path))
        page._apply_compare_preset("ABL.efi", "efisp_fakelock_global.efi")
        assert page._cmp_a_edit.text().endswith("ABL.efi")
        assert page._cmp_b_edit.text().endswith("efisp_fakelock_global.efi")

        page._swap_compare_inputs()
        assert page._cmp_a_edit.text().endswith("efisp_fakelock_global.efi")
        assert page._cmp_b_edit.text().endswith("ABL.efi")

        f_a = tmp_path / "ABL.efi"
        f_b = tmp_path / "efisp_fakelock_global.efi"
        f_a.write_bytes(_make_minimal_pe64(b"AAAA"))
        f_b.write_bytes(_make_minimal_pe64(b"AABB"))
        page._last_compare_result = abl_patcher.compare_abl_files(f_a, f_b)
        page._render_compare_result()
        assert page._cmp_table.rowCount() == 7
        assert "2" in page._cmp_status_pill._text
        assert "0x00000202" in page._cmp_diff_view.toPlainText()
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()
