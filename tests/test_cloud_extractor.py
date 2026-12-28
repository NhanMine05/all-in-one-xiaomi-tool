"""Unit and Qt UI tests for Cloud Extractor (HTTP Range OTA payload.bin / ZIP & Xiaomi ROM Lookup)."""

from __future__ import annotations

import bz2
import hashlib
import http.server
import json
import lzma
import os
import socketserver
import struct
import threading
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from core import cloud_extractor as ce
from core.cloud_extractor import (
    CANONICAL_REGIONS,
    LOOKUP_SOURCES,
    ROM_MIRRORS,
    CloudExtractSummary,
    CloudExtractWorker,
    CloudSession,
    RomLookupEntry,
    lookup_mifirm_roms,
    lookup_mirom_ezbox_roms,
    lookup_xiaomi_recovery_roms,
    merge_rom_lookup_entries,
    normalize_region_label,
    parse_hyperos_fans_device_json,
    parse_hyperos_fans_index,
    parse_mifirm_ajax_models,
    parse_mifirm_download_filename,
    parse_mifirm_model_zip_links,
    parse_mirom_ezbox_device_html,
    parse_mirom_ezbox_index,
    parse_rom_zip_metadata,
    parse_xiaomirom_region_zips,
    parse_xiaomirom_series_links,
)
from core.device_manager import DeviceStateStore
from core.i18n import I18nManager
from core.models import DeviceInfo
from ui.cloud_extract_page import CloudExtractPage, RomLookupDialog, XiaomiRomLookupDialog
from ui.styles import build_stylesheet
from ui.theme import TOKENS as T
from ui.widgets import refresh_widget_tree_theme


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _pb_varint(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _pb_fv(fnum: int, val: int) -> bytes:
    return _pb_varint((fnum << 3) | 0) + _pb_varint(val)


def _pb_fb(fnum: int, data: bytes) -> bytes:
    return _pb_varint((fnum << 3) | 2) + _pb_varint(len(data)) + data


def test_parse_xiaomirom_unquoted_myron_html_and_zip_versions() -> None:
    # Exact unquoted HTML structure served by xiaomirom.com/series/myron/
    sample_html = (
        '<dt class=col-sm-6 data-id=30><a href=https://xiaomirom.com/series/myron/>'
        '红米 K90 Pro Max / POCO F8 Ultra (myron)</a></dt>'
        '<dd class=col-sm-6>'
        '<a nav=/rom/redmi-k90-pro-max-poco-f8-ultra-myron-china-fastboot-recovery-rom/ '
        'href=https://xiaomirom.com/rom/redmi-k90-pro-max-poco-f8-ultra-myron-china-fastboot-recovery-rom/>国行版</a>, '
        '<a href="https://xiaomirom.com/rom/redmi-k90-pro-max-poco-f8-ultra-myron-global-fastboot-recovery-rom/">全球版</a>'
        '</dd>'
    )
    links = parse_xiaomirom_series_links(sample_html, filter_token="myron")
    assert links == [
        "https://xiaomirom.com/rom/redmi-k90-pro-max-poco-f8-ultra-myron-china-fastboot-recovery-rom/",
        "https://xiaomirom.com/rom/redmi-k90-pro-max-poco-f8-ultra-myron-global-fastboot-recovery-rom/",
    ]

    region_html = (
        "<p>myron-ota_full-OS4.0.8.0.XPMCNXM-user-17.0-ca83a8bdc4.zip | 8.15 GB</p>"
        "<p>miui_FUXI_OS1.0.8.0.UMCCNXM_123456789a_14.0.zip | 6.2 GB</p>"
    )
    entries = parse_xiaomirom_region_zips(region_html, "China")
    assert len(entries) == 2
    assert entries[0].version == "OS4.0.8.0.XPMCNXM"
    assert entries[0].android_ver == "17.0"
    assert entries[0].source == "xiaomirom.com"
    assert entries[0].url.endswith("/OS4.0.8.0.XPMCNXM/myron-ota_full-OS4.0.8.0.XPMCNXM-user-17.0-ca83a8bdc4.zip")
    assert parse_rom_zip_metadata("miui_FUXI_OS1.0.8.0.UMCCNXM_123456789a_14.0.zip") == (
        "OS1.0.8.0.UMCCNXM",
        "14.0",
    )


def test_normalize_region_label_all_canonical_regions() -> None:
    cases = {
        "cn": "China",
        "China": "China",
        "redmi-k100-pro-max-songyuan-china-fastboot-recovery-rom": "China",
        "global": "Global",
        "mi": "Global",
        "eea": "EEA",
        "eu": "EEA",
        "europe": "EEA",
        "songyuan_eea_global": "EEA",
        "tw": "Taiwan",
        "songyuan_tw_global": "Taiwan",
        "in": "India",
        "houji_in_global": "India",
        "id": "Indonesia",
        "songyuan_id_global": "Indonesia",
        "ru": "Russia",
        "songyuan_ru_global": "Russia",
        "tr": "Turkey",
        "songyuan_tr_global": "Turkey",
        "jp": "Japan",
        "songyuan_jp_global": "Japan",
    }
    for raw, expected in cases.items():
        assert normalize_region_label(raw) == expected
    assert set(CANONICAL_REGIONS) == {
        "China",
        "Global",
        "EEA",
        "Taiwan",
        "India",
        "Indonesia",
        "Russia",
        "Turkey",
        "Japan",
    }


def test_parse_hyperos_fans_device_json_and_index() -> None:
    sample_device = {
        "device": "songyuan",
        "name": {"zh": "REDMI K100 Pro Max", "en": "REDMI K100 Pro Max"},
        "branches": [
            {
                "name": {"en": "Xiaomi HyperOS China MiStore Demo"},
                "branchCode": "songyuan_demo",
                "region": "cn",
                "ep": 0,
                "idtag": "CnOD",
                "roms": {
                    "OS4.0.2.0.XGNCNDM": {
                        "os": "OS4.0.2.0.XGNCNDM",
                        "android": "17.0",
                        "recovery": "songyuan_demo-ota_full-OS4.0.2.0.XGNCNDM-user-17.0-40b3b7290f.zip",
                    }
                },
            },
            {
                "name": {"en": "Xiaomi HyperOS Stable"},
                "branchCode": "songyuan",
                "region": "cn",
                "ep": 0,
                "idtag": "CnOO",
                "roms": {
                    "OS4.0.9.0.XGNCNXM": {
                        "os": "OS4.0.9.0.XGNCNXM",
                        "android": "17.0",
                        "recovery": "songyuan-ota_full-OS4.0.9.0.XGNCNXM-user-17.0-297fd10336.zip",
                        "fastboot": "",
                    },
                    "OS4.0.8.0.XGNCNXM": {
                        "os": "OS4.0.8.0.XGNCNXM",
                        "android": "17.0",
                        "recovery": "",
                        "fastboot": "songyuan_images_OS4.0.8.0.tgz",
                    },
                },
            },
            {
                "name": {"en": "Xiaomi HyperOS Europe EEA Stable"},
                "branchCode": "songyuan_eea_global",
                "region": "eea",
                "ep": 0,
                "idtag": "EEAO",
                "roms": {
                    "OS4.0.1.0.XGNEUXM": {
                        "os": "OS4.0.1.0.XGNEUXM",
                        "android": "17.0",
                        "recovery": "songyuan_eea_global-ota_full-OS4.0.1.0.XGNEUXM-user-17.0-da7c1cc1de.zip",
                    }
                },
            },
            {
                "name": {"en": "Xiaomi HyperOS Japan Stable"},
                "branchCode": "songyuan_jp_global",
                "region": "jp",
                "ep": 0,
                "idtag": "JAPS",
                "roms": {
                    "OS3.0.309.0.WGNJPXM": {
                        "os": "OS3.0.309.0.WGNJPXM",
                        "android": "16.0",
                        "recovery": "https://cdnorg.d.miui.com/OS3.0.309.0.WGNJPXM/songyuan_jp_global-ota_full-OS3.0.309.0.WGNJPXM-user-16.0-b247298319.zip",
                    }
                },
            },
        ],
    }

    entries = parse_hyperos_fans_device_json(sample_device, max_per_region=2)
    assert len(entries) == 4
    assert all(e.source == "hyperos.fans" for e in entries)
    # Stable CN must precede Demo CN even though Demo appeared earlier in JSON
    assert [e.region for e in entries] == ["China", "China", "EEA", "Japan"]
    assert entries[0].version == "OS4.0.9.0.XGNCNXM"
    assert entries[1].version == "OS4.0.2.0.XGNCNDM"
    assert entries[2].url == (
        f"{ROM_MIRRORS[0]}/OS4.0.1.0.XGNEUXM/"
        "songyuan_eea_global-ota_full-OS4.0.1.0.XGNEUXM-user-17.0-da7c1cc1de.zip"
    )
    # Full URL in recovery field is preserved verbatim
    assert entries[3].url.startswith("https://cdnorg.d.miui.com/OS3.0.309.0.WGNJPXM/")

    # When capped to 1 per region, Stable beats Demo
    capped = parse_hyperos_fans_device_json(sample_device, max_per_region=1)
    cn_capped = [e for e in capped if e.region == "China"]
    assert len(cn_capped) == 1
    assert cn_capped[0].version == "OS4.0.9.0.XGNCNXM"

    # Index keyword matching
    sample_index = {
        "mi": {"devices": [{"code": "fuxi", "name": {"en": "Xiaomi 13", "zh": "小米 13"}}]},
        "redmi": {
            "devices": [
                {"code": "warsaw", "name": {"en": "REDMI K100", "zh": "REDMI K100"}},
                {"code": "songyuan", "name": {"en": "REDMI K100 Pro Max", "zh": "REDMI K100 Pro Max"}},
            ]
        },
    }
    assert parse_hyperos_fans_index(sample_index, "songyuan") == ["songyuan"]
    assert parse_hyperos_fans_index(sample_index, "k100 pro max") == ["songyuan"]
    assert parse_hyperos_fans_index(sample_index, "xiaomi 13") == ["fuxi"]


def test_merge_rom_lookup_entries_dedup_and_parallel_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    # Default source="" backward compatibility
    legacy = RomLookupEntry("China", "OS4.0.9.0.XGNCNXM", "17.0", "a.zip", "https://example.com/a.zip")
    assert legacy.source == ""

    shared_file = "songyuan-ota_full-OS4.0.9.0.XGNCNXM-user-17.0-297fd10336.zip"
    merged = merge_rom_lookup_entries(
        [
            RomLookupEntry(
                region="global",
                version="Unknown",
                android_ver="—",
                filename=shared_file,
                url=f"http://bigota.d.miui.com/OS4.0.9.0.XGNCNXM/{shared_file}",
                source="XiaomiFirmwareUpdater",
            ),
            RomLookupEntry(
                region="cn",
                version="OS4.0.9.0.XGNCNXM",
                android_ver="17.0",
                filename=shared_file,
                url=f"{ROM_MIRRORS[0]}/OS4.0.9.0.XGNCNXM/{shared_file}",
                source="xiaomirom.com",
            ),
            RomLookupEntry(
                region="cn",
                version="OS4.0.9.0.XGNCNXM",
                android_ver="17.0",
                filename=shared_file.upper(),
                url=f"{ROM_MIRRORS[0]}/OS4.0.9.0.XGNCNXM/{shared_file}",
                source="hyperos.fans",
            ),
            RomLookupEntry(
                region="eea",
                version="OS4.0.1.0.XGNEUXM",
                android_ver="17.0",
                filename="songyuan_eea_global-ota_full-OS4.0.1.0.XGNEUXM-user-17.0-da7c1cc1de.zip",
                url=f"{ROM_MIRRORS[0]}/OS4.0.1.0.XGNEUXM/songyuan_eea_global-ota_full-OS4.0.1.0.XGNEUXM-user-17.0-da7c1cc1de.zip",
                source="hyperos.fans",
            ),
            RomLookupEntry(
                region="turkey",
                version="OS4.0.1.0.XGNTRXM",
                android_ver="17.0",
                filename="songyuan_tr_global-ota_full-OS4.0.1.0.XGNTRXM-user-17.0-49a3378c6c.zip",
                url=f"{ROM_MIRRORS[0]}/OS4.0.1.0.XGNTRXM/songyuan_tr_global-ota_full-OS4.0.1.0.XGNTRXM-user-17.0-49a3378c6c.zip",
                source="xiaomirom.com",
            ),
        ]
    )
    assert len(merged) == 3
    assert [e.region for e in merged] == ["China", "EEA", "Turkey"]
    assert merged[0].source == "hyperos.fans"
    assert merged[0].url.startswith(ROM_MIRRORS[0])
    assert merged[2].source == "xiaomirom.com"

    # Parallel multi-source lookup + resilience when one source fails + XFU fallback
    hof_json = json.dumps(
        {
            "device": "songyuan",
            "branches": [
                {
                    "region": "eea",
                    "branchCode": "songyuan_eea_global",
                    "name": {"en": "EEA Stable"},
                    "ep": 0,
                    "roms": {
                        "OS4.0.1.0.XGNEUXM": {
                            "os": "OS4.0.1.0.XGNEUXM",
                            "android": "17.0",
                            "recovery": "songyuan_eea_global-ota_full-OS4.0.1.0.XGNEUXM-user-17.0-da7c1cc1de.zip",
                        }
                    },
                }
            ],
        }
    )

    def fake_get_both(url: str, timeout: float = 12.0) -> str:
        if "data.hyperos.fans/devices/songyuan.json" in url:
            return hof_json
        if "xiaomirom.com/series/songyuan/" in url:
            return '<a href="https://xiaomirom.com/rom/redmi-k100-songyuan-china-rom/">CN</a>'
        if "xiaomirom.com/rom/redmi-k100-songyuan-china-rom/" in url:
            return f"<p>{shared_file}</p>"
        raise RuntimeError(f"404 {url}")

    monkeypatch.setattr(ce, "_http_get_text", fake_get_both)
    combined = lookup_xiaomi_recovery_roms("songyuan")
    assert [(e.region, e.source) for e in combined] == [
        ("China", "xiaomirom.com"),
        ("EEA", "hyperos.fans"),
    ]

    # When xiaomirom.com fails completely, hyperos.fans still succeeds
    def fake_get_hof_only(url: str, timeout: float = 12.0) -> str:
        if "data.hyperos.fans/devices/songyuan.json" in url:
            return hof_json
        raise RuntimeError("xiaomirom offline")

    monkeypatch.setattr(ce, "_http_get_text", fake_get_hof_only)
    hof_only = lookup_xiaomi_recovery_roms("songyuan")
    assert len(hof_only) == 1
    assert hof_only[0].region == "EEA"
    assert hof_only[0].source == "hyperos.fans"

    # When both primary sources fail, XiaomiFirmwareUpdater fallback is used
    def fake_get_xfu_only(url: str, timeout: float = 12.0) -> str:
        if "miui-updates-tracker" in url:
            return (
                "- codename: songyuan\n"
                "  method: Recovery\n"
                "  name: REDMI K100 Pro Max China\n"
                f"  link: {ROM_MIRRORS[0]}/OS4.0.9.0.XGNCNXM/{shared_file}\n"
            )
        raise RuntimeError("primary offline")

    monkeypatch.setattr(ce, "_http_get_text", fake_get_xfu_only)
    xfu_res = lookup_xiaomi_recovery_roms("songyuan")
    assert len(xfu_res) == 1
    assert xfu_res[0].source == "XiaomiFirmwareUpdater"
    assert xfu_res[0].region == "China"


def test_mifirm_and_mirom_ezbox_parsers_and_five_source_parallel_lookup(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "mifirm.net" in LOOKUP_SOURCES
    assert "mirom.ezbox.idv.tw" in LOOKUP_SOURCES

    # 1. MiFirm model HTML must keep ZIP tabs only and ignore Fastboot .tgz tabs
    mifirm_model_html = (
        '<div id="cn-fastboot-stable"><table><tbody>'
        '<tr><td>OS4.0.8.0.XPMCNXM</td><td>17.0</td><td>12G</td><td>2026-12-01</td><td>10</td>'
        '<td><a href=" https://mifirm.net/download/11111">Download</a></td></tr>'
        '</tbody></table></div>'
        '<div id="cn-zip-stable"><table><tbody>'
        '<tr><td> OS4.0.8.0.XPMCNXM </td><td>17.0</td><td>9.5G</td><td>2026-12-02</td><td>34</td>'
        '<td><a href="https://mifirm.net/downloadzip/29988">Download</a></td></tr>'
        '</tbody></table></div>'
        '<div id="global-zip-stable"><table><tbody>'
        '<tr><td> OS4.0.4.0.XPMMIXM </td><td>17.0</td><td>8.3G</td><td>2026-12-22</td><td>20</td>'
        '<td><a href="/downloadzip/30228">Download</a></td></tr>'
        '</tbody></table></div>'
    )
    zip_rows = parse_mifirm_model_zip_links(mifirm_model_html, max_per_region=2)
    assert zip_rows == [
        ("China", "OS4.0.8.0.XPMCNXM", "17.0", "https://mifirm.net/downloadzip/29988"),
        ("Global", "OS4.0.4.0.XPMMIXM", "17.0", "https://mifirm.net/downloadzip/30228"),
    ]

    dl_html = (
        '<div class="col-4 mt-2 fw-information-title">File name</div>'
        '<div class="col-8">myron-ota_full-OS4.0.8.0.XPMCNXM-user-17.0-ca83a8bdc4.zip</div>'
    )
    assert (
        parse_mifirm_download_filename(dl_html)
        == "myron-ota_full-OS4.0.8.0.XPMCNXM-user-17.0-ca83a8bdc4.zip"
    )
    assert parse_mifirm_ajax_models(
        {
            "suggestions": [
                {"data": "myron", "value": "[myron] Redmi K90 Pro Max"},
                {"data": "myron", "value": "duplicate"},
            ]
        }
    ) == ["myron"]

    # 2. MiROM EzBox must extract full OTAs, infer regions from build codes, and skip incremental OTAs
    ezbox_html = (
        '<a href="https://bigota.d.miui.com/OS4.0.8.0.XPMCNXM/myron-ota_full-OS4.0.8.0.XPMCNXM-user-17.0-ca83a8bdc4.zip">CN</a>'
        '<a href="https://hugeota.d.miui.com/OS4.0.8.0.XPMCNXM/myron-ota_full-OS4.0.8.0.XPMCNXM-user-17.0-ca83a8bdc4.zip">CN mirror</a>'
        '<a href="https://bigota.d.miui.com/OS4.0.3.0.XPMEUXM/myron_eea_global-ota_incremental-OS4.0.1.0.XPMEUXM-OS4.0.3.0.XPMEUXM-user-17.0-43d5af4a6d.zip">Inc</a>'
        '<a href="https://bigota.d.miui.com/OS4.0.1.0.XPMTWXM/myron_tw_global-ota_full-OS4.0.1.0.XPMTWXM-user-17.0-05b5dcf568.zip">TW</a>'
    )
    ezbox_entries = parse_mirom_ezbox_device_html(ezbox_html)
    assert [(e.region, e.version, e.source) for e in ezbox_entries] == [
        ("China", "OS4.0.8.0.XPMCNXM", "mirom.ezbox.idv.tw"),
        ("Taiwan", "OS4.0.1.0.XPMTWXM", "mirom.ezbox.idv.tw"),
    ]
    assert all(e.url.startswith(ROM_MIRRORS[0]) for e in ezbox_entries)
    assert parse_mirom_ezbox_index(
        '<a href="/en/phone/myron/">Redmi K90 Pro Max</a><a href="/en/phone/houji/">Xiaomi 14</a>',
        "k90 pro max",
    ) == ["myron"]

    # 3. End-to-end 5-source parallel lookup with mifirm.net, mirom.ezbox.idv.tw, and XFU active together
    def fake_get_multi(url: str, timeout: float = 12.0) -> str:
        if "mifirm.net/ajax/model" in url:
            return json.dumps({"suggestions": [{"data": "myron", "value": "[myron] Redmi K90 Pro Max"}]})
        if "mifirm.net/model/myron.ttt" in url:
            return mifirm_model_html
        if "mifirm.net/downloadzip/29988" in url:
            return dl_html
        if "mifirm.net/downloadzip/30228" in url:
            return '<div class="col-4">File name</div><div class="col-8">myron_global-ota_full-OS4.0.4.0.XPMMIXM-user-17.0-2463abfee1.zip</div>'
        if "mirom.ezbox.idv.tw/en/phone/myron/" in url:
            return ezbox_html
        if "miui-updates-tracker" in url:
            return (
                "- codename: myron\n"
                "  method: Recovery\n"
                "  name: Redmi K90 Pro Max Indonesia\n"
                f"  link: {ROM_MIRRORS[0]}/OS4.0.2.0.XPMIDXM/myron_id_global-ota_full-OS4.0.2.0.XPMIDXM-user-17.0-3cbb20d8f3.zip\n"
            )
        raise RuntimeError(f"404 {url}")

    monkeypatch.setattr(ce, "_http_get_text", fake_get_multi)
    assert len(lookup_mifirm_roms("k90 pro max")) == 2
    assert len(lookup_mirom_ezbox_roms("myron")) == 2

    merged_all = lookup_xiaomi_recovery_roms("myron")
    assert [(e.region, e.source) for e in merged_all] == [
        ("China", "mifirm.net"),
        ("Global", "mifirm.net"),
        ("Taiwan", "mirom.ezbox.idv.tw"),
        ("Indonesia", "XiaomiFirmwareUpdater"),
    ]
    # China ROM was returned by both mifirm.net and mirom.ezbox.idv.tw -> both recorded in .sources
    assert merged_all[0].sources == ("mifirm.net", "mirom.ezbox.idv.tw")

    # Source dropdown includes all 5 sources and filtering by a secondary confirming source still matches
    dlg = XiaomiRomLookupDialog(I18nManager("vi"))
    combo_sources = [dlg._source_combo.itemData(i) for i in range(dlg._source_combo.count())]
    assert combo_sources == ["", *LOOKUP_SOURCES]
    dlg._on_lookup_ok(merged_all)
    ezbox_idx = dlg._source_combo.findData("mirom.ezbox.idv.tw")
    dlg._source_combo.setCurrentIndex(ezbox_idx)
    assert dlg._table.rowCount() == 2
    assert dlg._table.item(0, 1).text() == "mirom.ezbox.idv.tw"
    dlg.close()
    dlg.deleteLater()


def test_rom_lookup_dialog_empty_state_and_show_all_regions_ui(qapp: QApplication) -> None:
    assert RomLookupDialog is XiaomiRomLookupDialog
    orig_mode = T.current_mode
    try:
        for lang, expected_btn in (("vi", "Xem tất cả khu vực"), ("en", "Show All Regions")):
            for mode in ("light", "dark"):
                T.set_mode(mode, notify=False)
                qapp.setStyleSheet(build_stylesheet())

                dlg = XiaomiRomLookupDialog(I18nManager(lang))
                # Initial idle state must show empty-state card, never a blank table
                assert dlg._content_stack.currentIndex() == dlg._PAGE_EMPTY
                assert not dlg._pick_btn.isEnabled()

                # Simulate user searching 'songyuan' while region filter is set to 'EEA'
                dlg._query_input.setText("songyuan")
                dlg._last_query = "songyuan"
                eea_idx = dlg._region_combo.findData("EEA")
                assert eea_idx > 0
                dlg._region_combo.setCurrentIndex(eea_idx)

                sample_entries = [
                    RomLookupEntry(
                        region="China",
                        version="OS4.0.9.0.XGNCNXM",
                        android_ver="17.0",
                        filename="songyuan-ota_full-OS4.0.9.0.XGNCNXM-user-17.0-297fd10336.zip",
                        url=f"{ROM_MIRRORS[0]}/OS4.0.9.0.XGNCNXM/songyuan-ota_full-OS4.0.9.0.XGNCNXM-user-17.0-297fd10336.zip",
                        source="hyperos.fans",
                    ),
                    RomLookupEntry(
                        region="Global",
                        version="OS4.0.4.0.XGNMIXM",
                        android_ver="17.0",
                        filename="songyuan_global-ota_full-OS4.0.4.0.XGNMIXM-user-17.0-edda34d034.zip",
                        url=f"{ROM_MIRRORS[0]}/OS4.0.4.0.XGNMIXM/songyuan_global-ota_full-OS4.0.4.0.XGNMIXM-user-17.0-edda34d034.zip",
                        source="xiaomirom.com",
                    ),
                ]
                dlg._on_lookup_ok(sample_entries)

                # Must show helpful region-mismatch card (not blank table)
                assert dlg._content_stack.currentIndex() == dlg._PAGE_EMPTY
                assert "EEA" in dlg._empty_title_lbl.text()
                assert "China" in dlg._empty_desc_lbl.text()
                assert "Global" in dlg._empty_desc_lbl.text()
                assert not dlg._empty_primary_btn.isHidden()
                assert dlg._empty_primary_btn.text() == expected_btn

                # 1-click "Show All Regions" immediately resets filter and populates table
                dlg._empty_primary_btn.click()
                assert dlg._region_combo.currentData() == ""
                assert dlg._content_stack.currentIndex() == dlg._PAGE_TABLE
                assert dlg._table.rowCount() == 2
                assert dlg._table.item(0, 1).text() == "hyperos.fans"
                assert dlg._table.item(1, 1).text() == "xiaomirom.com"
                assert dlg._pick_btn.isEnabled()
                assert dlg._copy_url_btn.isEnabled()

                # Switching back to EEA and clicking the 'Global (1)' quick-jump chip filters directly
                dlg._region_combo.setCurrentIndex(eea_idx)
                assert dlg._content_stack.currentIndex() == dlg._PAGE_EMPTY
                chip_btns = dlg._chips_container.findChildren(QPushButton)
                global_chip = next(b for b in chip_btns if b.text().startswith("Global"))
                global_chip.click()
                assert dlg._region_combo.currentData() == "Global"
                assert dlg._content_stack.currentIndex() == dlg._PAGE_TABLE
                assert dlg._table.rowCount() == 1

                # Truly 0 results across all sources shows no-results recovery card
                dlg._on_lookup_ok([])
                assert dlg._content_stack.currentIndex() == dlg._PAGE_EMPTY
                assert "songyuan" in dlg._empty_title_lbl.text()
                assert not dlg._empty_primary_btn.isHidden()

                # Error state shows danger recovery card
                dlg._on_lookup_err("Connection timed out")
                assert dlg._content_stack.currentIndex() == dlg._PAGE_EMPTY
                assert "Connection timed out" in dlg._empty_desc_lbl.text()

                # Live theme refresh runs cleanly
                refresh_widget_tree_theme(dlg)
                dlg.close()
                dlg.deleteLater()
    finally:
        T.set_mode(orig_mode, notify=False)
        qapp.setStyleSheet(build_stylesheet())


def test_cloud_lookup_locale_keys_synchronized() -> None:
    root = Path(__file__).resolve().parent.parent
    vi = json.loads((root / "locales" / "vi.json").read_text(encoding="utf-8"))
    en = json.loads((root / "locales" / "en.json").read_text(encoding="utf-8"))
    assert set(vi["cloud"].keys()) == set(en["cloud"].keys())
    for key in (
        "lookup_col_source",
        "lookup_all_sources",
        "lookup_show_all_regions",
        "lookup_empty_region_title",
        "lookup_empty_region_desc",
    ):
        assert key in vi["cloud"] and vi["cloud"][key].strip()
        assert key in en["cloud"] and en["cloud"][key].strip()


def test_http_range_ota_payload_and_cloud_extract_page_handoff(
    qapp: QApplication, tmp_path: Path
) -> None:
    boot_b0 = b"BOOT_RAW" * 512
    boot_b1 = b"BOOT_XZ_" * 512
    vboot_b0 = b"VNDRBOOT" * 512
    expected_boot = boot_b0 + boot_b1

    d0 = boot_b0
    d1 = lzma.compress(boot_b1)
    d2 = bz2.compress(vboot_b0)
    blobs = d0 + d1 + d2 + (b"\xAA" * (256 * 1024))

    def make_op(op_t: int, off: int, data: bytes, s_blk: int) -> bytes:
        return (
            _pb_fv(1, op_t)
            + _pb_fv(2, off)
            + _pb_fv(3, len(data))
            + _pb_fb(6, _pb_fv(1, s_blk) + _pb_fv(2, 1))
            + _pb_fb(8, hashlib.sha256(data).digest())
        )

    part_boot = (
        _pb_fb(1, b"boot")
        + _pb_fb(7, _pb_fv(1, len(expected_boot)) + _pb_fb(2, hashlib.sha256(expected_boot).digest()))
        + _pb_fb(8, make_op(0, 0, d0, 0))
        + _pb_fb(8, make_op(8, len(d0), d1, 1))
    )
    part_vboot = (
        _pb_fb(1, b"vendor_boot")
        + _pb_fb(7, _pb_fv(1, len(vboot_b0)) + _pb_fb(2, hashlib.sha256(vboot_b0).digest()))
        + _pb_fb(8, make_op(1, len(d0) + len(d1), d2, 0))
    )
    manifest = (
        _pb_fv(3, 4096)
        + _pb_fv(12, 0)
        + _pb_fb(13, part_boot)
        + _pb_fb(13, part_vboot)
        + _pb_fb(18, b"2026-09-01")
    )
    payload_bin = b"CrAU" + struct.pack(">QQI", 2, len(manifest), 0) + manifest + blobs

    ota_zip = tmp_path / "myron_test.zip"
    with zipfile.ZipFile(ota_zip, "w") as zf:
        zf.writestr("META-INF/com/android/metadata", "pre-device=myron\n", compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("payload.bin", payload_bin, compress_type=zipfile.ZIP_STORED)

    class RangeHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(tmp_path), **kw)

        def log_message(self, *a):
            pass

        def do_GET(self):
            data = (tmp_path / self.path.lstrip("/")).read_bytes()
            rng = self.headers.get("Range", "bytes=0-")
            s_str, e_str = rng[6:].split("-", 1)
            s = int(s_str)
            e = min(int(e_str) if e_str else len(data) - 1, len(data) - 1)
            chunk = data[s : e + 1]
            self.send_response(206)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {s}-{e}/{len(data)}")
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk)

    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), RangeHandler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    try:
        url = f"http://127.0.0.1:{port}/myron_test.zip"
        sess = CloudSession(url)
        info = sess.open()
        assert info.mode == "zip_payload"
        assert info.security_patch == "2026-09-01"
        assert [it.name for it in info.items] == ["boot.img", "vendor_boot.img"]

        dev_store = DeviceStateStore()
        dev_store.set_device_info(DeviceInfo(serial="s1", connection_mode="fastboot", product="myron"))
        page = CloudExtractPage(I18nManager("vi"), device_store=dev_store)
        page._on_inspect_ok(sess, info)
        page._set_visible_checked(True)
        assert page._selection_map == {1: True, 2: True}

        out_dir = tmp_path / "extracted"
        worker = CloudExtractWorker(sess, info.items, out_dir, workers=2)
        summaries: list[CloudExtractSummary] = []
        worker.finished_summary.connect(summaries.append)
        worker.run()

        assert len(summaries) == 1
        assert summaries[0].succeeded == 2
        assert (out_dir / "boot.img").read_bytes() == expected_boot
        assert (out_dir / "vendor_boot.img").read_bytes() == vboot_b0

        page._on_extract_finished(summaries[0])
        assert not page._send_quick_flash_btn.isHidden()
        assert not page._send_vboot_btn.isHidden()

        quick_handoffs: list[str] = []
        vboot_handoffs: list[str] = []
        page.open_in_quick_flash_requested.connect(quick_handoffs.append)
        page.open_in_vendor_boot_requested.connect(vboot_handoffs.append)
        page._handoff_to_quick_flash()
        page._handoff_to_vendor_boot()
        assert Path(quick_handoffs[0]).name == "boot.img"
        assert Path(vboot_handoffs[0]).name == "vendor_boot.img"

        sess.close()
        page.close()
        page.deleteLater()
    finally:
        httpd.shutdown()
