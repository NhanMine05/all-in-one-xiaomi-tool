"""Cấu hình điều hướng 13 trang của ứng dụng: chỉ số trang, tiêu đề, icon thanh bên và từ khóa tìm nhanh."""

from __future__ import annotations

from typing import Dict, Tuple

from core.i18n import I18nManager

PAGE_OVERVIEW = 0
PAGE_CONVERT = 1
PAGE_CLOUD_EXTRACT = 2
PAGE_FLASH = 3
PAGE_QUICK_TOOLS = 4
PAGE_DEBLOAT = 5
PAGE_SCRCPY = 6
PAGE_VENDOR_BOOT = 7
PAGE_ABL_PATCHER = 8
PAGE_TOOLKIT = 9
PAGE_TERMINAL = 10
PAGE_TOOLS = 11
PAGE_SETTINGS = 12

PAGE_TITLES: Tuple[str, ...] = (
    "overview.page_title",
    "convert.page_title",
    "cloud.page_title",
    "flash.page_title",
    "quick.page_title",
    "debloat.page_title",
    "scrcpy.page_title",
    "vendor_boot.page_title",
    "abl_patcher.page_title",
    "toolkit.page_title",
    "terminal.page_title",
    "tools.page_title",
    "settings.page_title",
)

PAGE_SUBTITLES: Tuple[str, ...] = (
    "overview.page_subtitle",
    "convert.drop_subtitle",
    "nav.cloud_extract",
    "app.safety_rail_desc",
    "overview.qk_quick_sub",
    "overview.qk_debloat_sub",
    "overview.qk_scrcpy_sub",
    "overview.qk_vboot_sub",
    "abl_patcher.page_subtitle",
    "toolkit.page_title",
    "terminal.page_title",
    "overview.tools_detail_ready",
    "app.subtitle",
)

NAV_DEFS: Tuple[Tuple[str, str], ...] = (
    ("grid", "nav.overview"),
    ("convert", "nav.convert"),
    ("cloud_download", "nav.cloud_extract"),
    ("flash", "nav.flash"),
    ("power", "nav.quick_tools"),
    ("sparkles", "nav.debloat"),
    ("monitor", "nav.scrcpy"),
    ("shield_off", "nav.vendor_boot"),
    ("cpu", "nav.abl_patcher"),
    ("key", "nav.toolkit"),
    ("terminal", "nav.terminal"),
    ("tools", "nav.tools"),
    ("settings", "nav.settings"),
)

PAGE_KEY_MAP: Dict[str, int] = {
    "overview": PAGE_OVERVIEW,
    "convert": PAGE_CONVERT,
    "cloud_extract": PAGE_CLOUD_EXTRACT,
    "flash": PAGE_FLASH,
    "quick_tools": PAGE_QUICK_TOOLS,
    "debloat": PAGE_DEBLOAT,
    "scrcpy": PAGE_SCRCPY,
    "vendor_boot": PAGE_VENDOR_BOOT,
    "abl_patcher": PAGE_ABL_PATCHER,
    "toolkit": PAGE_TOOLKIT,
    "terminal": PAGE_TERMINAL,
    "tools": PAGE_TOOLS,
    "settings": PAGE_SETTINGS,
}

# Từ khóa tìm nhanh không dấu (VI + EN) ứng theo đúng chỉ số 0..12 của từng trang
PAGE_SEARCH_KEYWORDS: Tuple[str, ...] = (
    # 0: PAGE_OVERVIEW
    "overview dashboard home status device storage disk telemetry tong quan trang chu",
    # 1: PAGE_CONVERT
    "convert rom recovery fastboot payload payload.bin super.img super miflash hybrid fastbootd zip partition logical physical chuyen doi",
    # 2: PAGE_CLOUD_EXTRACT
    "cloud link url ota http range extract download remote rom payload hyperos xiaomirom lookup trich xuat tai",
    # 3: PAGE_FLASH
    "flash fastboot rom direct clean update wipe slot bootloader anti-brick flash_all truc tiep",
    # 4: PAGE_QUICK_TOOLS
    "flash quick img boot init_boot recovery vbmeta reboot edl fastboot fastbootd bootloader sideload adb khoi dong",
    # 5: PAGE_DEBLOAT
    "debloat debloater adb bloatware app remove uninstall disable package xiaomi miui xoa go app rac",
    # 6: PAGE_SCRCPY
    "scrcpy screen mirror display control record cast usb adb chieu man hinh dieu khien",
    # 7: PAGE_VENDOR_BOOT
    "vendor_boot vendor boot noavb no-avb avb avb0 dm-verity verity fstab patch ramdisk lz4 diff va",
    # 8: PAGE_ABL_PATCHER
    "abl superfastboot efisp fakelock hwc global extractfv patch_abl genfw linuxloader uefi qualcomm elf_inject compare diff so sanh",
    # 9: PAGE_TOOLKIT
    "k100 k100pm pro max tool toolkit unlock bootloader root kernelsu magisk apk zip module mo khoa",
    # 10: PAGE_TERMINAL
    "cmd terminal shell console command cli adb fastboot powershell dong lenh",
    # 11: PAGE_TOOLS
    "tools binary binaries payload-dumper fastboot adb lpmake scrcpy driver drivers usb qualcomm mediatek qcom mtk install download cong cu",
    # 12: PAGE_SETTINGS
    "settings config preferences language theme dark light appearance output folder url cai dat ngon ngu giao dien toi sang",
)


def build_quick_search_subtitle(i18n: I18nManager, page_index: int) -> str:
    """Tạo dòng mô tả phụ ngắn gọn hiển thị dưới tiêu đề mỗi dòng kết quả tìm nhanh."""
    translate = i18n.t
    if page_index == PAGE_OVERVIEW:
        return translate("overview.page_subtitle")
    if page_index == PAGE_CONVERT:
        return f"{translate('convert.page_title')} · payload.bin · super.img"
    if page_index == PAGE_CLOUD_EXTRACT:
        return translate("cloud.page_title")
    if page_index == PAGE_FLASH:
        return translate("flash.page_title")
    if page_index == PAGE_QUICK_TOOLS:
        return f"{translate('overview.qk_quick_sub')} · recovery · edl"
    if page_index == PAGE_DEBLOAT:
        return translate("overview.qk_debloat_sub")
    if page_index == PAGE_SCRCPY:
        return translate("overview.qk_scrcpy_sub")
    if page_index == PAGE_VENDOR_BOOT:
        return translate("overview.qk_vboot_sub")
    if page_index == PAGE_ABL_PATCHER:
        return translate("abl_patcher.page_subtitle")
    if page_index == PAGE_TOOLKIT:
        return translate("toolkit.page_title")
    if page_index == PAGE_TERMINAL:
        return translate("terminal.page_title")
    if page_index == PAGE_TOOLS:
        return translate("tools.page_title")
    if page_index == PAGE_SETTINGS:
        return f"{translate('settings.page_title')} · Light / Dark · VI / EN"
    return translate(PAGE_SUBTITLES[page_index])
