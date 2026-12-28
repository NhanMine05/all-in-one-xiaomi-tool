"""Bộ dựng 4 tab con cho trang K100 Pro / Pro Max Toolkit (`ToolkitPage`).

Tách phần tạo widget giao diện của 4 tab chức năng khỏi `ui/toolkit_page.py` để giữ
controller điều phối worker, trạng thái thiết bị và xử lý sự kiện gọn gàng, dễ bảo trì.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Tuple

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.k100_toolkit import MANUAL_COMMAND_PRESETS

if TYPE_CHECKING:
    from ui.toolkit_page import ToolkitPage

SCREEN_RECORD_MIN_SEC = 5
SCREEN_RECORD_MAX_SEC = 180
SCREEN_RECORD_DEFAULT_SEC = 30
WIFI_PAIR_CODE_MAX_WIDTH = 95


def wrap_in_scroll_area(inner_widget: QWidget) -> QScrollArea:
    """Bọc một tab con trong QScrollArea không viền để cuộn mượt trên màn hình nhỏ."""
    scroll_area = QScrollArea()
    scroll_area.setWidgetResizable(True)
    scroll_area.setFrameShape(QFrame.Shape.NoFrame)
    scroll_area.setWidget(inner_widget)
    return scroll_area


def create_section_panel(title: str, subtitle: str = "") -> Tuple[QFrame, QVBoxLayout]:
    """Tạo thẻ panel chuẩn kèm tiêu đề mục và dòng mô tả phụ tùy chọn."""
    frame = QFrame()
    frame.setProperty("panel", True)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)

    title_label = QLabel(title)
    title_label.setProperty("role", "sectionTitle")
    layout.addWidget(title_label)

    if subtitle:
        subtitle_label = QLabel(subtitle)
        subtitle_label.setWordWrap(True)
        subtitle_label.setProperty("role", "secondary")
        layout.addWidget(subtitle_label)

    return frame, layout


def build_unlock_tab(page: ToolkitPage) -> QWidget:
    """Tab 1: Các thao tác Mở khóa chuẩn, Giả khóa BL, Gỡ giả khóa và cứu Chấm than đỏ."""
    tab_widget = QWidget()
    tab_layout = QVBoxLayout(tab_widget)
    tab_layout.setContentsMargins(8, 8, 8, 8)
    tab_layout.setSpacing(10)

    locked_panel, locked_layout = create_section_panel(
        "Dành cho máy chưa mở khóa (Full Unlock / Fake-Lock)",
        "Cảnh báo: [1-1] và [1-2] sẽ XÓA toàn bộ dữ liệu. [2] và [3] GIỮ dữ liệu. Luôn sao lưu trước khi thao tác.",
    )
    locked_grid = QGridLayout()
    locked_grid.setSpacing(8)

    unlock_key_btn = QPushButton("[1-2] Mở khóa chuẩn + KernelSU (Phím cứng - Khuyên dùng, Xóa DL)")
    unlock_key_btn.setProperty("variant", "danger")
    unlock_key_btn.clicked.connect(page._run_f1_key)

    unlock_auto_btn = QPushButton("[1-1] Mở khóa chuẩn + KernelSU (Tự động Fastboot cam, Xóa DL)")
    unlock_auto_btn.setProperty("variant", "danger")
    unlock_auto_btn.clicked.connect(page._run_f1_auto)

    fake_lock_keep_btn = QPushButton("[2] Cài giả khóa BL + KernelSU (Giữ DL)")
    fake_lock_keep_btn.clicked.connect(page._run_f2)

    fake_lock_unlock_btn = QPushButton("[3] Giả khóa + Mở khóa Superfastboot (Giữ DL)")
    fake_lock_unlock_btn.clicked.connect(page._run_f3)

    locked_grid.addWidget(unlock_key_btn, 0, 0)
    locked_grid.addWidget(unlock_auto_btn, 0, 1)
    locked_grid.addWidget(fake_lock_keep_btn, 1, 0)
    locked_grid.addWidget(fake_lock_unlock_btn, 1, 1)
    locked_layout.addLayout(locked_grid)
    tab_layout.addWidget(locked_panel)

    unlocked_panel, unlocked_layout = create_section_panel(
        "Dành cho máy đã mở khóa / khôi phục sau gián đoạn",
        "Gỡ giả khóa [5] có thể chạy lặp lại nhiều lần nếu lần trước bị đứt giữa chừng (khi màn hình hiện chấm than đỏ).",
    )
    unlocked_grid = QGridLayout()
    unlocked_grid.setSpacing(8)

    fbflash_fake_btn = QPushButton("[4] Đã mở khóa → Cài giả khóa + KernelSU (Xóa DL)")
    fbflash_fake_btn.clicked.connect(page._run_f4)

    remove_fakelock_btn = QPushButton("[5] Gỡ giả khóa BL / Trả abl gốc + erase efisp (Xóa DL)")
    remove_fakelock_btn.setProperty("variant", "danger")
    remove_fakelock_btn.clicked.connect(page._run_f5)

    unlock_only_btn = QPushButton("[10] Chỉ mở khóa Superfastboot (unlock + critical, Giữ DL)")
    unlock_only_btn.clicked.connect(page._run_f10)

    redbang_guide_btn = QPushButton("[16] Hướng dẫn tự cứu Chấm than đỏ")
    redbang_guide_btn.clicked.connect(page._show_redbang_guide)

    unlocked_grid.addWidget(fbflash_fake_btn, 0, 0)
    unlocked_grid.addWidget(remove_fakelock_btn, 0, 1)
    unlocked_grid.addWidget(unlock_only_btn, 1, 0)
    unlocked_grid.addWidget(redbang_guide_btn, 1, 1)
    unlocked_layout.addLayout(unlocked_grid)
    tab_layout.addWidget(unlocked_panel)
    tab_layout.addStretch(1)
    return tab_widget


def build_root_tab(page: ToolkitPage) -> QWidget:
    """Tab 2: Lấy quyền Root tạm thời (98260/64560), Root/Gỡ Root 1 chạm, Sao lưu và Sửa allow_shell."""
    tab_widget = QWidget()
    tab_layout = QVBoxLayout(tab_widget)
    tab_layout.setContentsMargins(8, 8, 8, 8)
    tab_layout.setSpacing(10)

    exploit_panel, exploit_layout = create_section_panel(
        "[8] Lấy quyền Root tạm thời 1 chạm & [15-6] Chọn phương thức exploit",
        "98260 (mặc định, 15~80s/vòng): hỗ trợ 306/307/308/310/404/405/406/407/408/409. "
        "64560 (dự phòng): hỗ trợ 306/404/405. Tự cài su daemon tại /data/local/tmp/su (mất sau reboot).",
    )
    exploit_row = QHBoxLayout()
    exploit_row.setSpacing(8)

    auto_root_btn = QPushButton("[8] Lấy quyền tự động (theo mode hiện tại)")
    auto_root_btn.setProperty("variant", "primary")
    auto_root_btn.clicked.connect(lambda: page._run_getroot(None))

    cve_98260_btn = QPushButton("Chạy CVE-2026-98260")
    cve_98260_btn.clicked.connect(lambda: page._run_getroot("98260"))

    cve_64560_btn = QPushButton("Chạy CVE-2026-64560")
    cve_64560_btn.clicked.connect(lambda: page._run_getroot("64560"))

    toggle_mode_btn = QPushButton("[15-6] Đổi mặc định 98260 ↔ 64560")
    toggle_mode_btn.clicked.connect(page._toggle_root_mode)

    for button in (auto_root_btn, cve_98260_btn, cve_64560_btn, toggle_mode_btn):
        exploit_row.addWidget(button)
    exploit_layout.addLayout(exploit_row)
    tab_layout.addWidget(exploit_panel)

    partition_panel, partition_layout = create_section_panel(
        "[12] Root / [13] Gỡ Root 1 chạm & [15-5] Sửa quyền Shell KSU & [6] Sao lưu",
        "[12] & [13] flash cả init_boot_a + init_boot_b (máy phải đã mở khóa BL, giữ dữ liệu). "
        "[6] dump abl_a, abl_b, init_boot_a, init_boot_b, efisp vào _backup/.",
    )
    partition_grid = QGridLayout()
    partition_grid.setSpacing(8)

    root_oneclick_btn = QPushButton("[12] Root 1 chạm (Flash KSU init_boot_a/b + cài APK)")
    root_oneclick_btn.setProperty("variant", "primary")
    root_oneclick_btn.clicked.connect(lambda: page._run_f12_f13(patched=True))

    unroot_oneclick_btn = QPushButton("[13] Gỡ Root 1 chạm (Trả init_boot gốc + gỡ KSU APK)")
    unroot_oneclick_btn.clicked.connect(lambda: page._run_f12_f13(patched=False))

    backup_parts_btn = QPushButton("[6] Sao lưu 5 phân vùng (abl_a/b, init_boot_a/b, efisp)")
    backup_parts_btn.clicked.connect(page._run_backup)

    allow_shell_btn = QPushButton("[15-5] Sửa cấp quyền shell KSU (allow_shell=1)")
    allow_shell_btn.clicked.connect(page._run_allow_shell)

    partition_grid.addWidget(root_oneclick_btn, 0, 0)
    partition_grid.addWidget(unroot_oneclick_btn, 0, 1)
    partition_grid.addWidget(backup_parts_btn, 1, 0)
    partition_grid.addWidget(allow_shell_btn, 1, 1)
    partition_layout.addLayout(partition_grid)
    tab_layout.addWidget(partition_panel)
    tab_layout.addStretch(1)
    return tab_widget


def build_apps_play_tab(page: ToolkitPage) -> QWidget:
    """Tab 3: Cài APK/Module hàng loạt, Scrcpy, ADB không dây, Chụp/Quay màn hình và OTA."""
    tab_widget = QWidget()
    tab_layout = QVBoxLayout(tab_widget)
    tab_layout.setContentsMargins(8, 8, 8, 8)
    tab_layout.setSpacing(10)

    # Mục 1: APK, KernelSU Manager & Modules
    apk_panel, apk_layout = create_section_panel(
        "[15-8] KernelSU Manager · [15-9] Cài APK · [15-10] Cài hàng loạt Module",
        "Tắt 4 cờ chặn USB install trước khi đẩy vào /data/local/tmp và chạy pm install. "
        "Hỗ trợ .apk, .apks, .xapk, .apkm và module .zip (KernelSU/APatch/Magisk).",
    )
    apk_row = QHBoxLayout()
    install_ksu_btn = QPushButton("[15-8] Cài/Cập nhật KernelSU APK")
    install_ksu_btn.clicked.connect(page._run_install_ksu_apk)
    pick_apk_btn = QPushButton("[15-9] Chọn APK/XAPK...")
    pick_apk_btn.clicked.connect(page._pick_apks)
    pick_apk_dir_btn = QPushButton("Thư mục APK...")
    pick_apk_dir_btn.clicked.connect(page._pick_apk_dir)
    pick_module_btn = QPushButton("[15-10] Chọn Module .zip...")
    pick_module_btn.clicked.connect(page._pick_modules)
    pick_module_dir_btn = QPushButton("Thư mục Module...")
    pick_module_dir_btn.clicked.connect(page._pick_module_dir)
    for button in (
        install_ksu_btn,
        pick_apk_btn,
        pick_apk_dir_btn,
        pick_module_btn,
        pick_module_dir_btn,
    ):
        apk_row.addWidget(button)
    apk_layout.addLayout(apk_row)
    tab_layout.addWidget(apk_panel)

    # Mục 2: [15-1] Phản chiếu màn hình Scrcpy
    scrcpy_panel, scrcpy_layout = create_section_panel(
        "[15-1] Phản chiếu màn hình (Scrcpy từ bin/scrcpy hoặc ToolManager)"
    )
    scrcpy_row = QHBoxLayout()
    page._sc_quality = QComboBox()
    page._sc_quality.addItem("Mượt (1280 / 4Mbps / 30fps)", "smooth")
    page._sc_quality.addItem("Cân bằng (1920 / 8Mbps - Mặc định)", "balanced")
    page._sc_quality.addItem("Sắc nét (Gốc / 16Mbps)", "sharp")
    page._sc_quality.setCurrentIndex(1)
    page._sc_ro = QCheckBox("Chỉ xem (--no-control)")
    page._sc_off = QCheckBox("Tắt màn hình máy")
    page._sc_rec = QCheckBox("Quay video → _out/")
    launch_scrcpy_btn = QPushButton("Mở Scrcpy")
    launch_scrcpy_btn.setProperty("variant", "primary")
    launch_scrcpy_btn.clicked.connect(page._run_scrcpy)
    scrcpy_row.addWidget(page._sc_quality, 1)
    scrcpy_row.addWidget(page._sc_ro)
    scrcpy_row.addWidget(page._sc_off)
    scrcpy_row.addWidget(page._sc_rec)
    scrcpy_row.addWidget(launch_scrcpy_btn)
    scrcpy_layout.addLayout(scrcpy_row)
    tab_layout.addWidget(scrcpy_panel)

    # Mục 3: [15-2] ADB không dây
    wifi_panel, wifi_layout = create_section_panel("[15-2] ADB Không dây (Wireless ADB)")
    wifi_inputs_row = QHBoxLayout()
    page._wifi_pair_addr = QLineEdit()
    page._wifi_pair_addr.setPlaceholderText("IP:Cổng ghép đôi (vd 192.168.1.5:37123)")
    page._wifi_pair_code = QLineEdit()
    page._wifi_pair_code.setPlaceholderText("Mã 6 số")
    page._wifi_pair_code.setMaximumWidth(WIFI_PAIR_CODE_MAX_WIDTH)
    page._wifi_conn_addr = QLineEdit()
    page._wifi_conn_addr.setPlaceholderText("IP:Cổng kết nối (vd 192.168.1.5:5555)")
    wifi_inputs_row.addWidget(page._wifi_pair_addr, 2)
    wifi_inputs_row.addWidget(page._wifi_pair_code)
    wifi_inputs_row.addWidget(page._wifi_conn_addr, 2)
    wifi_layout.addLayout(wifi_inputs_row)

    wifi_actions_row = QHBoxLayout()
    wifi_pair_btn = QPushButton("Ghép đôi & Kết nối (Android 11+)")
    wifi_pair_btn.clicked.connect(page._run_wifi_pair)
    wifi_tcpip_btn = QPushButton("Chuyển TCP/IP 5555 & Kết nối")
    wifi_tcpip_btn.clicked.connect(page._run_wifi_tcpip)
    wifi_disconnect_btn = QPushButton("Ngắt không dây")
    wifi_disconnect_btn.clicked.connect(page._run_wifi_disconnect)
    wifi_usb_btn = QPushButton("Quay về USB")
    wifi_usb_btn.clicked.connect(page._run_wifi_usb)
    for button in (wifi_pair_btn, wifi_tcpip_btn, wifi_disconnect_btn, wifi_usb_btn):
        wifi_actions_row.addWidget(button)
    wifi_layout.addLayout(wifi_actions_row)
    tab_layout.addWidget(wifi_panel)

    # Mục 4: [15-3] Chụp/Quay màn hình & [15-4] Chặn OTA
    media_ota_panel, media_ota_layout = create_section_panel(
        "[15-3] Chụp / Quay màn hình & [15-4] Chặn cập nhật OTA (com.android.updater)"
    )
    media_ota_row = QHBoxLayout()
    screenshot_btn = QPushButton("Chụp màn hình (.png)")
    screenshot_btn.clicked.connect(page._run_screenshot)
    page._rec_sec = QSpinBox()
    page._rec_sec.setRange(SCREEN_RECORD_MIN_SEC, SCREEN_RECORD_MAX_SEC)
    page._rec_sec.setValue(SCREEN_RECORD_DEFAULT_SEC)
    page._rec_sec.setSuffix(" giây")
    record_btn = QPushButton("Quay màn hình (.mp4)")
    record_btn.clicked.connect(page._run_record)
    ota_check_btn = QPushButton("Kiểm tra OTA")
    ota_check_btn.clicked.connect(page._run_ota_check)
    ota_disable_btn = QPushButton("Tắt OTA")
    ota_disable_btn.clicked.connect(lambda: page._run_ota_toggle(False))
    ota_enable_btn = QPushButton("Bật lại OTA")
    ota_enable_btn.clicked.connect(lambda: page._run_ota_toggle(True))
    for widget in (
        screenshot_btn,
        page._rec_sec,
        record_btn,
        ota_check_btn,
        ota_disable_btn,
        ota_enable_btn,
    ):
        media_ota_row.addWidget(widget)
    media_ota_layout.addLayout(media_ota_row)
    tab_layout.addWidget(media_ota_panel)
    tab_layout.addStretch(1)
    return tab_widget


def build_diag_manual_tab(page: ToolkitPage) -> QWidget:
    """Tab 4: Tự kiểm tra SHA-256, chẩn đoán ADB, thu thập log/crash và bảng lệnh thủ công."""
    tab_widget = QWidget()
    tab_layout = QVBoxLayout(tab_widget)
    tab_layout.setContentsMargins(8, 8, 8, 8)
    tab_layout.setSpacing(10)

    diag_panel, diag_layout = create_section_panel(
        "[7] Tự kiểm tra · [15-7] Chẩn đoán · [9] Logs · [14] Giải phóng · Driver & Hỗ trợ"
    )
    diag_grid = QGridLayout()
    diag_grid.setSpacing(8)

    selftest_btn = QPushButton("[7] Tự kiểm tra toàn diện (Files + 7 Payload SHA-256 + ADB)")
    selftest_btn.setProperty("variant", "primary")
    selftest_btn.clicked.connect(page._run_selftest)

    logcat_btn = QPushButton("[15-7] Thu thập Logcat")
    logcat_btn.clicked.connect(page._run_logcat)

    crash_btn = QPushButton("[15-7] Thu thập gói Crash")
    crash_btn.clicked.connect(page._run_crash_bundle)

    fix_adb_btn = QPushButton("[15-7] Sửa ADB Daemon (5037/5038)")
    fix_adb_btn.clicked.connect(page._run_fix_adb)

    release_procs_btn = QPushButton("[14] Giải phóng adb/fastboot & _tmp")
    release_procs_btn.clicked.connect(page._run_release_procs)

    driver_btn = QPushButton("Mở bộ cài Driver Android đi kèm")
    driver_btn.clicked.connect(page._open_bundled_driver)

    outputs_btn = QPushButton("[9] Mở thư mục logs / _out / _backup")
    outputs_btn.clicked.connect(page._open_k100_outputs)

    author_btn = QPushButton("[11]/[17] Thông tin tác giả & hỗ trợ từ xa")
    author_btn.clicked.connect(page._show_author_info)

    diag_grid.addWidget(selftest_btn, 0, 0, 1, 2)
    diag_grid.addWidget(logcat_btn, 1, 0)
    diag_grid.addWidget(crash_btn, 1, 1)
    diag_grid.addWidget(fix_adb_btn, 2, 0)
    diag_grid.addWidget(release_procs_btn, 2, 1)
    diag_grid.addWidget(driver_btn, 3, 0)
    diag_grid.addWidget(outputs_btn, 3, 1)
    diag_grid.addWidget(author_btn, 4, 0, 1, 2)
    diag_layout.addLayout(diag_grid)
    tab_layout.addWidget(diag_panel)

    manual_panel, manual_layout = create_section_panel(
        "Bảng lệnh thủ công (tương đương 手动命令.bat)",
        "Lệnh ghi/xóa (flash, erase, lock, format, -w) sẽ luôn hỏi xác nhận lần 2.",
    )
    preset_row = QHBoxLayout()
    page._preset_combo = QComboBox()
    for preset_label, preset_cmd in MANUAL_COMMAND_PRESETS:
        page._preset_combo.addItem(preset_label, preset_cmd)
    fill_preset_btn = QPushButton("Điền lệnh mẫu")
    fill_preset_btn.clicked.connect(
        lambda: page._manual_cmd_edit.setText(str(page._preset_combo.currentData() or ""))
    )
    preset_row.addWidget(page._preset_combo, 1)
    preset_row.addWidget(fill_preset_btn)
    manual_layout.addLayout(preset_row)

    command_row = QHBoxLayout()
    page._manual_cmd_edit = QLineEdit()
    page._manual_cmd_edit.setPlaceholderText(
        "vd: fastboot getvar unlocked  hoặc  adb devices"
    )
    page._manual_cmd_edit.returnPressed.connect(page._run_manual_cmd)
    run_cmd_btn = QPushButton("Chạy lệnh")
    run_cmd_btn.setProperty("variant", "primary")
    run_cmd_btn.clicked.connect(page._run_manual_cmd)
    command_row.addWidget(page._manual_cmd_edit, 1)
    command_row.addWidget(run_cmd_btn)
    manual_layout.addLayout(command_row)
    tab_layout.addWidget(manual_panel)
    tab_layout.addStretch(1)
    return tab_widget
