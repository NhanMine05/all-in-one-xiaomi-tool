"""Kiểm thử cổng ẩn/mở khóa tính năng riêng bằng tệp khóa SHA-256."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from core import feature_gate


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_verify_activate_and_deactivate_owner_key_with_sha256(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample_secret = b"TEST-OWNER-KEY-LINE\nabcdef0123456789\n"
    expected_hash = feature_gate.compute_key_digest(sample_secret)
    monkeypatch.setattr(feature_gate, "OWNER_KEY_SHA256", expected_hash)

    app_root = tmp_path / "app"
    app_root.mkdir()
    assert feature_gate.is_owner_unlocked(app_root) is False

    # Tệp giả / rỗng / quá lớn đều bị từ chối
    bad_key = tmp_path / "fake.key"
    bad_key.write_bytes(b"wrong-key-data")
    assert feature_gate.verify_owner_key_file(bad_key) is False
    assert feature_gate.activate_owner_key_file(bad_key, app_root=app_root) is False
    assert feature_gate.is_owner_unlocked(app_root) is False

    # Tệp khóa đúng (kể cả khi đổi sang CRLF trên Windows) phải khớp SHA-256 và sao chép vào app_root
    good_key = tmp_path / "shared_owner.key"
    good_key.write_bytes(sample_secret.replace(b"\n", b"\r\n"))
    assert feature_gate.verify_owner_key_file(good_key) is True
    assert feature_gate.activate_owner_key_file(good_key, app_root=app_root) is True
    assert (app_root / feature_gate.OWNER_KEY_FILENAME).is_file()
    assert feature_gate.is_owner_unlocked(app_root) is True

    # Gỡ khóa phải xóa tệp trong app_root và khóa lại ngay
    assert feature_gate.deactivate_owner_key(app_root=app_root) is True
    assert not (app_root / feature_gate.OWNER_KEY_FILENAME).exists()
    assert feature_gate.is_owner_unlocked(app_root) is False


def test_main_window_hides_gated_pages_by_default_and_unlocks_on_key_drop(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core import config_store as cs_mod
    from core.cloud_extractor import CloudExtractSummary
    from ui import main_window as mw_mod
    from ui.main_window import MainWindow

    sample_secret = b"TEST-DROP-OWNER-KEY\n9876543210fedcba\n"
    expected_hash = feature_gate.compute_key_digest(sample_secret)
    app_root = tmp_path / "app_root"
    app_root.mkdir()

    monkeypatch.setattr(feature_gate, "OWNER_KEY_SHA256", expected_hash)
    monkeypatch.setattr(feature_gate, "get_app_root", lambda: app_root)

    orig_init = cs_mod.ConfigStore.__init__

    def isolated_init(self, config_path=None):
        orig_init(self, config_path=config_path or (tmp_path / "gate_config.json"))

    monkeypatch.setattr(cs_mod.ConfigStore, "__init__", isolated_init)
    monkeypatch.setattr(MainWindow, "_run_driver_check", lambda self: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)

    win = MainWindow()
    try:
        # Mặc định bị ẩn: Vendor Boot No-AVB, Vá ABL / SuperFastboot và K100 Pro / Max Tool
        assert win._owner_unlocked is False
        assert win._nav_buttons[win.PAGE_VENDOR_BOOT].isHidden() is True
        assert win._nav_buttons[win.PAGE_ABL_PATCHER].isHidden() is True
        assert win._nav_buttons[win.PAGE_TOOLKIT].isHidden() is True
        assert win._overview_page._qk_row_buttons["vendor_boot"].isHidden() is True
        assert win._overview_page._qk_all_target == "tools"
        assert win._settings_page._owner_panel.isHidden() is True

        # Tìm nhanh không lộ các trang bị ẩn
        for hidden_query in ("vendor_boot", "noavb", "abl", "superfastboot", "efisp", "k100", "unlock", "root"):
            assert win._match_quick_search(hidden_query) == []
        assert len(win._match_quick_search("")) == len(win.NAV_DEFS) - 3

        # Cố tình gọi switch_page sang trang bị ẩn sẽ quay về Tổng quan
        for gated_page in (win.PAGE_ABL_PATCHER, win.PAGE_VENDOR_BOOT, win.PAGE_TOOLKIT):
            win.switch_page(gated_page)
            assert win._active_page_idx == win.PAGE_OVERVIEW

        # Cloud Extractor cũng ẩn nút handoff sang Vendor Boot / ABL khi chưa mở khóa
        vboot_img = tmp_path / "vendor_boot.img"
        abl_img = tmp_path / "abl.img"
        vboot_img.write_bytes(b"VNDRBOOT")
        abl_img.write_bytes(b"\x7fELF_FVH")
        summary = CloudExtractSummary(
            succeeded=2,
            total=2,
            elapsed_sec=0.1,
            downloaded_bytes=16,
            source_total_bytes=16,
            cancelled=False,
            output_dir=tmp_path,
            extracted_paths=[vboot_img, abl_img],
        )
        win._cloud_extract_page._on_extract_finished(summary)
        assert win._cloud_extract_page._send_vboot_btn.isHidden() is True
        assert win._cloud_extract_page._send_abl_btn.isHidden() is True

        def _drop_file(path: Path) -> None:
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(path))])
            event = QDropEvent(
                QPointF(10, 10),
                Qt.DropAction.CopyAction,
                mime,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            win.dropEvent(event)

        # Thả tệp .key giả -> vẫn bị khóa
        fake_key = tmp_path / "fake.key"
        fake_key.write_bytes(b"not-valid")
        _drop_file(fake_key)
        assert win._owner_unlocked is False
        assert win._nav_buttons[win.PAGE_ABL_PATCHER].isHidden() is True

        # Thả tệp .key hợp lệ -> mở khóa tức thì toàn bộ bề mặt UI
        valid_key = tmp_path / "aio_owner.key"
        valid_key.write_bytes(sample_secret)
        _drop_file(valid_key)
        assert win._owner_unlocked is True
        assert win._nav_buttons[win.PAGE_VENDOR_BOOT].isHidden() is False
        assert win._nav_buttons[win.PAGE_ABL_PATCHER].isHidden() is False
        assert win._nav_buttons[win.PAGE_TOOLKIT].isHidden() is False
        assert win._overview_page._qk_row_buttons["vendor_boot"].isHidden() is False
        assert win._overview_page._qk_all_target == "toolkit"
        assert win._settings_page._owner_panel.isHidden() is False
        assert win._cloud_extract_page._send_vboot_btn.isHidden() is False
        assert win._cloud_extract_page._send_abl_btn.isHidden() is False
        assert win.PAGE_ABL_PATCHER in [m.page_index for m in win._match_quick_search("abl")]
        assert win.PAGE_VENDOR_BOOT in [m.page_index for m in win._match_quick_search("vendor_boot")]
        assert win.PAGE_TOOLKIT in [m.page_index for m in win._match_quick_search("k100")]

        # Chuyển sang trang K100 rồi tắt mở khóa -> tự động quay về Tổng quan và ẩn lại ngay
        win.switch_page(win.PAGE_TOOLKIT)
        assert win._active_page_idx == win.PAGE_TOOLKIT
        win.deactivate_owner_unlock()
        assert win._owner_unlocked is False
        assert win._active_page_idx == win.PAGE_OVERVIEW
        assert win._nav_buttons[win.PAGE_ABL_PATCHER].isHidden() is True
        assert win._nav_buttons[win.PAGE_VENDOR_BOOT].isHidden() is True
        assert win._nav_buttons[win.PAGE_TOOLKIT].isHidden() is True
        assert win._overview_page._qk_all_target == "tools"
        assert not (app_root / feature_gate.OWNER_KEY_FILENAME).exists()
        assert mw_mod.is_owner_unlocked() is False
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()
