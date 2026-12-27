## Xiaomi Recovery-to-Fastboot Studio v1.5.1

### Tiếng Việt — Thay đổi

#### Sửa icon ứng dụng (bỏ nền/viền đen)
- **Thiết kế lại icon**: thay ô vuông tối có viền bao quanh bằng **tia sét cam `#FF7A26` trên nền trong suốt** — không còn khung, không còn mảng đen phía sau.
- **Sửa file icon bị vỡ nét**: `app_icon.ico` cũ là một bitmap 16px bị phóng to cho mọi kích thước. Nay được render lại thành **7 frame thật** `16 / 24 / 32 / 48 / 64 / 128 / 256 px` (PNG + alpha), sắc nét ở title bar, taskbar, Alt-Tab và File Explorer.
- **Dùng đúng icon lúc chạy**: cửa sổ chính và `QApplication` dùng chung `app_icon()` thay cho glyph "brand" (khung vuông rỗng) trước đây; icon trên thanh tiêu đề giờ là tia sét, không còn ô viền mờ.
- **Đồng bộ Linux**: SVG desktop (`xiaomi-recovery-to-fastboot.svg`) dùng cùng thiết kế; `build.spec` bundle thêm file vector nguồn để icon luôn render từ SVG.
- **Kiểm thử**: thêm `tests/test_icon.py` kiểm tra góc trong suốt, màu tia sét và số frame của ICO. Toàn bộ **76 test pass**.

#### Tương thích
- Không thay đổi tính năng, cấu hình hay quy trình flash. Chỉ thay tài nguyên icon và cách nạp icon.

### Tệp tải về
- **Windows 10/11 (x64):** `XiaomiRecoveryToFastbootStudio.exe`
- **Linux CachyOS / Arch (x64):** `XiaomiRecoveryToFastbootStudio-linux-x64.tar.gz`
- **Linux Ubuntu / Debian / Mint (amd64):** `xiaomi-recovery-to-fastboot-studio_1.5.1_amd64.deb`

---

### English — Changes

#### App icon fix (no dark plate or border)
- **Redesigned icon**: the dark rounded-square plate with an outline is replaced by a **transparent orange bolt (`#FF7A26`)** — no frame, no black backing.
- **Fixed the broken icon file**: the previous `app_icon.ico` was a single 16 px bitmap upscaled to every size. It is now generated as **7 real frames** at `16 / 24 / 32 / 48 / 64 / 128 / 256 px` (PNG + alpha), crisp in the title bar, taskbar, Alt-Tab and File Explorer.
- **Uses the real icon at runtime**: `QApplication` and the main window now share `app_icon()` instead of the thin "brand" outline glyph, so the title bar shows the bolt rather than a faint empty box.
- **Linux parity**: the desktop SVG (`xiaomi-recovery-to-fastboot.svg`) uses the same artwork, and `build.spec` bundles the vector source so the icon always renders from SVG.
- **Tests**: added `tests/test_icon.py` covering transparent corners, bolt color and ICO frame count. All **76 tests pass**.

#### Compatibility
- No feature, settings or flashing changes. Only the icon asset and how it is loaded.

### Release Assets
- **Windows 10/11 (x64):** `XiaomiRecoveryToFastbootStudio.exe`
- **Linux CachyOS / Arch (x64):** `XiaomiRecoveryToFastbootStudio-linux-x64.tar.gz`
- **Linux Ubuntu / Debian / Mint (amd64):** `xiaomi-recovery-to-fastboot-studio_1.5.1_amd64.deb`
