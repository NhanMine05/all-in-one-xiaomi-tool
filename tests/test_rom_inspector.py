"""Unit tests for core/rom_inspector.py: metadata, dynamic_partitions_info, classification & validation."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from core.models import DynamicPartitionInfo, PartitionInfo, PartitionType, RomInfo
from core.rom_inspector import (
    InvalidRomError,
    MissingDumperError,
    build_fastboot_rom_name,
    classify_partitions,
    detect_rom_region,
    extract_metadata_summary,
    extract_release_version,
    inspect_rom_zip,
    parse_dynamic_partitions_info,
    parse_key_value_text,
    parse_payload_dumper_list_output,
)


def test_parse_dynamic_partitions_info_qti_vab() -> None:
    sample = """
    # Xiaomi HyperOS VAB dynamic partitions
    super_partition_groups=qti_dynamic_partitions
    super_qti_dynamic_partitions_group_size=9122611200
    super_qti_dynamic_partitions_partition_list=system system_ext product vendor odm mi_ext system_dlkm vendor_dlkm
    super_super_device_size=9126805504
    virtual_ab=true
    virtual_ab_compression=true
    """
    info = parse_dynamic_partitions_info(sample)
    assert info.group_name == "qti_dynamic_partitions"
    assert info.group_size == 9122611200
    assert info.super_device_size == 9126805504
    assert info.virtual_ab is True
    assert info.virtual_ab_compression is True
    assert info.partition_list == [
        "system",
        "system_ext",
        "product",
        "vendor",
        "odm",
        "mi_ext",
        "system_dlkm",
        "vendor_dlkm",
    ]


def test_parse_dynamic_partitions_info_main_group_without_groups_header() -> None:
    sample = """
    super_main_group_size=8585740288
    super_main_partition_list=system vendor product odm
    virtual_ab=true
    """
    info = parse_dynamic_partitions_info(sample)
    assert info.group_name == "main"
    assert info.group_size == 8585740288
    assert info.partition_list == ["system", "vendor", "product", "odm"]


def test_classify_partitions_uses_dynamic_info_primarily() -> None:
    dyn = DynamicPartitionInfo(
        group_name="qti_dynamic_partitions",
        partition_list=["system", "vendor", "custom_logical_part"],
    )
    raw = [
        ("boot", 104857600),
        ("dtbo", 25165824),
        ("system", 3221225472),
        ("vendor", 1073741824),
        ("custom_logical_part", 52428800),
        ("product", 2147483648),  # Not listed in dyn -> classified physical because dyn is authoritative
    ]
    parts, used_fallback = classify_partitions(raw, dyn)
    assert used_fallback is False
    by_name = {p.name: p.partition_type for p in parts}
    assert by_name["boot"] == PartitionType.PHYSICAL
    assert by_name["dtbo"] == PartitionType.PHYSICAL
    assert by_name["system"] == PartitionType.LOGICAL
    assert by_name["vendor"] == PartitionType.LOGICAL
    assert by_name["custom_logical_part"] == PartitionType.LOGICAL
    assert by_name["product"] == PartitionType.PHYSICAL


def test_classify_partitions_uses_fallback_when_dynamic_info_empty() -> None:
    empty_dyn = DynamicPartitionInfo(partition_list=[])
    raw = [
        ("boot", 100_000_000),
        ("init_boot", 8_388_608),
        ("vbmeta", 8192),
        ("system", 3_000_000_000),
        ("system_ext", 500_000_000),
        ("product", 2_000_000_000),
        ("vendor", 1_000_000_000),
        ("odm", 200_000_000),
        ("mi_ext", 150_000_000),
        ("system_dlkm", 40_000_000),
        ("vendor_dlkm", 60_000_000),
        ("odm_dlkm", 20_000_000),
        ("my_product", 300_000_000),
    ]
    parts, used_fallback = classify_partitions(raw, empty_dyn)
    assert used_fallback is True
    by_name = {p.name: p.partition_type for p in parts}
    assert by_name["boot"] == PartitionType.PHYSICAL
    assert by_name["init_boot"] == PartitionType.PHYSICAL
    assert by_name["vbmeta"] == PartitionType.PHYSICAL
    for logical_name in (
        "system",
        "system_ext",
        "product",
        "vendor",
        "odm",
        "mi_ext",
        "system_dlkm",
        "vendor_dlkm",
        "odm_dlkm",
        "my_product",
    ):
        assert by_name[logical_name] == PartitionType.LOGICAL


def test_parse_payload_dumper_list_output_formats() -> None:
    comma_output = """
    Payload Version: 2
    Payload Manifest Length: 190342
    Found partitions:
    boot (100 MB), dtbo (25 MB), init_boot (8.4 MB), system (3.2 GB), vbmeta (8.2 KB)
    """
    parsed = parse_payload_dumper_list_output(comma_output)
    names = [n for n, _ in parsed]
    assert names == ["boot", "dtbo", "init_boot", "system", "vbmeta"]
    assert parsed[0][1] == 100_000_000
    assert parsed[3][1] == 3_200_000_000

    multiline_output = """
    \x1b[32mboot\x1b[0m: 104857600
    vendor: 1.5 GiB
    odm    209715200
    """
    parsed2 = parse_payload_dumper_list_output(multiline_output)
    assert dict(parsed2) == {
        "boot": 104857600,
        "vendor": int(1.5 * 1024**3),
        "odm": 209715200,
    }


def test_extract_metadata_summary_hyperos() -> None:
    raw = """
    ota-type=AB
    pre-device=corot,corot_global
    post-build=Xiaomi/corot_global/corot:14/UP1A.231005.007/OS1.0.12.0.UMLMIXM:user/release-keys
    post-build-incremental=OS1.0.12.0.UMLMIXM
    post-sdk-level=34
    post-security-patch-level=2025-02-01
    """
    meta = parse_key_value_text(raw)
    codename, allowed, ver, android_ver, sdk, patch = extract_metadata_summary(meta)
    assert codename == "corot"
    assert allowed == ["corot", "corot_global"]
    assert ver == "OS1.0.12.0.UMLMIXM"
    assert android_ver == "14"
    assert sdk == "34"
    assert patch == "2025-02-01"


def test_inspect_rom_zip_rejects_missing_payload_bin(tmp_path: Path) -> None:
    bad_zip = tmp_path / "legacy_non_ab.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("META-INF/com/android/metadata", "pre-device=sweet\n")
        zf.writestr("system.new.dat.br", b"dummy")

    with pytest.raises(InvalidRomError, match="payload.bin"):
        inspect_rom_zip(bad_zip, payload_dumper_exe=None)


def test_inspect_rom_zip_raises_missing_dumper_when_payload_present(tmp_path: Path) -> None:
    valid_zip = tmp_path / "hyperos_corot.zip"
    with zipfile.ZipFile(valid_zip, "w") as zf:
        zf.writestr("payload.bin", b"CrAU" + b"\x00" * 32)
        zf.writestr("META-INF/com/android/metadata", "pre-device=corot\n")

    with pytest.raises(MissingDumperError):
        inspect_rom_zip(valid_zip, payload_dumper_exe=None)


@pytest.mark.parametrize(
    ("version", "post_build", "filename", "codename", "expected_region", "expected_slug"),
    [
        (
            "17OS4.0.261207.104242544.QCPEGL.S",
            "Xiaomi/myron_global/myron:17/AQ3A/17OS4.0.261207:user/release-keys",
            "myron_global-ota_full-OS4.0.4.0.XPMMIXM-user-17.0-2463abfee1.zip",
            "myron",
            "Global",
            "global",
        ),
        (
            "OS4.0.8.0.XPMCNXM",
            "Xiaomi/myron/myron:17/AQ3A/OS4.0.8.0.XPMCNXM:user/release-keys",
            "myron-ota_full-OS4.0.8.0.XPMCNXM-user-17.0-3d281abcde.zip",
            "myron",
            "China",
            "cn",
        ),
        (
            "OS2.0.10.0.VPMEUXM",
            "Xiaomi/fuxi_eea_global/fuxi:15/AQ3A/OS2.0.10.0.VPMEUXM:user/release-keys",
            "fuxi_eea_global-ota_full-OS2.0.10.0.VPMEUXM-user-15.0-99aabbccdd.zip",
            "fuxi",
            "EEA",
            "eea_global",
        ),
        (
            "OS2.0.3.0.VNCTWXM",
            "",
            "houji_tw_global-ota_full-OS2.0.3.0.VNCTWXM-user-15.0-1122334455.zip",
            "houji",
            "Taiwan",
            "tw_global",
        ),
        (
            "V14.0.6.0.TLMINXM",
            "",
            "miui_MONDRIANINGlobal_V14.0.6.0.TLMINXM_abcdef1234_13.0.zip",
            "mondrian",
            "India",
            "in_global",
        ),
        (
            "OS1.0.5.0.UNCRUXM",
            "",
            "houji_ru_global-ota_full-OS1.0.5.0.UNCRUXM-user-14.0-1234567890.zip",
            "houji",
            "Russia",
            "ru_global",
        ),
        (
            "OS2.0.1.0.VOPIDXM",
            "",
            "dada_id_global.zip",
            "dada",
            "Indonesia",
            "id_global",
        ),
        (
            "",
            "Xiaomi/myron/myron:17/AQ3A/17OS4.0.261207:user/release-keys",
            "myron-ota_full-17OS4.0.261207-user-17.0-abcdef1234.zip",
            "myron",
            "China",
            "cn",
        ),
        (
            "",
            "",
            "myron_cn",
            "myron",
            "China",
            "cn",
        ),
    ],
)
def test_detect_rom_region_covers_china_global_eea_and_regional_builds(
    version: str,
    post_build: str,
    filename: str,
    codename: str,
    expected_region: str,
    expected_slug: str,
) -> None:
    region, slug = detect_rom_region(
        version=version,
        post_build=post_build,
        filename=filename,
        codename=codename,
    )
    assert region == expected_region
    assert slug == expected_slug


def test_extract_release_version_and_build_fastboot_rom_name_strips_dates_and_hashes() -> None:
    # Trường hợp đúng với ảnh ROM thực tế của người dùng: post-build-incremental có ngày 261207, tên tệp có OS4.0.4.0.XPMMIXM
    clean_ver = extract_release_version(
        miui_version="17OS4.0.261207.104242544.QCPEGL.S",
        post_build="Xiaomi/myron_global/myron:17/AQ3A/17OS4.0.261207:user/release-keys",
        filename="myron_global-ota_full-OS4.0.4.0.XPMMIXM-user-17.0-2463abfee1.zip",
    )
    assert clean_ver == "OS4.0.4.0.XPMMIXM"

    global_rom = RomInfo(
        zip_path=Path("myron_global-ota_full-OS4.0.4.0.XPMMIXM-user-17.0-2463abfee1.zip"),
        zip_size_bytes=8_000_000_000,
        codename="myron",
        miui_or_hyperos_version="17OS4.0.261207.104242544.QCPEGL.S",
        android_version="17",
        post_build="Xiaomi/myron_global/myron:17/AQ3A/17OS4.0.261207:user/release-keys",
    )
    assert build_fastboot_rom_name(global_rom) == "myron_global-OS4.0.4.0.XPMMIXM-user-17.0"

    cn_dated_rom = RomInfo(
        zip_path=Path("HyperOS_1.5_MYRON_OS4.0.8.0.XPMCNXM_3d281_Official_27122026_NoToolbox.zip"),
        zip_size_bytes=7_000_000_000,
        codename="myron",
        miui_or_hyperos_version="OS4.0.8.0.XPMCNXM",
        android_version="17",
        rom_region="China",
        rom_region_slug="cn",
        build_variant="user",
    )
    name_cn = build_fastboot_rom_name(cn_dated_rom)
    assert name_cn == "myron_cn-OS4.0.8.0.XPMCNXM-user-17.0"
    assert "27122026" not in name_cn

    eea_rom = RomInfo(
        zip_path=Path("fuxi_eea_global-ota_full-OS2.0.10.0.VMCEUXM-user-15.0-9a8b7c6d5e.zip"),
        zip_size_bytes=6_000_000_000,
        codename="fuxi",
        miui_or_hyperos_version="OS2.0.10.0.VMCEUXM",
        android_version="15",
    )
    assert build_fastboot_rom_name(eea_rom) == "fuxi_eea_global-OS2.0.10.0.VMCEUXM-user-15.0"

    # Trường hợp ROM custom không có mã OS/V: vẫn loại bỏ ngày tháng YYYYMMDD và hash cuối
    fallback_rom = RomInfo(
        zip_path=Path("myron_global-20261230-custom-abcdef1234.zip"),
        zip_size_bytes=5_000_000_000,
        codename="myron",
        miui_or_hyperos_version="custom-20261230",
        android_version="16",
    )
    fallback_name = build_fastboot_rom_name(fallback_rom)
    assert "20261230" not in fallback_name
    assert fallback_name.startswith("myron_global-")
    assert fallback_name.endswith("-user-16.0")


def test_convert_page_displays_region_badge_and_clean_fastboot_folder_name(tmp_path: Path) -> None:
    from PySide6.QtWidgets import QApplication

    from core.config_store import ConfigStore
    from core.i18n import I18nManager
    from core.tool_manager import ToolManager
    from ui.convert_page import ConvertPage

    app = QApplication.instance() or QApplication([])
    store = ConfigStore(config_path=tmp_path / "cfg.json")
    store.settings.default_output_dir = str(tmp_path / "out")
    i18n = I18nManager(initial_lang="vi")
    page = ConvertPage(i18n, store, ToolManager(store.settings))
    try:
        info = RomInfo(
            zip_path=tmp_path / "myron_global-ota_full-OS4.0.4.0.XPMMIXM-user-17.0-2463abfee1.zip",
            zip_size_bytes=8_000_000_000,
            codename="myron",
            miui_or_hyperos_version="OS4.0.4.0.XPMMIXM",
            android_version="17",
            sdk_level="37",
            rom_region="Global",
            rom_region_slug="global",
            build_variant="user",
            partitions=[PartitionInfo(name="boot", size_bytes=64_000_000, partition_type=PartitionType.PHYSICAL)],
        )
        page._on_inspect_ok(info)
        assert not page._region_pill.isHidden()
        assert "Global" in page._region_pill._text
        assert Path(page._out_dir_input.text()).name == "myron_global-OS4.0.4.0.XPMMIXM-user-17.0"
    finally:
        page.close()
        page.deleteLater()
        app.processEvents()
