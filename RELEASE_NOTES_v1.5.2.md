## Xiaomi Recovery-to-Fastboot Studio v1.5.2

### Tiếng Việt — Thay đổi

#### Khôi phục icon MI, bỏ viền đen & đồng nhất màu giao diện
- **Khôi phục logo `MI` quen thuộc**: chuyển icon ứng dụng từ tia sét về lại biểu tượng **`MI` trắng** gọn sắc trên nền bo góc vuông (`squircle`) **xanh Cobalt Blue (`#2563EB` → `#1947A6`)** — đồng nhất hoàn toàn với giao diện **Cobalt Bento** của ứng dụng.
- **Loại bỏ hoàn toàn nền/viền đen bên ngoài**: 4 góc của icon trong suốt tuyệt đối (`alpha = 0`), không còn khung đen bao quanh file `.exe` trong File Explorer, taskbar hay thanh tiêu đề.
- **Tạo lại `app_icon.ico` đa kích thước sắc nét**: nhúng đủ **7 frame PNG 32-bit ARGB** (`16 / 24 / 32 / 48 / 64 / 128 / 256 px`).
- **Đồng bộ xuyên suốt ứng dụng & Linux**: cập nhật glyph `brand` ở góc trên bên trái (`#BrandTile`) và icon SVG desktop trên Linux (`packaging/linux/xiaomi-recovery-to-fastboot.svg`) dùng cùng một thiết kế `MI` xanh Cobalt.
- **Kiểm thử tự động**: cập nhật `tests/test_icon.py` xác minh 4 góc trong suốt, màu nền Cobalt Blue, nét `MI` trắng, đồng bộ SVG Windows/Linux và đủ 7 frame ICO. Toàn bộ **76 test pass**.

#### Tương thích
- Không thay đổi tính năng, cấu hình hay quy trình flash. Chỉ cập nhật tài nguyên icon và đồng bộ hiển thị.

### Tệp tải về
- **Windows 10/11 (x64):** `XiaomiRecoveryToFastbootStudio.exe`
- **Linux CachyOS / Arch (x64):** `XiaomiRecoveryToFastbootStudio-linux-x64.tar.gz`
- **Linux Ubuntu / Debian / Mint (amd64):** `xiaomi-recovery-to-fastboot-studio_1.5.2_amd64.deb`

---

### English — Changes

#### Restored MI app icon, removed dark border & unified Cobalt Blue colors
- **Restored the classic `MI` logo**: switched the app icon back to a crisp white **`MI`** glyph on a borderless **Cobalt Blue squircle (`#2563EB` → `#1947A6`)**, matching the app's **Cobalt Bento** visual identity.
- **Eliminated the outer dark plate/border**: all four icon corners are fully transparent (`alpha = 0`), removing the black frame around the `.exe` in File Explorer, taskbar, and window title bar.
- **Regenerated multi-resolution `app_icon.ico`**: embeds all **7 lossless 32-bit ARGB PNG frames** (`16 / 24 / 32 / 48 / 64 / 128 / 256 px`).
- **In-app & Linux parity**: aligned the sidebar `#BrandTile` glyph (`SVG_PATHS["brand"]`) and Linux desktop SVG (`packaging/linux/xiaomi-recovery-to-fastboot.svg`) with the same Cobalt Blue `MI` artwork.
- **Automated tests**: updated `tests/test_icon.py` to assert transparent corners, Cobalt Blue tile fill, white `MI` stroke, Windows/Linux SVG parity, and 7 ICO frames. All **76 tests pass**.

#### Compatibility
- No feature, settings, or flashing behavior changes. Icon assets and UI brand mark only.

### Release Assets
- **Windows 10/11 (x64):** `XiaomiRecoveryToFastbootStudio.exe`
- **Linux CachyOS / Arch (x64):** `XiaomiRecoveryToFastbootStudio-linux-x64.tar.gz`
- **Linux Ubuntu / Debian / Mint (amd64):** `xiaomi-recovery-to-fastboot-studio_1.5.2_amd64.deb`
