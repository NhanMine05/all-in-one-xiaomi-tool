"""Unit and Qt UI tests for Cloud Extractor (HTTP Range OTA payload.bin / ZIP & Xiaomi ROM Lookup)."""

from __future__ import annotations

import bz2
import hashlib
import http.server
import lzma
import os
import socketserver
import struct
import threading
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from core.cloud_extractor import (
    CloudExtractSummary,
    CloudExtractWorker,
    CloudSession,
    parse_rom_zip_metadata,
    parse_xiaomirom_region_zips,
    parse_xiaomirom_series_links,
)
from core.device_manager import DeviceStateStore
from core.i18n import I18nManager
from core.models import DeviceInfo
from ui.cloud_extract_page import CloudExtractPage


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
    assert entries[0].url.endswith("/OS4.0.8.0.XPMCNXM/myron-ota_full-OS4.0.8.0.XPMCNXM-user-17.0-ca83a8bdc4.zip")
    assert parse_rom_zip_metadata("miui_FUXI_OS1.0.8.0.UMCCNXM_123456789a_14.0.zip") == (
        "OS1.0.8.0.UMCCNXM",
        "14.0",
    )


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
